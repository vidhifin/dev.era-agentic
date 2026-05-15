'use client';

// ============================================================
// Chat Tab — ERA RAG Q&A over era_docs.duckdb
// Zero-hallucination: every claim cites [Source N]
// Sources always visible, cost shown per message
// ============================================================
import { useState, useRef, useEffect, useCallback } from 'react';
import { Button }   from '@/components/ui/button';
import { Input }    from '@/components/ui/input';
import { Badge }    from '@/components/ui/badge';
import { Card, CardContent } from '@/components/ui/card';
import { ScrollArea } from '@/components/ui/scroll-area';
import {
  Send, Bot, User, FileText, Loader2, AlertCircle, Upload, ChevronDown, ChevronUp,
} from 'lucide-react';

// ── ERA doc-chat source shape (from era-server/doc_chat_route.py) ─────────────
interface EraSource {
  id:          number;
  doc_type:    string;    // 'annual_report' | 'concall' | 'corp_ann'
  label:       string;    // e.g. "Annual Report FY2025"
  fiscal_year?: number;
  doc_date?:   string;
  chunk_idx:   number;
  score:       number;    // cosine similarity 0–1
  excerpt:     string;    // exact chunk text
  url?:        string;    // NSE filing URL (may be null for user uploads)
  page?:       number;    // page number parsed from chunk text
  pool?:       'user' | 'auto';  // 'user' = uploaded/URL ingested, 'auto' = NSE indexed
}

interface EraDocChatResponse {
  symbol:    string;
  question:  string;
  answer:    string;
  sources:   EraSource[];
  has_docs:  boolean;
  tokens?:   { embed: number; input: number; output: number; total: number };
  cost_usd?: number;
  latency_ms?: number;
  model?:    string;
  error?:    string;
}

interface UIMessage {
  id:       string;
  role:     'user' | 'assistant';
  content:  string;
  sources?: EraSource[];
  cost_usd?: number;
  latency_ms?: number;
  loading?: boolean;
}

// ── 4 starter queries ─────────────────────────────────────────────────────────
const STARTER_QUERIES = [
  "What revenue and margin guidance did management give?",
  "Did auditors issue any qualifications or emphasis-of-matter notes?",
  "What did the CEO say about growth outlook and key risks?",
  "Are there any significant related-party transactions to flag?",
];

// ── Doc-type badge config ─────────────────────────────────────────────────────
const DOC_BADGE: Record<string, { label: string; colour: string }> = {
  annual_report: { label: 'Annual Report', colour: 'bg-purple-100 text-purple-700' },
  concall:       { label: 'Con-call',      colour: 'bg-blue-100 text-blue-700'   },
  corp_ann:      { label: 'Corp Ann',      colour: 'bg-amber-100 text-amber-700' },
  other:         { label: 'Document',      colour: 'bg-gray-100 text-gray-600'   },
};

function docBadge(docType: string) {
  return DOC_BADGE[docType] ?? DOC_BADGE.other;
}

// ── Props ─────────────────────────────────────────────────────────────────────
interface ChatTabProps {
  symbol:          string;
  companyName?:    string;
  hasIndexedDocs?: boolean;   // false = nothing in era_docs.duckdb for this symbol
  autoIngesting?:  boolean;
  ingestStatus?:   string;
  onFetchDocs?:    () => void;
}

// ─────────────────────────────────────────────────────────────────────────────
export function ChatTab({
  symbol,
  companyName,
  hasIndexedDocs = true,
  autoIngesting  = false,
  ingestStatus   = '',
  onFetchDocs,
}: ChatTabProps) {
  const [messages,        setMessages]        = useState<UIMessage[]>([]);
  const [input,           setInput]           = useState('');
  const [isLoading,       setIsLoading]       = useState(false);
  const [eraHasDocs,      setEraHasDocs]      = useState<boolean | null>(null);
  // Tracks which source cards are expanded: key = `${messageId}-${sourceId}`
  const [expandedSources, setExpandedSources] = useState<Set<string>>(new Set());
  const bottomRef = useRef<HTMLDivElement>(null);
  const inputRef  = useRef<HTMLInputElement>(null);

  const toggleSource = useCallback((key: string) => {
    setExpandedSources(prev => {
      const next = new Set(prev);
      next.has(key) ? next.delete(key) : next.add(key);
      return next;
    });
  }, []);

  // Auto-scroll on new messages
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages]);

  // Reset state + check ERA doc status when symbol changes
  useEffect(() => {
    setMessages([]);
    setInput('');
    setEraHasDocs(null);

    if (!symbol) return;

    // Check if ERA has indexed docs for this symbol
    fetch(`/api/era-doc-chat?symbol=${encodeURIComponent(symbol)}`)
      .then(r => r.json())
      .then((d: { has_docs?: boolean }) => setEraHasDocs(d.has_docs ?? false))
      .catch(() => setEraHasDocs(false));
  }, [symbol]);

  const sendMessage = useCallback(async (text?: string) => {
    const query = (text ?? input).trim();
    if (!query || isLoading) return;

    setInput('');
    const uid = `u-${Date.now()}`;
    const aid = `a-${Date.now()}`;
    const userMsg:    UIMessage = { id: uid, role: 'user',      content: query };
    const loadingMsg: UIMessage = { id: aid, role: 'assistant', content: '', loading: true };

    setMessages(prev => [...prev, userMsg, loadingMsg]);
    setIsLoading(true);

    try {
      const res = await fetch('/api/era-doc-chat', {
        method:  'POST',
        headers: { 'Content-Type': 'application/json' },
        body:    JSON.stringify({ symbol, question: query, top_k: 6 }),
      });

      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data: EraDocChatResponse = await res.json();

      if (data.error) throw new Error(data.error);

      // If the server told us no docs exist, update state
      if (data.has_docs === false) setEraHasDocs(false);

      setMessages(prev =>
        prev.map(m =>
          m.id === aid
            ? {
                ...m,
                content:    data.answer,
                sources:    data.sources ?? [],
                cost_usd:   data.cost_usd,
                latency_ms: data.latency_ms,
                loading:    false,
              }
            : m
        )
      );
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Unknown error';
      setMessages(prev =>
        prev.map(m =>
          m.id === aid
            ? { ...m, content: `⚠ Error: ${msg}. Please try again.`, loading: false }
            : m
        )
      );
    } finally {
      setIsLoading(false);
      inputRef.current?.focus();
    }
  }, [input, isLoading, symbol]);

  // ── Determine effective "has docs" state ────────────────────────────────────
  // Prefer the live ERA status check; fall back to the prop from the parent
  const effectiveHasDocs = eraHasDocs !== null ? eraHasDocs : hasIndexedDocs;

  // ── Render ──────────────────────────────────────────────────────────────────
  return (
    <div className="flex h-[70vh] flex-col rounded-xl border border-[#e1e4e8] bg-white shadow-sm overflow-hidden">

      {/* ── Header ── */}
      <div className="flex items-center gap-3 border-b border-[#e1e4e8] px-4 py-3 bg-white">
        <div className="flex h-8 w-8 items-center justify-center rounded-full bg-indigo-600">
          <Bot className="h-4 w-4 text-white" />
        </div>
        <div>
          <p className="text-sm font-semibold text-[#1a1f36]">
            {companyName ? `${companyName} Document Analyst` : 'Document Analyst'}
          </p>
          <p className="text-xs text-[#6e7891]">
            Grounded answers — every claim cites the exact source
          </p>
        </div>
        <div className="ml-auto flex items-center gap-2">
          {eraHasDocs === null && (
            <Loader2 className="h-3 w-3 animate-spin text-gray-400" />
          )}
          <Badge className="bg-emerald-50 text-emerald-700 border border-emerald-200 text-xs">
            <span className="mr-1 inline-block h-1.5 w-1.5 rounded-full bg-emerald-500" />
            RAG · Claude Haiku
          </Badge>
        </div>
      </div>

      {/* ── Message area ── */}
      <ScrollArea className="flex-1 px-4 py-3">
        {messages.length === 0 ? (
          /* ── Empty state ── */
          <div className="flex flex-col items-center justify-center h-full py-10 text-center gap-3">
            {autoIngesting ? (
              <div className="w-full max-w-sm rounded-xl border border-indigo-200 bg-indigo-50 px-5 py-5 text-left">
                <div className="flex items-center gap-2 mb-2">
                  <Loader2 className="h-4 w-4 animate-spin text-indigo-600 flex-shrink-0" />
                  <p className="text-sm font-semibold text-indigo-800">
                    Indexing documents from NSE…
                  </p>
                </div>
                <p className="text-xs text-indigo-700 mb-1 pl-6">
                  {ingestStatus || 'Connecting to NSE India…'}
                </p>
                <p className="text-xs text-indigo-400 mt-3 pl-6">
                  Annual reports can take 1–3 min. Chat unlocks automatically.
                </p>
              </div>
            ) : !effectiveHasDocs ? (
              /* ── No ERA docs indexed ── */
              <div className="w-full max-w-sm rounded-xl border border-amber-200 bg-amber-50 px-5 py-4 text-left">
                <div className="flex items-start gap-2 mb-1">
                  <AlertCircle className="h-4 w-4 text-amber-600 mt-0.5 flex-shrink-0" />
                  <p className="text-sm font-semibold text-amber-800">
                    No documents indexed for {companyName ?? symbol}
                  </p>
                </div>
                <p className="text-xs text-amber-700 mb-3 pl-6">
                  Run the ingest pipeline for {symbol} first:
                </p>
                <pre className="text-xs bg-amber-100 text-amber-900 rounded-lg px-3 py-2 font-mono mb-3 overflow-x-auto">
                  python3 ingest_company.py {symbol}
                </pre>
                {onFetchDocs && (
                  <button
                    onClick={onFetchDocs}
                    className="rounded-lg bg-amber-600 px-4 py-2 text-xs font-semibold text-white hover:bg-amber-700 transition-colors"
                  >
                    Fetch &amp; Index Documents →
                  </button>
                )}
              </div>
            ) : (
              <>
                <p className="text-sm text-[#6e7891]">
                  Ask anything about{' '}
                  <strong className="text-[#1a1f36]">{companyName ?? symbol}</strong>'s
                  annual reports, concalls, and corporate announcements.
                </p>
                <p className="text-xs text-[#9ca3af]">
                  All answers are grounded in indexed documents — hallucination-free.
                </p>
              </>
            )}
          </div>
        ) : (
          /* ── Conversation ── */
          <div className="space-y-4">
            {messages.map(msg => (
              <div
                key={msg.id}
                className={`flex gap-2.5 ${msg.role === 'user' ? 'justify-end' : 'justify-start'}`}
              >
                {msg.role === 'assistant' && (
                  <div className="mt-1 flex h-6 w-6 flex-shrink-0 items-center justify-center rounded-full bg-indigo-600">
                    <Bot className="h-3 w-3 text-white" />
                  </div>
                )}

                <div className={`max-w-[82%] flex flex-col gap-1.5 ${msg.role === 'user' ? 'items-end' : 'items-start'}`}>

                  {/* Bubble */}
                  <div className={`rounded-2xl px-4 py-3 text-sm leading-relaxed ${
                    msg.role === 'user'
                      ? 'bg-indigo-600 text-white rounded-tr-sm'
                      : 'bg-[#f0f2f5] text-[#1a1f36] rounded-tl-sm'
                  }`}>
                    {msg.loading ? (
                      <div className="flex items-center gap-2">
                        <Loader2 className="h-4 w-4 animate-spin text-indigo-500" />
                        <span className="text-[#6e7891]">Searching indexed documents…</span>
                      </div>
                    ) : (
                      <div className="whitespace-pre-wrap">{msg.content}</div>
                    )}
                  </div>

                  {/* Cost + latency pill — only on assistant messages */}
                  {msg.role === 'assistant' && !msg.loading && msg.cost_usd !== undefined && (
                    <p className="text-[10px] text-[#9ca3af] px-1">
                      ${msg.cost_usd.toFixed(4)} · {msg.latency_ms}ms
                    </p>
                  )}

                  {/* ── Sources — always visible when present ── */}
                  {msg.role === 'assistant' && !msg.loading && msg.sources && msg.sources.length > 0 && (
                    <div className="w-full space-y-2 mt-0.5">
                      <p className="flex items-center gap-1 text-xs font-medium text-indigo-600 px-1">
                        <FileText className="h-3 w-3" />
                        {msg.sources.length} source{msg.sources.length > 1 ? 's' : ''} cited
                      </p>

                      {(() => {
                        const userSrcs = msg.sources.filter(s => s.pool === 'user');
                        const autoSrcs = msg.sources.filter(s => s.pool !== 'user');

                        // 1-line summary: first ~110 chars of excerpt
                        const oneLine = (text: string) =>
                          text.length > 110 ? text.slice(0, 110).trimEnd() + '…' : text;

                        // Expanded preview: first ~380 chars (≈4-5 lines)
                        const preview = (text: string) =>
                          text.length > 380 ? text.slice(0, 380).trimEnd() + '…' : text;

                        const renderCard = (src: EraSource, idx: number) => {
                          const badge      = docBadge(src.doc_type);
                          const isUser     = src.pool === 'user';
                          const expandKey  = `${msg.id}-${src.id}`;
                          const isExpanded = expandedSources.has(expandKey);
                          const pageRef    = src.page != null ? `p.${src.page}` : null;

                          return (
                            <Card
                              key={idx}
                              className={`shadow-sm ${isUser
                                ? 'border-emerald-300 bg-emerald-50/40'
                                : 'border-[#e1e4e8] bg-white'}`}
                            >
                              <CardContent className="px-3 py-2.5">

                                {/* ── Single compact row ── */}
                                <div className="flex items-center gap-2 min-w-0">

                                  {/* Source N badge / link */}
                                  {src.url ? (
                                    <a
                                      href={src.url}
                                      target="_blank"
                                      rel="noopener noreferrer"
                                      className="shrink-0 text-[11px] font-bold text-indigo-600 hover:underline"
                                    >
                                      S{src.id}
                                    </a>
                                  ) : (
                                    <span className="shrink-0 text-[11px] font-bold text-indigo-600">
                                      S{src.id}
                                    </span>
                                  )}

                                  {/* 1-line excerpt — fills available space */}
                                  <p className="flex-1 min-w-0 text-xs text-[#374151] truncate italic">
                                    &ldquo;{oneLine(src.excerpt)}&rdquo;
                                  </p>

                                  {/* Right-side meta: score + badges + expand toggle */}
                                  <div className="shrink-0 flex items-center gap-1.5">
                                    <span className="text-[10px] text-[#9ca3af]">
                                      {(src.score * 100).toFixed(0)}%
                                    </span>
                                    {isUser && (
                                      <span className="flex items-center gap-0.5 rounded-full bg-emerald-100 px-1.5 py-0.5 text-[10px] font-medium text-emerald-700">
                                        <Upload className="h-2.5 w-2.5" />
                                        Yours
                                      </span>
                                    )}
                                    <span className={`rounded-full px-1.5 py-0.5 text-[10px] ${badge.colour}`}>
                                      {badge.label}
                                    </span>
                                    {pageRef && (
                                      <span className="text-[10px] text-[#9ca3af] font-mono">{pageRef}</span>
                                    )}
                                    {/* Expand / collapse */}
                                    <button
                                      onClick={() => toggleSource(expandKey)}
                                      className="ml-0.5 rounded p-0.5 text-[#9ca3af] hover:text-indigo-600 hover:bg-indigo-50 transition-colors"
                                      title={isExpanded ? 'Collapse' : 'Expand'}
                                    >
                                      {isExpanded
                                        ? <ChevronUp   className="h-3.5 w-3.5" />
                                        : <ChevronDown className="h-3.5 w-3.5" />}
                                    </button>
                                  </div>
                                </div>

                                {/* ── Expanded excerpt (4-5 lines) ── */}
                                {isExpanded && (
                                  <div className={`mt-2 rounded-lg px-3 py-2 text-xs italic border leading-relaxed ${isUser
                                    ? 'text-emerald-900 bg-emerald-50 border-emerald-200'
                                    : 'text-[#374151] bg-[#f9fafb] border-[#e5e7eb]'}`}>
                                    <p className="mb-1.5">&ldquo;{preview(src.excerpt)}&rdquo;</p>
                                    <div className="flex items-center gap-3 text-[10px] not-italic text-[#9ca3af]">
                                      {src.fiscal_year && <span>FY{src.fiscal_year}</span>}
                                      {src.doc_date    && <span>{src.doc_date}</span>}
                                      <span>chunk #{src.chunk_idx}</span>
                                      {src.url && (
                                        <a
                                          href={src.url}
                                          target="_blank"
                                          rel="noopener noreferrer"
                                          className="ml-auto text-indigo-500 hover:underline"
                                        >
                                          Open source ↗
                                        </a>
                                      )}
                                    </div>
                                  </div>
                                )}

                              </CardContent>
                            </Card>
                          );
                        };

                        return (
                          <>
                            {userSrcs.length > 0 && (
                              <>
                                <p className="flex items-center gap-1 text-[10px] font-semibold text-emerald-700 px-1 pt-1">
                                  <Upload className="h-3 w-3" /> Your uploaded content
                                </p>
                                {userSrcs.map((src, i) => renderCard(src, i))}
                              </>
                            )}
                            {autoSrcs.length > 0 && (
                              <>
                                {userSrcs.length > 0 && (
                                  <p className="flex items-center gap-1 text-[10px] font-semibold text-indigo-600 px-1 pt-1">
                                    <FileText className="h-3 w-3" /> Auto-indexed filings
                                  </p>
                                )}
                                {autoSrcs.map((src, i) => renderCard(src, userSrcs.length + i))}
                              </>
                            )}
                          </>
                        );
                      })()}
                    </div>
                  )}
                </div>

                {msg.role === 'user' && (
                  <div className="mt-1 flex h-6 w-6 flex-shrink-0 items-center justify-center rounded-full bg-gray-200">
                    <User className="h-3 w-3 text-[#6e7891]" />
                  </div>
                )}
              </div>
            ))}
            <div ref={bottomRef} />
          </div>
        )}
      </ScrollArea>

      {/* ── Starter chips — shown only on empty state ── */}
      {messages.length === 0 && effectiveHasDocs && !autoIngesting && (
        <div className="px-4 pb-2 flex flex-wrap gap-2">
          {STARTER_QUERIES.map((q, i) => (
            <button
              key={i}
              onClick={() => sendMessage(q)}
              disabled={isLoading}
              className="rounded-full border border-[#e1e4e8] bg-[#f5f6f8] px-3 py-1.5 text-xs text-[#6e7891] hover:border-indigo-400 hover:text-indigo-600 transition-colors text-left disabled:opacity-50"
            >
              {q}
            </button>
          ))}
        </div>
      )}

      {/* ── Input ── */}
      <div className="border-t border-[#e1e4e8] px-4 py-3 bg-white">
        <div className="flex gap-2">
          <Input
            ref={inputRef}
            value={input}
            onChange={e => setInput(e.target.value)}
            onKeyDown={e => e.key === 'Enter' && !e.shiftKey && sendMessage()}
            placeholder={
              !effectiveHasDocs
                ? `Index ${symbol} documents first…`
                : `Ask about ${companyName ?? symbol} filings…`
            }
            disabled={isLoading || (!effectiveHasDocs && !autoIngesting)}
            className="bg-[#f5f6f8] border-[#e1e4e8] text-[#1a1f36] placeholder:text-[#9ca3af] flex-1"
          />
          <Button
            onClick={() => sendMessage()}
            disabled={isLoading || !input.trim() || (!effectiveHasDocs && !autoIngesting)}
            className="bg-indigo-600 hover:bg-indigo-700 text-white"
          >
            {isLoading
              ? <Loader2 className="h-4 w-4 animate-spin" />
              : <Send className="h-4 w-4" />}
          </Button>
        </div>
        <p className="mt-1.5 text-[10px] text-[#9ca3af]">
          Powered by OpenAI embeddings + Claude Haiku · ~$0.006 per query
        </p>
      </div>
    </div>
  );
}
