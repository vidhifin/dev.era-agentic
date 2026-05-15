'use client';

import { useState, useEffect, useCallback, useMemo } from 'react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Progress } from '@/components/ui/progress';
import type { DiscoveredDocument, DiscoveryResult, YearGroup } from '@/lib/promise-tracker/document-discovery';

// Category display config
const CAT_CONFIG: Record<string, { label: string; emoji: string }> = {
  annual_report:         { label: 'Annual Report',          emoji: '📋' },
  earnings_call:         { label: 'Con Call / Transcript',  emoji: '📞' },
  quarterly_results:     { label: 'Quarterly Results',      emoji: '📊' },
  investor_presentation: { label: 'Investor Presentation',  emoji: '📈' },
  other:                 { label: 'Other Filing',           emoji: '📁' },
};

const CAT_ORDER: (keyof YearGroup)[] = [
  'annual_report',
  'earnings_call',
  'quarterly_results',
  'investor_presentation',
  'other',
];

// Ingest progress per document
interface IngestProgress {
  id:     string;
  title:  string;
  status: 'pending' | 'downloading' | 'ingesting' | 'done' | 'error';
  error?: string;
}

interface Props {
  symbol:      string;
  onClose:     () => void;
  onIngested?: (count: number) => void;
}

export function DocumentPicker({ symbol, onClose, onIngested }: Props) {
  const [loading,      setLoading]      = useState(true);
  const [error,        setError]        = useState<string | null>(null);
  const [result,       setResult]       = useState<DiscoveryResult | null>(null);
  const [selected,     setSelected]     = useState<Set<string>>(new Set());
  const [progress,     setProgress]     = useState<IngestProgress[]>([]);
  const [ingesting,    setIngesting]    = useState(false);
  const [showAllYears, setShowAllYears] = useState(false);

  // Manual URL paste state
  const [manualUrl,      setManualUrl]      = useState('');
  const [manualTitle,    setManualTitle]    = useState('');
  const [manualDocType,  setManualDocType]  = useState('annual_report');
  const [manualLoading,  setManualLoading]  = useState(false);
  const [manualError,    setManualError]    = useState<string | null>(null);
  const [showManual,     setShowManual]     = useState(false);

  // Discover on mount
  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    fetch(`/api/promise-tracker/discover?symbol=${encodeURIComponent(symbol)}`)
      .then(r => r.json())
      .then(data => {
        if (cancelled) return;
        if (data.error) setError(data.error);
        else setResult(data as DiscoveryResult);
      })
      .catch(e => { if (!cancelled) setError(e.message ?? 'Discovery failed'); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [symbol]);

  const toggle = useCallback((id: string) => {
    setSelected(prev => {
      const next = new Set(prev);
      next.has(id) ? next.delete(id) : next.add(id);
      return next;
    });
  }, []);

  const toggleYear = useCallback((yearGroup: YearGroup) => {
    const allDocs = CAT_ORDER.flatMap(c => yearGroup[c] as DiscoveredDocument[]);
    setSelected(prev => {
      const next = new Set(prev);
      const allSelected = allDocs.every(d => next.has(d.id));
      allDocs.forEach(d => allSelected ? next.delete(d.id) : next.add(d.id));
      return next;
    });
  }, []);

  const toggleCategory = useCallback((docs: DiscoveredDocument[]) => {
    setSelected(prev => {
      const next = new Set(prev);
      const allSelected = docs.every(d => next.has(d.id));
      docs.forEach(d => allSelected ? next.delete(d.id) : next.add(d.id));
      return next;
    });
  }, []);

  const importSelected = useCallback(async () => {
    if (!result || selected.size === 0) return;
    const allDocs = result.documents;
    const toIngest = allDocs.filter(d => selected.has(d.id));

    setProgress(toIngest.map(d => ({ id: d.id, title: d.title, status: 'pending' })));
    setIngesting(true);

    let successCount = 0;

    for (const doc of toIngest) {
      setProgress(prev => prev.map(p => p.id === doc.id ? { ...p, status: 'downloading' } : p));

      try {
        const dlRes = await fetch('/api/promise-tracker/download', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ url: doc.url, title: doc.title }),
        });
        if (!dlRes.ok) throw new Error(`Download failed: ${dlRes.statusText}`);
        const { text_content, page_count } = await dlRes.json() as { text_content: string; page_count: number };

        setProgress(prev => prev.map(p => p.id === doc.id ? { ...p, status: 'ingesting' } : p));

        const ingestRes = await fetch('/api/promise-tracker/ingest', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            company_symbol: symbol,
            doc_type:
              doc.category === 'earnings_call'         ? 'earnings_call'
            : doc.category === 'quarterly_results'     ? 'press_release'
            : doc.category === 'annual_report'         ? 'annual_report'
            : doc.category === 'investor_presentation' ? 'investor_ppt'
            : 'other',
            title:          doc.title,
            fiscal_year:    doc.fiscal_year,
            fiscal_quarter: doc.fiscal_quarter,
            source_url:     doc.url,
            text_content,
            metadata: { source: doc.source, page_count },
          }),
        });
        if (!ingestRes.ok) throw new Error(`Ingest failed: ${ingestRes.statusText}`);

        setProgress(prev => prev.map(p => p.id === doc.id ? { ...p, status: 'done' } : p));
        successCount++;
      } catch (e) {
        const msg = e instanceof Error ? e.message : String(e);
        setProgress(prev => prev.map(p => p.id === doc.id ? { ...p, status: 'error', error: msg } : p));
      }
    }

    setIngesting(false);
    onIngested?.(successCount);
  }, [result, selected, symbol, onIngested]);

  const importManualUrl = useCallback(async () => {
    const url = manualUrl.trim();
    if (!url) return;
    const title = manualTitle.trim() || `${symbol} ${manualDocType.replace('_', ' ')} (manual)`;
    setManualLoading(true);
    setManualError(null);
    try {
      const dlRes = await fetch('/api/promise-tracker/download', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ url, title }),
      });
      if (!dlRes.ok) throw new Error(`Download failed: HTTP ${dlRes.status}`);
      const { text_content, page_count } = await dlRes.json() as { text_content: string; page_count: number };
      if (!text_content) throw new Error('No text could be extracted from this PDF');

      const ingestRes = await fetch('/api/promise-tracker/ingest', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          company_symbol: symbol,
          doc_type:       manualDocType,
          title,
          source_url:     url,
          text_content,
          metadata: { source: 'Manual', page_count },
        }),
      });
      if (!ingestRes.ok) throw new Error(`Ingest failed: HTTP ${ingestRes.status}`);

      setManualUrl('');
      setManualTitle('');
      onIngested?.(1);
    } catch (e) {
      setManualError(e instanceof Error ? e.message : String(e));
    } finally {
      setManualLoading(false);
    }
  }, [manualUrl, manualTitle, manualDocType, symbol, onIngested]);

  const doneCount  = progress.filter(p => p.status === 'done').length;
  const totalCount = progress.length;
  const hasDocs    = result && result.documents.length > 0;

  // Only show latest year by default; "Show older" expands the rest
  const visibleYears = useMemo(() => {
    if (!result?.by_year) return [];
    return showAllYears ? result.by_year : result.by_year.slice(0, 1);
  }, [result, showAllYears]);
  const olderYearCount = (result?.by_year?.length ?? 0) - 1;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm">
      <div className="bg-white rounded-2xl shadow-2xl w-full max-w-2xl max-h-[88vh] flex flex-col">

        {/* Header */}
        <div className="flex items-center justify-between px-6 py-4 border-b">
          <div>
            <h2 className="text-base font-semibold text-gray-900">
              Discover Documents — <span className="text-indigo-600">{symbol}</span>
            </h2>
            <p className="text-xs text-gray-500 mt-0.5">
              Filings fetched from BSE India &amp; NSE India
            </p>
          </div>
          <button onClick={onClose} disabled={ingesting}
            className="text-gray-400 hover:text-gray-600 text-xl leading-none w-8 h-8 flex items-center justify-center rounded-full hover:bg-gray-100">
            ✕
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto px-6 py-4">

          {/* Loading */}
          {loading && (
            <div className="text-center py-16 text-gray-400">
              <div className="text-4xl mb-3 animate-pulse">🔍</div>
              <p className="text-sm">Searching BSE &amp; NSE for {symbol} filings…</p>
              <p className="text-xs mt-1 text-gray-300">This takes 5–10 seconds</p>
            </div>
          )}

          {/* Error */}
          {!loading && error && (
            <div className="rounded-lg bg-red-50 border border-red-200 p-4 text-sm text-red-700">
              <strong>Discovery failed:</strong> {error}
            </div>
          )}

          {/* Ingest Progress */}
          {progress.length > 0 && (
            <div className="space-y-3">
              <div className="flex items-center justify-between text-sm font-medium text-gray-700">
                <span>Importing &amp; analysing documents…</span>
                <span className="text-indigo-600 font-semibold">{doneCount}/{totalCount}</span>
              </div>
              <Progress value={totalCount > 0 ? (doneCount / totalCount) * 100 : 0} className="h-2" />
              <div className="space-y-1.5 max-h-64 overflow-y-auto rounded-lg border p-3 bg-gray-50">
                {progress.map(p => (
                  <div key={p.id} className="flex items-center gap-2.5 text-sm">
                    <span className="text-base w-5 flex-shrink-0">
                      {p.status === 'pending'     && '⏳'}
                      {p.status === 'downloading' && '⬇️'}
                      {p.status === 'ingesting'   && '⚙️'}
                      {p.status === 'done'        && '✅'}
                      {p.status === 'error'       && '❌'}
                    </span>
                    <span className="flex-1 truncate text-gray-700">{p.title}</span>
                    {p.status === 'error' && (
                      <span className="text-xs text-red-500 truncate max-w-[180px]">{p.error}</span>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* No documents */}
          {!loading && !error && result && !hasDocs && progress.length === 0 && (
            <div className="text-center py-12 text-gray-400">
              <div className="text-4xl mb-3">📭</div>
              <p className="text-sm font-medium">No documents found for <strong className="text-gray-600">{symbol}</strong></p>
              <p className="text-xs mt-1">The symbol may be incorrect, or try adding documents manually in the Documents tab.</p>
            </div>
          )}

          {/* Year-first document tree */}
          {!loading && !error && result && hasDocs && progress.length === 0 && (
            <div className="space-y-4">
              {visibleYears.map(yearGroup => {
                const yearDocs = CAT_ORDER.flatMap(c => yearGroup[c] as DiscoveredDocument[]);
                if (yearDocs.length === 0) return null;
                const yearAllSelected = yearDocs.every(d => selected.has(d.id));
                const yearSomeSelected = yearDocs.some(d => selected.has(d.id));

                return (
                  <div key={yearGroup.fiscal_year} className="rounded-xl border border-gray-200 overflow-hidden">
                    {/* Year header */}
                    <div className="flex items-center justify-between bg-gray-50 px-4 py-2.5 border-b border-gray-200">
                      <div className="flex items-center gap-2">
                        <input
                          type="checkbox"
                          checked={yearAllSelected}
                          ref={el => { if (el) el.indeterminate = yearSomeSelected && !yearAllSelected; }}
                          onChange={() => toggleYear(yearGroup)}
                          className="h-4 w-4 rounded border-gray-300 text-indigo-600"
                        />
                        <span className="font-semibold text-sm text-gray-800">
                          {yearGroup.fiscal_year}
                        </span>
                        <Badge variant="secondary" className="text-xs px-1.5 py-0">
                          {yearDocs.length} filing{yearDocs.length !== 1 ? 's' : ''}
                        </Badge>
                      </div>
                      <button
                        onClick={() => toggleYear(yearGroup)}
                        className="text-xs text-indigo-500 hover:text-indigo-700"
                      >
                        {yearAllSelected ? 'Deselect all' : 'Select all'}
                      </button>
                    </div>

                    {/* Categories within this year */}
                    <div className="divide-y divide-gray-100">
                      {CAT_ORDER.map(cat => {
                        const docs = yearGroup[cat] as DiscoveredDocument[];
                        if (!docs.length) return null;
                        const cfg = CAT_CONFIG[cat as string];
                        const catAllSelected = docs.every(d => selected.has(d.id));

                        return (
                          <div key={cat as string} className="px-4 py-3">
                            {/* Category row */}
                            <div className="flex items-center gap-2 mb-2">
                              <span className="text-sm">{cfg.emoji}</span>
                              <span className="text-xs font-semibold text-gray-600 uppercase tracking-wide">
                                {cfg.label}
                              </span>
                              {docs.length > 1 && (
                                <button
                                  onClick={() => toggleCategory(docs)}
                                  className="ml-auto text-xs text-gray-400 hover:text-indigo-500"
                                >
                                  {catAllSelected ? 'Deselect' : 'Select'} all ({docs.length})
                                </button>
                              )}
                            </div>

                            {/* Individual documents */}
                            <div className="space-y-1.5 pl-1">
                              {docs.map(doc => (
                                <label key={doc.id} className="flex items-start gap-2.5 cursor-pointer group">
                                  <input
                                    type="checkbox"
                                    checked={selected.has(doc.id)}
                                    onChange={() => toggle(doc.id)}
                                    className="mt-0.5 h-4 w-4 rounded border-gray-300 text-indigo-600 flex-shrink-0"
                                  />
                                  <div className="flex-1 min-w-0">
                                    <div className="flex items-center gap-1.5 flex-wrap">
                                      <span className="text-sm text-gray-800 group-hover:text-indigo-700 leading-snug">
                                        {doc.title}
                                      </span>
                                      <span className={`text-[10px] font-bold px-1.5 py-0.5 rounded ${
                                        doc.source === 'NSE'
                                          ? 'bg-blue-100 text-blue-700'
                                          : 'bg-red-100 text-red-700'
                                      }`}>
                                        {doc.source}
                                      </span>
                                    </div>
                                    <div className="flex items-center gap-3 mt-0.5 text-xs text-gray-400">
                                      {doc.fiscal_quarter && <span>{doc.fiscal_quarter}</span>}
                                      {doc.date && doc.date !== new Date().toISOString().slice(0,10) && (
                                        <span>{doc.date}</span>
                                      )}
                                      <a
                                        href={doc.url}
                                        target="_blank"
                                        rel="noopener noreferrer"
                                        onClick={e => e.stopPropagation()}
                                        className="text-indigo-400 hover:text-indigo-600 hover:underline"
                                      >
                                        Preview ↗
                                      </a>
                                    </div>
                                  </div>
                                </label>
                              ))}
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                );
              })}

              {/* Show older years toggle */}
              {!showAllYears && olderYearCount > 0 && (
                <button
                  onClick={() => setShowAllYears(true)}
                  className="w-full rounded-lg border border-dashed border-gray-300 py-2.5 text-xs text-gray-400 hover:border-indigo-400 hover:text-indigo-500 transition-colors"
                >
                  Show {olderYearCount} older year{olderYearCount !== 1 ? 's' : ''} (FY{result!.by_year[result!.by_year.length - 1]?.fiscal_year} – FY{result!.by_year[1]?.fiscal_year}) ↓
                </button>
              )}
              {showAllYears && olderYearCount > 0 && (
                <button
                  onClick={() => setShowAllYears(false)}
                  className="w-full rounded-lg border border-dashed border-gray-200 py-2 text-xs text-gray-300 hover:text-gray-500 transition-colors"
                >
                  Show latest year only ↑
                </button>
              )}
            </div>
          )}
          {/* Manual URL section — always shown when not ingesting */}
          {!ingesting && progress.length === 0 && (
            <div className="mt-4 rounded-xl border border-dashed border-gray-300">
              <button
                onClick={() => setShowManual(v => !v)}
                className="w-full flex items-center justify-between px-4 py-3 text-xs text-gray-500 hover:text-indigo-600 transition-colors"
              >
                <span className="font-medium">📎 Paste a PDF URL manually (if Annual Report not listed above)</span>
                <span>{showManual ? '▲' : '▼'}</span>
              </button>

              {showManual && (
                <div className="px-4 pb-4 space-y-3 border-t border-gray-200 pt-3">
                  <p className="text-xs text-gray-400">
                    Find the Annual Report PDF on the company IR page or BSE/NSE, copy the direct PDF link, and paste it here.
                  </p>
                  <div className="flex gap-2">
                    <select
                      value={manualDocType}
                      onChange={e => setManualDocType(e.target.value)}
                      className="text-xs border border-gray-300 rounded-lg px-2 py-1.5 text-gray-700 bg-white"
                    >
                      <option value="annual_report">Annual Report</option>
                      <option value="earnings_call">Earnings Call</option>
                      <option value="press_release">Quarterly Results</option>
                      <option value="investor_ppt">Investor Presentation</option>
                      <option value="other">Other</option>
                    </select>
                    <Input
                      value={manualTitle}
                      onChange={e => setManualTitle(e.target.value)}
                      placeholder="Title (optional)"
                      className="text-xs h-8 flex-1"
                    />
                  </div>
                  <div className="flex gap-2">
                    <Input
                      value={manualUrl}
                      onChange={e => setManualUrl(e.target.value)}
                      placeholder="https://www.bseindia.com/.../AnnualReport.pdf"
                      className="text-xs h-8 flex-1 font-mono"
                    />
                    <Button
                      size="sm"
                      onClick={importManualUrl}
                      disabled={manualLoading || !manualUrl.trim()}
                      className="h-8 text-xs bg-indigo-600 hover:bg-indigo-700 text-white flex-shrink-0"
                    >
                      {manualLoading ? '⏳ Importing…' : 'Import'}
                    </Button>
                  </div>
                  {manualError && (
                    <p className="text-xs text-red-600">⚠ {manualError}</p>
                  )}
                </div>
              )}
            </div>
          )}
        </div>

        {/* Footer */}
        {!loading && !error && result && hasDocs && progress.length === 0 && (
          <div className="flex items-center justify-between px-6 py-3 border-t bg-gray-50 rounded-b-2xl">
            <span className="text-sm text-gray-500">
              {selected.size === 0
                ? 'Select documents to import'
                : `${selected.size} document${selected.size !== 1 ? 's' : ''} selected`}
            </span>
            <div className="flex gap-2">
              <Button variant="outline" size="sm" onClick={onClose}>Cancel</Button>
              <Button
                size="sm"
                onClick={importSelected}
                disabled={selected.size === 0}
                className="bg-indigo-600 hover:bg-indigo-700 text-white"
              >
                Import &amp; Analyse Selected
              </Button>
            </div>
          </div>
        )}

        {/* Footer: done */}
        {progress.length > 0 && !ingesting && (
          <div className="flex items-center justify-between px-6 py-3 border-t bg-gray-50 rounded-b-2xl">
            <span className="text-sm text-gray-600">
              {doneCount} of {totalCount} imported successfully
            </span>
            <Button size="sm" onClick={onClose} className="bg-green-600 hover:bg-green-700 text-white">
              Done — Go to Dashboard
            </Button>
          </div>
        )}
      </div>
    </div>
  );
}
