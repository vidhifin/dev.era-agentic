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
import { extractKPIs } from '../chains/kpi-extractor';
import { extractRisks } from '../chains/risk-extractor';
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
    /\b(in our opinion|unmodified opinion|unqualified opinion|statutory auditor|independent auditor)\b/i,
    /\b(true and fair view|free from material misstatement|reasonable assurance|audit evidence)\b/i,
    /\b(basis for opinion|responsibilities of auditor|auditor's responsibility|scope of our audit)\b/i,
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

  if (docErr) throw new Error(`DB insert failed (pvd_documents): ${docErr.message ?? JSON.stringify(docErr)}`);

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

  if (jobErr) throw new Error(`DB insert failed (pvd_ingestion_jobs): ${jobErr.message ?? JSON.stringify(jobErr)}`);

  try {
    // 4. Get text content
    let text = request.text_content ?? '';

    if (!text && request.file_content) {
      text = await extractTextFromBase64(request.file_content, request.doc_type);
    }

    if (!text) throw new Error('No text content to ingest');

    // Sanitize: remove null bytes and control chars that PostgreSQL rejects
    text = text
      .replace(/\u0000/g, '')
      .replace(/[\x01-\x08\x0B\x0C\x0E-\x1F\x7F]/g, '')
      .replace(/[\uD800-\uDFFF]/g, '');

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
      if (chunkErr) throw new Error(`DB insert failed (pvd_document_chunks): ${chunkErr.message ?? JSON.stringify(chunkErr)}`);
      chunkIds = chunkIds.concat((inserted ?? []).map(c => c.id));
    }

    // 9. Run downstream extraction chains in parallel
    // Collect filtered chunk text for each chain type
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

    // KPIs: run over ALL chunks (numbers appear everywhere)
    const allChunkText = chunkRows.map(c => c.content).join('\n\n');

    // Risks: general + unusual_event sections (also check MDA / all for annual reports)
    const riskChunks = chunkRows
      .filter(c =>
        c.section_type === 'unusual_event' ||
        c.section_type === 'general' ||
        c.section_type === 'forward_looking'
      )
      .map(c => c.content)
      .join('\n\n---\n\n');

    const [promisesResult, auditorResult, rptResult, kpiResult, riskResult] =
      await Promise.allSettled([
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
        // ── New chains ──────────────────────────────────────────
        extractKPIs({
          text:          allChunkText,
          sourceText:    text,
          companyId:     company.id,
          documentId:    doc.id,
          fiscalYear:    request.fiscal_year ?? '',
          fiscalQuarter: request.fiscal_quarter ?? '',
        }),
        riskChunks
          ? extractRisks({
              text:          riskChunks,
              sourceText:    text,
              companyId:     company.id,
              documentId:    doc.id,
              fiscalYear:    request.fiscal_year ?? '',
              fiscalQuarter: request.fiscal_quarter ?? '',
            })
          : Promise.resolve(0),
      ]);

    const promisesExtracted =
      promisesResult.status === 'fulfilled' ? (promisesResult.value as unknown[]).length : 0;
    const kpisExtracted =
      kpiResult.status === 'fulfilled' ? (kpiResult.value as number) : 0;
    const risksExtracted =
      riskResult.status === 'fulfilled' ? (riskResult.value as number) : 0;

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
          kpis_extracted:      kpisExtracted,
          risks_extracted:     risksExtracted,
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
    const msg = err instanceof Error ? err.message : (typeof err === 'object' && err !== null ? JSON.stringify(err) : String(err));
    await db.from('pvd_documents').update({ ingestion_status: 'failed', ingestion_error: msg }).eq('id', doc.id);
    await db.from('pvd_ingestion_jobs').update({ status: 'failed', error_msg: msg, completed_at: new Date().toISOString() }).eq('id', job.id);
    throw err;
  }
}

// ── Text extraction from base64 ───────────────────────────────
// Supports: PDF (all doc types), DOCX (via mammoth), PPTX (via officeparser),
// plain text (TXT/MD) — falls back to UTF-8 decoding if unsupported.
async function extractTextFromBase64(base64: string, docType: DocumentType): Promise<string> {
  const buffer = Buffer.from(base64, 'base64');

  // Detect actual file type from magic bytes (first 4 bytes)
  const magic = buffer.slice(0, 4).toString('hex');
  const isPDF  = magic.startsWith('25504446'); // %PDF
  // ZIP magic covers DOCX, PPTX, XLSX — Office Open XML formats
  const isZIP  = magic.startsWith('504b0304');

  // ── PDF: all doc types that arrive as PDF ──
  if (isPDF) {
    try {
      // eslint-disable-next-line @typescript-eslint/no-require-imports
      const { PDFParse } = require('pdf-parse');
      const parser = new PDFParse({ data: buffer });
      const result = await parser.getText();
      return result.text ?? '';
    } catch (e) {
      console.warn('[Ingestion] pdf-parse failed, falling back to UTF-8:', e);
      return buffer.toString('utf-8');
    }
  }

  // ── DOCX: Word documents ──
  if (isZIP && (docType === 'mda' || docType === 'other')) {
    try {
      // eslint-disable-next-line @typescript-eslint/no-require-imports
      const mammoth = require('mammoth');
      const result = await mammoth.extractRawText({ buffer });
      if (result.value?.trim()) return result.value;
    } catch {
      // fall through to UTF-8
    }
  }

  // ── PPTX: Investor presentations — extract slide XML text ──
  if (isZIP && docType === 'investor_ppt') {
    try {
      // eslint-disable-next-line @typescript-eslint/no-require-imports
      const AdmZip = require('adm-zip');
      const zip = new AdmZip(buffer);
      const slideEntries = zip.getEntries()
        .filter((e: { entryName: string }) => /ppt\/slides\/slide\d+\.xml/.test(e.entryName))
        .sort((a: { entryName: string }, b: { entryName: string }) => a.entryName.localeCompare(b.entryName));

      const slideTexts = slideEntries.map((entry: { getData: () => Buffer }) => {
        const xml = entry.getData().toString('utf-8');
        // Extract text from <a:t> elements in OOXML
        const matches = xml.match(/<a:t[^>]*>([^<]+)<\/a:t>/g) ?? [];
        return matches.map(m => m.replace(/<[^>]+>/g, '')).join(' ');
      });

      const text = slideTexts.join('\n\n---\n\n').trim();
      if (text.length > 100) return text;
    } catch {
      // fall through to UTF-8
    }
  }

  // ── Plain text fallback (TXT, MD, or any unrecognised format) ──
  return buffer.toString('utf-8');
}
