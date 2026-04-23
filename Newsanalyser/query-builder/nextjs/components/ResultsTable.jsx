'use client';
/**
 * ResultsTable — Results grid with sortable columns, colour coding, pagination
 *
 * Props:
 *   results     array of stock objects
 *   total       number (total matching stocks)
 *   page        number
 *   pageSize    number
 *   onPageChange (page: number) => void
 *   onSort      (metric: string, dir: 'asc'|'desc') => void
 *   sortMetric  string
 *   sortDir     'asc'|'desc'
 *   onExportCSV () => void
 *   onExportXLS () => void
 *   loading     boolean
 */

import { useState } from 'react';

// ─── Column definitions ───────────────────────────────────
const ALL_COLUMNS = [
  { id:'ticker',         label:'Ticker',    width:90,  fixed:true,  fmt:(v)=>v },
  { id:'name',           label:'Company',   width:180, fixed:true,  fmt:(v)=>v },
  { id:'sector',         label:'Sector',    width:110, fixed:false, fmt:(v)=>v },
  { id:'cmp',            label:'CMP (₹)',   width:90,  fixed:false, fmt:fmtNum(2) },
  { id:'market_cap_cr',  label:'MCap (Cr)', width:110, fixed:false, fmt:fmtCr },
  { id:'pe',             label:'P/E',       width:75,  fixed:false, fmt:fmtNum(1), colorFn:colorPE },
  { id:'pb',             label:'P/B',       width:75,  fixed:false, fmt:fmtNum(1) },
  { id:'ev_ebitda',      label:'EV/EBITDA', width:95,  fixed:false, fmt:fmtNum(1) },
  { id:'roe',            label:'ROE %',     width:80,  fixed:false, fmt:fmtPct, colorFn:colorROE },
  { id:'roce',           label:'ROCE %',    width:80,  fixed:false, fmt:fmtPct, colorFn:colorROCE },
  { id:'opm',            label:'OPM %',     width:80,  fixed:false, fmt:fmtPct },
  { id:'npm',            label:'NPM %',     width:80,  fixed:false, fmt:fmtPct },
  { id:'de_ratio',       label:'D/E',       width:75,  fixed:false, fmt:fmtNum(2), colorFn:colorDE },
  { id:'rev_cagr_5y',    label:'Rev CAGR 5Y',width:105,fixed:false,fmt:fmtPct, colorFn:colorGrowth },
  { id:'pat_cagr_5y',    label:'PAT CAGR 5Y',width:110,fixed:false,fmt:fmtPct, colorFn:colorGrowth },
  { id:'rev_cagr_3y',    label:'Rev CAGR 3Y',width:105,fixed:false,fmt:fmtPct },
  { id:'pat_cagr_3y',    label:'PAT CAGR 3Y',width:110,fixed:false,fmt:fmtPct },
  { id:'dividend_yield', label:'Div Yield', width:90,  fixed:false, fmt:fmtPct },
  { id:'ttm_revenue_cr', label:'Revenue(Cr)',width:110, fixed:false, fmt:fmtCr },
  { id:'ttm_pat_cr',     label:'PAT (Cr)',  width:100, fixed:false, fmt:fmtCr },
  { id:'graham_number',  label:'Graham #',  width:90,  fixed:false, fmt:fmtNum(0) },
  { id:'fcf_yield',      label:'FCF Yield', width:90,  fixed:false, fmt:fmtPct },
  { id:'peg',            label:'PEG',       width:70,  fixed:false, fmt:fmtNum(1) },
];

// Default visible columns
const DEFAULT_VISIBLE = ['ticker','name','sector','cmp','market_cap_cr','pe','roe','roce','opm','de_ratio','rev_cagr_5y','pat_cagr_5y'];

function fmtNum(d) { return (v) => v == null ? '—' : Number(v).toFixed(d); }
function fmtPct(v) { if (v == null) return '—'; const p = parseFloat(v); return `${(p > 1 ? p : p * 100).toFixed(1)}%`; }
function fmtCr(v)  { if (v == null) return '—'; const n = parseFloat(v); return n >= 100000 ? `${(n/100000).toFixed(1)}L` : n >= 1000 ? `${(n/1000).toFixed(1)}K` : n.toFixed(0); }

function colorPE(v)   { if (v == null) return null; return v < 15 ? '#22c55e' : v < 25 ? '#f59e0b' : '#ef4444'; }
function colorROE(v)  { if (v == null) return null; const p = v > 1 ? v : v*100; return p > 20 ? '#22c55e' : p > 12 ? '#f59e0b' : '#ef4444'; }
function colorROCE(v) { if (v == null) return null; const p = v > 1 ? v : v*100; return p > 20 ? '#22c55e' : p > 12 ? '#f59e0b' : '#ef4444'; }
function colorDE(v)   { if (v == null) return null; return v < 0.1 ? '#22c55e' : v < 0.5 ? '#f59e0b' : '#ef4444'; }
function colorGrowth(v){ if (v == null) return null; const p = v > 1 ? v : v*100; return p > 15 ? '#22c55e' : p > 8 ? '#f59e0b' : '#ef4444'; }

export default function ResultsTable({
  results = [],
  total = 0,
  page = 1,
  pageSize = 50,
  onPageChange,
  onSort,
  sortMetric,
  sortDir = 'desc',
  onExportCSV,
  onExportXLS,
  loading = false,
}) {
  const [visibleCols, setVisibleCols] = useState(DEFAULT_VISIBLE);
  const [showColPicker, setShowColPicker]   = useState(false);

  const columns = ALL_COLUMNS.filter(c => c.fixed || visibleCols.includes(c.id));
  const totalPages = Math.ceil(total / pageSize);

  const toggleCol = (id) => {
    setVisibleCols(prev =>
      prev.includes(id) ? prev.filter(c => c !== id) : [...prev, id]
    );
  };

  const handleSort = (colId) => {
    if (!onSort) return;
    if (sortMetric === colId) {
      onSort(colId, sortDir === 'desc' ? 'asc' : 'desc');
    } else {
      onSort(colId, 'desc');
    }
  };

  if (loading) {
    return (
      <div style={{ textAlign: 'center', padding: '60px 20px', color: '#64748b' }}>
        <div style={{ fontSize: 32, marginBottom: 12, animation: 'pulse 1.5s infinite' }}>⏳</div>
        <div style={{ fontSize: 14 }}>Running query...</div>
      </div>
    );
  }

  return (
    <div>
      {/* Toolbar */}
      <div style={{ display:'flex', alignItems:'center', justifyContent:'space-between', marginBottom:12, flexWrap:'wrap', gap:8 }}>
        <div style={{ color:'#94a3b8', fontSize:13 }}>
          {total > 0 ? (
            <><strong style={{color:'#e2e8f0'}}>{total}</strong> stocks matched &nbsp;·&nbsp; showing {((page-1)*pageSize)+1}–{Math.min(page*pageSize, total)}</>
          ) : (
            'No stocks matched your query'
          )}
        </div>

        <div style={{ display:'flex', gap:8 }}>
          {/* Column picker */}
          <div style={{ position:'relative' }}>
            <button
              onClick={() => setShowColPicker(p => !p)}
              style={btnStyle('#334155')}
            >
              ⚙ Columns
            </button>
            {showColPicker && (
              <div style={{
                position:'absolute', right:0, top:'100%', marginTop:4, zIndex:200,
                background:'#1e293b', border:'1px solid rgba(255,255,255,0.1)', borderRadius:10,
                padding:12, width:220, maxHeight:320, overflowY:'auto',
                boxShadow:'0 8px 32px rgba(0,0,0,0.4)',
              }}>
                <div style={{color:'#94a3b8',fontSize:11,fontWeight:600,marginBottom:8,letterSpacing:0.5}}>TOGGLE COLUMNS</div>
                {ALL_COLUMNS.filter(c => !c.fixed).map(col => (
                  <label key={col.id} style={{display:'flex',alignItems:'center',gap:8,padding:'4px 0',cursor:'pointer',color:'#cbd5e1',fontSize:13}}>
                    <input
                      type="checkbox"
                      checked={visibleCols.includes(col.id)}
                      onChange={() => toggleCol(col.id)}
                      style={{ accentColor:'#6366f1' }}
                    />
                    {col.label}
                  </label>
                ))}
              </div>
            )}
          </div>

          <button onClick={onExportCSV} style={btnStyle('#1e3a5f')}>⬇ CSV</button>
          <button onClick={onExportXLS} style={btnStyle('#1e3a5f')}>⬇ Excel</button>
        </div>
      </div>

      {/* Table */}
      {results.length === 0 ? (
        <div style={{
          textAlign:'center', padding:'60px 20px',
          background:'rgba(255,255,255,0.02)', borderRadius:12,
          border:'1px solid rgba(255,255,255,0.05)',
          color:'#475569',
        }}>
          <div style={{fontSize:40, marginBottom:16}}>🔍</div>
          <div style={{fontSize:15, marginBottom:8}}>No stocks match these criteria</div>
          <div style={{fontSize:13}}>Try relaxing some filters or changing the thresholds</div>
        </div>
      ) : (
        <div style={{ overflowX:'auto', borderRadius:12, border:'1px solid rgba(255,255,255,0.08)' }}>
          <table style={{ width:'100%', borderCollapse:'collapse', minWidth:800 }}>
            <thead>
              <tr style={{ background:'rgba(99,102,241,0.1)' }}>
                <th style={thStyle(50)}>#</th>
                {columns.map(col => (
                  <th
                    key={col.id}
                    onClick={() => !col.fixed && handleSort(col.id)}
                    style={{
                      ...thStyle(col.width),
                      cursor: col.fixed ? 'default' : 'pointer',
                      userSelect: 'none',
                    }}
                    title={col.id}
                  >
                    {col.label}
                    {sortMetric === col.id && (
                      <span style={{marginLeft:4}}>{sortDir==='desc'?'↓':'↑'}</span>
                    )}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {results.map((row, i) => (
                <tr
                  key={row.ticker}
                  style={{
                    borderBottom: '1px solid rgba(255,255,255,0.04)',
                    background: i % 2 === 0 ? 'transparent' : 'rgba(255,255,255,0.02)',
                    transition: 'background 0.15s',
                  }}
                  onMouseEnter={e => e.currentTarget.style.background='rgba(99,102,241,0.08)'}
                  onMouseLeave={e => e.currentTarget.style.background=i%2===0?'transparent':'rgba(255,255,255,0.02)'}
                >
                  <td style={tdStyle(50,true)}>{(page-1)*pageSize + i + 1}</td>
                  {columns.map(col => {
                    const v = row[col.id];
                    const formatted = col.fmt(v);
                    const color = col.colorFn ? col.colorFn(v) : null;
                    return (
                      <td key={col.id} style={{ ...tdStyle(col.width), color: color || undefined }}>
                        {col.id === 'ticker' ? (
                          <a
                            href={`https://www.screener.in/company/${v}/`}
                            target="_blank"
                            rel="noreferrer"
                            style={{ color:'#818cf8', textDecoration:'none', fontWeight:600, fontSize:13 }}
                          >
                            {v}
                          </a>
                        ) : col.id === 'name' ? (
                          <span style={{ fontSize:13 }}>{formatted}</span>
                        ) : (
                          <span style={{ fontWeight: color ? 600 : 400 }}>{formatted}</span>
                        )}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* Pagination */}
      {totalPages > 1 && (
        <div style={{ display:'flex', alignItems:'center', justifyContent:'center', gap:8, marginTop:16 }}>
          <button
            onClick={() => onPageChange(1)}
            disabled={page === 1}
            style={pageBtnStyle(false, page === 1)}
          >«</button>
          <button
            onClick={() => onPageChange(page - 1)}
            disabled={page === 1}
            style={pageBtnStyle(false, page === 1)}
          >‹</button>

          {Array.from({ length: Math.min(7, totalPages) }, (_, i) => {
            let p;
            if (totalPages <= 7) p = i + 1;
            else if (page <= 4) p = i + 1;
            else if (page >= totalPages - 3) p = totalPages - 6 + i;
            else p = page - 3 + i;
            return (
              <button
                key={p}
                onClick={() => onPageChange(p)}
                style={pageBtnStyle(p === page, false)}
              >{p}</button>
            );
          })}

          <button
            onClick={() => onPageChange(page + 1)}
            disabled={page === totalPages}
            style={pageBtnStyle(false, page === totalPages)}
          >›</button>
          <button
            onClick={() => onPageChange(totalPages)}
            disabled={page === totalPages}
            style={pageBtnStyle(false, page === totalPages)}
          >»</button>
        </div>
      )}
    </div>
  );
}

// ── Style helpers ────────────────────────────────────────
function thStyle(width) {
  return {
    width,
    minWidth: width,
    padding: '10px 12px',
    textAlign: 'right',
    fontSize: 11,
    fontWeight: 700,
    color: '#94a3b8',
    letterSpacing: 0.3,
    textTransform: 'uppercase',
    whiteSpace: 'nowrap',
    ':first-child': { textAlign: 'left' },
  };
}

function tdStyle(width, center = false) {
  return {
    width,
    minWidth: width,
    padding: '9px 12px',
    fontSize: 13,
    color: '#cbd5e1',
    textAlign: center ? 'center' : 'right',
    whiteSpace: 'nowrap',
    overflow: 'hidden',
    textOverflow: 'ellipsis',
    maxWidth: width,
  };
}

function pageBtnStyle(active, disabled) {
  return {
    width: 32,
    height: 32,
    border: active ? 'none' : '1px solid rgba(255,255,255,0.1)',
    borderRadius: 6,
    background: active ? '#6366f1' : 'rgba(255,255,255,0.03)',
    color: disabled ? '#334155' : active ? '#fff' : '#94a3b8',
    fontSize: 13,
    fontWeight: active ? 700 : 400,
    cursor: disabled ? 'not-allowed' : 'pointer',
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'center',
  };
}

function btnStyle(bg) {
  return {
    background: bg,
    border: '1px solid rgba(255,255,255,0.1)',
    borderRadius: 6,
    color: '#cbd5e1',
    padding: '6px 12px',
    fontSize: 12,
    cursor: 'pointer',
    whiteSpace: 'nowrap',
  };
}
