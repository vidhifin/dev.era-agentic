// ============================================================
// API Route: POST /api/promise-tracker/seed
// Auto-fetches last N years of NSE filings for a company:
//   - Annual Reports
//   - Quarterly Financial Results
//   - Corporate Announcements (investor presentations)
//   - Earnings Call Transcripts
// Downloads each PDF, extracts text, runs full RAG ingestion.
// Returns a streaming (SSE) response so progress is visible live.
// ============================================================
import { NextRequest } from 'next/server';
import { ingestDocument } from '@/lib/promise-tracker/rag/ingestion';
import { getOrCreateCompany } from '@/lib/promise-tracker/supabase-client';
import type { DocumentType } from '@/lib/promise-tracker/types';

// ── Types ─────────────────────────────────────────────────────
interface NSEDoc {
  title:          string;
  url:            string;
  doc_type:       DocumentType;
  fiscal_year?:   string;
  fiscal_quarter?: string;
  date?:          string;
}

// ── Fiscal year helpers ───────────────────────────────────────
function currentFY(): number {
  // Returns e.g. 26 for FY26 (Apr 2025 – Mar 2026)
  const now = new Date();
  return now.getMonth() >= 3 // April onward
    ? now.getFullYear() - 2000 + 1
    : now.getFullYear() - 2000;
}

function fyFromDate(dateStr: string): { fiscal_year: string; fiscal_quarter: string } | null {
  if (!dateStr) return null;
  // Handle formats: "30-SEP-2024", "2024-09-30", "2024-10-15 10:30:00"
  const clean = dateStr.trim().replace(' ', 'T');
  const d = new Date(clean);
  if (isNaN(d.getTime())) {
    // Try DD-MMM-YYYY
    const m = dateStr.match(/(\d{1,2})-([A-Za-z]{3})-(\d{4})/);
    if (m) {
      const months: Record<string,number> = { jan:0,feb:1,mar:2,apr:3,may:4,jun:5,jul:6,aug:7,sep:8,oct:9,nov:10,dec:11 };
      const mo = months[m[2].toLowerCase()];
      if (mo !== undefined) {
        const dd = new Date(parseInt(m[3]), mo, parseInt(m[1]));
        return fyFromDateObj(dd);
      }
    }
    return null;
  }
  return fyFromDateObj(d);
}

function fyFromDateObj(d: Date) {
  const month = d.getMonth() + 1;
  const year  = d.getFullYear();
  const fyNum = month >= 4 ? year - 2000 + 1 : year - 2000;
  const fy    = `FY${fyNum.toString().padStart(2,'0')}`;
  const q = month >= 4 && month <= 6 ? 'Q1'
          : month >= 7 && month <= 9 ? 'Q2'
          : month >= 10              ? 'Q3' : 'Q4';
  return { fiscal_year: fy, fiscal_quarter: q };
}

function isWithinYears(dateStr: string, years: number): boolean {
  if (!dateStr) return true; // include if no date
  const parsed = fyFromDate(dateStr);
  if (!parsed) return true;
  const fyNum = parseInt(parsed.fiscal_year.replace('FY', ''));
  return fyNum >= (currentFY() - years + 1);
}

// ── NSE session ───────────────────────────────────────────────
async function getNSECookies(): Promise<string> {
  const res = await fetch('https://www.nseindia.com/', {
    headers: {
      'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
      'Accept': 'text/html,application/xhtml+xml,*/*;q=0.8',
      'Accept-Language': 'en-US,en;q=0.9',
    },
    signal: AbortSignal.timeout(10000),
  });
  const raw = res.headers.getSetCookie?.() ?? [];
  return raw.map(c => c.split(';')[0]).join('; ');
}

function nseHeaders(cookies: string): HeadersInit {
  return {
    'Cookie':          cookies,
    'User-Agent':      'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
    'Accept':          'application/json, text/plain, */*',
    'Accept-Language': 'en-US,en;q=0.9',
    'Referer':         'https://www.nseindia.com/',
  };
}

// ── NSE fetchers ──────────────────────────────────────────────

async function fetchNSEAnnualReports(symbol: string, cookies: string, years: number): Promise<NSEDoc[]> {
  const url = `https://www.nseindia.com/api/annual-reports?index=equities&symbol=${encodeURIComponent(symbol)}`;
  const res = await fetch(url, { headers: nseHeaders(cookies), signal: AbortSignal.timeout(12000) });
  if (!res.ok) return [];
  const raw = await res.json();
  const items: Record<string, string>[] = Array.isArray(raw) ? raw : (raw?.data ?? []);

  return items
    .filter(item => {
      const rawYear = item.year ?? '';
      // rawYear like "2023-24" → end year 2024 → FY24
      if (!rawYear) return true;
      const endYear = rawYear.toString().includes('-')
        ? parseInt(rawYear.toString().split('-')[1]) % 100
        : parseInt(rawYear.toString()) % 100;
      return endYear >= (currentFY() - years + 1);
    })
    .slice(0, years)
    .map(item => {
      const rawYear = item.year ?? '';
      const fyShort = rawYear.includes('-')
        ? `FY${rawYear.split('-')[1].slice(-2)}`
        : rawYear ? `FY${rawYear.slice(-2)}` : undefined;
      const pdfUrl = item.fileName ?? item.pdfUrl ?? item.url ?? '';
      const title  = (item.name && !/^annual report$/i.test(item.name.trim()))
        ? item.name
        : `Annual Report ${rawYear || fyShort || ''}`.trim();
      return {
        title,
        url: pdfUrl.startsWith('http') ? pdfUrl : `https://www.nseindia.com${pdfUrl}`,
        doc_type: 'annual_report' as DocumentType,
        fiscal_year: fyShort,
        date: item.date ?? item.fromDate ?? '',
      };
    })
    .filter(d => d.url && !d.url.endsWith('nseindia.com'));
}

async function fetchNSEQuarterlyResults(symbol: string, cookies: string, years: number): Promise<NSEDoc[]> {
  const url = `https://www.nseindia.com/api/corporates-financial-results?index=equities&symbol=${encodeURIComponent(symbol)}&period=Quarterly`;
  const res = await fetch(url, { headers: nseHeaders(cookies), signal: AbortSignal.timeout(12000) });
  if (!res.ok) return [];
  const raw = await res.json();
  const items: Record<string, string>[] = Array.isArray(raw) ? raw : (raw?.data ?? []);

  const docs: NSEDoc[] = [];
  const seen = new Set<string>();

  for (const item of items) {
    const dateStr = item.toDate ?? item.broadcastDateTime ?? item.date ?? '';
    if (!isWithinYears(dateStr, years)) continue;

    // Only use actual PDF attachments — XBRL/XML files are not parseable
    const pdfUrl = item.pdfAttachment ?? item.attchmntFile ?? '';
    if (!pdfUrl || seen.has(pdfUrl)) continue;
    // Skip XBRL/XML files
    if (/\.(xml|xbrl)$/i.test(pdfUrl)) continue;
    seen.add(pdfUrl);

    const fy    = fyFromDate(dateStr);
    const cType = item.consolidated === 'C' ? 'Consolidated' : 'Standalone';
    const period = item.period ?? (fy ? `${fy.fiscal_quarter} ${fy.fiscal_year}` : '');
    const title  = `${symbol} ${period} ${cType} Financial Results`.trim();

    docs.push({
      title,
      url: pdfUrl.startsWith('http') ? pdfUrl : `https://www.nseindia.com${pdfUrl}`,
      doc_type: 'press_release' as DocumentType,
      fiscal_year:   fy?.fiscal_year,
      fiscal_quarter: fy?.fiscal_quarter,
      date: dateStr,
    });

    if (docs.length >= years * 4) break; // ~4 quarters per year
  }
  return docs;
}

async function fetchNSEAnnouncements(symbol: string, cookies: string, years: number, category: string): Promise<NSEDoc[]> {
  const url = `https://www.nseindia.com/api/corporate-announcements?index=equities&symbol=${encodeURIComponent(symbol)}&category=${encodeURIComponent(category)}`;
  const res = await fetch(url, { headers: nseHeaders(cookies), signal: AbortSignal.timeout(12000) });
  if (!res.ok) return [];
  const raw = await res.json();
  const items: Record<string, string>[] = Array.isArray(raw) ? raw : (raw?.data ?? []);

  const docs: NSEDoc[] = [];
  const seen = new Set<string>();

  for (const item of items) {
    const dateStr = item.exchdisstime ?? item.an_dt ?? item.date ?? '';
    if (!isWithinYears(dateStr, years)) continue;

    const pdfUrl = item.attchmntFile ?? item.pdfUrl ?? '';
    if (!pdfUrl || seen.has(pdfUrl)) continue;
    seen.add(pdfUrl);

    const title = item.desc ?? item.subject ?? item.headline ?? 'NSE Announcement';
    const fy    = fyFromDate(dateStr);

    // Classify document type from title
    const tl = title.toLowerCase();
    const doc_type: DocumentType =
      /transcript|con.?call|earnings call|analyst call/i.test(tl) ? 'earnings_call'
      : /investor presentation|investor day|analyst day|roadshow/i.test(tl) ? 'investor_ppt'
      : /result|financial|quarterly/i.test(tl) ? 'press_release'
      : 'other';

    if (doc_type === 'other') continue; // skip noise

    docs.push({
      title,
      url: pdfUrl.startsWith('http') ? pdfUrl : `https://nsearchives.nseindia.com${pdfUrl}`,
      doc_type,
      fiscal_year:    fy?.fiscal_year,
      fiscal_quarter: fy?.fiscal_quarter,
      date: dateStr.slice(0, 10),
    });
  }
  return docs.slice(0, years * 6);
}

// ── Text sanitizer ────────────────────────────────────────────
// Removes characters PostgreSQL rejects in JSON/text columns:
//   - null bytes (\u0000)
//   - C0/C1 control chars (except tab \x09, newline \x0A, CR \x0D)
//   - lone surrogates
function sanitizeText(raw: string): string {
  return raw
    .replace(/\u0000/g, '')                         // null bytes
    .replace(/[\x01-\x08\x0B\x0C\x0E-\x1F\x7F]/g, '') // control chars
    .replace(/[\uD800-\uDFFF]/g, '')                // lone surrogates
    .replace(/\s+/g, ' ')
    .trim();
}

// ── PDF download + text extraction ────────────────────────────
async function downloadPDF(url: string): Promise<{ text: string; page_count: number }> {
  const res = await fetch(url, {
    headers: {
      'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36',
      'Accept': 'application/pdf,*/*',
      'Referer': 'https://www.nseindia.com/',
    },
    signal: AbortSignal.timeout(60000), // 60s for large PDFs
  });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);

  const contentType = res.headers.get('content-type') ?? '';
  const buffer = Buffer.from(await res.arrayBuffer());

  // Detect by magic bytes: %PDF starts with 0x25504446
  const magic = buffer.slice(0, 4).toString('hex');
  const isPDF = magic === '25504446' || contentType.includes('pdf');

  if (!isPDF) {
    // Reject XBRL/XML structured data — not useful as RAG narrative text
    const rawStr = buffer.slice(0, 2000).toString('utf-8');
    if (/xbrl|xmlns|<\?xml/i.test(rawStr)) {
      throw new Error('XBRL/XML structured data — not suitable for text analysis');
    }
    // Strip HTML tags and sanitize for PostgreSQL
    const text = sanitizeText(buffer.toString('utf-8').replace(/<[^>]+>/g, ' '));
    if (text.length < 100) throw new Error(`Not a PDF and text too short (content-type: ${contentType})`);
    return { text, page_count: 1 };
  }

  // eslint-disable-next-line @typescript-eslint/no-require-imports
  const { PDFParse } = require('pdf-parse');
  const parser = new PDFParse({ data: buffer });
  const result = await parser.getText();
  return { text: sanitizeText(result.text ?? ''), page_count: result.total ?? 0 };
}

// ── SSE helper ────────────────────────────────────────────────
function sseEvent(type: string, payload: Record<string, unknown>): string {
  return `data: ${JSON.stringify({ type, ...payload })}\n\n`;
}

// ── Main route ────────────────────────────────────────────────
export async function POST(req: NextRequest) {
  const { symbol = 'ITC', years = 5 } = await req.json() as { symbol?: string; years?: number };
  const sym = symbol.toUpperCase().trim();

  const encoder = new TextEncoder();
  const stream  = new TransformStream<string, Uint8Array>({
    transform(chunk, ctrl) { ctrl.enqueue(encoder.encode(chunk)); },
  });
  const writer = stream.writable.getWriter();

  const send = async (type: string, payload: Record<string, unknown>) => {
    await writer.write(sseEvent(type, payload));
  };

  // Run everything asynchronously
  (async () => {
    const summary = { discovered: 0, ingested: 0, skipped: 0, failed: 0, docs: [] as Record<string, unknown>[] };

    try {
      await send('status', { message: `Starting NSE document discovery for ${sym} (last ${years} years)…` });

      // Ensure company exists
      const company = await getOrCreateCompany(sym, undefined, true);
      if (!company) throw new Error(`Could not create company record for ${sym}`);
      await send('status', { message: `Company record ready: ${company.name} (${company.id})` });

      // Get NSE session
      await send('status', { message: 'Fetching NSE session cookies…' });
      let cookies = '';
      try {
        cookies = await getNSECookies();
        await send('status', { message: 'NSE session established ✓' });
      } catch {
        await send('warning', { message: 'Could not get NSE session — some requests may fail' });
      }

      // Discover all documents
      await send('status', { message: 'Fetching document lists from NSE…' });

      const [annualReports, quarterlyResults, presentations, transcripts] = await Promise.allSettled([
        fetchNSEAnnualReports(sym, cookies, years),
        fetchNSEQuarterlyResults(sym, cookies, years),
        fetchNSEAnnouncements(sym, cookies, years, 'investor presentations,-annual report'),
        fetchNSEAnnouncements(sym, cookies, years, 'Transcript'),
      ]);

      const allDocs: NSEDoc[] = [
        ...(annualReports.status  === 'fulfilled' ? annualReports.value  : []),
        ...(quarterlyResults.status === 'fulfilled' ? quarterlyResults.value : []),
        ...(presentations.status  === 'fulfilled' ? presentations.value  : []),
        ...(transcripts.status   === 'fulfilled' ? transcripts.value   : []),
      ];

      // Deduplicate by URL
      const seen = new Set<string>();
      const unique = allDocs.filter(d => {
        if (!d.url || seen.has(d.url)) return false;
        seen.add(d.url);
        return true;
      });

      summary.discovered = unique.length;
      await send('discovered', {
        message: `Found ${unique.length} documents (${annualReports.status === 'fulfilled' ? annualReports.value.length : 0} annual reports, ${quarterlyResults.status === 'fulfilled' ? quarterlyResults.value.length : 0} quarterly, ${presentations.status === 'fulfilled' ? presentations.value.length : 0} presentations, ${transcripts.status === 'fulfilled' ? transcripts.value.length : 0} transcripts)`,
        total: unique.length,
      });

      if (unique.length === 0) {
        await send('warning', { message: 'No documents found. NSE may have blocked the session. Try again in a few seconds.' });
        await writer.close();
        return;
      }

      // Ingest each document
      for (const [i, doc] of unique.entries()) {
        await send('progress', {
          message: `[${i + 1}/${unique.length}] ${doc.title}`,
          index: i + 1,
          total: unique.length,
          title: doc.title,
          doc_type: doc.doc_type,
        });

        try {
          // Download PDF
          await send('progress', { message: `  ⬇ Downloading PDF…`, index: i + 1, total: unique.length, title: doc.title, doc_type: doc.doc_type });
          const { text, page_count } = await downloadPDF(doc.url);

          if (!text || text.trim().length < 200) {
            await send('skip', { message: `  ⚠ Skipped (insufficient text — ${text.length} chars)`, title: doc.title, doc_type: doc.doc_type });
            summary.skipped++;
            summary.docs.push({ title: doc.title, status: 'skipped', reason: 'insufficient text' });
            continue;
          }

          // Ingest
          await send('progress', { message: `  ⚙ Ingesting ${page_count} pages, ${Math.round(text.length / 1000)}k chars…`, index: i + 1, total: unique.length, title: doc.title, doc_type: doc.doc_type });
          const result = await ingestDocument({
            company_symbol: sym,
            doc_type:       doc.doc_type,
            title:          doc.title,
            fiscal_year:    doc.fiscal_year,
            fiscal_quarter: doc.fiscal_quarter,
            source_url:     doc.url,
            text_content:   text,
            metadata:       { source: 'NSE', page_count, seeded: true },
          });

          summary.ingested++;
          summary.docs.push({
            title:     doc.title,
            status:    'ingested',
            chunks:    result.chunks_created,
            promises:  result.promises_extracted,
            doc_type:  doc.doc_type,
            fiscal_year: doc.fiscal_year,
          });

          await send('ingested', {
            message: `  ✅ Done — ${result.chunks_created} chunks, ${result.promises_extracted} guidance items extracted`,
            title: doc.title,
            chunks: result.chunks_created,
            promises: result.promises_extracted,
            index: i + 1,
            total: unique.length,
            doc_type: doc.doc_type,
          });

        } catch (e) {
          const err = e instanceof Error
            ? e.message
            : (typeof e === 'object' && e !== null)
              ? JSON.stringify(e)
              : String(e);
          summary.failed++;
          summary.docs.push({ title: doc.title, status: 'failed', error: err });
          await send('error', { message: `  ❌ Failed: ${err}`, title: doc.title, doc_type: doc.doc_type });
        }

        // Small pause between documents to avoid rate limits
        await new Promise(r => setTimeout(r, 500));
      }

      await send('done', {
        message: `Seeding complete for ${sym}`,
        symbol: sym,
        summary,
      });

    } catch (e) {
      const err = e instanceof Error ? e.message : String(e);
      await send('fatal', { message: `Fatal error: ${err}` });
    } finally {
      await writer.close();
    }
  })();

  return new Response(stream.readable as unknown as BodyInit, {
    headers: {
      'Content-Type':  'text/event-stream',
      'Cache-Control': 'no-cache',
      'Connection':    'keep-alive',
      'X-Accel-Buffering': 'no',
    },
  });
}
