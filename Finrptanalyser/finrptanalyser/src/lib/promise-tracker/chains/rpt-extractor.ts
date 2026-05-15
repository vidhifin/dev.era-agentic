// ============================================================
// Chain 3: Related Party Transaction (RPT) Extractor
// Extracts and risk-scores RPTs from annual reports and filings
// ============================================================
import Anthropic from '@anthropic-ai/sdk';
import { getPvdSupabaseClient } from '../supabase-client';
import type { RelatedPartyTransaction } from '../types';

const client = new Anthropic({ apiKey: process.env.ANTHROPIC_API_KEY });

const SYSTEM_PROMPT = `You are a corporate governance expert specializing in Indian listed companies and SEBI regulations.

Extract ALL Related Party Transactions (RPTs) from the provided text.

For each transaction:
- counterparty_name: name of the related party
- counterparty_type: subsidiary | associate | promoter | director | kmp | joint_venture | other
- relationship: specific relationship (e.g. "Wholly-owned subsidiary", "Promoter-controlled entity")
- transaction_type: sale | purchase | loan | guarantee | lease | service | royalty | dividend | other
- transaction_description: brief description of what the transaction is
- amount_cr: amount in ₹ Crores (convert if in other units)
- is_arm_length: true if board/audit committee certified it as arm's length; false if not stated; null if uncertain
- approval_status: "approved" | "not_disclosed" | "questioned"
- red_flag_score: 0.0 (totally benign) to 1.0 (highly suspicious)
- red_flags: array of specific concern tags from:
  [
    "large_unsecured_loan", "below_market_rate", "no_approval_disclosed",
    "circular_transaction", "promoter_benefit", "fund_diversion_signal",
    "non_arm_length_pricing", "related_party_dominance", "nfra_red_flag",
    "repeated_transaction_increase", "disclosure_gap"
  ]
- interpretation: plain English risk assessment (2-3 sentences)
- nfra_risk_signal: true if this raises NFRA-type concerns (fictitious revenue, fund diversion, false certification)

Look for:
- Loans to promoters or group companies
- Sales/purchases at non-market prices
- Guarantees to promoter entities
- Transactions not approved by audit committee
- Transactions increasing year over year without business rationale
- Shell company counterparties
- Circular transactions

Return JSON array.`;

export async function extractRPTs(params: {
  text: string;
  companyId: string;
  documentId: string;
  fiscalYear: string;
}): Promise<RelatedPartyTransaction[]> {
  if (!params.text.trim()) return [];

  const message = await client.messages.create({
    model:      'claude-sonnet-4-5',
    max_tokens: 4096,
    system:     SYSTEM_PROMPT,
    messages: [
      {
        role:    'user',
        content: `Extract all RPTs from this document (FY ${params.fiscalYear}):\n\n${params.text}`,
      },
    ],
  });

  const responseText = message.content
    .filter(b => b.type === 'text')
    .map(b => b.text)
    .join('');

  const jsonMatch = responseText.match(/\[[\s\S]*\]/);
  if (!jsonMatch) return [];

  let extracted: Record<string, unknown>[] = [];
  try {
    extracted = JSON.parse(jsonMatch[0]);
  } catch {
    return [];
  }

  if (!extracted.length) return [];

  const db = getPvdSupabaseClient();
  const rows = extracted.map(e => ({
    company_id:               params.companyId,
    document_id:              params.documentId,
    fiscal_year:              params.fiscalYear,
    counterparty_name:        e.counterparty_name ?? 'Unknown',
    counterparty_type:        e.counterparty_type ?? 'other',
    relationship:             e.relationship ?? null,
    transaction_type:         e.transaction_type ?? 'other',
    transaction_description:  e.transaction_description ?? null,
    amount_cr:                e.amount_cr ?? null,
    currency:                 'INR',
    is_arm_length:            e.is_arm_length ?? null,
    approval_status:          e.approval_status ?? 'not_disclosed',
    red_flag_score:           e.red_flag_score ?? 0.2,
    red_flags:                e.red_flags ?? [],
    interpretation:           e.interpretation ?? null,
    nfra_risk_signal:         Boolean(e.nfra_risk_signal),
    raw_text:                 null,
    metadata:                 {},
  }));

  const { data, error } = await db
    .from('pvd_related_party_transactions')
    .insert(rows)
    .select();

  if (error) {
    console.error('[RPTExtractor] DB error:', error);
    return [];
  }

  return (data ?? []) as RelatedPartyTransaction[];
}
