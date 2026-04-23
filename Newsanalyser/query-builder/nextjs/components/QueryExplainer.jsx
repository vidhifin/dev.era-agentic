'use client';
/**
 * QueryExplainer — Visual breakdown of parsed filters
 * Shows each filter as a chip with metric, operator, value, and color coding
 *
 * Props:
 *   structured  StructuredQuery object
 *   sql         string (generated SQL)
 *   showSQL     boolean
 */

import { useState } from 'react';

const METRIC_LABELS = {
  ttm_revenue_cr:'Revenue (TTM)',   ttm_pat_cr:'PAT (TTM)',         ttm_eps:'EPS (TTM)',
  opm:'Operating Margin',           npm:'Net Margin',               roe:'ROE',
  roce:'ROCE',                      roa:'ROA',                      roic:'ROIC',
  pe:'P/E Ratio',                   pb:'P/B Ratio',                 ev_ebitda:'EV/EBITDA',
  de_ratio:'Debt/Equity',           interest_coverage:'Interest Coverage',
  rev_cagr_3y:'Revenue CAGR (3Y)',  rev_cagr_5y:'Revenue CAGR (5Y)',
  rev_cagr_7y:'Revenue CAGR (7Y)',  rev_cagr_10y:'Revenue CAGR (10Y)',
  pat_cagr_3y:'PAT CAGR (3Y)',      pat_cagr_5y:'PAT CAGR (5Y)',
  dividend_yield:'Dividend Yield',  payout_ratio:'Payout Ratio',
  fcf_yield:'FCF Yield',            fcf_margin:'FCF Margin',
  market_cap_cr:'Market Cap',       cmp:'Price',
  graham_number:'Graham Number',    cmp_vs_graham:'Price/Graham',
  zero_debt:'Zero Debt',            profit_consistent_5y:'Consistent Profit (5Y)',
  roce_gt20_5y:'ROCE > 20% (5Y)',   sector:'Sector',                nifty50:'Nifty 50',
};

const OP_SYMBOLS = { gt:'>',  gte:'≥',  lt:'<',  lte:'≤',  eq:'=', between:'between', custom:'custom' };

const PCT_METRICS = new Set([
  'opm','npm','roe','roce','roa','roic','rev_cagr_3y','rev_cagr_5y','rev_cagr_7y','rev_cagr_10y',
  'pat_cagr_3y','pat_cagr_5y','dividend_yield','payout_ratio','fcf_yield','fcf_margin',
  'avg_roe_5y','avg_roce_5y','cmp_vs_graham',
]);

function fmtValue(metric, value, op) {
  if (typeof value === 'boolean') return value ? 'Yes' : 'No';
  if (op === 'custom') return JSON.stringify(value);
  if (typeof value === 'string') return value;
  const num = parseFloat(value);
  if (isNaN(num)) return String(value);
  if (PCT_METRICS.has(metric)) return `${(num * 100).toFixed(1)}%`;
  if (metric === 'market_cap_cr') return `₹${num >= 1000 ? (num/1000).toFixed(0)+'K' : num} Cr`;
  return num % 1 === 0 ? num.toString() : num.toFixed(2);
}

function chipColor(op) {
  if (['gt','gte'].includes(op)) return { bg:'rgba(34,197,94,0.12)', border:'rgba(34,197,94,0.3)', text:'#4ade80' };
  if (['lt','lte'].includes(op)) return { bg:'rgba(239,68,68,0.12)', border:'rgba(239,68,68,0.3)',  text:'#f87171' };
  if (op === 'eq')               return { bg:'rgba(99,102,241,0.12)',border:'rgba(99,102,241,0.3)', text:'#818cf8' };
  return { bg:'rgba(245,158,11,0.12)', border:'rgba(245,158,11,0.3)', text:'#fbbf24' };
}

export default function QueryExplainer({ structured, sql, showSQL = false }) {
  const [expandSQL, setExpandSQL] = useState(false);

  if (!structured || !structured.filters?.length) return null;

  const { filters, sort, limit } = structured;

  return (
    <div style={{
      padding: '14px 16px',
      background: 'rgba(99,102,241,0.05)',
      border: '1px solid rgba(99,102,241,0.15)',
      borderRadius: 10,
      marginBottom: 16,
    }}>
      {/* Filter chips */}
      <div style={{ display:'flex', flexWrap:'wrap', gap:8, alignItems:'center', marginBottom: sort ? 12 : 0 }}>
        <span style={{ color:'#6366f1', fontSize:11, fontWeight:700, letterSpacing:0.5 }}>FILTERS</span>

        {filters.map((f, i) => {
          const colors = chipColor(f.op);
          const metricLabel = METRIC_LABELS[f.metric] || f.metric.replace(/_/g,' ');
          const opSym = OP_SYMBOLS[f.op] || f.op;
          const valueStr = fmtValue(f.metric, f.value, f.op);

          return (
            <span key={i} style={{
              background: colors.bg,
              border: `1px solid ${colors.border}`,
              borderRadius: 20,
              padding: '4px 12px',
              fontSize: 12,
              color: '#e2e8f0',
              display: 'inline-flex',
              alignItems: 'center',
              gap: 4,
            }}>
              <span style={{ color:'#94a3b8' }}>{metricLabel}</span>
              <span style={{ color:colors.text, fontWeight:700 }}>{opSym}</span>
              <span style={{ fontWeight:600 }}>{valueStr}</span>
            </span>
          );
        })}

        {i > 0 && filters.length > 1 && (
          <span style={{ color:'#475569', fontSize:11 }}>AND</span>
        )}
      </div>

      {/* Sort + limit */}
      {sort && (
        <div style={{ display:'flex', gap:12, alignItems:'center', flexWrap:'wrap' }}>
          <span style={{ color:'#6366f1', fontSize:11, fontWeight:700, letterSpacing:0.5 }}>SORT</span>
          <span style={{ color:'#cbd5e1', fontSize:12 }}>
            {METRIC_LABELS[sort.metric] || sort.metric} · {sort.dir === 'desc' ? 'Highest first' : 'Lowest first'}
          </span>
          <span style={{ color:'#475569', fontSize:11 }}>|</span>
          <span style={{ color:'#6366f1', fontSize:11, fontWeight:700 }}>LIMIT</span>
          <span style={{ color:'#cbd5e1', fontSize:12 }}>{limit} stocks</span>
        </div>
      )}

      {/* SQL toggle */}
      {showSQL && sql && (
        <div style={{ marginTop:12 }}>
          <button
            onClick={() => setExpandSQL(s => !s)}
            style={{
              background:'none', border:'none',
              color:'#475569', fontSize:11, cursor:'pointer',
              padding:0, textDecoration:'underline', textDecorationStyle:'dotted',
            }}
          >
            {expandSQL ? '▲ Hide SQL' : '▼ View generated SQL'}
          </button>

          {expandSQL && (
            <pre style={{
              marginTop:8,
              padding:'12px 14px',
              background:'#0f172a',
              border:'1px solid rgba(255,255,255,0.08)',
              borderRadius:8,
              color:'#94a3b8',
              fontSize:11,
              overflowX:'auto',
              lineHeight:1.7,
              maxHeight:240,
            }}>
              {sql}
            </pre>
          )}
        </div>
      )}
    </div>
  );
}
