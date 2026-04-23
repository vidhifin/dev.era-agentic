// ============================================================
// Promise vs Delivery Tracker — RAG Retrieval
// Hybrid retrieval: dense vector search + keyword fallback
// ============================================================
import { matchChunks, getPvdSupabaseClient } from '../supabase-client';
import { embedText } from './embeddings';
import type { MatchedChunk, SourceReference, DocumentType } from '../types';

export interface RetrievalOptions {
  companyId?: string;
  docTypes?: DocumentType[];
  sectionTypes?: string[];
  matchThreshold?: number;
  matchCount?: number;
  fiscalYear?: string;
  fiscalQuarter?: string;
}

export interface RetrievalResult {
  chunks: MatchedChunk[];
  sources: SourceReference[];
}

/**
 * Main retrieval function.
 * 1. Embed the query
 * 2. Run pgvector ANN search
 * 3. Enrich results with document metadata
 * 4. Build SourceReference objects for citation
 */
export async function retrieveRelevantChunks(
  query: string,
  opts: RetrievalOptions = {}
): Promise<RetrievalResult> {
  const queryEmbedding = await embedText(query);

  const rawChunks = await matchChunks({
    query_embedding: queryEmbedding,
    match_threshold: opts.matchThreshold ?? 0.68,
    match_count:     opts.matchCount ?? 12,
    filter_company:  opts.companyId,
    filter_doc_type: opts.docTypes as string[],
    filter_section:  opts.sectionTypes,
  });

  if (rawChunks.length === 0) {
    return { chunks: [], sources: [] };
  }

  // Fetch document metadata for matched chunks
  const db = getPvdSupabaseClient();
  const docIds = [...new Set(rawChunks.map(c => c.document_id))];
  const { data: docs } = await db
    .from('pvd_documents')
    .select('id, title, doc_type, fiscal_year, fiscal_quarter, published_date, source_url')
    .in('id', docIds);

  const docMap = new Map((docs ?? []).map(d => [d.id, d]));

  const chunks: MatchedChunk[] = rawChunks.map(c => ({
    ...c,
    document: docMap.get(c.document_id),
  }));

  const sources: SourceReference[] = chunks.map(c => ({
    chunk_id:      c.id,
    doc_id:        c.document_id,
    doc_title:     c.document?.title ?? 'Unknown Document',
    doc_type:      (c.document?.doc_type ?? 'other') as DocumentType,
    fiscal_year:   c.document?.fiscal_year,
    fiscal_quarter: c.document?.fiscal_quarter,
    page:          c.page_number,
    section:       c.section_title ?? c.section_type,
    snippet:       c.content.slice(0, 300) + (c.content.length > 300 ? '…' : ''),
    similarity:    c.similarity,
  }));

  return { chunks, sources };
}

/**
 * Retrieve specifically guidance/forward-looking chunks for a company
 */
export async function retrieveGuidanceChunks(
  companyId: string,
  query: string,
  opts?: Pick<RetrievalOptions, 'fiscalYear' | 'fiscalQuarter' | 'matchCount'>
): Promise<RetrievalResult> {
  return retrieveRelevantChunks(query, {
    companyId,
    sectionTypes: ['guidance', 'forward_looking'],
    matchCount: opts?.matchCount ?? 10,
    ...opts,
  });
}

/**
 * Retrieve auditor comment chunks
 */
export async function retrieveAuditorChunks(
  companyId: string,
  query: string
): Promise<RetrievalResult> {
  return retrieveRelevantChunks(query, {
    companyId,
    sectionTypes: ['auditor_comment'],
    matchCount: 8,
    matchThreshold: 0.60,  // slightly lower threshold for auditor sections
  });
}

/**
 * Retrieve RPT-related chunks
 */
export async function retrieveRPTChunks(
  companyId: string,
  query: string
): Promise<RetrievalResult> {
  return retrieveRelevantChunks(query, {
    companyId,
    sectionTypes: ['rpt'],
    matchCount: 8,
    matchThreshold: 0.60,
  });
}

/**
 * Retrieve unusual event chunks
 */
export async function retrieveUnusualChunks(
  companyId: string,
  query: string
): Promise<RetrievalResult> {
  return retrieveRelevantChunks(query, {
    companyId,
    sectionTypes: ['unusual_event'],
    matchCount: 8,
    matchThreshold: 0.60,
  });
}

/**
 * Build a context string from retrieved chunks for LLM prompting.
 * Includes source attribution in the text.
 */
export function buildContext(chunks: MatchedChunk[]): string {
  return chunks.map((c, i) => {
    const doc = c.document;
    const ref = doc
      ? `[Source ${i + 1}: ${doc.title}, ${doc.fiscal_quarter ?? ''} ${doc.fiscal_year ?? ''}, Page ${c.page_number ?? 'N/A'}]`
      : `[Source ${i + 1}]`;
    return `${ref}\n${c.content}`;
  }).join('\n\n---\n\n');
}

/**
 * Deduplicate overlapping chunks (same document, adjacent indexes)
 */
export function deduplicateChunks(chunks: MatchedChunk[]): MatchedChunk[] {
  const seen = new Set<string>();
  return chunks.filter(c => {
    const key = `${c.document_id}:${c.content.slice(0, 100)}`;
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}
