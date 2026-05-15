'use client';

// ============================================================
// ERA Documents Tab
// Lists docs indexed in era_docs.duckdb for a symbol.
// Allows uploading new PDF / audio / video files.
// ============================================================
import { useState, useRef, useEffect, useCallback } from 'react';
import { Card, CardContent } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Input }  from '@/components/ui/input';
import { Button } from '@/components/ui/button';
import {
  FileText, Mic, Video, Upload, Loader2,
  CheckCircle2, AlertCircle, RefreshCw, X, Link,
} from 'lucide-react';

// ── Types ─────────────────────────────────────────────────────────────────────
interface EraDoc {
  doc_id:      string;
  doc_type:    string;
  fiscal_year?: number;
  doc_date?:   string;
  label:       string;
  filename?:   string;
  pages:       number;
  raw_tokens:  number;
  chunks:      number;
  status:      string;
  ingested_at?: string;
}

interface UploadState {
  file:       File;
  status:     'pending' | 'uploading' | 'done' | 'error';
  progress?:  string;
  result?:    { chunks: number; embed_cost: number };
  error?:     string;
}

// ── Helpers ───────────────────────────────────────────────────────────────────
const DOC_BADGE: Record<string, { label: string; colour: string; icon: React.ReactNode }> = {
  annual_report: {
    label:  'Annual Report',
    colour: 'bg-purple-100 text-purple-700',
    icon:   <FileText className="h-3.5 w-3.5" />,
  },
  concall: {
    label:  'Con-call',
    colour: 'bg-blue-100 text-blue-700',
    icon:   <Mic className="h-3.5 w-3.5" />,
  },
  corp_ann: {
    label:  'Corp Ann',
    colour: 'bg-amber-100 text-amber-700',
    icon:   <FileText className="h-3.5 w-3.5" />,
  },
  user_upload: {
    label:  'Uploaded',
    colour: 'bg-emerald-100 text-emerald-700',
    icon:   <Upload className="h-3.5 w-3.5" />,
  },
  other: {
    label:  'Document',
    colour: 'bg-gray-100 text-gray-600',
    icon:   <FileText className="h-3.5 w-3.5" />,
  },
};

function getBadge(docType: string) {
  return DOC_BADGE[docType] ?? DOC_BADGE.other;
}

function fmtTokens(n: number) {
  return n >= 1_000_000
    ? `${(n / 1_000_000).toFixed(1)}M`
    : n >= 1_000
    ? `${(n / 1_000).toFixed(0)}k`
    : String(n);
}

const ACCEPTED_TYPES = '.pdf,.mp3,.mp4,.m4a,.wav,.webm,.ogg';

// ── Props ─────────────────────────────────────────────────────────────────────
interface EraDocumentsTabProps {
  symbol:       string;
  companyName?: string;
  onDocsChange?: () => void; // called after successful upload so Chat knows to refresh
}

// ─────────────────────────────────────────────────────────────────────────────
export function EraDocumentsTab({ symbol, companyName, onDocsChange }: EraDocumentsTabProps) {
  const [docs,       setDocs]       = useState<EraDoc[]>([]);
  const [loading,    setLoading]    = useState(false);
  const [uploads,    setUploads]    = useState<UploadState[]>([]);
  const [dragOver,   setDragOver]   = useState(false);
  const [urlInput,   setUrlInput]   = useState('');
  const [urlLoading, setUrlLoading] = useState(false);
  const [urlStatus,  setUrlStatus]  = useState<{ ok: boolean; msg: string } | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const loadDocs = useCallback(async () => {
    if (!symbol) return;
    setLoading(true);
    try {
      const res = await fetch(`/api/era-doc-chat/documents?symbol=${encodeURIComponent(symbol)}`);
      if (res.ok) {
        const data = await res.json();
        setDocs(data.documents ?? []);
      }
    } finally {
      setLoading(false);
    }
  }, [symbol]);

  useEffect(() => {
    setDocs([]);
    setUploads([]);
    loadDocs();
  }, [symbol, loadDocs]);

  // ── Upload a single file ───────────────────────────────────────────────────
  const uploadFile = useCallback(async (file: File) => {
    const id = `${file.name}-${Date.now()}`;

    setUploads(prev => [...prev, { file, status: 'uploading', progress: 'Uploading…' }]);

    // Determine doc_type hint from extension
    const ext = file.name.split('.').pop()?.toLowerCase() ?? '';
    const isAudio = ['mp3', 'mp4', 'm4a', 'wav', 'webm', 'ogg'].includes(ext);
    const docType = isAudio ? 'concall' : 'user_upload';

    const form = new FormData();
    form.append('symbol',   symbol);
    form.append('doc_type', docType);
    form.append('file',     file);

    // Show "transcribing" hint for audio
    if (isAudio) {
      setUploads(prev =>
        prev.map(u => u.file === file ? { ...u, progress: 'Transcribing with Whisper…' } : u)
      );
    }

    try {
      const res  = await fetch('/api/era-doc-chat/upload', { method: 'POST', body: form });
      const data = await res.json();

      if (!res.ok) throw new Error(data.detail ?? data.error ?? `HTTP ${res.status}`);

      setUploads(prev =>
        prev.map(u =>
          u.file === file
            ? { ...u, status: 'done', progress: undefined, result: { chunks: data.chunks, embed_cost: data.embed_cost } }
            : u
        )
      );
      // Refresh docs list
      await loadDocs();
      onDocsChange?.();
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setUploads(prev =>
        prev.map(u =>
          u.file === file ? { ...u, status: 'error', progress: undefined, error: msg } : u
        )
      );
    }
  }, [symbol, loadDocs, onDocsChange]);

  const handleFiles = useCallback((files: FileList | null) => {
    if (!files) return;
    Array.from(files).forEach(f => uploadFile(f));
  }, [uploadFile]);

  // ── Ingest a video/audio URL ───────────────────────────────────────────────
  const ingestUrl = useCallback(async () => {
    const url = urlInput.trim();
    if (!url || urlLoading) return;
    setUrlLoading(true);
    setUrlStatus(null);
    try {
      const res  = await fetch('/api/era-doc-chat/ingest-url', {
        method:  'POST',
        headers: { 'Content-Type': 'application/json' },
        body:    JSON.stringify({ symbol, url, doc_type: 'concall' }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error ?? data.detail ?? `HTTP ${res.status}`);
      setUrlStatus({ ok: true, msg: `Indexed "${data.title}" — ${data.chunks} chunks` });
      setUrlInput('');
      await loadDocs();
      onDocsChange?.();
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setUrlStatus({ ok: false, msg });
    } finally {
      setUrlLoading(false);
    }
  }, [urlInput, urlLoading, symbol, loadDocs, onDocsChange]);

  // ── Group docs by type ─────────────────────────────────────────────────────
  const grouped = docs.reduce<Record<string, EraDoc[]>>((acc, doc) => {
    const key = doc.doc_type;
    acc[key] = acc[key] ?? [];
    acc[key].push(doc);
    return acc;
  }, {});

  const ORDER = ['annual_report', 'concall', 'corp_ann', 'user_upload'];
  const sortedKeys = [
    ...ORDER.filter(k => grouped[k]),
    ...Object.keys(grouped).filter(k => !ORDER.includes(k)),
  ];

  // ── Render ─────────────────────────────────────────────────────────────────
  return (
    <div className="space-y-4">

      {/* ── Drop zone / upload button ── */}
      <div
        className={`relative rounded-xl border-2 border-dashed px-6 py-8 text-center transition-colors ${
          dragOver
            ? 'border-indigo-400 bg-indigo-50'
            : 'border-[#d1d5db] bg-[#f9fafb] hover:border-indigo-300 hover:bg-indigo-50/40'
        }`}
        onDragOver={e  => { e.preventDefault(); setDragOver(true);  }}
        onDragLeave={() => setDragOver(false)}
        onDrop={e => {
          e.preventDefault();
          setDragOver(false);
          handleFiles(e.dataTransfer.files);
        }}
        onClick={() => fileInputRef.current?.click()}
        style={{ cursor: 'pointer' }}
      >
        <input
          ref={fileInputRef}
          type="file"
          accept={ACCEPTED_TYPES}
          multiple
          className="hidden"
          onChange={e => handleFiles(e.target.files)}
        />
        <div className="flex flex-col items-center gap-2">
          <div className="flex gap-3 text-[#9ca3af]">
            <FileText className="h-6 w-6" />
            <Mic      className="h-6 w-6" />
            <Video    className="h-6 w-6" />
          </div>
          <p className="text-sm font-medium text-[#374151]">
            Drop files here or click to upload
          </p>
          <p className="text-xs text-[#9ca3af]">
            PDF · MP3 · MP4 · M4A · WAV · WEBM · OGG
          </p>
          <p className="text-xs text-[#9ca3af]">
            Audio & video are transcribed automatically with Whisper
          </p>
        </div>
      </div>

      {/* ── URL ingestion ── */}
      <div className="rounded-xl border border-[#e1e4e8] bg-white px-4 py-3">
        <p className="text-xs font-medium text-[#374151] mb-2 flex items-center gap-1.5">
          <Link className="h-3.5 w-3.5 text-indigo-500" />
          Ingest from URL
          <span className="text-[#9ca3af] font-normal">— YouTube, Loom, earnings webcasts, Twitter/X&hellip;</span>
        </p>
        <div className="flex gap-2">
          <Input
            value={urlInput}
            onChange={e => { setUrlInput(e.target.value); setUrlStatus(null); }}
            onKeyDown={e => e.key === 'Enter' && ingestUrl()}
            placeholder="https://youtube.com/watch?v=..."
            className="flex-1 text-sm bg-[#f9fafb] border-[#e1e4e8] text-[#1a1f36] placeholder:text-[#9ca3af]"
            disabled={urlLoading}
          />
          <Button
            onClick={ingestUrl}
            disabled={urlLoading || !urlInput.trim()}
            className="bg-indigo-600 hover:bg-indigo-700 text-white shrink-0"
          >
            {urlLoading
              ? <Loader2 className="h-4 w-4 animate-spin" />
              : 'Ingest'}
          </Button>
        </div>
        {urlLoading && (
          <p className="mt-1.5 text-xs text-indigo-500 flex items-center gap-1">
            <Loader2 className="h-3 w-3 animate-spin" />
            Downloading &amp; transcribing… this may take a minute for long videos.
          </p>
        )}
        {urlStatus && (
          <p className={`mt-1.5 text-xs flex items-center gap-1 ${urlStatus.ok ? 'text-emerald-600' : 'text-red-500'}`}>
            {urlStatus.ok
              ? <CheckCircle2 className="h-3.5 w-3.5 flex-shrink-0" />
              : <AlertCircle  className="h-3.5 w-3.5 flex-shrink-0" />}
            {urlStatus.msg}
          </p>
        )}
      </div>

      {/* ── Active uploads ── */}
      {uploads.length > 0 && (
        <div className="space-y-2">
          {uploads.map((u, i) => (
            <div
              key={i}
              className="flex items-center gap-3 rounded-lg border border-[#e5e7eb] bg-white px-4 py-3"
            >
              {u.status === 'uploading' ? (
                <Loader2 className="h-4 w-4 animate-spin text-indigo-500 flex-shrink-0" />
              ) : u.status === 'done' ? (
                <CheckCircle2 className="h-4 w-4 text-emerald-500 flex-shrink-0" />
              ) : (
                <AlertCircle  className="h-4 w-4 text-red-500 flex-shrink-0" />
              )}

              <div className="flex-1 min-w-0">
                <p className="text-xs font-medium text-[#1a1f36] truncate">{u.file.name}</p>
                {u.status === 'uploading' && (
                  <p className="text-xs text-indigo-500">{u.progress}</p>
                )}
                {u.status === 'done' && u.result && (
                  <p className="text-xs text-emerald-600">
                    Indexed — {u.result.chunks} chunks · ${u.result.embed_cost.toFixed(4)} embed cost
                  </p>
                )}
                {u.status === 'error' && (
                  <p className="text-xs text-red-500 truncate">{u.error}</p>
                )}
              </div>

              {u.status !== 'uploading' && (
                <button
                  onClick={e => { e.stopPropagation(); setUploads(prev => prev.filter((_, j) => j !== i)); }}
                  className="text-[#9ca3af] hover:text-[#6b7280]"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              )}
            </div>
          ))}
        </div>
      )}

      {/* ── Indexed documents ── */}
      <div className="flex items-center justify-between">
        <p className="text-sm font-semibold text-[#1a1f36]">
          Indexed documents
          {docs.length > 0 && (
            <span className="ml-2 text-xs font-normal text-[#6e7891]">
              {docs.length} file{docs.length !== 1 ? 's' : ''} · {docs.reduce((s, d) => s + d.chunks, 0)} total chunks
            </span>
          )}
        </p>
        <button
          onClick={loadDocs}
          disabled={loading}
          className="flex items-center gap-1 text-xs text-[#6e7891] hover:text-indigo-600 transition-colors disabled:opacity-50"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
          Refresh
        </button>
      </div>

      {loading && docs.length === 0 && (
        <div className="flex items-center justify-center py-8">
          <Loader2 className="h-5 w-5 animate-spin text-indigo-400" />
        </div>
      )}

      {!loading && docs.length === 0 && (
        <div className="rounded-xl border border-[#e5e7eb] bg-[#f9fafb] px-6 py-8 text-center">
          <p className="text-sm text-[#6e7891]">
            No documents indexed for <strong>{companyName ?? symbol}</strong> yet.
          </p>
          <p className="text-xs text-[#9ca3af] mt-1">
            Run <code className="bg-[#e5e7eb] px-1 rounded">python3 ingest_company.py {symbol}</code> to
            index NSE filings, or upload files above.
          </p>
        </div>
      )}

      {sortedKeys.map(docType => {
        const badge = getBadge(docType);
        return (
          <div key={docType}>
            <div className="flex items-center gap-2 mb-2">
              <span className={`flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-medium ${badge.colour}`}>
                {badge.icon}
                {badge.label}
              </span>
              <span className="text-xs text-[#9ca3af]">{grouped[docType].length} file{grouped[docType].length !== 1 ? 's' : ''}</span>
            </div>

            <div className="space-y-2">
              {grouped[docType].map(doc => (
                <Card key={doc.doc_id} className="border-[#e5e7eb] bg-white shadow-sm">
                  <CardContent className="px-4 py-3">
                    <div className="flex items-start justify-between gap-2">
                      <div className="flex-1 min-w-0">
                        <p className="text-sm font-medium text-[#1a1f36] truncate">{doc.label}</p>
                        <div className="flex flex-wrap items-center gap-x-3 gap-y-0.5 mt-0.5 text-[10px] text-[#9ca3af]">
                          {doc.fiscal_year && <span>FY{doc.fiscal_year}</span>}
                          {doc.doc_date    && <span>{doc.doc_date}</span>}
                          {doc.pages > 0   && <span>{doc.pages} pages</span>}
                          <span>{fmtTokens(doc.raw_tokens)} tokens</span>
                          <span>{doc.chunks} chunks</span>
                        </div>
                      </div>
                      <span className={`flex-shrink-0 rounded-full px-2 py-0.5 text-[10px] font-medium ${
                        doc.status === 'ingested'
                          ? 'bg-emerald-50 text-emerald-700'
                          : 'bg-red-50 text-red-600'
                      }`}>
                        {doc.status === 'ingested' ? '✓ indexed' : doc.status}
                      </span>
                    </div>
                  </CardContent>
                </Card>
              ))}
            </div>
          </div>
        );
      })}
    </div>
  );
}
