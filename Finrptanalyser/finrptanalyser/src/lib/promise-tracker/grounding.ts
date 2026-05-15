// ============================================================
// Source Grounding Utility
// ============================================================
// Replicates the core value of LangExtract's character-level
// span detection — no Python sidecar, no Gemini dependency.
//
// Every LLM extraction chain asks the model for a `raw_quote`
// (verbatim text from the source). This module then VERIFIES
// that the quote actually exists in the source document,
// returning character offsets. If it can't be found the
// extraction is flagged as potentially hallucinated.
// ============================================================

export type MatchQuality = 'exact' | 'partial' | 'none';

export interface GroundingResult {
  is_grounded: boolean;
  char_start?: number;
  char_end?: number;
  match_quality: MatchQuality;
}

/**
 * Verify that a quote exists in the source text.
 * Strategy (in priority order):
 *   1. Exact match (normalised whitespace)
 *   2. Case-insensitive exact match
 *   3. Partial match on first 80 chars of quote
 *   4. Sliding 6-word window search
 */
export function verifyGrounding(quote: string, sourceText: string): GroundingResult {
  if (!quote?.trim() || !sourceText) {
    return { is_grounded: false, match_quality: 'none' };
  }

  const normQ = quote.trim().replace(/\s+/g, ' ');
  const normS = sourceText.replace(/\s+/g, ' ');

  // 1. Exact match
  const exactIdx = normS.indexOf(normQ);
  if (exactIdx !== -1) {
    return { is_grounded: true, char_start: exactIdx, char_end: exactIdx + normQ.length, match_quality: 'exact' };
  }

  // 2. Case-insensitive exact
  const lQ = normQ.toLowerCase();
  const lS = normS.toLowerCase();
  const ciIdx = lS.indexOf(lQ);
  if (ciIdx !== -1) {
    return { is_grounded: true, char_start: ciIdx, char_end: ciIdx + normQ.length, match_quality: 'exact' };
  }

  // 3. Partial — first 80 chars (handles truncated quotes)
  const partial = normQ.slice(0, Math.min(80, Math.floor(normQ.length * 0.6)));
  if (partial.length >= 20) {
    const partIdx = lS.indexOf(partial.toLowerCase());
    if (partIdx !== -1) {
      return { is_grounded: true, char_start: partIdx, char_end: partIdx + normQ.length, match_quality: 'partial' };
    }
  }

  // 4. Sliding 6-word window
  const words = normQ.split(' ');
  for (let i = 0; i <= words.length - 6; i++) {
    const phrase = words.slice(i, i + 6).join(' ').toLowerCase();
    const phraseIdx = lS.indexOf(phrase);
    if (phraseIdx !== -1) {
      return { is_grounded: true, char_start: phraseIdx, char_end: phraseIdx + normQ.length, match_quality: 'partial' };
    }
  }

  return { is_grounded: false, match_quality: 'none' };
}

/**
 * Add grounding info to an array of extracted records.
 * Each record must have a field containing the verbatim quote.
 */
export function groundExtracted<T extends Record<string, unknown>>(
  items: T[],
  sourceText: string,
  quoteField: 'raw_quote' | 'raw_text' = 'raw_quote',
): (T & GroundingResult)[] {
  return items.map(item => ({
    ...item,
    ...verifyGrounding(String(item[quoteField] ?? ''), sourceText),
  }));
}
