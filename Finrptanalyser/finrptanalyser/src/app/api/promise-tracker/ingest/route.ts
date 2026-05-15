// ============================================================
// API Route: POST /api/promise-tracker/ingest
// Document ingestion endpoint
// ============================================================
import { NextRequest, NextResponse } from 'next/server';
import { ingestDocument } from '@/lib/promise-tracker/rag/ingestion';
import { getPvdSupabaseClient } from '@/lib/promise-tracker/supabase-client';
import type { IngestRequest } from '@/lib/promise-tracker/types';

export async function POST(req: NextRequest) {
  try {
    const body = (await req.json()) as IngestRequest;

    if (!body.company_symbol) return NextResponse.json({ error: 'company_symbol required' }, { status: 400 });
    if (!body.doc_type)       return NextResponse.json({ error: 'doc_type required' }, { status: 400 });
    if (!body.title)          return NextResponse.json({ error: 'title required' }, { status: 400 });

    if (!body.text_content && !body.file_content) {
      return NextResponse.json({ error: 'Either text_content or file_content (base64) is required' }, { status: 400 });
    }

    const result = await ingestDocument(body);
    return NextResponse.json(result, { status: 201 });

  } catch (err) {
    console.error('[Ingest API]', err);
    return NextResponse.json(
      { error: err instanceof Error ? err.message : 'Ingestion failed' },
      { status: 500 }
    );
  }
}

// Check ingestion status
export async function GET(req: NextRequest) {
  const jobId = req.nextUrl.searchParams.get('job_id');
  const docId = req.nextUrl.searchParams.get('document_id');

  const db = getPvdSupabaseClient();

  if (jobId) {
    const { data, error } = await db
      .from('pvd_ingestion_jobs')
      .select('*')
      .eq('id', jobId)
      .single();
    if (error) return NextResponse.json({ error: error.message }, { status: 500 });
    return NextResponse.json(data);
  }

  if (docId) {
    const { data, error } = await db
      .from('pvd_documents')
      .select('id, ingestion_status, ingestion_error, word_count')
      .eq('id', docId)
      .single();
    if (error) return NextResponse.json({ error: error.message }, { status: 500 });
    return NextResponse.json(data);
  }

  return NextResponse.json({ error: 'Provide job_id or document_id' }, { status: 400 });
}
