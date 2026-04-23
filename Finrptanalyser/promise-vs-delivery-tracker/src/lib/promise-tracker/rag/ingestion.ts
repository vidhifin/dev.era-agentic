// ============================================================
// Promise vs Delivery Tracker — RAG Ingestion Pipeline
// Handles: PDF, DOCX, TXT, Markdown text extraction
// Splits into chunks → embeds → stores in Supabase pgvector
// Also auto-detects: guidance, auditor comments, RPTs, unusual events
// ============================================================
import { getPvdSupabaseClient, getOrCreateCompany } from '../supabase-client';
import { embedBatch } from './embeddings';
import { extractPromises } from '../chains/promise-extractor';
import { analyzeAuditorComments } from '../chains/auditor-analyzer';
import { extractRPTs } from '../chains/rpt-extractor';
import type { DocumentType, IngestRequest } from '../types';

// ── Chunking constants ────────────────────────────────────────
const CHUNK_SIZE_TOKENS = 400;      // ~300 words
const CHUNK_OVERLAP_TOKENS = 80;    // ~60 words overlap
const CHARS_PER_TOKEN = 4;          // rough estimate

const CHUNK_CHARS = CHUNK_SIZE_TOKENS * CHARS_PER_TOKEN;
const OVERLAP_CHARS = CHUNK_OVERLAP_TOKENS * CHARS_PER_TOKEN;

// ── Section detection keywords ────────────────────────────────
const SECTION_PATTERNS: Record<string, RegExp[]> = {
  forward_looking: [
    /\b(expect|guidance|target|aim|forecast|outlook|anticipated|project|plan to|intend to)\b/i,
    /\b(next quarter|next year|fy\d{2}|going forward|medium.?term|long.?term)\b/i,
  ],
  auditor_comment: [
    /\b(auditor|audit report|qualified opinion|emphasis of matter|key audit matter|going concern|material misstatement)\b/i,
    /\b(basis for qualified|modification to our opinion|internal financial controls)\b/i,
  ],
  rpt: [
    /\b(related party|related.?party transaction|arm.?s.?length|material rpt|promoter|subsidiary|associate company)\b/i,
    /\b(transactions with related|disclosures under section 188|ind as 24)\b/i,
  ],
  unusual_event: [
    /\b(investigation|fraud|forensic|diversion|misappropriation|default|insolvency|winding.?up|show cause|penalty|seizure)\b/i,
    /\b(regulatory action|sebi order|nclt|nclat|cbi|enforcement directorate|income tax raid)\b/i,
  ],
  guidance: [
    /\b(revenue guidance|ebitda guidance|margin guidance|volume guidance|capex guidance|growth guidance)\b/i,
    /\b(we guide|management guidance|guidance for|our guidance|targets? of)\b/i,
  ],
};

function detectSectionType(text: string): string {
  const scores: Record<string, number> = {
    auditor_comment: 0,
    rpt: 0,
    unusual_event: 0,
    guidance: 0,
    forward_looking: 0,
    general: 0,
  };

  for (const [type, patterns] of Object.entries(SECTION_PATTERNS)) {
    for (const pattern of patterns) {
      if (pattern.test(text)) scores[type]++;
    }
  }

  const best = Object.entries(scores).sort((a, b) => b[1] - a[1])[0];
  return best[1] > 0 ? best[0] : 'general';
}

// ── Text splitting ────────────────────────────────────────────
function splitIntoChunks(text: string): string[] {
  const chunks: string[] = [];
  let start = 0;

  while (start < text.length) {
    let end = Math.min(start + CHUNK_CHARS, text.length);

    // Try to break at sentence boundary
    if (end < text.length) {
      const breakAt = text.lastIndexOf('. ', end);
      if (breakAt > start + CHUNK_CHARS * 0.5) end = breakAt + 2;
    }

    const chunk = text.slice(start, end).trim();
    if (chunk.length > 50) chunks.push(chunk);

    start = Math.max(start + 1, end - OVERLAP_CHARS);
  }

  return chunks;
}

// ── Page-aware text from PDF ──────────────────────────────────
function extractPageInfo(chunkIndex: number, fullText: string, chunkStart: number): number {
  // Simple heuristic: count form-feed characters (\f) before position
  const before = fullText.slice(0, chunkStart);
  return (before.match(/\f/g) ?? []).length + 1;
}

// ── Main Ingestion Function ───────────────────────────────────
export async function ingestDocument(request: IngestRequest): Promise<{
  document_id: string;
  job_id: string;
  chunks_created: number;
  promises_extracted: number;
}> {
  const db = getPvdSupabaseClient();

  // 1. Resolve company
  const company = await getOrCreateCompany(request.company_symbol, undefined, true);
  if (!company) throw new Error(`Company ${request.company_symbol} not found`);

  // 2. Create document record
  const { data: doc, error: docErr } = await db
    .from('pvd_documents')
    .insert({
      company_id:       company.id,
      doc_type:         request.doc_type,
      title:            request.title,
      fiscal_year:      request.fiscal_year,
      fiscal_quarter:   request.fiscal_quarter,
      source_url:       request.source_url,
      ingestion_status: 'processing',
      metadata:         request.metadata ?? {},
    })
    .select()
    .single();

  if (docErr) throw docErr;

  // 3. Create ingestion job
  const { data: job, error: jobErr } = await db
    .from('pvd_ingestion_jobs')
    .insert({
      company_id:  company.id,
      document_id: doc.id,
      job_type:    'full_ingest',
      status:      'running',
      started_at:  new Date().toISOString(),
    })
    .select()
    .single();

  if (jobErr) throw jobErr;

  try {
    // 4. Get text content
    let text = request.text_content ?? '';

    if (!text && request.file_content) {
      text = await extractTextFromBase64(request.file_content, request.doc_type);
    }

    if (!text) throw new Error('No text content to ingest');

    const wordCount = text.split(/\s+/).length;

    // 5. Split into chunks
    const rawChunks = splitIntoChunks(text);
    console.log(`[Ingest] ${rawChunks.length} chunks from ${wordCount} words`);

    // 6. Embed all chunks
    const embeddings = await embedBatch(rawChunks);

    // 7. Prepare chunk rows
    const chunkRows = rawChunks.map((content, i) => ({
      document_id:   doc.id,
      company_id:    company.id,
      chunk_index:   i,
      content,
      section_type:  detectSectionType(content),
      embedding:     `[${embeddings[i].join(',')}]`,  // pgvector literal format
      metadata:      {},
    }));

    // 8. Insert chunks in batches of 50
    let chunkIds: string[] = [];
    for (let i = 0; i < chunkRows.length; i += 50) {
      const batch = chunkRows.slice(i, i + 50);
      const { data: inserted, error: chunkErr } = await db
        .from('pvd_document_chunks')
        .insert(batch)
        .select('id, section_type, content');
      if (chunkErr) throw chunkErr;
      chunkIds = chunkIds.concat((inserted ?? []).map(c => c.id));
    }

    // 9. Run downstream extraction chains in parallel
    const guidanceChunks = chunkRows
      .filter(c => c.section_type === 'guidance' || c.section_type === 'forward_looking')
      .map(c => c.content)
      .join('\n\n---\n\n');

    const auditorChunks = chunkRows
      .filter(c => c.section_type === 'auditor_comment')
      .map(c => c.content)
      .join('\n\n---\n\n');

    const rptChunks = chunkRows
      .filter(c => c.section_type === 'rpt')
      .map(c => c.content)
      .join('\n\n---\n\n');

    const [promisesResult, auditorResult, rptResult] = await Promise.allSettled([
      guidanceChunks
        ? extractPromises({
            text: guidanceChunks,
            companyId: company.id,
            documentId: doc.id,
            fiscalYear: request.fiscal_year ?? '',
            fiscalQuarter: request.fiscal_quarter ?? '',
          })
        : Promise.resolve([]),
      auditorChunks
        ? analyzeAuditorComments({
            text: auditorChunks,
            companyId: company.id,
            documentId: doc.id,
            fiscalYear: request.fiscal_year ?? '',
          })
        : Promise.resolve([]),
      rptChunks
        ? extractRPTs({
            text: rptChunks,
            companyId: company.id,
            documentId: doc.id,
            fiscalYear: request.fiscal_year ?? '',
          })
        : Promise.resolve([]),
    ]);

    const promisesExtracted =
      promisesResult.status === 'fulfilled' ? (promisesResult.value as unknown[]).length : 0;

    // 10. Update document and job status
    await db
      .from('pvd_documents')
      .update({
        ingestion_status: 'completed',
        word_count:       wordCount,
        updated_at:       new Date().toISOString(),
      })
      .eq('id', doc.id);

    await db
      .from('pvd_ingestion_jobs')
      .update({
        status:       'completed',
        completed_at: new Date().toISOString(),
        progress:     {
          chunks_created:      chunkIds.length,
          promises_extracted:  promisesExtracted,
          auditor_analyzed:    auditorResult.status === 'fulfilled',
          rpts_extracted:      rptResult.status === 'fulfilled',
        },
      })
      .eq('id', job.id);

    return {
      document_id:        doc.id,
      job_id:             job.id,
      chunks_created:     chunkIds.length,
      promises_extracted: promisesExtracted,
    };

  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err);
    await db.from('pvd_documents').update({ ingestion_status: 'failed', ingestion_error: msg }).eq('id', doc.id);
    await db.from('pvd_ingestion_jobs').update({ status: 'failed', error_msg: msg, completed_at: new Date().toISOString() }).eq('id', job.id);
    throw err;
  }
}

// ── Text extraction from base64 ───────────────────────────────
async function extractTextFromBase64(base64: string, docType: DocumentType): Promise<string> {
  // In production, use pdf-parse, mammoth, or similar
  // Here we demonstrate the integration points

  const buffer = Buffer.from(base64, 'base64');

  if (docType === 'earnings_call' || docType === 'press_release') {
    // Likely TXT/PDF — attempt pdf-parse
    try {
      const pdfParse = await import('pdf-parse').then(m => m.default);
      const result = await pdfParse(buffer);
      return result.text;
    } catch {
      return buffer.toString('utf-8');
    }
  }

  if (docType === 'investor_ppt') {
    // PPTX — extract slide text
    // Use officeparser or similar
    return buffer.toString('utf-8');
  }

  if (docType === 'annual_report') {
    try {
      const pdfParse = await import('pdf-parse').then(m => m.default);
      const result = await pdfParse(buffer);
      return result.text;
    } catch {
      return buffer.toString('utf-8');
    }
  }

  return buffer.toString('utf-8');
}
