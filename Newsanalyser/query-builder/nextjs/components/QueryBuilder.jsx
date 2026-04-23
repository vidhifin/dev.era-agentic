'use client';
/**
 * QueryBuilder — Main orchestrator component
 *
 * Wires together: NLQueryInput → parse-nl API → execute-query API → ResultsTable
 * with SavedQueries sidebar and QueryExplainer strip.
 */

import { useState, useCallback, useRef } from 'react';
import NLQueryInput   from './NLQueryInput.jsx';
import ResultsTable   from './ResultsTable.jsx';
import SavedQueries   from './SavedQueries.jsx';
import QueryExplainer from './QueryExplainer.jsx';

const DEFAULT_QUERY = 'ROCE above 20% and revenue CAGR above 15% for 5 years and debt to equity below 0.5';

export default function QueryBuilder() {
  const [nlQuery, setNlQuery]         = useState(DEFAULT_QUERY);
  const [structured, setStructured]   = useState(null);
  const [sql, setSql]                 = useState('');
  const [results, setResults]         = useState([]);
  const [total, setTotal]             = useState(0);
  const [page, setPage]               = useState(1);
  const [pageSize]                    = useState(50);
  const [sortMetric, setSortMetric]   = useState('market_cap_cr');
  const [sortDir, setSortDir]         = useState('desc');
  const [confidence, setConfidence]   = useState(null);
  const [explain, setExplain]         = useState('');
  const [loading, setLoading]         = useState(false);
  const [error, setError]             = useState('');
  const [execMs, setExecMs]           = useState(null);
  const abortRef = useRef(null);

  // ── Core: parse → execute ─────────────────────────────
  const runQuery = useCallback(async (queryText = nlQuery, pg = 1, sort = { metric: sortMetric, dir: sortDir }) => {
    if (!queryText.trim()) return;

    // Cancel any in-flight request
    abortRef.current?.abort();
    const ctrl = new AbortController();
    abortRef.current = ctrl;

    setLoading(true);
    setError('');

    try {
      // Step 1: Parse natural language
      const parseRes = await fetch('/api/query-builder/parse-nl', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ query: queryText, useLLM: false }),
        signal: ctrl.signal,
      });

      if (!parseRes.ok) {
        const e = await parseRes.json();
        throw new Error(e.error || 'Parse failed');
      }

      const parsed = await parseRes.json();
      setStructured(parsed.structured);
      setSql(parsed.sql || '');
      setConfidence(parsed.confidence);
      setExplain(parsed.explain);

      // Override sort from structured if user hasn't manually sorted
      const effectiveSort = parsed.structured?.sort || sort;

      // Step 2: Execute query
      const execRes = await fetch('/api/query-builder/execute-query', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          structured: {
            ...parsed.structured,
            sort: effectiveSort,
          },
          page: pg,
          pageSize,
        }),
        signal: ctrl.signal,
      });

      if (!execRes.ok) {
        const e = await execRes.json();
        throw new Error(e.error || 'Query execution failed');
      }

      const data = await execRes.json();
      setResults(data.results || []);
      setTotal(data.total || 0);
      setPage(pg);
      setExecMs(data.execMs);

      if (data.sql) setSql(data.sql);

    } catch (err) {
      if (err.name === 'AbortError') return;
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }, [nlQuery, sortMetric, sortDir, pageSize]);

  const handleSubmit = () => {
    setPage(1);
    runQuery(nlQuery, 1);
  };

  const handlePageChange = (pg) => {
    runQuery(nlQuery, pg);
  };

  const handleSort = (metric, dir) => {
    setSortMetric(metric);
    setSortDir(dir);
    // Re-execute with new sort
    if (structured) {
      const updated = { ...structured, sort: { metric, dir } };
      setStructured(updated);
      executeWithStructured(updated, page);
    }
  };

  const executeWithStructured = async (struct, pg) => {
    setLoading(true);
    try {
      const res = await fetch('/api/query-builder/execute-query', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ structured: struct, page: pg, pageSize }),
      });
      const data = await res.json();
      setResults(data.results || []);
      setTotal(data.total || 0);
      setExecMs(data.execMs);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  const handleSelectSavedQuery = (query) => {
    setNlQuery(query);
    setPage(1);
    runQuery(query, 1);
  };

  const handleRefine = async (instruction) => {
    setLoading(true);
    try {
      const res = await fetch('/api/query-builder/parse-nl', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ query: nlQuery, refineInstruction: instruction }),
      });
      const data = await res.json();
      if (data.refinedQuery) {
        setNlQuery(data.refinedQuery);
        runQuery(data.refinedQuery, 1);
      }
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  // ── Export ────────────────────────────────────────────
  const exportCSV = () => {
    if (!results.length) return;
    const cols = Object.keys(results[0]);
    const rows = [cols.join(','), ...results.map(r => cols.map(c => JSON.stringify(r[c] ?? '')).join(','))];
    const blob = new Blob([rows.join('\n')], { type: 'text/csv' });
    const a = document.createElement('a'); a.href = URL.createObjectURL(blob);
    a.download = `stock_screen_${Date.now()}.csv`; a.click();
  };

  const exportXLS = () => {
    if (!results.length) return;
    const cols = Object.keys(results[0]);
    const tsv  = [cols.join('\t'), ...results.map(r => cols.map(c => r[c] ?? '').join('\t'))].join('\n');
    const blob  = new Blob([tsv], { type: 'application/vnd.ms-excel;charset=utf-8' });
    const a = document.createElement('a'); a.href = URL.createObjectURL(blob);
    a.download = `stock_screen_${Date.now()}.xls`; a.click();
  };

  // ── Layout ─────────────────────────────────────────────
  return (
    <div style={{
      display: 'grid',
      gridTemplateColumns: '240px 1fr',
      gap: 20,
      minHeight: '100vh',
    }}>
      {/* Left sidebar */}
      <aside style={{ minWidth: 0 }}>
        <SavedQueries
          onSelect={handleSelectSavedQuery}
          currentQuery={nlQuery}
          onSave={(name, q) => console.log('Saved:', name)}
        />
      </aside>

      {/* Main content */}
      <main style={{ minWidth: 0 }}>
        {/* Header */}
        <div style={{ marginBottom: 20 }}>
          <h1 style={{
            fontSize: 22,
            fontWeight: 700,
            color: '#f1f5f9',
            margin: '0 0 4px',
            display: 'flex',
            alignItems: 'center',
            gap: 8,
          }}>
            🔍 Stock Query Builder
          </h1>
          <p style={{ color: '#64748b', fontSize: 13, margin: 0 }}>
            Ask in plain English — no syntax required. Filter by any financial metric across 5000+ Indian stocks.
          </p>
        </div>

        {/* Query input */}
        <div style={{ marginBottom: 16 }}>
          <NLQueryInput
            value={nlQuery}
            onChange={setNlQuery}
            onSubmit={handleSubmit}
            onRefine={handleRefine}
            loading={loading}
            confidence={confidence}
            explain={explain}
          />
        </div>

        {/* Error */}
        {error && (
          <div style={{
            padding: '10px 14px',
            background: 'rgba(239,68,68,0.1)',
            border: '1px solid rgba(239,68,68,0.3)',
            borderRadius: 8,
            color: '#f87171',
            fontSize: 13,
            marginBottom: 12,
          }}>
            ⚠ {error}
          </div>
        )}

        {/* Query explainer */}
        {structured && !loading && (
          <QueryExplainer
            structured={structured}
            sql={sql}
            showSQL={true}
          />
        )}

        {/* Execution stats */}
        {execMs !== null && !loading && results.length > 0 && (
          <div style={{ color:'#334155', fontSize:11, textAlign:'right', marginBottom:6 }}>
            Query executed in {execMs}ms
          </div>
        )}

        {/* Results */}
        <ResultsTable
          results={results}
          total={total}
          page={page}
          pageSize={pageSize}
          onPageChange={handlePageChange}
          onSort={handleSort}
          sortMetric={sortMetric}
          sortDir={sortDir}
          onExportCSV={exportCSV}
          onExportXLS={exportXLS}
          loading={loading}
        />

        {/* Empty state hint */}
        {!loading && results.length === 0 && !error && structured && (
          <div style={{
            marginTop: 24,
            padding: '16px',
            background: 'rgba(245,158,11,0.06)',
            border: '1px solid rgba(245,158,11,0.2)',
            borderRadius: 10,
            color: '#f59e0b',
            fontSize: 13,
          }}>
            <strong>Tip:</strong> Try relaxing one filter at a time. For example, lower a CAGR threshold by 5%, or raise the D/E limit slightly.
          </div>
        )}
      </main>
    </div>
  );
}
