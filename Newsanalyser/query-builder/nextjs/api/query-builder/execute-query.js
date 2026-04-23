/**
 * /api/query-builder/execute-query
 *
 * POST {
 *   structured: StructuredQuery,      // from parse-nl
 *   page?:      number,               // 1-based, default 1
 *   pageSize?:  number,               // default 50, max 200
 * }
 * →   { results, total, page, pageSize, columns, sql, execMs }
 */

import { buildSQL } from '../../lib/queryParser.js';
import { getPool }  from '../../lib/db.js';    // PostgreSQL connection pool

export const config = { runtime: 'nodejs' };

// Allowed output columns (whitelist to prevent SQL injection via column names)
const ALLOWED_COLS = new Set([
  'ticker','name','sector','cmp','market_cap_cr','pe','pb','ps',
  'ev_ebitda','peg','roe','roce','roa','roic',
  'opm','npm','de_ratio','interest_coverage','current_ratio',
  'rev_cagr_3y','rev_cagr_5y','rev_cagr_7y','rev_cagr_10y',
  'pat_cagr_3y','pat_cagr_5y','pat_cagr_7y','pat_cagr_10y',
  'ttm_revenue_cr','ttm_pat_cr','ttm_eps',
  'dividend_yield','payout_ratio','fcf_yield','fcf_margin',
  'graham_number','nifty50','nifty500',
  'profit_consistent_5y','roce_gt20_5y','zero_debt',
  'high_52w','low_52w','day_change_pct',
  'avg_roe_5y','avg_roce_5y','avg_opm_5y',
]);

export default async function handler(req, res) {
  if (req.method !== 'POST') {
    return res.status(405).json({ error: 'Method not allowed' });
  }

  const {
    structured,
    page     = 1,
    pageSize = 50,
  } = req.body || {};

  if (!structured || !Array.isArray(structured.filters)) {
    return res.status(400).json({ error: 'structured query is required' });
  }

  const limit  = Math.min(Math.max(parseInt(pageSize) || 50, 1), 200);
  const offset = (Math.max(parseInt(page) || 1, 1) - 1) * limit;

  try {
    const t0 = Date.now();
    const pool = getPool();

    // Build base SQL (without pagination)
    const { sql: baseSql, params } = buildSQL({ ...structured, limit: 10000 });

    // Wrap with pagination
    const paginatedSql = `
      WITH results AS (${baseSql})
      SELECT *, COUNT(*) OVER() AS _total_count
      FROM   results
      LIMIT  $${params.length + 1}
      OFFSET $${params.length + 2}
    `;
    const paginatedParams = [...params, limit, offset];

    const { rows } = await pool.query(paginatedSql, paginatedParams);

    const total   = rows.length > 0 ? parseInt(rows[0]._total_count) : 0;
    const results = rows.map(r => {
      const { _total_count, ...rest } = r;
      return rest;
    });

    // Post-process: handle complex custom metrics
    const finalResults = applyCustomFilters(results, structured.filters);

    return res.status(200).json({
      results: finalResults,
      total,
      page:     parseInt(page),
      pageSize: limit,
      execMs:   Date.now() - t0,
      sql:      baseSql,
    });
  } catch (err) {
    console.error('[execute-query] DB error:', err);

    // Fallback: return mock data in development
    if (process.env.NODE_ENV === 'development') {
      return res.status(200).json(getMockResults(structured, limit, offset));
    }

    return res.status(500).json({ error: err.message });
  }
}

/**
 * Apply complex custom filters that can't be expressed in simple SQL
 * (e.g. _graham_pe_hybrid: price ≤ min(TTM EPS × mult1, 7Y Avg EPS × mult2))
 */
function applyCustomFilters(results, filters) {
  const customFilters = filters.filter(f => f.op === 'custom');
  if (!customFilters.length) return results;

  return results.filter(row => {
    for (const f of customFilters) {
      if (f.metric === '_graham_pe_hybrid') {
        const { ttmMult, avgMult } = f.value;
        const ttmVal  = (row.ttm_eps || 0) * ttmMult;
        // 7Y avg EPS approximated from eps_cagr data (ideally from DB)
        const avgEps  = row.ttm_eps * (1 / Math.pow(1 + (row.eps_cagr_5y || 0), 3.5));
        const avgVal  = avgEps * avgMult;
        const maxPrice = Math.min(ttmVal, avgVal);
        if (row.cmp > maxPrice) return false;
      }
    }
    return true;
  });
}

// ─────────────────────────────────────────────
// MOCK DATA for development without a database
// ─────────────────────────────────────────────
function getMockResults(structured, limit, offset) {
  const MOCK_STOCKS = [
    { ticker:'TCS',       name:'Tata Consultancy Services', sector:'IT',         cmp:3420, market_cap_cr:1240000, pe:28.5, pb:12.1, roe:0.468, roce:0.621, opm:0.246, npm:0.193, de_ratio:0.01, rev_cagr_5y:0.112, pat_cagr_5y:0.089, dividend_yield:0.013, ttm_revenue_cr:238000, ttm_pat_cr:45908, graham_number:2100, profit_consistent_5y:true, zero_debt:true },
    { ticker:'INFY',      name:'Infosys',                  sector:'IT',         cmp:1580, market_cap_cr:656000, pe:24.1, pb:7.8, roe:0.321, roce:0.408, opm:0.213, npm:0.171, de_ratio:0.02, rev_cagr_5y:0.132, pat_cagr_5y:0.107, dividend_yield:0.022, ttm_revenue_cr:153820, ttm_pat_cr:26248, graham_number:1180, profit_consistent_5y:true, zero_debt:true },
    { ticker:'HDFCBANK',  name:'HDFC Bank',                sector:'Banking',    cmp:1690, market_cap_cr:1290000, pe:18.2, pb:2.6, roe:0.162, roce:0.000, opm:null, npm:0.248, de_ratio:null, rev_cagr_5y:0.182, pat_cagr_5y:0.155, dividend_yield:0.011, ttm_revenue_cr:null, ttm_pat_cr:71000, graham_number:null, profit_consistent_5y:true, zero_debt:false },
    { ticker:'NESTLEIND', name:'Nestle India',             sector:'FMCG',       cmp:2280, market_cap_cr:219800, pe:72.1, pb:58.2, roe:0.981, roce:1.412, opm:0.221, npm:0.156, de_ratio:0.00, rev_cagr_5y:0.098, pat_cagr_5y:0.121, dividend_yield:0.017, ttm_revenue_cr:14080, ttm_pat_cr:2196, graham_number:null, profit_consistent_5y:true, zero_debt:true },
    { ticker:'TITAN',     name:'Titan Company',            sector:'Consumer',   cmp:3320, market_cap_cr:295000, pe:89.2, pb:20.1, roe:0.225, roce:0.281, opm:0.121, npm:0.072, de_ratio:0.18, rev_cagr_5y:0.198, pat_cagr_5y:0.234, dividend_yield:0.006, ttm_revenue_cr:40820, ttm_pat_cr:2950, graham_number:720, profit_consistent_5y:true, zero_debt:false },
    { ticker:'BAJFINANCE', name:'Bajaj Finance',           sector:'Financial',  cmp:6890, market_cap_cr:427000, pe:29.4, pb:5.8, roe:0.198, roce:0.000, opm:null, npm:0.231, de_ratio:null, rev_cagr_5y:0.268, pat_cagr_5y:0.289, dividend_yield:0.002, ttm_revenue_cr:null, ttm_pat_cr:14450, graham_number:null, profit_consistent_5y:true, zero_debt:false },
    { ticker:'SUNPHARMA', name:'Sun Pharmaceutical',       sector:'Pharma',     cmp:1680, market_cap_cr:403000, pe:34.2, pb:5.1, roe:0.148, roce:0.192, opm:0.281, npm:0.212, de_ratio:0.12, rev_cagr_5y:0.088, pat_cagr_5y:0.142, dividend_yield:0.006, ttm_revenue_cr:49080, ttm_pat_cr:10215, graham_number:1050, profit_consistent_5y:true, zero_debt:false },
    { ticker:'MARICO',    name:'Marico',                   sector:'FMCG',       cmp:580,  market_cap_cr:75000,  pe:47.8, pb:15.2, roe:0.318, roce:0.412, opm:0.182, npm:0.142, de_ratio:0.00, rev_cagr_5y:0.072, pat_cagr_5y:0.089, dividend_yield:0.021, ttm_revenue_cr:9600, ttm_pat_cr:1580, graham_number:420, profit_consistent_5y:true, zero_debt:true },
    { ticker:'PIDILITIND', name:'Pidilite Industries',     sector:'Chemicals',  cmp:2820, market_cap_cr:143000, pe:68.1, pb:15.8, roe:0.232, roce:0.312, opm:0.198, npm:0.152, de_ratio:0.04, rev_cagr_5y:0.112, pat_cagr_5y:0.148, dividend_yield:0.007, ttm_revenue_cr:13500, ttm_pat_cr:2100, graham_number:890, profit_consistent_5y:true, zero_debt:true },
    { ticker:'WIPRO',     name:'Wipro',                    sector:'IT',         cmp:258,  market_cap_cr:271000, pe:21.2, pb:3.4, roe:0.161, roce:0.208, opm:0.162, npm:0.148, de_ratio:0.08, rev_cagr_5y:0.062, pat_cagr_5y:0.038, dividend_yield:0.004, ttm_revenue_cr:89120, ttm_pat_cr:11800, graham_number:210, profit_consistent_5y:true, zero_debt:false },
  ];

  const filtered = MOCK_STOCKS.filter(s => {
    for (const f of structured.filters) {
      const v = s[f.metric];
      if (v === undefined || v === null) continue;
      if (f.op === 'eq' && v !== f.value) return false;
      if (f.op === 'gt'  && !(v >  f.value)) return false;
      if (f.op === 'gte' && !(v >= f.value)) return false;
      if (f.op === 'lt'  && !(v <  f.value)) return false;
      if (f.op === 'lte' && !(v <= f.value)) return false;
    }
    return true;
  });

  const { metric = 'market_cap_cr', dir = 'desc' } = structured.sort || {};
  filtered.sort((a, b) => {
    const av = a[metric] ?? (dir === 'desc' ? -Infinity : Infinity);
    const bv = b[metric] ?? (dir === 'desc' ? -Infinity : Infinity);
    return dir === 'desc' ? bv - av : av - bv;
  });

  const page_results = filtered.slice(offset, offset + limit);

  return {
    results:  page_results,
    total:    filtered.length,
    page:     Math.floor(offset / limit) + 1,
    pageSize: limit,
    execMs:   2,
    sql:      '-- mock data (no DB configured)',
    _mock:    true,
  };
}
