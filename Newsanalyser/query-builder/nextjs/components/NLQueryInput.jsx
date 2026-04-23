'use client';
/**
 * NLQueryInput — Natural Language Query Input with Autocomplete
 *
 * Props:
 *   value       string
 *   onChange    (val: string) => void
 *   onSubmit    () => void
 *   onRefine    (instruction: string) => void
 *   loading     boolean
 *   confidence  'high'|'medium'|'low'|null
 *   explain     string
 */

import { useState, useRef, useEffect, useCallback } from 'react';
import { AUTOCOMPLETE_TERMS } from '../lib/queryParser.js';

export default function NLQueryInput({ value, onChange, onSubmit, onRefine, loading, confidence, explain }) {
  const [suggestions, setSuggestions]   = useState([]);
  const [suggIdx, setSuggIdx]           = useState(-1);
  const [showRefine, setShowRefine]     = useState(false);
  const [refineText, setRefineText]     = useState('');
  const [showExplain, setShowExplain]   = useState(false);
  const textareaRef = useRef(null);
  const suggBoxRef  = useRef(null);

  // ── Autocomplete ────────────────────────────────────────
  const updateSuggestions = useCallback((text) => {
    if (!text.trim()) { setSuggestions([]); return; }

    // Find the last "word group" being typed after the last "and"/"or"
    const tail = text.split(/\band\b|\bor\b/i).pop().trim().toLowerCase();
    if (!tail || tail.length < 2) { setSuggestions([]); return; }

    const matches = AUTOCOMPLETE_TERMS.filter(t =>
      t.label.toLowerCase().includes(tail) ||
      (t.example || '').toLowerCase().includes(tail)
    ).slice(0, 8);

    setSuggestions(matches);
    setSuggIdx(-1);
  }, []);

  const handleChange = (e) => {
    const v = e.target.value;
    onChange(v);
    updateSuggestions(v);
  };

  const applySuggestion = (term) => {
    // Replace the tail token with the suggestion
    const parts = value.split(/\band\b|\bor\b/i);
    if (parts.length > 1) {
      parts[parts.length - 1] = ' ' + term.label;
      onChange(parts.join(' and '));
    } else {
      onChange(term.label + ' ');
    }
    setSuggestions([]);
    textareaRef.current?.focus();
  };

  const handleKeyDown = (e) => {
    if (suggestions.length > 0) {
      if (e.key === 'ArrowDown') { e.preventDefault(); setSuggIdx(i => Math.min(i + 1, suggestions.length - 1)); return; }
      if (e.key === 'ArrowUp')   { e.preventDefault(); setSuggIdx(i => Math.max(i - 1, -1)); return; }
      if (e.key === 'Tab' || (e.key === 'Enter' && suggIdx >= 0)) {
        e.preventDefault();
        applySuggestion(suggestions[suggIdx >= 0 ? suggIdx : 0]);
        return;
      }
      if (e.key === 'Escape') { setSuggestions([]); return; }
    }
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      onSubmit();
    }
  };

  // Close suggestions on outside click
  useEffect(() => {
    const handler = (e) => {
      if (!suggBoxRef.current?.contains(e.target) && !textareaRef.current?.contains(e.target)) {
        setSuggestions([]);
      }
    };
    document.addEventListener('mousedown', handler);
    return () => document.removeEventListener('mousedown', handler);
  }, []);

  const handleRefineSubmit = () => {
    if (!refineText.trim()) return;
    onRefine(refineText.trim());
    setRefineText('');
    setShowRefine(false);
  };

  const confidenceColor = { high: '#22c55e', medium: '#f59e0b', low: '#ef4444' }[confidence] || '#6b7280';
  const confidenceLabel = { high: 'Query understood', medium: 'Partial match', low: 'Low confidence — try rephrasing' }[confidence] || '';

  return (
    <div style={{ position: 'relative' }}>
      {/* Main input */}
      <div style={{
        background: 'rgba(255,255,255,0.05)',
        border: '1px solid rgba(255,255,255,0.15)',
        borderRadius: 12,
        padding: '4px 4px 4px 16px',
        display: 'flex',
        alignItems: 'flex-end',
        gap: 8,
        transition: 'border-color 0.2s',
      }}>
        <textarea
          ref={textareaRef}
          value={value}
          onChange={handleChange}
          onKeyDown={handleKeyDown}
          placeholder="Describe the stocks you want... e.g. 'ROCE above 20% and revenue CAGR above 15% for 5 years and debt to equity below 0.5'"
          rows={2}
          style={{
            flex: 1,
            background: 'transparent',
            border: 'none',
            outline: 'none',
            color: '#f1f5f9',
            fontSize: 15,
            lineHeight: 1.6,
            resize: 'none',
            padding: '10px 0',
            fontFamily: 'inherit',
          }}
          disabled={loading}
        />
        <div style={{ display: 'flex', flexDirection: 'column', gap: 4, padding: '4px 4px 4px 0' }}>
          <button
            onClick={onSubmit}
            disabled={loading || !value.trim()}
            style={{
              background: loading ? '#475569' : 'linear-gradient(135deg, #6366f1, #8b5cf6)',
              border: 'none',
              borderRadius: 8,
              color: '#fff',
              padding: '8px 20px',
              fontSize: 14,
              fontWeight: 600,
              cursor: loading || !value.trim() ? 'not-allowed' : 'pointer',
              display: 'flex',
              alignItems: 'center',
              gap: 6,
              whiteSpace: 'nowrap',
            }}
          >
            {loading ? (
              <><SpinIcon /> Searching...</>
            ) : (
              <><SearchIcon /> Run Query</>
            )}
          </button>
          <button
            onClick={() => setShowRefine(r => !r)}
            title="AI Refine — describe how to adjust your query"
            style={{
              background: 'rgba(139,92,246,0.2)',
              border: '1px solid rgba(139,92,246,0.4)',
              borderRadius: 8,
              color: '#a78bfa',
              padding: '5px 12px',
              fontSize: 12,
              fontWeight: 500,
              cursor: 'pointer',
              display: 'flex',
              alignItems: 'center',
              gap: 4,
            }}
          >
            <SparkleIcon /> AI Refine
          </button>
        </div>
      </div>

      {/* Autocomplete suggestions */}
      {suggestions.length > 0 && (
        <div
          ref={suggBoxRef}
          style={{
            position: 'absolute',
            top: '100%',
            left: 0,
            right: 0,
            background: '#1e293b',
            border: '1px solid rgba(99,102,241,0.4)',
            borderRadius: 10,
            marginTop: 4,
            zIndex: 100,
            overflow: 'hidden',
            boxShadow: '0 8px 32px rgba(0,0,0,0.4)',
          }}
        >
          {suggestions.map((term, i) => (
            <div
              key={i}
              onMouseDown={() => applySuggestion(term)}
              style={{
                padding: '10px 16px',
                cursor: 'pointer',
                background: i === suggIdx ? 'rgba(99,102,241,0.2)' : 'transparent',
                borderBottom: i < suggestions.length - 1 ? '1px solid rgba(255,255,255,0.05)' : 'none',
                display: 'flex',
                alignItems: 'center',
                gap: 10,
              }}
            >
              <span style={{
                fontSize: 10,
                fontWeight: 600,
                color: categoryColor(term.category),
                background: `${categoryColor(term.category)}22`,
                padding: '2px 6px',
                borderRadius: 4,
                textTransform: 'uppercase',
                letterSpacing: 0.5,
                flexShrink: 0,
              }}>{term.category}</span>
              <span style={{ color: '#e2e8f0', fontSize: 13 }}>{term.label}</span>
              {term.name && (
                <span style={{ color: '#64748b', fontSize: 11, marginLeft: 'auto' }}>{term.name}</span>
              )}
            </div>
          ))}
        </div>
      )}

      {/* Confidence + explanation bar */}
      {confidence && (
        <div style={{
          marginTop: 8,
          display: 'flex',
          alignItems: 'center',
          gap: 8,
          flexWrap: 'wrap',
        }}>
          <span style={{
            fontSize: 11,
            fontWeight: 600,
            color: confidenceColor,
            background: `${confidenceColor}22`,
            padding: '2px 8px',
            borderRadius: 4,
          }}>● {confidenceLabel}</span>

          {explain && (
            <>
              <span style={{ color: '#475569', fontSize: 11 }}>|</span>
              <button
                onClick={() => setShowExplain(s => !s)}
                style={{
                  background: 'none',
                  border: 'none',
                  color: '#94a3b8',
                  fontSize: 12,
                  cursor: 'pointer',
                  padding: 0,
                  textDecoration: 'underline',
                  textDecorationStyle: 'dotted',
                }}
              >
                {showExplain ? 'Hide' : 'Explain Query'}
              </button>
            </>
          )}
        </div>
      )}

      {showExplain && explain && (
        <div style={{
          marginTop: 6,
          padding: '10px 14px',
          background: 'rgba(99,102,241,0.08)',
          border: '1px solid rgba(99,102,241,0.2)',
          borderRadius: 8,
          color: '#cbd5e1',
          fontSize: 13,
          lineHeight: 1.6,
        }}>
          {explain}
        </div>
      )}

      {/* AI Refine panel */}
      {showRefine && (
        <div style={{
          marginTop: 8,
          padding: '14px 16px',
          background: 'rgba(139,92,246,0.08)',
          border: '1px solid rgba(139,92,246,0.25)',
          borderRadius: 10,
        }}>
          <div style={{ color: '#a78bfa', fontSize: 12, fontWeight: 600, marginBottom: 8 }}>
            ✦ AI Refine — describe how to adjust the query
          </div>
          <div style={{ display: 'flex', gap: 8 }}>
            <input
              autoFocus
              value={refineText}
              onChange={e => setRefineText(e.target.value)}
              onKeyDown={e => e.key === 'Enter' && handleRefineSubmit()}
              placeholder='e.g. "add a large-cap filter", "make ROCE stricter", "also show dividend yield"'
              style={{
                flex: 1,
                background: 'rgba(255,255,255,0.05)',
                border: '1px solid rgba(139,92,246,0.3)',
                borderRadius: 6,
                color: '#f1f5f9',
                padding: '8px 12px',
                fontSize: 13,
                outline: 'none',
              }}
            />
            <button
              onClick={handleRefineSubmit}
              disabled={!refineText.trim()}
              style={{
                background: 'rgba(139,92,246,0.4)',
                border: '1px solid rgba(139,92,246,0.6)',
                borderRadius: 6,
                color: '#fff',
                padding: '8px 16px',
                fontSize: 13,
                cursor: refineText.trim() ? 'pointer' : 'not-allowed',
              }}
            >
              Apply
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

function categoryColor(cat) {
  const map = { metric:'#6366f1', period:'#06b6d4', operator:'#10b981',
                sector:'#f59e0b', boolean:'#ec4899', sort:'#8b5cf6',
                limit:'#94a3b8', template:'#22c55e', conjunction:'#64748b' };
  return map[cat] || '#94a3b8';
}

function SearchIcon() {
  return <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5"><circle cx="11" cy="11" r="8"/><path d="m21 21-4.35-4.35"/></svg>;
}
function SpinIcon() {
  return <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" style={{animation:'spin 0.8s linear infinite'}}><path d="M21 12a9 9 0 1 1-6.219-8.56"/></svg>;
}
function SparkleIcon() {
  return <svg width="12" height="12" viewBox="0 0 24 24" fill="currentColor"><path d="M12 2l2.4 7.4H22l-6.2 4.5 2.4 7.4L12 17l-6.2 4.3 2.4-7.4L2 9.4h7.6z"/></svg>;
}
