'use client';
/**
 * SavedQueries — Sidebar panel showing saved & system query templates
 *
 * Props:
 *   onSelect   (query: string) => void
 *   currentQuery string
 *   onSave     (name: string, query: string) => void
 */

import { useState, useEffect } from 'react';

const SYSTEM_QUERIES = [
  { id:'sys1', name:'Consistent Compounders',  category:'quality',  query:'ROCE above 20% and revenue CAGR above 15% for 5 years and consistent profit and debt to equity below 0.5' },
  { id:'sys2', name:'Graham Value Picks',       category:'value',    query:'price below Graham Number and debt to equity below 1 and market cap above 500 crore' },
  { id:'sys3', name:'High Dividend Payers',     category:'dividend', query:'dividend yield above 3% and payout ratio below 60% and consistent profit' },
  { id:'sys4', name:'Debt-Free Growers',        category:'growth',   query:'zero debt and revenue CAGR above 20% for 3 years and ROE above 15%' },
  { id:'sys5', name:'Beaten-Down Quality',      category:'value',    query:'ROCE above 15% and net profit margin above 10% and PE below 20' },
  { id:'sys6', name:'Classic Value (PB < 2)',   category:'value',    query:'PE below 20 and PB below 2 and ROE above 12% and debt to equity below 0.5' },
  { id:'sys7', name:'High-Growth IT',           category:'growth',   query:'PAT CAGR above 25% for 5 years and ROCE above 30% and sector IT' },
  { id:'sys8', name:'Large-Cap Safe Haven',     category:'quality',  query:'market cap above 50000 crore and consistent profit and dividend yield above 1% and debt to equity below 0.5' },
];

const CATEGORY_COLORS = {
  quality:  '#6366f1',
  value:    '#22c55e',
  growth:   '#f59e0b',
  dividend: '#ec4899',
  custom:   '#94a3b8',
};

export default function SavedQueries({ onSelect, currentQuery, onSave }) {
  const [userQueries, setUserQueries] = useState([]);
  const [showSaveModal, setShowSaveModal] = useState(false);
  const [saveName, setSaveName]           = useState('');
  const [search, setSearch]               = useState('');
  const [activeTab, setActiveTab]         = useState('system'); // 'system' | 'saved'

  // Load from localStorage
  useEffect(() => {
    try {
      const stored = localStorage.getItem('qb_saved_queries');
      if (stored) setUserQueries(JSON.parse(stored));
    } catch {}
  }, []);

  const saveQuery = () => {
    if (!saveName.trim() || !currentQuery.trim()) return;
    const newQ = {
      id:       `usr_${Date.now()}`,
      name:     saveName.trim(),
      category: 'custom',
      query:    currentQuery,
      savedAt:  new Date().toISOString(),
    };
    const updated = [newQ, ...userQueries];
    setUserQueries(updated);
    try { localStorage.setItem('qb_saved_queries', JSON.stringify(updated)); } catch {}
    setSaveName('');
    setShowSaveModal(false);
    setActiveTab('saved');
    onSave?.(newQ.name, newQ.query);
  };

  const deleteQuery = (id) => {
    const updated = userQueries.filter(q => q.id !== id);
    setUserQueries(updated);
    try { localStorage.setItem('qb_saved_queries', JSON.stringify(updated)); } catch {}
  };

  const filtered = (list) =>
    search.trim()
      ? list.filter(q => q.name.toLowerCase().includes(search.toLowerCase()) || q.query.toLowerCase().includes(search.toLowerCase()))
      : list;

  return (
    <div style={{
      background: 'rgba(255,255,255,0.03)',
      border: '1px solid rgba(255,255,255,0.08)',
      borderRadius: 12,
      overflow: 'hidden',
    }}>
      {/* Header */}
      <div style={{ padding:'14px 16px 10px', borderBottom:'1px solid rgba(255,255,255,0.06)' }}>
        <div style={{ display:'flex', alignItems:'center', justifyContent:'space-between', marginBottom:10 }}>
          <span style={{ color:'#e2e8f0', fontSize:13, fontWeight:600 }}>📋 Saved Queries</span>
          <button
            onClick={() => { setShowSaveModal(true); setSaveName(''); }}
            disabled={!currentQuery?.trim()}
            title="Save current query"
            style={{
              background: currentQuery?.trim() ? 'rgba(99,102,241,0.25)' : 'rgba(255,255,255,0.05)',
              border: '1px solid rgba(99,102,241,0.3)',
              borderRadius: 6,
              color: currentQuery?.trim() ? '#818cf8' : '#475569',
              padding: '4px 10px',
              fontSize: 11,
              cursor: currentQuery?.trim() ? 'pointer' : 'not-allowed',
              fontWeight: 600,
            }}
          >
            + Save
          </button>
        </div>

        {/* Search */}
        <input
          value={search}
          onChange={e => setSearch(e.target.value)}
          placeholder="Search queries..."
          style={{
            width: '100%',
            background: 'rgba(255,255,255,0.05)',
            border: '1px solid rgba(255,255,255,0.1)',
            borderRadius: 6,
            color: '#f1f5f9',
            padding: '6px 10px',
            fontSize: 12,
            outline: 'none',
            boxSizing: 'border-box',
          }}
        />

        {/* Tabs */}
        <div style={{ display:'flex', gap:4, marginTop:10 }}>
          {['system','saved'].map(tab => (
            <button
              key={tab}
              onClick={() => setActiveTab(tab)}
              style={{
                flex:1,
                background: activeTab === tab ? 'rgba(99,102,241,0.25)' : 'transparent',
                border: activeTab === tab ? '1px solid rgba(99,102,241,0.4)' : '1px solid transparent',
                borderRadius: 6,
                color: activeTab === tab ? '#818cf8' : '#64748b',
                padding: '5px 0',
                fontSize: 11,
                fontWeight: 600,
                cursor: 'pointer',
                textTransform: 'capitalize',
              }}
            >
              {tab === 'saved' ? `My Queries (${userQueries.length})` : 'Templates'}
            </button>
          ))}
        </div>
      </div>

      {/* Query list */}
      <div style={{ maxHeight: 420, overflowY:'auto' }}>
        {activeTab === 'system' && (
          filtered(SYSTEM_QUERIES).map(q => (
            <QueryCard key={q.id} q={q} onSelect={onSelect} current={currentQuery} />
          ))
        )}
        {activeTab === 'saved' && (
          userQueries.length === 0 ? (
            <div style={{ padding:'24px 16px', textAlign:'center', color:'#475569', fontSize:12 }}>
              No saved queries yet.<br/>Run a query and click "+ Save"
            </div>
          ) : (
            filtered(userQueries).map(q => (
              <QueryCard key={q.id} q={q} onSelect={onSelect} current={currentQuery} onDelete={() => deleteQuery(q.id)} />
            ))
          )
        )}
      </div>

      {/* Save modal */}
      {showSaveModal && (
        <div style={{
          position:'fixed', inset:0, zIndex:1000,
          background:'rgba(0,0,0,0.6)',
          display:'flex', alignItems:'center', justifyContent:'center',
        }} onClick={(e) => e.target === e.currentTarget && setShowSaveModal(false)}>
          <div style={{
            background:'#1e293b',
            border:'1px solid rgba(99,102,241,0.4)',
            borderRadius:14,
            padding:24,
            width:420,
            boxShadow:'0 20px 60px rgba(0,0,0,0.5)',
          }}>
            <div style={{ color:'#e2e8f0', fontWeight:700, fontSize:15, marginBottom:16 }}>Save Query</div>
            <div style={{ color:'#64748b', fontSize:12, marginBottom:12, fontStyle:'italic', lineHeight:1.5 }}>
              {currentQuery}
            </div>
            <input
              autoFocus
              value={saveName}
              onChange={e => setSaveName(e.target.value)}
              onKeyDown={e => e.key === 'Enter' && saveQuery()}
              placeholder="Give it a name (e.g. 'My Value Screen')"
              style={{
                width:'100%', boxSizing:'border-box',
                background:'rgba(255,255,255,0.06)',
                border:'1px solid rgba(99,102,241,0.3)',
                borderRadius:8,
                color:'#f1f5f9',
                padding:'10px 12px',
                fontSize:14,
                outline:'none',
                marginBottom:14,
              }}
            />
            <div style={{ display:'flex', gap:8, justifyContent:'flex-end' }}>
              <button onClick={() => setShowSaveModal(false)} style={{ ...modalBtnStyle('#334155'), color:'#94a3b8' }}>Cancel</button>
              <button onClick={saveQuery} disabled={!saveName.trim()} style={modalBtnStyle('#6366f1', !saveName.trim())}>Save</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function QueryCard({ q, onSelect, current, onDelete }) {
  const isActive = current === q.query;
  const catColor = CATEGORY_COLORS[q.category] || '#94a3b8';

  return (
    <div
      onClick={() => onSelect(q.query)}
      style={{
        padding: '10px 16px',
        cursor: 'pointer',
        borderBottom: '1px solid rgba(255,255,255,0.04)',
        background: isActive ? 'rgba(99,102,241,0.1)' : 'transparent',
        borderLeft: isActive ? '3px solid #6366f1' : '3px solid transparent',
        transition: 'background 0.15s',
      }}
      onMouseEnter={e => !isActive && (e.currentTarget.style.background='rgba(255,255,255,0.04)')}
      onMouseLeave={e => !isActive && (e.currentTarget.style.background='transparent')}
    >
      <div style={{ display:'flex', alignItems:'center', justifyContent:'space-between', marginBottom:4 }}>
        <span style={{ color: isActive ? '#a5b4fc' : '#e2e8f0', fontSize:12, fontWeight:600 }}>{q.name}</span>
        <div style={{ display:'flex', alignItems:'center', gap:6 }}>
          <span style={{
            fontSize:9, fontWeight:700, color:catColor,
            background:`${catColor}22`, padding:'2px 6px', borderRadius:3,
            textTransform:'uppercase', letterSpacing:0.5,
          }}>{q.category}</span>
          {onDelete && (
            <button
              onClick={(e) => { e.stopPropagation(); onDelete(); }}
              title="Delete"
              style={{ background:'none', border:'none', color:'#475569', cursor:'pointer', fontSize:12, padding:0, lineHeight:1 }}
            >✕</button>
          )}
        </div>
      </div>
      <div style={{
        color: '#64748b',
        fontSize: 11,
        lineHeight: 1.4,
        overflow: 'hidden',
        display: '-webkit-box',
        WebkitLineClamp: 2,
        WebkitBoxOrient: 'vertical',
        textOverflow: 'ellipsis',
      }}>
        {q.query}
      </div>
      {q.savedAt && (
        <div style={{ color:'#334155', fontSize:10, marginTop:4 }}>
          {new Date(q.savedAt).toLocaleDateString('en-IN', { day:'numeric', month:'short' })}
        </div>
      )}
    </div>
  );
}

function modalBtnStyle(bg, disabled = false) {
  return {
    background: disabled ? '#334155' : bg,
    border: 'none',
    borderRadius: 8,
    color: disabled ? '#475569' : '#fff',
    padding: '8px 20px',
    fontSize: 13,
    fontWeight: 600,
    cursor: disabled ? 'not-allowed' : 'pointer',
  };
}
