// ============================================================
// Chain 1: Promise / Guidance Extractor
// Extracts forward-looking statements & structured guidance
// from earnings call transcripts, MDA, investor presentations
// ============================================================
import Anthropic from '@anthropic-ai/sdk';
import { getPvdSupabaseClient } from '../supabase-client';
import type { ManagementPromise } from '../types';

const client = new Anthropic({ apiKey: process.env.ANTHROPIC_API_KEY });

const SYSTEM_PROMPT = `You are a financial analyst specializing in Indian listed companies.
Your task is to extract ALL management promises, guidance, and forward-looking statements from the provided document text.

For each promise/guidance found, extract:
- category: one of [revenue_growth, ebitda_margin, capex, volume, debt_reduction, expansion, product_launch, divestiture, dividend, other]
- metric_name: the specific KPI being guided (e.g. "Revenue Growth", "EBITDA Margin", "Hotel RevPAR", "Cigarette Volume")
- business_unit: the specific segment (e.g. "FMCG", "Hotels", "Agri", "Overall", "ITC Infotech")
- raw_quote: the EXACT verbatim text from the document (critical for citation)
- speaker_name: name of the person who said it (if available)
- speaker_role: CEO / CFO / MD / Director / Analyst / Other
- guidance_value: numeric value if quantitative (e.g. 15 for "15% growth")
- guidance_unit: unit (%, ₹Cr, x, bps, MT, MW)
- guidance_direction: grow / decline / maintain / achieve / target / launch / divest
- guidance_qualifier: "at least" / "approximately" / "expect to" / "aim for" / "confident of" etc.
- time_horizon: when the guidance is for (e.g. "FY26", "next 2 years", "by Q4 FY27")
- target_quarter: Q1/Q2/Q3/Q4 if specified
- target_fy: FY25/FY26/FY27 etc
- is_quantitative: true if a specific number is given
- confidence_score: your confidence in this extraction (0.0-1.0)

Return a valid JSON array. Extract EVERY guidance statement you find, even vague ones.
Be careful to capture the speaker context and exact quotes.

Return format:
[
  {
    "category": "...",
    "metric_name": "...",
    "business_unit": "...",
    "raw_quote": "...",
    "speaker_name": "...",
    "speaker_role": "...",
    "guidance_value": null or number,
    "guidance_unit": "...",
    "guidance_direction": "...",
    "guidance_qualifier": "...",
    "time_horizon": "...",
    "target_quarter": "...",
    "target_fy": "...",
    "is_quantitative": false,
    "confidence_score": 0.9
  }
]`;

export async function extractPromises(params: {
  text: string;
  companyId: string;
  documentId: string;
  fiscalYear: string;
  fiscalQuarter: string;
}): Promise<ManagementPromise[]> {
  if (!params.text.trim()) return [];

  const message = await client.messages.create({
    model:      'claude-sonnet-4-5',
    max_tokens: 4096,
    system:     SYSTEM_PROMPT,
    messages: [
      {
        role:    'user',
        content: `Extract all management promises and guidance from this text.\nFiscal period: ${params.fiscalQuarter} ${params.fiscalYear}\n\n${params.text}`,
      },
    ],
  });

  const responseText = message.content
    .filter(b => b.type === 'text')
    .map(b => b.text)
    .join('');

  // Parse JSON from response
  const jsonMatch = responseText.match(/\[[\s\S]*\]/);
  if (!jsonMatch) return [];

  let extracted: Record<string, unknown>[] = [];
  try {
    extracted = JSON.parse(jsonMatch[0]);
  } catch {
    console.error('[PromiseExtractor] JSON parse error');
    return [];
  }

  if (!extracted.length) return [];

  // Store in DB
  const db = getPvdSupabaseClient();
  const rows = extracted.map(e => ({
    company_id:         params.companyId,
    document_id:        params.documentId,
    category:           e.category ?? 'other',
    sub_category:       null,
    metric_name:        e.metric_name ?? null,
    business_unit:      e.business_unit ?? null,
    raw_quote:          e.raw_quote ?? '',
    speaker_name:       e.speaker_name ?? null,
    speaker_role:       e.speaker_role ?? null,
    guidance_value:     e.guidance_value ?? null,
    guidance_unit:      e.guidance_unit ?? null,
    guidance_direction: e.guidance_direction ?? null,
    guidance_qualifier: e.guidance_qualifier ?? null,
    time_horizon:       e.time_horizon ?? null,
    target_quarter:     e.target_quarter ?? null,
    target_fy:          e.target_fy ?? null,
    fiscal_year:        params.fiscalYear,
    fiscal_quarter:     params.fiscalQuarter,
    is_quantitative:    Boolean(e.is_quantitative),
    confidence_score:   e.confidence_score ?? 0.8,
    extraction_method:  'llm',
  }));

  const { data, error } = await db
    .from('pvd_promises')
    .insert(rows)
    .select();

  if (error) {
    console.error('[PromiseExtractor] DB insert error:', error);
    return [];
  }

  return (data ?? []) as ManagementPromise[];
}

/**
 * Map a specific promise to an actual result using LLM.
 * Returns delivery verdict + variance.
 */
export async function mapPromiseToActual(params: {
  promise: ManagementPromise;
  actualContext: string;  // relevant text from results quarter
}): Promise<{
  delivery_status: string;
  variance_pct?: number;
  llm_analysis: string;
  delivery_score: number;
}> {
  const prompt = `You are evaluating whether management delivered on a specific promise.

PROMISE (made in ${params.promise.fiscal_quarter} ${params.promise.fiscal_year}):
Category: ${params.promise.category}
Metric: ${params.promise.metric_name ?? 'N/A'}
Business Unit: ${params.promise.business_unit ?? 'Overall'}
Quote: "${params.promise.raw_quote}"
${params.promise.guidance_value ? `Guidance: ${params.promise.guidance_direction} ${params.promise.guidance_value}${params.promise.guidance_unit}` : ''}
Target: ${params.promise.target_quarter ?? ''} ${params.promise.target_fy ?? params.promise.time_horizon ?? ''}

ACTUAL RESULTS CONTEXT:
${params.actualContext}

Based on the actual results, evaluate the delivery:
1. delivery_status: met | missed | partially_met | exceeded | not_applicable | deferred
2. variance_pct: percentage variance from guidance (positive = exceeded, negative = missed). null if not quantifiable
3. delivery_score: 0.0 (total miss) to 1.0 (fully met or exceeded)
4. llm_analysis: 2-3 sentence explanation of what happened

Return JSON:
{
  "delivery_status": "...",
  "variance_pct": null or number,
  "delivery_score": 0.7,
  "llm_analysis": "..."
}`;

  const message = await client.messages.create({
    model:      'claude-sonnet-4-5',
    max_tokens: 512,
    messages:   [{ role: 'user', content: prompt }],
  });

  const text = message.content.filter(b => b.type === 'text').map(b => b.text).join('');
  const jsonMatch = text.match(/\{[\s\S]*\}/);
  if (!jsonMatch) {
    return { delivery_status: 'pending', llm_analysis: 'Analysis unavailable', delivery_score: 0.5 };
  }

  try {
    return JSON.parse(jsonMatch[0]);
  } catch {
    return { delivery_status: 'pending', llm_analysis: 'Parse error', delivery_score: 0.5 };
  }
}
