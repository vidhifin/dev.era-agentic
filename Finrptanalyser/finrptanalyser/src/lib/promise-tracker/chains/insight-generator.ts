// ============================================================
// Chain 4: Insight Generator
// Auto-generates key insights from all the extracted data
// Credibility scoring, trend analysis, red flag synthesis
// ============================================================
import Anthropic from '@anthropic-ai/sdk';
import { getPvdSupabaseClient, getGuidanceHitRate } from '../supabase-client';
import type {
  Company, ManagementPromise, PromiseActual, AuditorComment,
  RelatedPartyTransaction, UnusualEvent, CredibilityScore, Insight,
} from '../types';

const client = new Anthropic({ apiKey: process.env.ANTHROPIC_API_KEY });

// ── Credibility Score Calculator ──────────────────────────────
export async function computeCredibilityScore(params: {
  companyId: string;
  fiscalYear: string;
  fiscalQuarter: string;
  promiseActuals: PromiseActual[];
  auditorComments: AuditorComment[];
  rpTs: RelatedPartyTransaction[];
  unusualEvents: UnusualEvent[];
}): Promise<CredibilityScore> {
  const db = getPvdSupabaseClient();
  const pa = params.promiseActuals;

  const met     = pa.filter(p => ['met', 'exceeded'].includes(p.delivery_status)).length;
  const missed  = pa.filter(p => p.delivery_status === 'missed').length;
  const partial = pa.filter(p => p.delivery_status === 'partially_met').length;
  const total   = pa.filter(p => p.delivery_status !== 'pending').length;

  const hit_rate = total > 0 ? ((met + partial * 0.5) / total) * 100 : null;

  // Delivery score (40% weight)
  const deliveryScore = hit_rate ?? 50;

  // Auditor score (25% weight) — inverse of red flag
  const avgAuditRisk = params.auditorComments.length > 0
    ? params.auditorComments.reduce((s, c) => s + (c.red_flag_score ?? 0.3), 0) / params.auditorComments.length
    : 0.2;
  const auditorScore = Math.max(0, 100 - avgAuditRisk * 100);

  // RPT score (20% weight)
  const avgRPTRisk = params.rpTs.length > 0
    ? params.rpTs.reduce((s, r) => s + (r.red_flag_score ?? 0.2), 0) / params.rpTs.length
    : 0.1;
  const rptScore = Math.max(0, 100 - avgRPTRisk * 100);

  // Transparency score (15% weight) — based on disclosure completeness
  const unusualRisk = params.unusualEvents.filter(e => e.severity === 'high' || e.severity === 'critical').length;
  const transparencyScore = Math.max(0, 100 - unusualRisk * 15);

  // Consistency score — compare with prior quarters
  const hitRate4q = await getGuidanceHitRate(params.companyId, 4);
  const consistencyScore = hitRate4q?.hit_rate_pct ?? deliveryScore;

  // Composite (weighted)
  const overall = (
    deliveryScore    * 0.40 +
    auditorScore     * 0.25 +
    rptScore         * 0.20 +
    transparencyScore * 0.10 +
    consistencyScore * 0.05
  );

  // Grade
  const grade =
    overall >= 90 ? 'A+' :
    overall >= 80 ? 'A'  :
    overall >= 70 ? 'B+' :
    overall >= 60 ? 'B'  :
    overall >= 50 ? 'C'  :
    overall >= 40 ? 'D'  : 'F';

  // Repeat miss flags
  const missedCategories = pa
    .filter(p => p.delivery_status === 'missed')
    .map(p => p.promise?.category ?? 'other');
  const repeatMisses = missedCategories.filter(
    (c, i, arr) => arr.indexOf(c) !== i
  );

  const scoreRow = {
    company_id:          params.companyId,
    fiscal_year:         params.fiscalYear,
    fiscal_quarter:      params.fiscalQuarter,
    promises_made:       total,
    promises_met:        met,
    promises_missed:     missed,
    promises_partial:    partial,
    guidance_hit_rate:   hit_rate,
    delivery_score:      deliveryScore,
    auditor_score:       auditorScore,
    rpt_score:           rptScore,
    transparency_score:  transparencyScore,
    consistency_score:   consistencyScore,
    overall_credibility: overall,
    credibility_trend:   overall >= 70 ? 'improving' : overall >= 50 ? 'stable' : 'deteriorating',
    credibility_grade:   grade,
    is_over_promiser:    hit_rate !== null && hit_rate < 40,
    is_under_promiser:   hit_rate !== null && hit_rate > 95 && total > 5,
    repeat_miss_flags:   [...new Set(repeatMisses)],
  };

  const { data, error } = await db
    .from('pvd_credibility_scores')
    .upsert(scoreRow, { onConflict: 'company_id,fiscal_year,fiscal_quarter' })
    .select()
    .single();

  if (error) throw error;
  return data as CredibilityScore;
}

// ── Key Insights Generator ────────────────────────────────────
export async function generateKeyInsights(params: {
  company: Company;
  credibilityScores: CredibilityScore[];
  recentPromises: ManagementPromise[];
  recentActuals: PromiseActual[];
  auditorComments: AuditorComment[];
  rpTs: RelatedPartyTransaction[];
  unusualEvents: UnusualEvent[];
}): Promise<Insight[]> {
  const summaryData = {
    company: params.company.name,
    credibility_trend: params.credibilityScores.slice(0, 4).map(s => ({
      period:  `${s.fiscal_quarter} ${s.fiscal_year}`,
      grade:   s.credibility_grade,
      hit_rate: s.guidance_hit_rate,
    })),
    top_misses: params.recentActuals
      .filter(a => a.delivery_status === 'missed')
      .map(a => a.promise?.category)
      .slice(0, 5),
    auditor_issues: params.auditorComments
      .filter(c => ['high', 'critical'].includes(c.severity))
      .map(c => `[${c.severity.toUpperCase()}] ${c.title} (FY${c.fiscal_year})`),
    rpt_concerns: params.rpTs
      .filter(r => (r.red_flag_score ?? 0) > 0.5)
      .map(r => `${r.counterparty_name} — ₹${r.amount_cr ?? 'N/A'}Cr (${r.transaction_type})`),
    unusual_events: params.unusualEvents
      .filter(e => ['high', 'critical'].includes(e.severity))
      .map(e => `[${e.event_type}] ${e.title}`),
  };

  const message = await client.messages.create({
    model:      'claude-sonnet-4-5',
    max_tokens: 2048,
    messages: [
      {
        role:    'user',
        content: `Generate 5-8 key investor insights for ${params.company.name} based on this data:
${JSON.stringify(summaryData, null, 2)}

For each insight, return:
- type: guidance_trend | repeat_miss | auditor_risk | rpt_risk | unusual_pattern | credibility_change
- severity: low | medium | high | critical
- title: concise 8-12 word title
- body: 2-3 sentence insight with specific data points

Return JSON array of insights.`,
      },
    ],
  });

  const text = message.content.filter(b => b.type === 'text').map(b => b.text).join('');
  const jsonMatch = text.match(/\[[\s\S]*\]/);
  if (!jsonMatch) return [];

  try {
    const raw = JSON.parse(jsonMatch[0]);
    return raw.map((r: Record<string, unknown>, i: number) => ({
      id:             `insight-${Date.now()}-${i}`,
      type:           r.type,
      severity:       r.severity,
      title:          r.title,
      body:           r.body,
      supporting_data: {},
      created_at:     new Date().toISOString(),
    })) as Insight[];
  } catch {
    return [];
  }
}

// ── Chat Answer Generator (RAG + Analysis) ────────────────────
export async function generateChatAnswer(params: {
  query: string;
  context: string;
  companyName?: string;
  indexedDocTypes?: string[];   // e.g. ['earnings_call', 'quarterly_results']
  chatHistory?: Array<{ role: 'user' | 'assistant'; content: string }>;
}): Promise<string> {
  const docTypeFriendly: Record<string, string> = {
    earnings_call:      'Earnings Call transcript',
    quarterly_results:  'Quarterly Results filing',
    annual_report:      'Annual Report',
    press_release:      'Press Release',
    investor_ppt:       'Investor Presentation',
    mda:                'MD&A section',
    bse_filing:         'BSE Filing',
    nse_filing:         'NSE Filing',
    other:              'filing',
  };
  const friendlyDocs = (params.indexedDocTypes ?? [])
    .map(t => docTypeFriendly[t] ?? t)
    .filter((v, i, a) => a.indexOf(v) === i)   // unique
    .join(', ');

  const docContext = friendlyDocs
    ? `Currently indexed document types for this company: ${friendlyDocs}.`
    : '';

  const systemPrompt = `You are a sharp financial analyst answering questions about company filings.${params.companyName ? ` Company: ${params.companyName}.` : ''}
${docContext}

Rules:
1. Answer ONLY from the context provided below. No outside knowledge or training data.
2. ALWAYS use whatever partial information the context contains, even if incomplete.
   — e.g. if the context says "unmodified opinion" → that answers "any qualifications?" (answer: No, clean opinion).
   — e.g. if context has some KAMs but not all → list what you have, then note others may be in uncited pages.
3. Only say information is "not indexed" if there is genuinely NOTHING relevant in the context whatsoever.
4. Do NOT deflect to "review the full report" if the context already contains a direct answer or strong signal.
5. Be direct: answer the question in 2–5 sentences. Cite source + year inline (e.g. "per the FY25 Annual Report…").
6. For auditor questions specifically:
   — "Unmodified opinion" = clean audit, no qualifications → say so explicitly.
   — List all Key Audit Matters found in the context by name.
   — Note any emphasis-of-matter paragraphs or going concern language if present.
7. No bullet lists or headers unless explicitly asked. Use ₹ Crores for amounts.
8. Never speculate. Never hallucinate figures or dates.`;

  const messages: Anthropic.MessageParam[] = [
    ...(params.chatHistory ?? []).map(m => ({
      role: m.role as 'user' | 'assistant',
      content: m.content,
    })),
    {
      role: 'user' as const,
      content: `Context from filings:\n\n${params.context}\n\n---\n\nQuestion: ${params.query}`,
    },
  ];

  const message = await client.messages.create({
    model:      'claude-sonnet-4-5',
    max_tokens: 600,
    system:     systemPrompt,
    messages,
  });

  return message.content
    .filter(b => b.type === 'text')
    .map(b => b.text)
    .join('');
}
