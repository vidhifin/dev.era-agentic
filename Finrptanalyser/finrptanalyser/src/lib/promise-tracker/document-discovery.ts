// ============================================================
// Document Discovery Service
// Automatically fetches available documents from:
//   1. NSE India  — results, annual reports, con-call transcripts
//   2. BSE India  — announcements, annual reports, investor presentations
// Returns a structured list for the user to choose from.
// ============================================================

export type DiscoveredDocCategory =
  | 'earnings_call'
  | 'quarterly_results'
  | 'annual_report'
  | 'investor_presentation'
  | 'other';

export interface DiscoveredDocument {
  id:          string;       // stable hash of url+title
  title:       string;
  category:    DiscoveredDocCategory;
  source:      'NSE' | 'BSE' | 'Company IR';
  url:         string;       // direct PDF / page URL
  date:        string;       // ISO date string
  fiscal_year?: string;      // e.g. FY26
  fiscal_quarter?: string;   // Q1/Q2/Q3/Q4
  size_mb?:    number;
  description?: string;
}

// ── NSE session (required for NSE API calls) ──────────────────
let _nseSession: { cookies: string; expires: number } | null = null;

const NSE_UA = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36';

/** Extract Set-Cookie values from a Response, compatible with Node 18 & 20 */
function extractCookies(res: Response): string {
  // Node 20+ / fetch spec: getSetCookie() returns string[]
  if (typeof res.headers.getSetCookie === 'function') {
    return res.headers.getSetCookie().map(c => c.split(';')[0]).join('; ');
  }
  // Fallback: get('set-cookie') returns comma-joined string in some runtimes
  const raw = res.headers.get('set-cookie') ?? '';
  return raw.split(',').map(c => c.trim().split(';')[0]).join('; ');
}

async function getNSEHeaders(): Promise<HeadersInit> {
  const now = Date.now();
  if (_nseSession && _nseSession.expires > now) {
    return {
      'Cookie':          _nseSession.cookies,
      'User-Agent':      NSE_UA,
      'Accept':          'application/json, text/plain, */*',
      'Accept-Language': 'en-US,en;q=0.9',
      'Referer':         'https://www.nseindia.com/',
      'X-Requested-With': 'XMLHttpRequest',
    };
  }

  // ── Step 1: Hit homepage to get initial cookies (nseappid, bm_sz, etc.) ──
  try {
    const homeRes = await fetch('https://www.nseindia.com/', {
      headers: {
        'User-Agent': NSE_UA,
        'Accept':     'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8',
        'Accept-Language': 'en-US,en;q=0.9',
      },
      signal: AbortSignal.timeout(10000),
    });
    const cookies1 = extractCookies(homeRes);

    // ── Step 2: Hit marketStatus API — NSE sets the critical `nsit` cookie here ──
    const warmRes = await fetch('https://www.nseindia.com/api/marketStatus', {
      headers: {
        'Cookie':          cookies1,
        'User-Agent':      NSE_UA,
        'Accept':          'application/json, text/plain, */*',
        'Referer':         'https://www.nseindia.com/',
        'X-Requested-With': 'XMLHttpRequest',
      },
      signal: AbortSignal.timeout(8000),
    });
    const cookies2 = extractCookies(warmRes);

    // Merge both cookie sets (later values override earlier ones for same key)
    const cookieMap = new Map<string, string>();
    for (const pair of [...cookies1.split('; '), ...cookies2.split('; ')]) {
      const [k, ...rest] = pair.split('=');
      if (k?.trim()) cookieMap.set(k.trim(), rest.join('='));
    }
    const mergedCookies = Array.from(cookieMap.entries())
      .map(([k, v]) => `${k}=${v}`)
      .join('; ');

    _nseSession = { cookies: mergedCookies, expires: now + 4 * 60 * 1000 };

    return {
      'Cookie':           mergedCookies,
      'User-Agent':       NSE_UA,
      'Accept':           'application/json, text/plain, */*',
      'Accept-Language':  'en-US,en;q=0.9',
      'Referer':          'https://www.nseindia.com/',
      'X-Requested-With': 'XMLHttpRequest',
    };
  } catch {
    // Return minimal headers — request will likely fail but won't crash
    return {
      'User-Agent': NSE_UA,
      'Accept':     'application/json, */*',
      'Referer':    'https://www.nseindia.com/',
    };
  }
}

// ── Utility helpers ───────────────────────────────────────────
function stableId(str: string): string {
  let hash = 0;
  for (let i = 0; i < str.length; i++) {
    hash = ((hash << 5) - hash) + str.charCodeAt(i);
    hash |= 0;
  }
  return Math.abs(hash).toString(36);
}

function parseFiscalPeriod(dateStr: string): { fiscal_year?: string; fiscal_quarter?: string } {
  if (!dateStr) return {};
  const d = new Date(dateStr);
  if (isNaN(d.getTime())) return {};
  const month = d.getMonth() + 1; // 1-12
  const year  = d.getFullYear();

  // Indian FY: April (4) to March (3)
  const fy     = month >= 4 ? `FY${(year + 1).toString().slice(-2)}` : `FY${year.toString().slice(-2)}`;
  const quarter = month >= 4 && month <= 6   ? 'Q1'
                : month >= 7 && month <= 9   ? 'Q2'
                : month >= 10 && month <= 12 ? 'Q3'
                : 'Q4';

  return { fiscal_year: fy, fiscal_quarter: quarter };
}

function classifyByTitle(title: string): DiscoveredDocCategory {
  const t = title.toLowerCase();
  if (/earnings call|con.?call|conference call|analyst call|earnings transcript|transcript/i.test(t))
    return 'earnings_call';
  if (/annual report|annual accounts|ar 20/i.test(t))
    return 'annual_report';
  if (/investor presentation|investor day|analyst day|roadshow|investor meet/i.test(t))
    return 'investor_presentation';
  if (/quarterly|financial results|q[1-4] fy|q[1-4]fy|results for|standalone.*results|consolidated.*results/i.test(t))
    return 'quarterly_results';
  return 'other';
}

// ── NSE Discovery ─────────────────────────────────────────────
async function discoverNSEAnnualReports(symbol: string): Promise<DiscoveredDocument[]> {
  try {
    const headers = await getNSEHeaders();
    const url = `https://www.nseindia.com/api/annual-reports?index=equities&symbol=${encodeURIComponent(symbol)}`;
    const res = await fetch(url, { headers, signal: AbortSignal.timeout(10000) });
    if (!res.ok) return [];

    const data = await res.json();
    const items = Array.isArray(data) ? data : (data?.data ?? []);

    return items.slice(0, 1).map((item: Record<string, string>, idx: number) => {
      const pdfUrl  = item.fileName ?? item.pdfUrl ?? item.url ?? '';
      // NSE returns year as e.g. "2024-25" or "2024" — extract it
      const rawYear = item.year ?? item.fromYear ?? item.toYear ?? '';
      // Build a proper FY label: "2024-25" → FY25, "2024" → FY24
      const fyShort = rawYear.toString().includes('-')
        ? `FY${rawYear.toString().split('-')[1].slice(-2)}`
        : rawYear ? `FY${rawYear.toString().slice(-2)}` : `FY${(new Date().getFullYear() - idx).toString().slice(-2)}`;
      const fyFull  = rawYear.toString().includes('-')
        ? rawYear.toString()
        : rawYear ? `${rawYear}-${(parseInt(rawYear) + 1).toString().slice(-2)}` : '';
      // Build descriptive title
      const title   = item.name && !/^annual report$/i.test(item.name.trim())
        ? item.name
        : `Annual Report ${fyFull || fyShort}`;
      // Best-effort date: use fromDate/toDate, else derive from fiscal year
      const rawDate = item.date ?? item.fromDate ?? item.toDate ?? '';
      const date    = rawDate && rawDate !== 'Invalid Date'
        ? rawDate.slice(0, 10)
        : `${rawYear ? parseInt(rawYear.toString().split('-')[0] || rawYear) + 1 : new Date().getFullYear()}-03-31`;

      return {
        id:           stableId(pdfUrl + title),
        title,
        category:     'annual_report' as DiscoveredDocCategory,
        source:       'NSE' as const,
        url:          pdfUrl.startsWith('http') ? pdfUrl : `https://www.nseindia.com${pdfUrl}`,
        date,
        fiscal_year:  fyShort,
        description:  `Annual Report ${fyFull || fyShort} from NSE`,
      };
    }).filter((d: DiscoveredDocument) => d.url && d.url !== 'https://www.nseindia.com');
  } catch {
    return [];
  }
}

async function discoverNSEQuarterlyResults(symbol: string): Promise<DiscoveredDocument[]> {
  try {
    const headers = await getNSEHeaders();
    const url = `https://www.nseindia.com/api/corporates-financial-results?index=equities&symbol=${encodeURIComponent(symbol)}&period=Quarterly`;
    const res = await fetch(url, { headers, signal: AbortSignal.timeout(10000) });
    if (!res.ok) return [];

    const data = await res.json();
    const items: Record<string, string>[] = Array.isArray(data) ? data : (data?.data ?? []);

    return items.slice(0, 4).map((item) => {
      const pdfUrl = item.xbrlAttachment ?? item.pdfUrl ?? '';
      const period = item.period ?? '';
      const toDate = item.toDate ?? item.date ?? '';
      const { fiscal_year, fiscal_quarter } = parseFiscalPeriod(toDate);

      const compType = item.consolidated === 'C' ? 'Consolidated' : 'Standalone';
      const title = `${symbol} ${period} ${compType} Financial Results`;

      return {
        id:              stableId(pdfUrl + title + period),
        title,
        category:        'quarterly_results' as DiscoveredDocCategory,
        source:          'NSE' as const,
        url:             pdfUrl.startsWith('http') ? pdfUrl : `https://www.nseindia.com${pdfUrl}`,
        date:            toDate || new Date().toISOString().slice(0, 10),
        fiscal_year,
        fiscal_quarter,
        description:     `${compType} results for period ending ${toDate}`,
      };
    }).filter((d) => d.url && d.url !== 'https://www.nseindia.com');
  } catch {
    return [];
  }
}

async function discoverNSECorporateAnnouncements(symbol: string): Promise<DiscoveredDocument[]> {
  try {
    const headers = await getNSEHeaders();
    // Investor presentations and earnings call transcripts
    const url = `https://www.nseindia.com/api/corporate-announcements?index=equities&symbol=${encodeURIComponent(symbol)}&category=investor%20presentations`;
    const res = await fetch(url, { headers, signal: AbortSignal.timeout(10000) });
    if (!res.ok) return [];

    const data = await res.json();
    const items: Record<string, string>[] = Array.isArray(data) ? data : (data?.data ?? []);

    return items.slice(0, 6).map((item) => {
      const attUrl = item.attchmntFile ?? item.pdfUrl ?? '';
      const title  = item.desc ?? item.subject ?? item.headline ?? 'NSE Announcement';
      const date   = item.exchdisstime ?? item.date ?? '';
      const { fiscal_year, fiscal_quarter } = parseFiscalPeriod(date);
      const category = classifyByTitle(title);

      return {
        id:            stableId(attUrl + title),
        title,
        category,
        source:        'NSE' as const,
        url:           attUrl.startsWith('http') ? attUrl : `https://www.nseindia.com${attUrl}`,
        date:          date.slice(0, 10) || new Date().toISOString().slice(0, 10),
        fiscal_year,
        fiscal_quarter,
        description:   item.smIndustry ?? item.category ?? '',
      };
    }).filter((d) => d.url && d.url !== 'https://www.nseindia.com' && d.category !== 'other');
  } catch {
    return [];
  }
}

// Fallback: pull annual reports from NSE corporate announcements
// (the dedicated /api/annual-reports endpoint needs browser session cookies;
// this announcements endpoint works with a simple cookie refresh)
async function discoverNSEAnnualReportAnnouncements(symbol: string): Promise<DiscoveredDocument[]> {
  try {
    const headers = await getNSEHeaders();
    const url = `https://www.nseindia.com/api/corporate-announcements?index=equities&symbol=${encodeURIComponent(symbol)}&category=Annual+Report`;
    const res = await fetch(url, { headers, signal: AbortSignal.timeout(10000) });
    if (!res.ok) return [];

    const data = await res.json();
    const items: Record<string, string>[] = Array.isArray(data) ? data : (data?.data ?? []);

    return items.slice(0, 2).map((item) => {
      const attUrl = item.attchmntFile ?? item.pdfUrl ?? '';
      const title  = item.desc ?? item.subject ?? item.headline ?? `Annual Report`;
      const date   = item.exchdisstime ?? item.date ?? '';
      const { fiscal_year } = parseFiscalPeriod(date);

      return {
        id:           stableId(attUrl + title),
        title,
        category:     'annual_report' as DiscoveredDocCategory,
        source:       'NSE' as const,
        url:          attUrl.startsWith('http') ? attUrl : `https://www.nseindia.com${attUrl}`,
        date:         date.slice(0, 10) || new Date().toISOString().slice(0, 10),
        fiscal_year,
        description:  'Annual Report from NSE announcement',
      };
    }).filter((d) => d.url && d.url !== 'https://www.nseindia.com');
  } catch {
    return [];
  }
}

// ── BSE Discovery ─────────────────────────────────────────────
async function getBSEScripCode(symbol: string): Promise<string | null> {
  try {
    const url = `https://api.bseindia.com/BseIndiaAPI/api/ddlsearch/w?Type=C&text=${encodeURIComponent(symbol)}`;
    const res = await fetch(url, {
      headers: {
        'User-Agent': 'Mozilla/5.0',
        'Referer': 'https://www.bseindia.com/',
        'Accept': 'application/json',
      },
      signal: AbortSignal.timeout(8000),
    });
    if (!res.ok) return null;
    const data = await res.json();
    const items: Record<string, string>[] = Array.isArray(data) ? data : (data?.Table ?? []);
    // Match exact symbol or first result
    const match = items.find(i =>
      (i.shortName ?? '').toUpperCase() === symbol.toUpperCase() ||
      (i.companyName ?? '').toUpperCase().includes(symbol.toUpperCase())
    ) ?? items[0];
    return match?.scripCode ?? match?.SCRIP_CD ?? null;
  } catch {
    return null;
  }
}

async function discoverBSEAnnouncements(scripCode: string): Promise<DiscoveredDocument[]> {
  try {
    const categories = [
      'Company Update',   // investor presentations, con-call transcripts
      'Result',           // quarterly results
      'Annual Report',    // direct annual report filings
      'AGM/EGM',          // annual meeting docs
    ];

    const allDocs: DiscoveredDocument[] = [];

    for (const cat of categories) {
      try {
        const url = `https://api.bseindia.com/BseIndiaAPI/api/AnnGetData/w?scrip_cd=${scripCode}&Category=${encodeURIComponent(cat)}&sub_category=&From=&To=&Type=C`;
        const res = await fetch(url, {
          headers: {
            'User-Agent': 'Mozilla/5.0',
            'Referer': 'https://www.bseindia.com/',
            'Accept': 'application/json',
          },
          signal: AbortSignal.timeout(10000),
        });
        if (!res.ok) continue;
        const data = await res.json();
        const items: Record<string, string>[] = data?.Table ?? data?.Table1 ?? [];

        items.slice(0, 4).forEach((item) => {
          const attFile = item.ATTACHMENTNAME ?? item.ATTCHMNTFILE ?? '';
          const title   = item.NEWSSUB ?? item.HEADLINE ?? item.SUBJECT ?? 'BSE Announcement';
          const date    = item.NEWS_DT ?? item.DT_TM ?? '';
          const { fiscal_year, fiscal_quarter } = parseFiscalPeriod(date);
          const pdfUrl  = attFile
            ? `https://www.bseindia.com/xml-data/corpfiling/AttachLive/${attFile}`
            : '';

          if (!pdfUrl) return;

          allDocs.push({
            id:             stableId(pdfUrl + title),
            title,
            category:       classifyByTitle(title),
            source:         'BSE' as const,
            url:            pdfUrl,
            date:           date.slice(0, 10) || new Date().toISOString().slice(0, 10),
            fiscal_year,
            fiscal_quarter,
            description:    `BSE ${cat} filing`,
          });
        });
      } catch { /* skip this category */ }
    }

    return allDocs;
  } catch {
    return [];
  }
}

async function discoverBSEAnnualReports(scripCode: string): Promise<DiscoveredDocument[]> {
  try {
    const url = `https://api.bseindia.com/BseIndiaAPI/api/AnnualReport/w?ISIN=&CATEGORY=Annual%20Report&scrip_cd=${scripCode}`;
    const res = await fetch(url, {
      headers: {
        'User-Agent': 'Mozilla/5.0',
        'Referer': 'https://www.bseindia.com/',
        'Accept': 'application/json',
      },
      signal: AbortSignal.timeout(10000),
    });
    if (!res.ok) return [];
    const data = await res.json();
    const items: Record<string, string>[] = data?.Table ?? [];

    return items.slice(0, 1).map((item) => {
      const attFile = item.ATTACHMENTNAME ?? item.ATTCHMNTFILE ?? '';
      const title   = item.NEWSSUB ?? `Annual Report ${item.YEAR ?? ''}`;
      const date    = item.NEWS_DT ?? item.DT_TM ?? '';
      const pdfUrl  = attFile
        ? `https://www.bseindia.com/xml-data/corpfiling/AttachLive/${attFile}`
        : '';

      return {
        id:          stableId(pdfUrl + title),
        title,
        category:    'annual_report' as DiscoveredDocCategory,
        source:      'BSE' as const,
        url:         pdfUrl,
        date:        date.slice(0, 10) || new Date().toISOString().slice(0, 10),
        fiscal_year: item.YEAR ? `FY${item.YEAR.toString().slice(-2)}` : undefined,
        description: 'Annual Report from BSE',
      };
    }).filter((d) => d.url);
  } catch {
    return [];
  }
}

// ── Main discovery entrypoint ─────────────────────────────────
export interface YearGroup {
  fiscal_year:          string;          // e.g. "FY26"
  annual_report:        DiscoveredDocument[];
  earnings_call:        DiscoveredDocument[];
  quarterly_results:    DiscoveredDocument[];
  investor_presentation: DiscoveredDocument[];
  other:                DiscoveredDocument[];
}

export interface DiscoveryResult {
  symbol:           string;
  bse_scrip_code:   string | null;
  documents:        DiscoveredDocument[];
  by_category: {
    earnings_call:          DiscoveredDocument[];
    quarterly_results:      DiscoveredDocument[];
    annual_report:          DiscoveredDocument[];
    investor_presentation:  DiscoveredDocument[];
    other:                  DiscoveredDocument[];
  };
  /** Documents grouped by fiscal year (descending), each year having sub-categories */
  by_year:          YearGroup[];
  fetched_at: string;
  error?:     string;
}

export async function discoverDocuments(symbol: string): Promise<DiscoveryResult> {
  const upper = symbol.toUpperCase();

  // Run NSE and BSE scrip code lookup in parallel
  const [nseAR, nseQR, nseAnn, nseARann, bseScripCode] = await Promise.allSettled([
    discoverNSEAnnualReports(upper),
    discoverNSEQuarterlyResults(upper),
    discoverNSECorporateAnnouncements(upper),
    discoverNSEAnnualReportAnnouncements(upper),   // fallback AR path
    getBSEScripCode(upper),
  ]);

  const bseCode = bseScripCode.status === 'fulfilled' ? bseScripCode.value : null;
  const nseARannDocs = nseARann.status === 'fulfilled' ? nseARann.value : [];

  // BSE discovery (if we have scrip code)
  const [bseAnn, bseAR] = bseCode
    ? await Promise.allSettled([
        discoverBSEAnnouncements(bseCode),
        discoverBSEAnnualReports(bseCode),
      ])
    : [{ status: 'fulfilled' as const, value: [] }, { status: 'fulfilled' as const, value: [] }];

  // Merge all documents, deduplicate by URL
  const allDocs: DiscoveredDocument[] = [
    ...(nseAR.status  === 'fulfilled' ? nseAR.value  : []),
    ...nseARannDocs,                                         // fallback AR announcements
    ...(nseQR.status  === 'fulfilled' ? nseQR.value  : []),
    ...(nseAnn.status === 'fulfilled' ? nseAnn.value : []),
    ...(bseAnn.status === 'fulfilled' ? bseAnn.value : []),
    ...(bseAR.status  === 'fulfilled' ? bseAR.value  : []),
  ];

  // Deduplicate by URL (prefer NSE over BSE)
  const seen = new Map<string, DiscoveredDocument>();
  for (const doc of allDocs) {
    const key = doc.url.split('/').pop() ?? doc.url; // use filename as key
    if (!seen.has(key)) seen.set(key, doc);
  }

  const unique = Array.from(seen.values())
    .filter(d => d.url && d.title)
    .sort((a, b) => new Date(b.date).getTime() - new Date(a.date).getTime());

  const by_category = {
    earnings_call:         unique.filter(d => d.category === 'earnings_call'),
    quarterly_results:     unique.filter(d => d.category === 'quarterly_results'),
    annual_report:         unique.filter(d => d.category === 'annual_report'),
    investor_presentation: unique.filter(d => d.category === 'investor_presentation'),
    other:                 unique.filter(d => d.category === 'other'),
  };

  // Build by_year: group all docs by fiscal_year, sorted descending
  // Docs without a fiscal_year get bucketed under their calendar year
  const yearMap = new Map<string, YearGroup>();
  for (const doc of unique) {
    const fy = doc.fiscal_year ?? `FY${new Date(doc.date || Date.now()).getFullYear().toString().slice(-2)}`;
    if (!yearMap.has(fy)) {
      yearMap.set(fy, {
        fiscal_year:          fy,
        annual_report:        [],
        earnings_call:        [],
        quarterly_results:    [],
        investor_presentation: [],
        other:                [],
      });
    }
    const group = yearMap.get(fy)!;
    (group[doc.category as keyof YearGroup] as DiscoveredDocument[]).push(doc);
  }

  // Sort years descending (FY26 > FY25 > ...)
  const by_year = Array.from(yearMap.values()).sort((a, b) => {
    const numA = parseInt(a.fiscal_year.replace(/\D/g, '')) || 0;
    const numB = parseInt(b.fiscal_year.replace(/\D/g, '')) || 0;
    return numB - numA;
  });

  return {
    symbol:         upper,
    bse_scrip_code: bseCode,
    documents:      unique,
    by_category,
    by_year,
    fetched_at:     new Date().toISOString(),
  };
}

// ── Download PDF and extract text ─────────────────────────────
export async function downloadAndExtractText(url: string): Promise<{
  text: string;
  page_count: number;
  error?: string;
}> {
  try {
    const res = await fetch(url, {
      headers: {
        'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36',
        'Accept':     'application/pdf,*/*',
        'Referer':    url.includes('nseindia') ? 'https://www.nseindia.com/' : 'https://www.bseindia.com/',
      },
      signal: AbortSignal.timeout(30000),
    });

    if (!res.ok) throw new Error(`HTTP ${res.status}: ${url}`);

    const buffer = await res.arrayBuffer();
    const nodeBuffer = Buffer.from(buffer);

    // Try PDF parsing
    try {
      // eslint-disable-next-line @typescript-eslint/no-require-imports
      const { PDFParse } = require('pdf-parse');
      const parser = new PDFParse({ data: nodeBuffer });
      const result = await parser.getText();
      return {
        text:       result.text ?? '',
        page_count: result.total ?? 0,
      };
    } catch {
      // If pdf-parse fails, return raw text attempt
      const rawText = nodeBuffer.toString('utf-8');
      return { text: rawText, page_count: 0 };
    }
  } catch (e) {
    return {
      text:       '',
      page_count: 0,
      error:      e instanceof Error ? e.message : 'Download failed',
    };
  }
}
