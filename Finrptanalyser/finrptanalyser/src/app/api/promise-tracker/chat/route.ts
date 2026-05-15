// ============================================================
// API Route: POST /api/promise-tracker/chat
// Handles RAG-based Q&A over company documents
// ============================================================
import { NextRequest, NextResponse } from 'next/server';
import { getPvdSupabaseClient, getOrCreateCompany } from '@/lib/promise-tracker/supabase-client';
import {
  retrieveRelevantChunks,
  retrieveGuidanceChunks,
  retrieveAuditorChunks,
  retrieveRPTChunks,
  buildContext,
  deduplicateChunks,
} from '@/lib/promise-tracker/rag/retrieval';
import { generateChatAnswer } from '@/lib/promise-tracker/chains/insight-generator';
import type { ChatRequest, ChatResponse, SourceReference } from '@/lib/promise-tracker/types';

// Detect query intent to route to the right retriever
function detectQueryIntent(query: string): string[] {
  const q = query.toLowerCase();
  const intents: string[] = ['general'];

  if (/\b(promise|guidance|target|expect|guide|outlook|forecast)\b/.test(q)) {
    intents.push('guidance');
  }
  if (/\b(auditor|audit|qualification|emphasis|going concern|kam)\b/.test(q)) {
    intents.push('auditor');
  }
  if (/\b(related party|rpt|promoter|subsidiary|arm.?s.?length)\b/.test(q)) {
    intents.push('rpt');
  }
  if (/\b(suspicious|unusual|fraud|diversion|investigation|penalty|sebi)\b/.test(q)) {
    intents.push('unusual');
  }
  if (/\b(deliver|result|actual|achieved|performance|hit rate|credibility)\b/.test(q)) {
    intents.push('delivery');
  }

  return intents;
}

export async function POST(req: NextRequest) {
  const startTime = Date.now();

  try {
    const body = (await req.json()) as ChatRequest;
    const { message, session_id, company_symbol, fiscal_year, fiscal_quarter, doc_types } = body;

    if (!message?.trim()) {
      return NextResponse.json({ error: 'message is required' }, { status: 400 });
    }

    const db = getPvdSupabaseClient();

    // Resolve or create chat session
    let sessionId = session_id;
    let companyId: string | undefined;

    if (company_symbol) {
      const company = await getOrCreateCompany(company_symbol, undefined, true);
      companyId = company?.id;
    }

    if (!sessionId) {
      const { data: session, error } = await db
        .from('pvd_chat_sessions')
        .insert({
          company_id: companyId,
          title:      message.slice(0, 60),
        })
        .select()
        .single();
      if (error) throw error;
      sessionId = session.id;
    }

    // Save user message
    await db.from('pvd_chat_messages').insert({
      session_id: sessionId,
      role:       'user',
      content:    message,
    });

    // Retrieve chat history (last 6 turns)
    const { data: history } = await db
      .from('pvd_chat_messages')
      .select('role, content')
      .eq('session_id', sessionId)
      .order('created_at', { ascending: false })
      .limit(12);

    const chatHistory = (history ?? [])
      .reverse()
      .slice(0, -1) // exclude current message
      .map(m => ({ role: m.role as 'user' | 'assistant', content: m.content }));

    // Detect intent and retrieve from multiple sources
    const intents = detectQueryIntent(message);
    const retrievals = await Promise.allSettled([
      // Always do a general retrieval — wider net for dense docs
      retrieveRelevantChunks(message, {
        companyId,
        docTypes:       doc_types,
        matchCount:     20,
        matchThreshold: 0.15,
      }),
      // Intent-specific retrievals
      intents.includes('guidance')
        ? retrieveGuidanceChunks(companyId ?? '', message, { matchCount: 6 })
        : Promise.resolve({ chunks: [], sources: [] }),
      intents.includes('auditor')
        ? retrieveAuditorChunks(companyId ?? '', message)
        : Promise.resolve({ chunks: [], sources: [] }),
      intents.includes('rpt')
        ? retrieveRPTChunks(companyId ?? '', message)
        : Promise.resolve({ chunks: [], sources: [] }),
    ]);

    // Merge and deduplicate chunks
    let allChunks = retrievals
      .filter(r => r.status === 'fulfilled')
      .flatMap(r => (r as PromiseFulfilledResult<{ chunks: unknown[] }>).value.chunks);

    allChunks = deduplicateChunks(allChunks as Parameters<typeof deduplicateChunks>[0]);

    // Short-circuit: if no chunks found, skip Claude entirely
    if (allChunks.length === 0) {
      const notAvailableAnswer = `This information is not available in the indexed documents for ${company_symbol ?? 'this company'}. ` +
        `Please ingest the relevant filing first — use the "Fetch Docs" button to discover and import documents from BSE/NSE.`;

      await db.from('pvd_chat_messages').insert({
        session_id: sessionId,
        role:       'assistant',
        content:    notAvailableAnswer,
        sources:    [],
        model_used: 'none',
        latency_ms: Date.now() - startTime,
      });

      return NextResponse.json({
        session_id:  sessionId!,
        message_id:  'not-available',
        answer:      notAvailableAnswer,
        sources:     [],
        latency_ms:  Date.now() - startTime,
      } satisfies ChatResponse);
    }

    // Build context for LLM
    const context = buildContext(allChunks as Parameters<typeof buildContext>[0]);

    // Collect unique doc types from retrieved chunks (for the system prompt)
    const indexedDocTypes = [
      ...new Set(
        (allChunks as Array<{ document?: { doc_type?: string } }>)
          .map(c => c.document?.doc_type)
          .filter(Boolean) as string[]
      ),
    ];

    // Get company name for system prompt
    let companyName: string | undefined;
    if (companyId) {
      const { data: co } = await db.from('pvd_companies').select('name').eq('id', companyId).single();
      companyName = co?.name;
    }

    // Generate answer
    const answer = await generateChatAnswer({
      query:       message,
      context,
      companyName,
      indexedDocTypes,
      chatHistory,
    });

    // Collect sources
    const sources: SourceReference[] = retrievals
      .filter(r => r.status === 'fulfilled')
      .flatMap(r => (r as PromiseFulfilledResult<{ sources: SourceReference[] }>).value.sources)
      .filter((s, i, arr) => arr.findIndex(x => x.chunk_id === s.chunk_id) === i)
      .slice(0, 8);

    const latency = Date.now() - startTime;

    // Save assistant message
    const { data: savedMsg } = await db
      .from('pvd_chat_messages')
      .insert({
        session_id:  sessionId,
        role:        'assistant',
        content:     answer,
        sources:     sources,
        model_used:  'claude-sonnet-4-5',
        latency_ms:  latency,
      })
      .select()
      .single();

    const response: ChatResponse = {
      session_id:  sessionId!,
      message_id:  savedMsg?.id ?? 'unknown',
      answer,
      sources,
      latency_ms:  latency,
    };

    return NextResponse.json(response);

  } catch (err) {
    console.error('[Chat API]', err);
    return NextResponse.json(
      { error: err instanceof Error ? err.message : 'Internal server error' },
      { status: 500 }
    );
  }
}

export async function GET(req: NextRequest) {
  const sessionId = req.nextUrl.searchParams.get('session_id');
  if (!sessionId) return NextResponse.json({ error: 'session_id required' }, { status: 400 });

  const db = getPvdSupabaseClient();
  const { data, error } = await db
    .from('pvd_chat_messages')
    .select('*')
    .eq('session_id', sessionId)
    .order('created_at', { ascending: true });

  if (error) return NextResponse.json({ error: error.message }, { status: 500 });
  return NextResponse.json({ messages: data });
}
