/**
 * queryParser.js — Natural Language → Structured Query
 *
 * Two-tier approach:
 *   1. Regex-based fast path  (no LLM needed for common patterns)
 *   2. LLM fallback via Claude API (for ambiguous / complex queries)
 *
 * Output shape (StructuredQuery):
 * {
 *   filters: [{ metric, op, value, period?, label }],
 *   sort:    { metric, dir },          // default: market_cap_cr DESC
 *   limit:   number,                   // default 50
 *   columns: string[],                 // metrics to display
 *   explain: string,                   // human-readable explanation
 *   confidence: 'high' | 'medium' | 'low'
 * }
 */

// ─────────────────────────────────────────────
// METRIC ALIASES  (NL phrase → DB column)
// ─────────────────────────────────────────────
const METRIC_ALIASES = {
  // Revenue / Sales
  'revenue':          'ttm_revenue_cr',
  'sales':            'ttm_revenue_cr',
  'net sales':        'ttm_revenue_cr',
  'turnover':         'ttm_revenue_cr',
  'revenue cagr':     'rev_cagr_5y',    // default 5y; period logic overrides
  'sales growth':     'rev_cagr_3y',
  'topline growth':   'rev_cagr_3y',

  // Profit
  'pat':              'ttm_pat_cr',
  'net profit':       'ttm_pat_cr',
  'profit':           'ttm_pat_cr',
  'earnings':         'ttm_pat_cr',
  'pat cagr':         'pat_cagr_5y',
  'profit growth':    'pat_cagr_3y',
  'earnings growth':  'pat_cagr_3y',

  // EPS
  'eps':              'ttm_eps',
  'earnings per share': 'ttm_eps',

  // Margins
  'opm':              'opm',
  'operating margin': 'opm',
  'ebitda margin':    'opm',
  'gross margin':     'opm',
  'npm':              'npm',
  'net margin':       'npm',
  'net profit margin': 'npm',
  'profit margin':    'npm',

  // Returns
  'roe':              'roe',
  'return on equity': 'roe',
  'roce':             'roce',
  'return on capital employed': 'roce',
  'return on capital': 'roce',
  'roa':              'roa',
  'return on assets': 'roa',
  'roic':             'roic',

  // Valuation
  'pe':               'pe',
  'p/e':              'pe',
  'price to earnings': 'pe',
  'price earnings':   'pe',
  'pe ratio':         'pe',
  'pb':               'pb',
  'p/b':              'pb',
  'price to book':    'pb',
  'book value':       'pb',
  'ev/ebitda':        'ev_ebitda',
  'enterprise value': 'ev_ebitda',
  'peg':              'peg',

  // Leverage
  'debt to equity':   'de_ratio',
  'debt equity':      'de_ratio',
  'd/e':              'de_ratio',
  'de ratio':         'de_ratio',
  'leverage':         'de_ratio',
  'debt':             'de_ratio',
  'zero debt':        'zero_debt',
  'debt free':        'zero_debt',
  'no debt':          'zero_debt',
  'interest coverage': 'interest_coverage',
  'current ratio':    'current_ratio',

  // Dividend
  'dividend yield':   'dividend_yield',
  'yield':            'dividend_yield',
  'dividend':         'dividend_yield',
  'payout':           'payout_ratio',
  'payout ratio':     'payout_ratio',
  'dividend payout':  'payout_ratio',

  // FCF
  'fcf':              'fcf_yield',
  'free cash flow':   'fcf_margin',
  'cash flow':        'fcf_margin',
  'fcf margin':       'fcf_margin',
  'fcf yield':        'fcf_yield',

  // Market data
  'market cap':       'market_cap_cr',
  'market capitalisation': 'market_cap_cr',
  'mcap':             'market_cap_cr',
  'cmp':              'cmp',
  'price':            'cmp',
  'current price':    'cmp',
  '52 week high':     'high_52w',
  '52w high':         'high_52w',
  '52 week low':      'low_52w',
  '52w low':          'low_52w',

  // Graham
  'graham number':    'graham_number',
  'intrinsic value':  'graham_number',

  // Consistency
  'consistent profit': 'profit_consistent_5y',
  'profit every year': 'profit_consistent_5y',
  'roce above 20 consistently': 'roce_gt20_5y',

  // Growth period shorthand → canonical metric
  '3 year revenue cagr': 'rev_cagr_3y',
  '3y revenue cagr':     'rev_cagr_3y',
  '5 year revenue cagr': 'rev_cagr_5y',
  '5y revenue cagr':     'rev_cagr_5y',
  '7 year revenue cagr': 'rev_cagr_7y',
  '10 year revenue cagr':'rev_cagr_10y',
  '3 year pat cagr':     'pat_cagr_3y',
  '3y pat cagr':         'pat_cagr_3y',
  '5 year pat cagr':     'pat_cagr_5y',
  '5y pat cagr':         'pat_cagr_5y',
};

// ─────────────────────────────────────────────
// OPERATOR ALIASES
// ─────────────────────────────────────────────
const OP_ALIASES = {
  'above':            'gt',
  'more than':        'gt',
  'greater than':     'gt',
  'exceeds':          'gt',
  'higher than':      'gt',
  'at least':         'gte',
  'minimum':          'gte',
  'below':            'lt',
  'less than':        'lt',
  'under':            'lt',
  'at most':          'lte',
  'maximum':          'lte',
  'equal to':         'eq',
  'exactly':          'eq',
  'between':          'between',
};

// ─────────────────────────────────────────────
// PERIOD ALIASES → suffix for CAGR metrics
// ─────────────────────────────────────────────
const PERIOD_SUFFIX = {
  '3 year': '3y',  '3y': '3y',  '3-year': '3y',
  '5 year': '5y',  '5y': '5y',  '5-year': '5y',
  '7 year': '7y',  '7y': '7y',  '7-year': '7y',
  '10 year':'10y', '10y':'10y', '10-year':'10y',
  'ttm':    'ttm', 'trailing': 'ttm', 'last 12 months': 'ttm',
};

// ─────────────────────────────────────────────
// UNIT NORMALISERS  (e.g. "3000 crore" → 3000, "500 billion" → 50000)
// ─────────────────────────────────────────────
function normaliseValue(raw, metric) {
  if (raw === null || raw === undefined) return null;

  const s = String(raw).toLowerCase().trim();

  // Detect unit
  let value = parseFloat(s.replace(/[,%]/g, ''));
  if (isNaN(value)) return null;

  if (s.includes('billion'))  value *= 100;        // 1 billion ≈ 100 crore approx; actually 10 (1B = 1000Cr)
  if (s.includes('thousand crore')) value *= 1000;
  if (s.includes('lakh crore'))     value *= 100000;

  // Percentage metrics: convert "15%" or "15" → 0.15 (stored as decimal)
  const pctMetrics = new Set([
    'opm','npm','roe','roce','roa','roic',
    'rev_cagr_3y','rev_cagr_5y','rev_cagr_7y','rev_cagr_10y',
    'pat_cagr_3y','pat_cagr_5y','pat_cagr_7y','pat_cagr_10y',
    'eps_cagr_3y','eps_cagr_5y',
    'dividend_yield','payout_ratio','fcf_yield','fcf_margin',
    'avg_roe_3y','avg_roe_5y','avg_roce_3y','avg_roce_5y',
    'avg_opm_3y','avg_opm_5y',
  ]);

  if (pctMetrics.has(metric)) {
    // If user wrote "15" treat as 15%; if they wrote "0.15" treat as 0.15
    if (value > 1.5) value = value / 100;  // assume percentage
  }

  return value;
}

// ─────────────────────────────────────────────
// REGEX-BASED PARSER
// ─────────────────────────────────────────────
const METRIC_PATTERN = Object.keys(METRIC_ALIASES)
  .sort((a, b) => b.length - a.length)  // longest first to avoid partial matches
  .map(k => k.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))
  .join('|');

const OP_PATTERN = Object.keys(OP_ALIASES)
  .sort((a, b) => b.length - a.length)
  .map(k => k.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))
  .join('|');

const PERIOD_PATTERN = Object.keys(PERIOD_SUFFIX)
  .sort((a, b) => b.length - a.length)
  .map(k => k.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))
  .join('|');

const NUMBER_RE = /[\d,]+(?:\.\d+)?(?:\s*(?:crore|cr|lakh|billion|%|x))?/i;

// Main extraction: one filter per clause
function extractFilters(text) {
  const lower = text.toLowerCase();
  const filters = [];

  // Special boolean patterns
  if (/\b(zero debt|debt[ -]?free|no debt)\b/.test(lower)) {
    filters.push({ metric: 'zero_debt', op: 'eq', value: true, label: 'Zero Debt' });
  }
  if (/\b(consistent profit|profitable every year|profit every year)\b/.test(lower)) {
    filters.push({ metric: 'profit_consistent_5y', op: 'eq', value: true, label: 'Consistently Profitable (5Y)' });
  }
  if (/\bprice.*below.*graham|trading.*below.*graham|graham.*number.*above.*price/i.test(lower)) {
    filters.push({ metric: 'cmp_vs_graham', op: 'lt', value: 1.0, label: 'Price Below Graham Number' });
  }
  if (/\b(roce.*above\s+20.*(?:5|five)\s*year|roce.*consistent\s+above\s+20)/i.test(lower)) {
    filters.push({ metric: 'roce_gt20_5y', op: 'eq', value: true, label: 'ROCE > 20% (5 consecutive years)' });
  }

  // Sector filter
  const sectorMatch = lower.match(/\b(?:in|from|sector[:\s]+)\s*(banking|it|software|fmcg|pharma|auto|energy|telecom|infra|realty|metal|cement|insurance|financial|nifty50)\b/i);
  if (sectorMatch) {
    const secMap = { nifty50: '_nifty50', banking: 'Banking', it: 'IT', software: 'IT',
                     fmcg: 'FMCG', pharma: 'Pharma', auto: 'Auto', energy: 'Energy',
                     telecom: 'Telecom', infra: 'Infrastructure', realty: 'Realty',
                     metal: 'Metal', cement: 'Cement', insurance: 'Insurance', financial: 'Financial Services' };
    const sec = secMap[sectorMatch[1].toLowerCase()];
    if (sec === '_nifty50') {
      filters.push({ metric: 'nifty50', op: 'eq', value: true, label: 'Nifty 50 Only' });
    } else if (sec) {
      filters.push({ metric: 'sector', op: 'eq', value: sec, label: `Sector: ${sec}` });
    }
  }

  // Market cap range: "between X and Y crore"
  const mcapBetween = lower.match(/market\s*cap\s+between\s+([\d,]+)\s*(?:crore|cr)?\s+and\s+([\d,]+)\s*(?:crore|cr)?/i);
  if (mcapBetween) {
    filters.push({ metric: 'market_cap_cr', op: 'gte', value: parseFloat(mcapBetween[1].replace(/,/g,'')), label: `Market Cap ≥ ${mcapBetween[1]} Cr` });
    filters.push({ metric: 'market_cap_cr', op: 'lte', value: parseFloat(mcapBetween[2].replace(/,/g,'')), label: `Market Cap ≤ ${mcapBetween[2]} Cr` });
  }

  // Complex: "minimum of TTM EPS × 20 and 7-year average EPS × 25"
  const complexEps = lower.match(/(?:minimum|min|lower)\s+of\s+ttm\s+eps\s*[×x\*]\s*(\d+)\s+and\s+(?:7[- ]year|7y)\s+average\s+eps\s*[×x\*]\s*(\d+)/i);
  if (complexEps) {
    filters.push({
      metric: '_graham_pe_hybrid',
      op: 'custom',
      value: { ttmMult: parseInt(complexEps[1]), avgMult: parseInt(complexEps[2]) },
      label: `Price ≤ min(TTM EPS×${complexEps[1]}, 7Y Avg EPS×${complexEps[2]})`
    });
  }

  // Numeric filter pattern: <period> <metric> <op> <value>
  const numericRE = new RegExp(
    `(?:(${PERIOD_PATTERN})\\s+)?` +
    `(${METRIC_PATTERN})` +
    `\\s+(${OP_PATTERN})\\s+` +
    `(${NUMBER_RE.source})`,
    'gi'
  );

  let m;
  while ((m = numericRE.exec(lower)) !== null) {
    const [, periodRaw, metricRaw, opRaw, valueRaw] = m;
    const opKey = opRaw.trim().toLowerCase();
    let op = OP_ALIASES[opKey] || 'gt';

    // Resolve metric with period
    let metricKey = METRIC_ALIASES[metricRaw.trim().toLowerCase()];
    if (!metricKey) continue;

    // Override with period suffix if applicable (CAGR metrics)
    if (periodRaw) {
      const suffix = PERIOD_SUFFIX[periodRaw.trim().toLowerCase()];
      if (suffix && metricKey.startsWith('rev_cagr')) metricKey = `rev_cagr_${suffix}`;
      if (suffix && metricKey.startsWith('pat_cagr')) metricKey = `pat_cagr_${suffix}`;
      if (suffix && metricKey.startsWith('eps_cagr')) metricKey = `eps_cagr_${suffix}`;
    }

    const value = normaliseValue(valueRaw, metricKey);
    if (value === null) continue;

    // Skip if already covered by boolean filter
    const already = filters.some(f => f.metric === metricKey);
    if (already) continue;

    filters.push({
      metric: metricKey,
      op,
      value,
      label: buildLabel(metricRaw.trim(), opRaw.trim(), valueRaw.trim(), metricKey)
    });
  }

  return filters;
}

function buildLabel(metricRaw, opRaw, valueRaw, metricKey) {
  const pctMetrics = new Set(['opm','npm','roe','roce','roa','roic','rev_cagr_3y',
    'rev_cagr_5y','rev_cagr_7y','rev_cagr_10y','pat_cagr_3y','pat_cagr_5y',
    'dividend_yield','payout_ratio','fcf_yield','fcf_margin']);
  const displayMetric = metricRaw.replace(/\b\w/g, c => c.toUpperCase());
  const displayOp = opRaw === 'above' ? '>' : opRaw === 'below' ? '<' : opRaw;
  const numVal = parseFloat(valueRaw.replace(/[,%]/g,''));
  const displayVal = pctMetrics.has(metricKey)
    ? `${numVal > 1.5 ? numVal : (numVal * 100).toFixed(1)}%`
    : valueRaw;
  return `${displayMetric} ${displayOp} ${displayVal}`;
}

function extractSort(text) {
  const lower = text.toLowerCase();
  // "sorted by X descending" / "top X by Y" / "rank by Y"
  const sortMatch = lower.match(/(?:sort(?:ed)?\s+by|rank(?:ed)?\s+by|order(?:ed)?\s+by|top\s+\d+\s+by)\s+([\w\s/]+?)(?:\s+(asc(?:ending)?|desc(?:ending)?|highest|lowest))?(?:\s|$)/i);
  if (!sortMatch) {
    // Default: market cap descending
    return { metric: 'market_cap_cr', dir: 'desc' };
  }
  const rawMetric = sortMatch[1].trim().toLowerCase();
  const dir = /asc|lowest/.test(sortMatch[2] || '') ? 'asc' : 'desc';
  const metric = METRIC_ALIASES[rawMetric] || 'market_cap_cr';
  return { metric, dir };
}

function extractLimit(text) {
  const m = text.match(/\btop\s+(\d+)\b/i);
  return m ? Math.min(parseInt(m[1]), 200) : 50;
}

function buildExplanation(filters, sort, limit) {
  if (!filters.length) return 'No filters detected.';
  const parts = filters.map(f => f.label).join(', ');
  const sortDir = sort.dir === 'desc' ? 'highest first' : 'lowest first';
  const sortLabel = sort.metric.replace(/_/g,' ').replace(/\b\w/g,c=>c.toUpperCase());
  return `Showing ${limit} stocks where ${parts}, sorted by ${sortLabel} (${sortDir}).`;
}

// ─────────────────────────────────────────────
// FILTERS → SQL  (safe parameterised query)
// ─────────────────────────────────────────────

// Map metric to actual column in mv_stock_screener
const METRIC_TO_COL = {
  cmp_vs_graham:      '(cmp / NULLIF(graham_number, 0))',
  _graham_pe_hybrid:  null,   // handled separately
  _nifty50:           'nifty50',
};

const SORT_COLS = {
  market_cap_cr: 'market_cap_cr', pe: 'pe', pb: 'pb', roe: 'roe', roce: 'roce',
  rev_cagr_5y: 'rev_cagr_5y', pat_cagr_5y: 'pat_cagr_5y', dividend_yield: 'dividend_yield',
  opm: 'opm', npm: 'npm', de_ratio: 'de_ratio', cmp: 'cmp',
};

export function buildSQL(structured) {
  const { filters, sort, limit } = structured;
  const params = [];
  const clauses = [];

  for (const f of filters) {
    const col = METRIC_TO_COL[f.metric] !== undefined
      ? METRIC_TO_COL[f.metric]
      : f.metric;

    if (!col) continue;  // complex custom — skip here, handle in app layer

    if (f.metric === 'sector') {
      params.push(f.value);
      clauses.push(`sector = $${params.length}`);
      continue;
    }

    if (f.op === 'eq' && typeof f.value === 'boolean') {
      clauses.push(`${col} = ${f.value}`);
      continue;
    }

    const opMap = { gt: '>', gte: '>=', lt: '<', lte: '<=', eq: '=' };
    const sqlOp = opMap[f.op] || '>';
    params.push(f.value);
    clauses.push(`${col} IS NOT NULL AND ${col} ${sqlOp} $${params.length}`);
  }

  const where = clauses.length ? `WHERE ${clauses.join(' AND ')}` : '';
  const sortCol = SORT_COLS[sort.metric] || 'market_cap_cr';
  const sortDir = sort.dir === 'asc' ? 'ASC' : 'DESC';

  const sql = `
SELECT ticker, name, sector, cmp, market_cap_cr, pe, pb, roe, roce,
       opm, npm, de_ratio, rev_cagr_5y, pat_cagr_5y, dividend_yield,
       ttm_revenue_cr, ttm_pat_cr, graham_number, ev_ebitda, peg
FROM   mv_stock_screener
${where}
ORDER  BY ${sortCol} ${sortDir} NULLS LAST
LIMIT  ${limit}
  `.trim();

  return { sql, params };
}

// ─────────────────────────────────────────────
// LLM FALLBACK (Claude API)
// ─────────────────────────────────────────────
async function parseviaLLM(nlQuery) {
  const CLAUDE_API_KEY = process.env.ANTHROPIC_API_KEY;
  if (!CLAUDE_API_KEY) throw new Error('ANTHROPIC_API_KEY not set');

  const systemPrompt = `You are a financial query parser for Indian stock markets.
Convert natural language queries into a structured JSON filter object.

Available metrics and their DB column names:
${JSON.stringify(Object.entries(METRIC_ALIASES).slice(0, 40), null, 2)}

Operators: gt (>), gte (>=), lt (<), lte (<=), eq (=), between

Percentage metrics are stored as decimals (0.15 = 15%). Convert user input accordingly.
Market cap is in Crores (INR).

Return ONLY valid JSON in this exact format:
{
  "filters": [
    { "metric": "roce", "op": "gt", "value": 0.20, "label": "ROCE > 20%" }
  ],
  "sort": { "metric": "market_cap_cr", "dir": "desc" },
  "limit": 50,
  "confidence": "high"
}`;

  const response = await fetch('https://api.anthropic.com/v1/messages', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'x-api-key': CLAUDE_API_KEY,
      'anthropic-version': '2023-06-01',
    },
    body: JSON.stringify({
      model: 'claude-haiku-4-5-20251001',
      max_tokens: 512,
      system: systemPrompt,
      messages: [{ role: 'user', content: nlQuery }],
    }),
  });

  if (!response.ok) {
    const err = await response.text();
    throw new Error(`Claude API error: ${err}`);
  }

  const data = await response.json();
  const text = data.content[0].text.trim();

  // Extract JSON from response
  const jsonMatch = text.match(/\{[\s\S]*\}/);
  if (!jsonMatch) throw new Error('LLM returned no JSON');

  return JSON.parse(jsonMatch[0]);
}

// ─────────────────────────────────────────────
// MAIN EXPORT
// ─────────────────────────────────────────────
export async function parseNLQuery(nlQuery, { useLLM = false } = {}) {
  const text = nlQuery.trim();

  // Fast-path: regex parsing
  const filters  = extractFilters(text);
  const sort     = extractSort(text);
  const limit    = extractLimit(text);
  const explain  = buildExplanation(filters, sort, limit);

  const regexResult = { filters, sort, limit, explain, confidence: filters.length > 0 ? 'high' : 'low' };

  // If confidence is low and LLM is enabled, use Claude
  if (useLLM && regexResult.confidence === 'low') {
    try {
      const llmResult = await parseviaLLM(text);
      const llmExplain = buildExplanation(llmResult.filters || [], llmResult.sort || sort, llmResult.limit || limit);
      return {
        ...regexResult,
        ...llmResult,
        explain: llmExplain,
        source: 'llm',
      };
    } catch (e) {
      console.error('[queryParser] LLM fallback failed:', e.message);
      // Fall through to regex result
    }
  }

  return { ...regexResult, source: 'regex' };
}

// ─────────────────────────────────────────────
// QUERY REFINE (AI improve)
// ─────────────────────────────────────────────
export async function refineQuery(nlQuery, instruction) {
  const CLAUDE_API_KEY = process.env.ANTHROPIC_API_KEY;
  if (!CLAUDE_API_KEY) {
    // Deterministic fallback
    return applyDeterministicRefinement(nlQuery, instruction);
  }

  const prompt = `Original query: "${nlQuery}"
User wants to refine it: "${instruction}"
Return only the improved natural language query string, nothing else.`;

  const response = await fetch('https://api.anthropic.com/v1/messages', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'x-api-key': CLAUDE_API_KEY,
      'anthropic-version': '2023-06-01',
    },
    body: JSON.stringify({
      model: 'claude-haiku-4-5-20251001',
      max_tokens: 200,
      messages: [{ role: 'user', content: prompt }],
    }),
  });

  if (!response.ok) return applyDeterministicRefinement(nlQuery, instruction);
  const data = await response.json();
  return data.content[0].text.trim().replace(/^["']|["']$/g, '');
}

function applyDeterministicRefinement(query, instruction) {
  const lower = instruction.toLowerCase();
  let refined = query;

  if (/add.*dividend/i.test(lower))   refined += ' and dividend yield above 1%';
  if (/large\s*cap/i.test(lower))     refined += ' and market cap above 20000 crore';
  if (/mid\s*cap/i.test(lower))       refined += ' and market cap between 5000 and 20000 crore';
  if (/small\s*cap/i.test(lower))     refined += ' and market cap below 5000 crore';
  if (/no\s*debt/i.test(lower))       refined += ' and zero debt';
  if (/nifty\s*50/i.test(lower))      refined += ' and in nifty50';
  if (/more.*strict|tighter/i.test(lower)) refined = refined.replace(/above\s+(\d+)%/gi, (m, n) => `above ${parseInt(n)+5}%`);

  return refined;
}

// ─────────────────────────────────────────────
// AUTOCOMPLETE SUGGESTIONS
// ─────────────────────────────────────────────
export const AUTOCOMPLETE_TERMS = [
  // Metrics
  { label: 'ROCE above', category: 'metric', example: 'ROCE above 20%' },
  { label: 'ROE above', category: 'metric', example: 'ROE above 15%' },
  { label: 'PE below', category: 'metric', example: 'PE below 25' },
  { label: 'Revenue CAGR above', category: 'metric', example: 'Revenue CAGR above 15% for 5 years' },
  { label: 'PAT CAGR above', category: 'metric', example: 'PAT CAGR above 20% for 3 years' },
  { label: 'Debt to Equity below', category: 'metric', example: 'Debt to Equity below 0.5' },
  { label: 'Net Profit Margin above', category: 'metric', example: 'Net Profit Margin above 15%' },
  { label: 'Operating Margin above', category: 'metric', example: 'Operating Margin above 20%' },
  { label: 'Dividend Yield above', category: 'metric', example: 'Dividend Yield above 2%' },
  { label: 'Market Cap above', category: 'metric', example: 'Market Cap above 10000 crore' },
  { label: 'EPS above', category: 'metric', example: 'EPS above 50' },
  { label: 'Price below Graham Number', category: 'metric', example: 'Price below Graham Number' },
  { label: 'FCF Yield above', category: 'metric', example: 'FCF Yield above 3%' },
  { label: 'EV/EBITDA below', category: 'metric', example: 'EV/EBITDA below 15' },

  // Time periods
  { label: 'for 3 years', category: 'period' },
  { label: 'for 5 years', category: 'period' },
  { label: 'for 7 years', category: 'period' },
  { label: 'for 10 years', category: 'period' },
  { label: 'TTM', category: 'period' },

  // Operators
  { label: 'above', category: 'operator' },
  { label: 'below', category: 'operator' },
  { label: 'between', category: 'operator' },
  { label: 'at least', category: 'operator' },

  // Conjunctions
  { label: 'and', category: 'conjunction' },
  { label: 'or', category: 'conjunction' },

  // Sector filters
  { label: 'in Banking', category: 'sector' },
  { label: 'in IT', category: 'sector' },
  { label: 'in FMCG', category: 'sector' },
  { label: 'in Pharma', category: 'sector' },
  { label: 'in nifty50', category: 'sector' },

  // Consistency
  { label: 'zero debt', category: 'boolean' },
  { label: 'consistent profit', category: 'boolean' },
  { label: 'profit every year', category: 'boolean' },

  // Sort
  { label: 'sorted by market cap', category: 'sort' },
  { label: 'sorted by ROCE', category: 'sort' },
  { label: 'sorted by dividend yield', category: 'sort' },
  { label: 'top 20', category: 'limit' },
  { label: 'top 50', category: 'limit' },

  // Template seeds
  { label: 'ROCE above 20% and revenue CAGR above 15% for 5 years and debt to equity below 0.5', category: 'template', name: 'Consistent Compounder' },
  { label: 'dividend yield above 3% and payout ratio below 60% and consistent profit', category: 'template', name: 'Dividend Aristocrat' },
  { label: 'PE below 15 and ROE above 15% and debt to equity below 1', category: 'template', name: 'Classic Value' },
  { label: 'price below Graham Number and market cap above 500 crore', category: 'template', name: 'Graham Value' },
  { label: 'PAT CAGR above 25% for 5 years and ROE above 20% and zero debt', category: 'template', name: 'High Growth Quality' },
];

export { METRIC_ALIASES, normaliseValue };
