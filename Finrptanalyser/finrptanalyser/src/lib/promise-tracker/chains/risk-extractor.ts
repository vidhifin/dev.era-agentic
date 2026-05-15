// ============================================================
// Chain 5: Key Risk Extractor
// ============================================================
// Extracts management-flagged risks from annual reports,
// MDA sections, earnings call transcripts, and filings.
//
// Covers all 5 categories the user selected:
//   1. Key risks (operational, market, regulatory, competitive)
//   2. Auditor remarks  ← supplemented by auditor-analyzer.ts
//
// Source grounding: every risk is verified against the source
// document with character offsets recorded.
// ============================================================
import Anthropic from '@anthropic-ai/sdk';
import { getPvdSupabaseClient } from '../supabase-client';
import { verifyGrounding } from '../grounding';

const client = new Anthropic({ apiKey: process.env.ANTHROPIC_API_KEY });

const EXTRACTION_MODEL = 'claude-haiku-4-5-20251001';

const SYSTEM_PROMPT = `You are a risk analyst specializing in Indian listed companies. Extract ALL key risks explicitly mentioned in the document.

For each risk return:
- risk_category: one of:
    "market"        — interest rates, FX, commodity prices, market conditions
    "operational"   — supply chain, manufacturing, IT, people, execution
    "regulatory"    — government policy, compliance, licensing, tax
    "competitive"   — competition, pricing pressure, market share
    "financial"     — liquidity, credit, refinancing, leverage
    "esg"           — environmental, climate, ESG-related risks
    "geopolitical"  — country risk, sanctions, trade policy
    "other"         — anything that doesn't fit above
- severity: "low" | "medium" | "high" | "critical"
    critical: existential threat, going concern doubt, SEBI/NCLT action
    high:     material impact on financials possible, regulatory/legal risk
    medium:   could impact margins or growth if conditions worsen
    low:      acknowledged but manageable, standard business risk
- title: 6-10 word descriptive title
- description: 2-3 sentence plain English explanation of the risk and its potential impact
- raw_quote: EXACT verbatim sentence(s) from the document where this risk is stated
- affected_segment: which business unit / segment is most exposed (or "All" / "Group")
- is_new_risk: true if this risk appears to be newly flagged vs prior period, else false (use false if unsure)
- mitigation_mentioned: true if the document also mentions steps being taken to mitigate this risk

Return a JSON array (empty array if no risks found):
[
  {
    "risk_category": "regulatory",
    "severity": "high",
    "title": "GST rate changes could compress cigarette margins",
    "description": "Government has historically increased GST on tobacco products. A further GST hike could reduce volume demand and compress contribution margins for the cigarette business segment.",
    "raw_quote": "We remain exposed to regulatory risks from potential changes in excise duty and GST rates on tobacco products, which could materially impact volumes.",
    "affected_segment": "FMCG - Cigarettes",
    "is_new_risk": false,
    "mitigation_mentioned": true
  }
]`;

export async function extractRisks(params: {
  text: string;
  sourceText: string;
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
      max_tokens: 6144,
      system:     SYSTEM_PROMPT,
      messages: [{
        role:    'user',
        content: `Extract all key risks from this document.\nFiscal period: ${params.fiscalQuarter} ${params.fiscalYear}\n\n${params.text}`,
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
    console.error('[RiskExtractor] LLM/parse error:', e);
    return 0;
  }

  if (!extracted.length) return 0;

  const db = getPvdSupabaseClient();

  const rows = extracted.map(e => {
    const grounding = verifyGrounding(String(e.raw_quote ?? ''), params.sourceText);
    return {
      company_id:           params.companyId,
      document_id:          params.documentId,
      risk_category:        String(e.risk_category ?? 'other'),
      severity:             String(e.severity ?? 'medium'),
      title:                String(e.title ?? 'Unlabelled Risk'),
      description:          String(e.description ?? ''),
      raw_quote:            String(e.raw_quote ?? ''),
      affected_segment:     e.affected_segment != null ? String(e.affected_segment) : null,
      is_new_risk:          Boolean(e.is_new_risk ?? false),
      mitigation_mentioned: Boolean(e.mitigation_mentioned ?? false),
      fiscal_year:          params.fiscalYear,
      fiscal_quarter:       params.fiscalQuarter,
      // Grounding
      is_grounded:          grounding.is_grounded,
      char_start:           grounding.char_start ?? null,
      char_end:             grounding.char_end ?? null,
      match_quality:        grounding.match_quality,
    };
  });

  const { error } = await db.from('pvd_risks').insert(rows);
  if (error) console.error('[RiskExtractor] DB insert error:', error);

  const groundedCount = rows.filter(r => r.is_grounded).length;
  console.log(`[RiskExtractor] ${rows.length} risks extracted, ${groundedCount} grounded`);

  return rows.length;
}
