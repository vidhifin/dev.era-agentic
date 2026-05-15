'use client';

// ============================================================
// Documents Tab — Auto-discover from BSE/NSE or manual ingest
// ============================================================
import { useState, useCallback } from 'react';
import { useDropzone } from 'react-dropzone';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Badge } from '@/components/ui/badge';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import {
  Upload, FileText, CheckCircle, XCircle, Clock, Loader2, RefreshCw, ExternalLink, Search, Sparkles
} from 'lucide-react';
import type { PvdDocument, DocumentType } from '@/lib/promise-tracker/types';
import { DocumentPicker } from '@/components/promise-tracker/DocumentPicker';

const DOC_TYPE_LABELS: Record<DocumentType, string> = {
  earnings_call:  'Earnings Call Transcript',
  press_release:  'Quarterly Press Release',
  mda:            'MD&A / Management Discussion',
  investor_ppt:   'Investor Presentation',
  annual_report:  'Annual Report',
  bse_filing:     'BSE Filing',
  nse_filing:     'NSE Filing',
  other:          'Other',
};

const STATUS_ICONS: Record<string, React.ReactNode> = {
  completed:  <CheckCircle className="h-4 w-4 text-emerald-400" />,
  failed:     <XCircle     className="h-4 w-4 text-red-400" />,
  processing: <Loader2     className="h-4 w-4 text-indigo-400 animate-spin" />,
  pending:    <Clock       className="h-4 w-4 text-gray-400" />,
};

interface Props {
  symbol: string;
  companyId?: string;
}

export function DocumentsTab({ symbol, companyId }: Props) {
  const [documents, setDocuments] = useState<PvdDocument[]>([]);
  const [docsLoading, setDocsLoading] = useState(false);
  const [showPicker, setShowPicker]   = useState(false);

  // Upload form state
  const [docType,  setDocType]  = useState<DocumentType>('earnings_call');
  const [title,    setTitle]    = useState('');
  const [fy,       setFy]       = useState('');
  const [quarter,  setQuarter]  = useState('');
  const [srcUrl,   setSrcUrl]   = useState('');
  const [textContent, setTextContent] = useState('');
  const [uploading,   setUploading]   = useState(false);
  const [uploadResult, setUploadResult] = useState<{ success: boolean; message: string } | null>(null);

  const loadDocuments = useCallback(async () => {
    if (!companyId) return;
    setDocsLoading(true);
    try {
      const res  = await fetch(`/api/promise-tracker/documents?company_id=${companyId}`);
      const data = await res.json();
      setDocuments(data.documents ?? []);
    } finally {
      setDocsLoading(false);
    }
  }, [companyId]);

  // Load on mount
  useState(() => { loadDocuments(); });

  // Dropzone for file upload
  const onDrop = useCallback(async (acceptedFiles: File[]) => {
    const file = acceptedFiles[0];
    if (!file) return;

    // Auto-fill title if empty
    if (!title) setTitle(file.name.replace(/\.[^.]+$/, ''));

    // Read file as base64
    const reader = new FileReader();
    reader.onload = () => {
      const base64 = (reader.result as string).split(',')[1];
      handleUpload(base64);
    };
    reader.readAsDataURL(file);
  }, [title, symbol, docType, fy, quarter, srcUrl]);

  const { getRootProps, getInputProps, isDragActive } = useDropzone({
    onDrop,
    accept: {
      'application/pdf':          ['.pdf'],
      'text/plain':               ['.txt'],
      'application/vnd.openxmlformats-officedocument.wordprocessingml.document': ['.docx'],
    },
    maxFiles: 1,
  });

  const handleUpload = async (base64?: string) => {
    if (!title.trim()) { setUploadResult({ success: false, message: 'Document title is required' }); return; }
    if (!base64 && !textContent.trim()) { setUploadResult({ success: false, message: 'Provide file or paste text content' }); return; }

    setUploading(true);
    setUploadResult(null);
    try {
      const res = await fetch('/api/promise-tracker/ingest', {
        method:  'POST',
        headers: { 'Content-Type': 'application/json' },
        body:    JSON.stringify({
          company_symbol: symbol,
          doc_type:       docType,
          title:          title.trim(),
          fiscal_year:    fy     || undefined,
          fiscal_quarter: quarter || undefined,
          source_url:     srcUrl || undefined,
          file_content:   base64,
          text_content:   !base64 ? textContent : undefined,
        }),
      });

      if (!res.ok) {
        const err = await res.json();
        throw new Error(err.error ?? 'Upload failed');
      }

      const data = await res.json();
      setUploadResult({
        success: true,
        message: `Ingested! ${data.chunks_created} chunks created, ${data.promises_extracted} promises extracted.`,
      });

      // Reset form
      setTitle(''); setFy(''); setQuarter(''); setSrcUrl(''); setTextContent('');

      // Refresh doc list
      setTimeout(loadDocuments, 1500);

    } catch (e) {
      setUploadResult({ success: false, message: e instanceof Error ? e.message : 'Unknown error' });
    } finally {
      setUploading(false);
    }
  };

  return (
    <>
    {/* ── Auto-Discover banner ──────────────────────────────── */}
    <div className="mb-6 rounded-xl border border-indigo-500/40 bg-gradient-to-r from-indigo-950/60 to-blue-950/40 p-5 flex items-center gap-5">
      <div className="flex-1">
        <div className="flex items-center gap-2 mb-1">
          <Sparkles className="h-4 w-4 text-indigo-400" />
          <span className="text-sm font-semibold text-white">Auto-Discover from BSE &amp; NSE</span>
        </div>
        <p className="text-xs text-gray-400 leading-relaxed">
          Automatically fetch earnings transcripts, annual reports, quarterly results, and investor
          presentations for <strong className="text-gray-200">{symbol}</strong> directly from BSE India
          and NSE India. Select the documents you want and we'll download &amp; analyse them for you.
        </p>
      </div>
      <Button
        onClick={() => setShowPicker(true)}
        className="flex-shrink-0 bg-indigo-600 hover:bg-indigo-500 text-white gap-2"
      >
        <Search className="h-4 w-4" />
        Discover Documents
      </Button>
    </div>

    <div className="grid gap-6 lg:grid-cols-2">
      {/* ── Left: Upload panel ─────────────────────────────── */}
      <div className="space-y-4">
        <Card className="border-gray-800 bg-gray-900">
          <CardHeader>
            <CardTitle className="text-sm text-gray-300 flex items-center gap-2">
              <Upload className="h-4 w-4" /> Ingest New Document
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-3">
            {/* Doc type */}
            <div>
              <label className="text-xs text-gray-400 mb-1 block">Document Type *</label>
              <Select value={docType} onValueChange={v => setDocType(v as DocumentType)}>
                <SelectTrigger className="bg-gray-800 border-gray-700 text-white">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent className="bg-gray-800 border-gray-700">
                  {Object.entries(DOC_TYPE_LABELS).map(([k, v]) => (
                    <SelectItem key={k} value={k} className="text-white hover:bg-gray-700">{v}</SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>

            {/* Title */}
            <div>
              <label className="text-xs text-gray-400 mb-1 block">Document Title *</label>
              <Input
                value={title}
                onChange={e => setTitle(e.target.value)}
                placeholder="e.g. ITC Q3 FY26 Earnings Call Transcript"
                className="bg-gray-800 border-gray-700 text-white"
              />
            </div>

            {/* FY + Quarter */}
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="text-xs text-gray-400 mb-1 block">Fiscal Year</label>
                <Input
                  value={fy}
                  onChange={e => setFy(e.target.value)}
                  placeholder="FY26"
                  className="bg-gray-800 border-gray-700 text-white"
                />
              </div>
              <div>
                <label className="text-xs text-gray-400 mb-1 block">Quarter</label>
                <Select value={quarter} onValueChange={setQuarter}>
                  <SelectTrigger className="bg-gray-800 border-gray-700 text-white">
                    <SelectValue placeholder="Select" />
                  </SelectTrigger>
                  <SelectContent className="bg-gray-800 border-gray-700">
                    {['Q1','Q2','Q3','Q4','Full Year'].map(q => (
                      <SelectItem key={q} value={q} className="text-white hover:bg-gray-700">{q}</SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            </div>

            {/* Source URL */}
            <div>
              <label className="text-xs text-gray-400 mb-1 block">Source URL (optional)</label>
              <Input
                value={srcUrl}
                onChange={e => setSrcUrl(e.target.value)}
                placeholder="https://www.bseindia.com/..."
                className="bg-gray-800 border-gray-700 text-white"
              />
            </div>

            {/* Drop zone */}
            <div>
              <label className="text-xs text-gray-400 mb-1 block">Upload File (PDF / DOCX / TXT)</label>
              <div
                {...getRootProps()}
                className={`rounded-lg border-2 border-dashed p-6 text-center cursor-pointer transition-colors ${
                  isDragActive ? 'border-indigo-500 bg-indigo-950/30' : 'border-gray-700 hover:border-gray-600'
                }`}
              >
                <input {...getInputProps()} />
                <Upload className="mx-auto mb-2 h-6 w-6 text-gray-500" />
                <p className="text-xs text-gray-400">
                  {isDragActive ? 'Drop file here…' : 'Drag & drop or click to upload'}
                </p>
                <p className="text-xs text-gray-600 mt-1">PDF, DOCX, TXT accepted</p>
              </div>
            </div>

            {/* Or paste text */}
            <div>
              <label className="text-xs text-gray-400 mb-1 block">Or Paste Text Content</label>
              <textarea
                value={textContent}
                onChange={e => setTextContent(e.target.value)}
                placeholder="Paste transcript or report text here…"
                rows={6}
                className="w-full rounded-md border border-gray-700 bg-gray-800 px-3 py-2 text-xs text-white placeholder:text-gray-600 focus:outline-none focus:ring-1 focus:ring-indigo-500 resize-none"
              />
            </div>

            {/* Upload button */}
            <Button
              onClick={() => handleUpload()}
              disabled={uploading}
              className="w-full bg-indigo-700 hover:bg-indigo-600"
            >
              {uploading ? (
                <><Loader2 className="mr-2 h-4 w-4 animate-spin" />Ingesting…</>
              ) : (
                <><Upload className="mr-2 h-4 w-4" />Ingest Document</>
              )}
            </Button>

            {uploadResult && (
              <div className={`rounded-lg p-3 text-xs ${
                uploadResult.success
                  ? 'bg-emerald-950 border border-emerald-700 text-emerald-300'
                  : 'bg-red-950 border border-red-700 text-red-300'
              }`}>
                {uploadResult.success
                  ? <><CheckCircle className="inline mr-1 h-3 w-3" />{uploadResult.message}</>
                  : <><XCircle className="inline mr-1 h-3 w-3" />{uploadResult.message}</>
                }
              </div>
            )}
          </CardContent>
        </Card>

        {/* BSE/NSE quick links */}
        <Card className="border-gray-800 bg-gray-900">
          <CardContent className="pt-4 pb-3">
            <p className="text-xs font-semibold text-gray-400 mb-2">Quick Links for {symbol}</p>
            <div className="grid grid-cols-2 gap-2">
              {[
                { label: 'BSE Filings', url: `https://www.bseindia.com/stock-share-price/equityright.html?Isin=INE${symbol}` },
                { label: 'NSE Filings', url: `https://www.nseindia.com/companies-listing/corporate-filings-announcements` },
                { label: 'BSE Corp Actions', url: `https://www.bseindia.com/corporates/corp_act.html` },
                { label: 'Screener.in', url: `https://www.screener.in/company/${symbol}/` },
              ].map((link, i) => (
                <a
                  key={i}
                  href={link.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="flex items-center gap-1.5 rounded-lg border border-gray-700 bg-gray-800 px-3 py-2 text-xs text-gray-300 hover:border-indigo-600 hover:text-white transition"
                >
                  <ExternalLink className="h-3 w-3" />
                  {link.label}
                </a>
              ))}
            </div>
          </CardContent>
        </Card>
      </div>

      {/* ── Right: Indexed documents ───────────────────────── */}
      <div className="space-y-3">
        <div className="flex items-center justify-between">
          <h3 className="text-sm font-semibold text-gray-300">Indexed Documents</h3>
          <Button
            variant="ghost"
            size="sm"
            onClick={loadDocuments}
            disabled={docsLoading}
            className="text-gray-400 hover:text-white h-7"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${docsLoading ? 'animate-spin' : ''}`} />
          </Button>
        </div>

        {documents.length === 0 && !docsLoading && (
          <div className="rounded-xl border border-dashed border-gray-700 p-10 text-center">
            <FileText className="mx-auto mb-2 h-8 w-8 text-gray-600" />
            <p className="text-sm text-gray-500">No documents ingested yet</p>
            <p className="text-xs text-gray-600 mt-1">Upload documents to start analysing</p>
          </div>
        )}

        {docsLoading ? (
          <div className="space-y-2">
            {Array.from({ length: 4 }).map((_, i) => (
              <Card key={i} className="border-gray-800 bg-gray-900 h-16 animate-pulse" />
            ))}
          </div>
        ) : (
          <div className="space-y-2 max-h-[70vh] overflow-y-auto pr-1">
            {documents.map(doc => (
              <Card key={doc.id} className="border-gray-800 bg-gray-900 hover:border-gray-700 transition-colors">
                <CardContent className="p-3">
                  <div className="flex items-start gap-2">
                    {STATUS_ICONS[doc.ingestion_status] ?? STATUS_ICONS.pending}
                    <div className="flex-1 min-w-0">
                      <p className="text-sm text-white font-medium truncate">{doc.title}</p>
                      <div className="flex flex-wrap items-center gap-2 mt-1">
                        <Badge variant="outline" className="text-xs border-gray-700 text-gray-400">
                          {DOC_TYPE_LABELS[doc.doc_type] ?? doc.doc_type}
                        </Badge>
                        {doc.fiscal_quarter && <span className="text-xs text-gray-500">{doc.fiscal_quarter}</span>}
                        {doc.fiscal_year    && <span className="text-xs text-gray-500">{doc.fiscal_year}</span>}
                        {doc.word_count     && <span className="text-xs text-gray-600">{doc.word_count.toLocaleString()} words</span>}
                      </div>
                      {doc.ingestion_error && (
                        <p className="text-xs text-red-400 mt-1 truncate">{doc.ingestion_error}</p>
                      )}
                    </div>
                    {doc.source_url && (
                      <a href={doc.source_url} target="_blank" rel="noopener noreferrer" className="flex-shrink-0">
                        <ExternalLink className="h-3.5 w-3.5 text-gray-600 hover:text-indigo-400" />
                      </a>
                    )}
                  </div>
                </CardContent>
              </Card>
            ))}
          </div>
        )}
      </div>
    </div>

    {/* ── DocumentPicker modal ──────────────────────────────── */}
    {showPicker && (
      <DocumentPicker
        symbol={symbol}
        onClose={() => setShowPicker(false)}
        onIngested={(count) => {
          setShowPicker(false);
          if (count > 0) setTimeout(loadDocuments, 1000);
        }}
      />
    )}
    </>
  );
}
