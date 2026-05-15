// ============================================================
// Chain 2: Auditor Comment Analyzer
// Extracts and classifies auditor observations, qualifications,
// EoM, KAMs, and internal control weaknesses
// ============================================================
import Anthropic from '@anthropic-ai/sdk';
import { getPvdSupabaseClient } from '../supabase-client';
import type { AuditorComment } from '../types';

const client = new Anthropic({ apiKey: process.env.ANTHROPIC_API_KEY });

const SYSTEM_PROMPT = `You are a forensic accounting expert and Chartered Accountant specializing in analyzing Indian company audit reports.

Extract ALL significant auditor observations from the provided text. For each observation:

- comment_type: one of [qualified_opinion, adverse_opinion, disclaimer, emphasis_of_matter, key_audit_matter, internal_control_weakness, going_concern, other]
- severity: low | medium | high | critical
  - critical: qualified/adverse opinion, going concern, NFRA red flag
  - high: Emphasis of Matter, significant KAM with uncertainty, internal control breakdown
  - medium: routine KAM, minor qualification, disclosure gap
  - low: informational emphasis, immaterial adjustment
- title: brief 5-10 word title for this issue
- raw_text: EXACT verbatim text from the audit report
- interpretation: plain English explanation of what this means for investors (2-3 sentences). Be specific about risks.
- red_flag_score: 0.0 (no concern) to 1.0 (extremely concerning)
- auditor_name: name of signing auditor if mentioned
- auditor_firm: name of audit firm (e.g. "Deloitte Haskins & Sells", "B S R & Co. LLP")

Red flag signals to look for:
- Revenue recognition concerns
- Inventory valuation issues
- Related party transaction concerns
- Management override of controls
- Significant estimates with high uncertainty
- Going concern doubts
- Regulatory non-compliance
- Unexplained transactions or balances

Return JSON array:
[
  {
    "comment_type": "emphasis_of_matter",
    "severity": "high",
    "title": "Significant uncertainty in goodwill impairment test",
    "raw_text": "...",
    "interpretation": "...",
    "red_flag_score": 0.65,
    "auditor_name": "...",
    "auditor_firm": "..."
  }
]`;

export async function analyzeAuditorComments(params: {
  text: string;
  companyId: string;
  documentId: string;
  fiscalYear: string;
}): Promise<AuditorComment[]> {
  if (!params.text.trim()) return [];

  const message = await client.messages.create({
    model:      'claude-sonnet-4-5',
    max_tokens: 4096,
    system:     SYSTEM_PROMPT,
    messages: [
      {
        role:    'user',
        content: `Analyze auditor comments from this Annual Report for FY ${params.fiscalYear}:\n\n${params.text}`,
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
    company_id:     params.companyId,
    document_id:    params.documentId,
    comment_type:   e.comment_type ?? 'other',
    severity:       e.severity ?? 'medium',
    title:          e.title ?? 'Auditor Observation',
    raw_text:       e.raw_text ?? '',
    interpretation: e.interpretation ?? null,
    red_flag_score: e.red_flag_score ?? 0.3,
    fiscal_year:    params.fiscalYear,
    auditor_name:   e.auditor_name ?? null,
    auditor_firm:   e.auditor_firm ?? null,
    is_repeat:      false,
    metadata:       {},
  }));

  const { data, error } = await db
    .from('pvd_auditor_comments')
    .insert(rows)
    .select();

  if (error) {
    console.error('[AuditorAnalyzer] DB error:', error);
    return [];
  }

  return (data ?? []) as AuditorComment[];
}

/**
 * Generate a summary assessment of auditor health for a company over multiple years
 */
export async function generateAuditorSummary(params: {
  companyName: string;
  comments: AuditorComment[];
}): Promise<string> {
  if (!params.comments.length) {
    return 'No auditor observations found in the analyzed documents.';
  }

  const commentSummary = params.comments.map(c =>
    `FY${c.fiscal_year} | ${c.comment_type.toUpperCase()} [${c.severity}] | ${c.title}\n${c.interpretation ?? c.raw_text.slice(0, 200)}`
  ).join('\n\n');

  const message = await client.messages.create({
    model:      'claude-sonnet-4-5',
    max_tokens: 800,
    messages: [
      {
        role:    'user',
        content: `Provide a 3-4 sentence overall assessment of audit risk for ${params.companyName} based on these observations:\n\n${commentSummary}\n\nFocus on: trends over time, severity of issues, and what investors should watch for.`,
      },
    ],
  });

  return message.content
    .filter(b => b.type === 'text')
    .map(b => b.text)
    .join('');
}
