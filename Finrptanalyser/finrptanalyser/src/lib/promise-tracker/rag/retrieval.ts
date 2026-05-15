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
    match_threshold: opts.matchThreshold ?? 0.25,
    match_count:     opts.matchCount ?? 15,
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

  const chunks = rawChunks.map(c => ({
    ...c,
    document: docMap.get(c.document_id),
  })) as unknown as MatchedChunk[];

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
 * Retrieve auditor comment chunks — always combines typed + broad search.
 * Lower threshold because auditor report language is formulaic and scores
 * below generic retrieval thresholds against conversational queries.
 */
export async function retrieveAuditorChunks(
  companyId: string,
  query: string
): Promise<RetrievalResult> {
  const db = getPvdSupabaseClient();

  // 1. Section-typed search — wide net, low threshold
  const typed = await retrieveRelevantChunks(query, {
    companyId,
    sectionTypes: ['auditor_comment'],
    matchCount:     20,
    matchThreshold: 0.10,  // low — auditor text is verbose/formulaic
  });

  // 2. Broad search regardless of section type
  const broad = await retrieveRelevantChunks(query, {
    companyId,
    matchCount:     15,
    matchThreshold: 0.15,
  });

  // 3. Keyword fallback — look for chunks containing KAM / emphasis-of-matter terms
  const keywords = ['key audit matter', 'emphasis of matter', 'qualified opinion',
                    'qualification', 'going concern', 'material uncertainty',
                    'unmodified opinion', 'unqualified opinion', 'basis for opinion'];
  const kwQuery = keywords
    .map(k => k.split(' ').join(' & '))
    .join(' | ');

  const { data: kwChunks } = await db
    .from('pvd_document_chunks')
    .select('id, document_id, content, section_type, chunk_index')
    .eq('company_id', companyId)
    .textSearch('content', kwQuery, { type: 'plain', config: 'english' })
    .limit(15);

  const docIds = [...new Set([
    ...typed.chunks.map(c => c.document_id),
    ...broad.chunks.map(c => c.document_id),
    ...(kwChunks ?? []).map(c => c.document_id),
  ])];
  const { data: docs } = await db
    .from('pvd_documents')
    .select('id, title, doc_type, fiscal_year, fiscal_quarter, published_date, source_url')
    .in('id', docIds);
  const docMap = new Map((docs ?? []).map(d => [d.id, d]));

  // Merge all three pools, deduplicate
  const seen = new Set<string>();
  const merged: MatchedChunk[] = [];

  for (const chunk of [...typed.chunks, ...broad.chunks]) {
    const key = chunk.id;
    if (!seen.has(key)) {
      seen.add(key);
      merged.push({ ...chunk, document: docMap.get(chunk.document_id) } as MatchedChunk);
    }
  }

  for (const kc of kwChunks ?? []) {
    if (!seen.has(kc.id)) {
      seen.add(kc.id);
      merged.push({
        id:          kc.id,
        document_id: kc.document_id,
        content:     kc.content,
        section_type: kc.section_type,
        chunk_index: kc.chunk_index,
        similarity:  0.5,     // placeholder — keyword match, not vector
        document:    docMap.get(kc.document_id),
      } as unknown as MatchedChunk);
    }
  }

  const sources: SourceReference[] = merged.map(c => ({
    chunk_id:       c.id,
    doc_id:         c.document_id,
    doc_title:      c.document?.title ?? 'Unknown Document',
    doc_type:       (c.document?.doc_type ?? 'other') as DocumentType,
    fiscal_year:    c.document?.fiscal_year,
    fiscal_quarter: c.document?.fiscal_quarter,
    page:           c.page_number,
    section:        c.section_title ?? c.section_type,
    snippet:        c.content.slice(0, 300) + (c.content.length > 300 ? '…' : ''),
    similarity:     c.similarity,
  }));

  return { chunks: merged, sources };
}

/**
 * Retrieve RPT-related chunks — typed first, unfiltered fallback
 */
export async function retrieveRPTChunks(
  companyId: string,
  query: string
): Promise<RetrievalResult> {
  const typed = await retrieveRelevantChunks(query, {
    companyId,
    sectionTypes: ['rpt'],
    matchCount: 10,
    matchThreshold: 0.25,
  });
  if (typed.chunks.length > 0) return typed;
  return retrieveRelevantChunks(query, { companyId, matchCount: 15, matchThreshold: 0.25 });
}

/**
 * Retrieve unusual event chunks — typed first, unfiltered fallback
 */
export async function retrieveUnusualChunks(
  companyId: string,
  query: string
): Promise<RetrievalResult> {
  const typed = await retrieveRelevantChunks(query, {
    companyId,
    sectionTypes: ['unusual_event'],
    matchCount: 10,
    matchThreshold: 0.25,
  });
  if (typed.chunks.length > 0) return typed;
  return retrieveRelevantChunks(query, { companyId, matchCount: 15, matchThreshold: 0.25 });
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
