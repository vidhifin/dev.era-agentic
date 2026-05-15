// ============================================================
// Chain 4: KPI / Financial Metrics Extractor
// ============================================================
// Extracts structured financial KPIs from earnings calls,
// annual reports, and investor presentations.
//
// Uses Claude Haiku (cheap, fast) for structured extraction.
// Every extracted number is source-grounded: we verify the
// raw_quote exists in the original document and record the
// character offsets — so users can click any KPI and jump
// to the exact line in the PDF it came from.
//
// Replace ANTHROPIC_API_KEY with GOOGLE_AI_API_KEY + Gemini
// later for free-tier extraction on public documents.
// ============================================================
import Anthropic from '@anthropic-ai/sdk';
import { getPvdSupabaseClient } from '../supabase-client';
import { verifyGrounding } from '../grounding';

const client = new Anthropic({ apiKey: process.env.ANTHROPIC_API_KEY });

// Use Haiku — structured extraction doesn't need Sonnet-level reasoning.
// Cost: ~$0.0004 per 1k input tokens vs $0.003 for Sonnet (~7x cheaper).
const EXTRACTION_MODEL = 'claude-haiku-4-5-20251001';

const SYSTEM_PROMPT = `You are a financial analyst extracting key performance indicators from Indian listed company documents.

Extract ALL financial metrics and KPIs that are explicitly stated. For each metric return:

- metric_name: standardised name. Use one of these where applicable:
    Revenue | EBITDA | EBITDA Margin | PAT | PAT Margin | EPS | Gross Debt | Net Debt |
    Cash & Equivalents | ROCE | ROE | Operating Cash Flow | Free Cash Flow | Capex |
    Volume | Realisation | Occupancy | RevPAR | Gross Margin | ARPU | Order Book |
    Other (specify)
- business_unit: segment name if segment-specific, else "Consolidated" or "Standalone"
- period: reporting period label (e.g. "Q3 FY26", "FY25", "9M FY26", "H1 FY26")
- period_type: "quarterly" | "half_yearly" | "annual" | "ytd"
- value: numeric value only (no commas, no units)
- unit: "₹ Cr" | "₹ Mn" | "₹ Bn" | "%" | "x" | "₹" | "bps" | "MT" | "MW" | "USD Mn" | "Units"
- yoy_change_pct: year-on-year % change if explicitly stated (number, not string), else null
- qoq_change_pct: quarter-on-quarter % change if explicitly stated, else null
- raw_quote: the EXACT verbatim sentence from which this metric was extracted (this is critical — copy word-for-word)
- is_actual: true if reported result, false if guidance/target/forecast

Rules:
- Only extract explicitly stated numbers — do NOT calculate or infer
- Do NOT include stock price, market cap, or shareholding percentages
- Include both consolidated and standalone figures when both are stated
- If a segment breakdown is given, include each segment separately

Return a JSON array (empty array if no metrics found):
[
  {
    "metric_name": "Revenue",
    "business_unit": "Consolidated",
    "period": "Q3 FY26",
    "period_type": "quarterly",
    "value": 19423,
    "unit": "₹ Cr",
    "yoy_change_pct": 12.5,
    "qoq_change_pct": null,
    "raw_quote": "Consolidated revenue for Q3 FY26 stood at ₹19,423 crore, registering a growth of 12.5% year-on-year.",
    "is_actual": true
  }
]`;

export async function extractKPIs(params: {
  text: string;         // section text to extract from (filtered chunks)
  sourceText: string;   // full document text for grounding verification
  companyId: string;
  documentId: string;
  fiscalYear: string;
  fiscalQuarter: string;
}): Promise<number> {
  if (!params.text.trim()) return 0;

  let extracted: Record<string, unknown>[] = [];
  try {
    const message = await client.messages.create({
      model:      EXTRACTION_MODEL,
      max_tokens: 8096,
      system:     SYSTEM_PROMPT,
      messages: [{
        role:    'user',
        content: `Extract all financial KPIs from this document.\nFiscal period: ${params.fiscalQuarter} ${params.fiscalYear}\n\n${params.text}`,
      }],
    });

    const responseText = message.content
      .filter(b => b.type === 'text')
      .map(b => b.text)
      .join('');

    const jsonMatch = responseText.match(/\[[\s\S]*\]/);
    if (!jsonMatch) return 0;
    extracted = JSON.parse(jsonMatch[0]);
  } catch (e) {
    console.error('[KPIExtractor] LLM/parse error:', e);
    return 0;
  }

  if (!extracted.length) return 0;

  const db = getPvdSupabaseClient();

  const rows = extracted.map(e => {
    const grounding = verifyGrounding(String(e.raw_quote ?? ''), params.sourceText);
    return {
      company_id:     params.companyId,
      document_id:    params.documentId,
      metric_name:    String(e.metric_name ?? 'Unknown'),
      business_unit:  String(e.business_unit ?? 'Consolidated'),
      period:         String(e.period ?? params.fiscalYear),
      period_type:    String(e.period_type ?? 'quarterly'),
      value:          typeof e.value === 'number' ? e.value : null,
      unit:           e.unit != null ? String(e.unit) : null,
      yoy_change_pct: typeof e.yoy_change_pct === 'number' ? e.yoy_change_pct : null,
      qoq_change_pct: typeof e.qoq_change_pct === 'number' ? e.qoq_change_pct : null,
      raw_quote:      String(e.raw_quote ?? ''),
      is_actual:      Boolean(e.is_actual ?? true),
      fiscal_year:    params.fiscalYear,
      fiscal_quarter: params.fiscalQuarter,
      // Grounding fields
      is_grounded:    grounding.is_grounded,
      char_start:     grounding.char_start ?? null,
      char_end:       grounding.char_end ?? null,
      match_quality:  grounding.match_quality,
    };
  });

  const { error } = await db.from('pvd_kpis').insert(rows);
  if (error) console.error('[KPIExtractor] DB insert error:', error);

  const groundedCount = rows.filter(r => r.is_grounded).length;
  console.log(`[KPIExtractor] ${rows.length} KPIs extracted, ${groundedCount} grounded`);

  return rows.length;
}
