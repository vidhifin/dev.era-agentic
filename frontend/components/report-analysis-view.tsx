"use client";

import { useEffect, useRef, useState } from "react";
import { cn } from "@/lib/utils";
import { api, ApiError } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Markdown } from "@/components/markdown";
import { SymbolSearch } from "@/components/symbol-search";
import {
  ScrollText,
  Search,
  AlertTriangle,
  Target,
  CheckCircle2,
  XCircle,
  HelpCircle,
  FileQuestion,
  RefreshCw,
  MessageSquare,
  Upload,
  Link2,
  FileText,
  Send,
  Loader2,
} from "lucide-react";

// ── Response shapes ───────────────────────────────────────────────────────────
type Verdict = "MET" | "MISSED" | "UNMEASURED";

interface PromiseItem {
  metric: string;
  target_value?: string;
  actual_value?: string;
  promise_text?: string;
  actual_text?: string;
  verdict?: Verdict | string;
  reasoning?: string;
  time_horizon?: string;
  source_year?: number;
  delivery_year?: number;
}

interface PromiseSummary {
  total_promises: number;
  met: number;
  missed: number;
  unmeasured: number;
  measurable: number;
  delivery_rate_pct: number | null;
  label: string;
}

interface PromiseScoreResponse {
  symbol: string;
  promise_year: number;
  delivery_year: number;
  cached?: boolean;
  data_coverage?: Record<string, number>;
  summary: PromiseSummary;
  breakdown: PromiseItem[];
}

interface DocSource {
  id: number;
  doc_type: string;
  label: string;
  fiscal_year?: number | null;
  doc_date?: string | null;
  excerpt: string;
  url?: string | null;
  page?: number | null;
  score?: number;
}

interface DocChatResponse {
  symbol: string;
  question: string;
  answer: string;
  sources: DocSource[];
  has_docs: boolean;
}

interface DocStatus {
  symbol: string;
  has_docs: boolean;
  doc_count: number;
  chunk_count: number;
  db_exists: boolean;
}

const VERDICT_META: Record<string, { label: string; cls: string; Icon: typeof CheckCircle2 }> = {
  MET: { label: "Met", cls: "bg-green-500/10 text-green-500 border-green-500/20", Icon: CheckCircle2 },
  MISSED: { label: "Missed", cls: "bg-destructive/10 text-destructive border-destructive/20", Icon: XCircle },
  UNMEASURED: { label: "Unmeasured", cls: "bg-yellow-500/10 text-yellow-500 border-yellow-500/20", Icon: HelpCircle },
};

function verdictMeta(v?: string) {
  return VERDICT_META[(v || "UNMEASURED").toUpperCase()] ?? VERDICT_META.UNMEASURED;
}
function labelColor(label: string) {
  if (label === "Excellent") return "text-green-500";
  if (label === "Good") return "text-primary";
  if (label === "Below Expectations") return "text-destructive";
  return "text-muted-foreground";
}

const CURRENT_FY = 2025;

export function ReportAnalysisView() {
  // Shared ticker across both tabs.
  const [ticker, setTicker] = useState("");
  const didSeed = useRef(false);

  // ── Promise score state ──
  const [promiseYear, setPromiseYear] = useState(CURRENT_FY - 1);
  const [deliveryYear, setDeliveryYear] = useState(CURRENT_FY);
  const [force, setForce] = useState(false);
  const [isScoring, setIsScoring] = useState(false);
  const [scoreResult, setScoreResult] = useState<PromiseScoreResponse | null>(null);
  const [scoreErr, setScoreErr] = useState("");

  const runScore = async (sym?: string) => {
    const symbol = (sym ?? ticker).trim().toUpperCase();
    if (!symbol) return;
    setIsScoring(true);
    setScoreErr("");
    setScoreResult(null);
    try {
      const qs = `promise_year=${promiseYear}&delivery_year=${deliveryYear}${force ? "&force=true" : ""}`;
      const data = await api.get<PromiseScoreResponse>(
        `/promise-score/${encodeURIComponent(symbol)}?${qs}`
      );
      setScoreResult(data);
    } catch (e) {
      setScoreErr(
        e instanceof ApiError
          ? e.message || `Request failed (HTTP ${e.status}).`
          : e instanceof Error
          ? e.message
          : "Couldn't run the promise score right now — please try again."
      );
    } finally {
      setIsScoring(false);
    }
  };

  // Auto-seed ticker from ?ticker= and kick off a promise score once.
  useEffect(() => {
    if (didSeed.current) return;
    if (typeof window === "undefined") return;
    const t = new URLSearchParams(window.location.search).get("ticker");
    if (t) {
      didSeed.current = true;
      const sym = t.trim().toUpperCase();
      setTicker(sym);
      runScore(sym);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const summary = scoreResult?.summary;
  const rate = summary?.delivery_rate_pct;

  return (
    <div className="space-y-5 animate-fade-in">
      {/* Shared ticker input — type-to-search picker (consistent across the site) */}
      <div className="glass-card rounded-xl p-4 flex flex-wrap gap-3 items-end">
        <div className="space-y-1.5 flex-1 min-w-[200px]">
          <label className="text-xs font-semibold text-muted-foreground uppercase">NSE/BSE Ticker</label>
          {ticker && <p className="text-xs text-muted-foreground">Selected: <span className="font-semibold text-primary">{ticker}</span></p>}
          <SymbolSearch
            placeholder="Search NSE/BSE stock — e.g. RELIANCE, INFY, HDFC Bank…"
            clearOnSelect={false}
            onSelect={(sym) => setTicker(sym)}
          />
        </div>
      </div>

      <Tabs defaultValue="promise" className="w-full">
        <TabsList className="w-full flex">
          <TabsTrigger value="promise" className="flex items-center justify-center gap-1.5 flex-1">
            <Target className="h-4 w-4" /> Promise Score
          </TabsTrigger>
          <TabsTrigger value="docchat" className="flex items-center justify-center gap-1.5 flex-1">
            <MessageSquare className="h-4 w-4" /> Document Q&amp;A
          </TabsTrigger>
        </TabsList>

        {/* ───────────────── Promise Score ───────────────── */}
        <TabsContent value="promise" className="mt-5 space-y-6">
          <div className="glass-card rounded-xl p-5 flex flex-wrap gap-4 items-end">
            <div className="space-y-1.5">
              <label className="text-xs font-semibold text-muted-foreground uppercase">Promise FY</label>
              <Input
                type="number"
                value={promiseYear}
                onChange={(e) => setPromiseYear(Number(e.target.value))}
                className="w-28 bg-secondary/50"
              />
            </div>
            <div className="space-y-1.5">
              <label className="text-xs font-semibold text-muted-foreground uppercase">Delivery FY</label>
              <Input
                type="number"
                value={deliveryYear}
                onChange={(e) => setDeliveryYear(Number(e.target.value))}
                className="w-28 bg-secondary/50"
              />
            </div>
            <label className="flex items-center gap-2 text-sm text-muted-foreground select-none cursor-pointer pb-2">
              <input
                type="checkbox"
                checked={force}
                onChange={(e) => setForce(e.target.checked)}
                className="h-4 w-4 rounded border-border accent-primary"
              />
              Force refresh (ignore cache)
            </label>
            <Button
              onClick={() => runScore()}
              disabled={!ticker.trim() || isScoring}
              className="bg-primary hover:bg-primary/90 text-primary-foreground font-semibold px-6 ml-auto"
            >
              {isScoring ? (
                <span className="flex items-center gap-2">
                  <Loader2 className="h-4 w-4 animate-spin" /> Scoring…
                </span>
              ) : (
                <span className="flex items-center gap-2">
                  <Target className="h-4 w-4" /> Run Promise Score
                </span>
              )}
            </Button>
          </div>

          {scoreErr && (
            <div className="bg-destructive/10 text-destructive border border-destructive/20 rounded-xl p-4 flex items-center gap-3">
              <AlertTriangle className="h-5 w-5 flex-shrink-0" />
              <p className="text-sm font-medium">{scoreErr}</p>
            </div>
          )}

          {isScoring && !scoreResult && (
            <div className="glass-card rounded-xl p-5 sm:p-10 flex flex-col items-center justify-center gap-3 text-center">
              <Loader2 className="h-8 w-8 animate-spin text-primary" />
              <p className="text-sm text-muted-foreground">
                Extracting promises and scoring delivery — this can take a little while on a
                first (uncached) run.
              </p>
            </div>
          )}

          {!isScoring && !scoreResult && !scoreErr && (
            <div className="glass-card rounded-xl p-5 sm:p-10 flex flex-col items-center justify-center gap-3 text-center">
              <FileQuestion className="h-10 w-10 text-muted-foreground" />
              <p className="text-sm text-muted-foreground max-w-md">
                Enter an NSE/BSE ticker to see how the company performed against its own stated
                targets and guidance.
              </p>
            </div>
          )}

          {scoreResult && summary && (
            <div className="space-y-6 animate-fade-in-up">
              <div className="glass-card rounded-xl p-6 text-center space-y-2">
                <div className="text-xs uppercase tracking-wide text-muted-foreground">
                  {scoreResult.symbol} · FY{scoreResult.promise_year} promises vs FY
                  {scoreResult.delivery_year} delivery
                  {scoreResult.cached ? " · cached" : ""}
                </div>
                <div className="flex items-end justify-center gap-3">
                  <span className="text-5xl font-bold">{rate != null ? `${rate}%` : "—"}</span>
                  <span className="text-sm text-muted-foreground mb-2">delivery rate</span>
                </div>
                <div className={cn("text-lg font-semibold", labelColor(summary.label))}>
                  {summary.label}
                </div>
              </div>

              <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
                {[
                  { k: "Promises", v: summary.total_promises, cls: "text-foreground" },
                  { k: "Met", v: summary.met, cls: "text-green-500" },
                  { k: "Missed", v: summary.missed, cls: "text-destructive" },
                  { k: "Unmeasured", v: summary.unmeasured, cls: "text-yellow-500" },
                ].map((tile) => (
                  <div key={tile.k} className="glass-card rounded-xl p-4 text-center">
                    <div className={cn("text-3xl font-bold", tile.cls)}>{tile.v}</div>
                    <div className="text-xs uppercase tracking-wide text-muted-foreground mt-1">
                      {tile.k}
                    </div>
                  </div>
                ))}
              </div>

              {/* Simple mode: condensed plain-English read of each promise. */}
              <div className="space-y-3 simple-only">
                <h3 className="text-lg font-semibold flex items-center gap-2">
                  <Target className="h-5 w-5 text-primary" /> What they promised — and whether it happened
                </h3>
                {scoreResult.breakdown.length === 0 && (
                  <div className="glass-card rounded-xl p-6 text-sm text-muted-foreground">
                    No individual promises were extracted for this period.
                  </div>
                )}
                {scoreResult.breakdown.map((p, i) => {
                  const meta = verdictMeta(p.verdict);
                  const { Icon } = meta;
                  return (
                    <div key={i} className="glass-card rounded-xl p-4">
                      <div className="flex items-start justify-between gap-3">
                        <p className="text-sm font-medium">
                          {p.metric || "Promise"}
                          {p.time_horizon ? <span className="font-normal text-muted-foreground"> · {p.time_horizon}</span> : null}
                        </p>
                        <span className={cn("shrink-0 inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-semibold border", meta.cls)}>
                          <Icon className="h-3 w-3" />{meta.label}
                        </span>
                      </div>
                      {(p.target_value || p.promise_text || p.actual_value || p.actual_text) && (
                        <p className="mt-1.5 text-sm text-muted-foreground">
                          {(p.target_value || p.promise_text) ? <>Promised <span className="text-foreground/90">{p.target_value || p.promise_text}</span>. </> : null}
                          {(p.actual_value || p.actual_text) ? <>Actual: <span className="text-foreground/90">{p.actual_value || p.actual_text}</span>.</> : null}
                        </p>
                      )}
                      {p.reasoning && <p className="mt-1 text-sm text-foreground/80">{p.reasoning}</p>}
                    </div>
                  );
                })}
                <p className="text-xs text-muted-foreground">
                  Met = delivered on the promise · Missed = fell short · Unmeasured = the company didn&apos;t disclose a comparable number, so it can&apos;t be checked yet.
                </p>
              </div>

              <div className="space-y-4 pro-only">
                <h3 className="text-lg font-semibold flex items-center gap-2">
                  <Target className="h-5 w-5 text-primary" /> Promise Breakdown
                </h3>
                {scoreResult.breakdown.length === 0 && (
                  <div className="glass-card rounded-xl p-6 text-sm text-muted-foreground">
                    No individual promises were returned for this period.
                  </div>
                )}
                {scoreResult.breakdown.map((p, i) => {
                  const meta = verdictMeta(p.verdict);
                  const { Icon } = meta;
                  return (
                    <div key={i} className="glass-card rounded-xl p-5 space-y-3">
                      <div className="flex items-start justify-between gap-4">
                        <div className="min-w-0">
                          <h4 className="font-semibold truncate">{p.metric || "Promise"}</h4>
                          {p.time_horizon && (
                            <p className="text-xs text-muted-foreground mt-0.5">
                              Horizon: {p.time_horizon}
                            </p>
                          )}
                        </div>
                        <span
                          className={cn(
                            "shrink-0 inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs font-semibold border",
                            meta.cls
                          )}
                        >
                          <Icon className="h-3.5 w-3.5" />
                          {meta.label}
                        </span>
                      </div>
                      <div className="grid sm:grid-cols-2 gap-4">
                        <div className="rounded-lg border border-border/50 p-3 bg-secondary/20">
                          <div className="text-xs uppercase tracking-wide text-muted-foreground mb-1">Target</div>
                          <div className="text-sm font-medium">{p.target_value || "—"}</div>
                          {p.promise_text && (
                            <p className="text-xs text-muted-foreground mt-2 italic">“{p.promise_text}”</p>
                          )}
                        </div>
                        <div className="rounded-lg border border-border/50 p-3 bg-secondary/20">
                          <div className="text-xs uppercase tracking-wide text-muted-foreground mb-1">Actual</div>
                          <div className="text-sm font-medium">{p.actual_value || "—"}</div>
                          {p.actual_text && (
                            <p className="text-xs text-muted-foreground mt-2 italic">“{p.actual_text}”</p>
                          )}
                        </div>
                      </div>
                      {p.reasoning && (
                        <p className="text-sm text-muted-foreground border-t border-border/50 pt-3">
                          {p.reasoning}
                        </p>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </TabsContent>

        {/* ───────────────── Document Q&A ───────────────── */}
        <TabsContent value="docchat" className="mt-5">
          <DocumentQA ticker={ticker} />
        </TabsContent>
      </Tabs>
    </div>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
//  Document Q&A sub-view — RAG over era_docs.duckdb
// ─────────────────────────────────────────────────────────────────────────────
export function DocumentQA({ ticker }: { ticker: string }) {
  const [status, setStatus] = useState<DocStatus | null>(null);
  const [question, setQuestion] = useState("");
  const [asking, setAsking] = useState(false);
  const [answer, setAnswer] = useState<DocChatResponse | null>(null);
  const [err, setErr] = useState("");

  // Upload / ingest
  const [uploading, setUploading] = useState(false);
  const [uploadMsg, setUploadMsg] = useState("");
  const [docType, setDocType] = useState("annual_report");
  const fileRef = useRef<HTMLInputElement>(null);
  const [url, setUrl] = useState("");
  const [ingesting, setIngesting] = useState(false);

  // Only admins may add documents (upload / ingest URL). The server enforces
  // this too (403) — this just hides the controls for customers.
  const [isAdmin, setIsAdmin] = useState(false);
  useEffect(() => {
    let alive = true;
    api.get<{ is_admin?: boolean }>("/api/auth/me")
      .then((u) => { if (alive) setIsAdmin(!!u?.is_admin); })
      .catch(() => { if (alive) setIsAdmin(false); });
    return () => { alive = false; };
  }, []);

  // Indexed document listing (shown on demand).
  const [docs, setDocs] = useState<any[]>([]);
  const [showDocs, setShowDocs] = useState(false);

  const sym = ticker.trim().toUpperCase();

  const loadStatus = async (s: string) => {
    if (!s) {
      setStatus(null);
      return;
    }
    try {
      setStatus(await api.get<DocStatus>(`/api/doc-chat/status?symbol=${encodeURIComponent(s)}`));
    } catch {
      setStatus(null);
    }
  };

  const loadDocs = async (s: string) => {
    if (!s) { setDocs([]); return; }
    try {
      const d = await api.get<{ documents?: any[] }>(`/api/doc-chat/documents?symbol=${encodeURIComponent(s)}`);
      setDocs(Array.isArray(d?.documents) ? d.documents : []);
    } catch { setDocs([]); }
  };

  useEffect(() => {
    loadStatus(sym);
    loadDocs(sym);
    setAnswer(null);
    setErr("");
  }, [sym]);

  const ask = async () => {
    const q = question.trim();
    if (!q || !sym) return;
    setAsking(true);
    setErr("");
    setAnswer(null);
    try {
      const data = await api.post<DocChatResponse>("/api/doc-chat", { symbol: sym, question: q });
      setAnswer(data);
    } catch (e) {
      setErr(
        e instanceof ApiError
          ? e.message
          : "Couldn't answer that right now — please try again."
      );
    } finally {
      setAsking(false);
    }
  };

  const onUpload = async () => {
    const f = fileRef.current?.files?.[0];
    if (!f || !sym) return;
    setUploading(true);
    setUploadMsg("");
    try {
      const form = new FormData();
      form.append("symbol", sym);
      form.append("doc_type", docType);
      form.append("file", f);
      const r = await api.postForm<{ chunks: number; label: string }>("/api/doc-chat/upload", form);
      setUploadMsg(`Indexed “${r.label}” — ${r.chunks} chunks added.`);
      if (fileRef.current) fileRef.current.value = "";
      loadStatus(sym);
    } catch (e) {
      setUploadMsg(e instanceof ApiError ? `Upload failed: ${e.message}` : "Upload failed — please try again.");
    } finally {
      setUploading(false);
    }
  };

  const onIngestUrl = async () => {
    const u = url.trim();
    if (!u || !sym) return;
    setIngesting(true);
    setUploadMsg("");
    try {
      const r = await api.post<{ chunks?: number; label?: string }>("/api/doc-chat/ingest-url", {
        symbol: sym,
        url: u,
        // User-pasted media URLs are user-provided content — tag them as such so
        // they don't masquerade as official scraped concalls (which sort/retrieve
        // with higher trust). Genuine concalls come from the auto-scrape pipeline.
        doc_type: "user_upload",
      });
      setUploadMsg(`Ingested “${r.label || u}”${r.chunks ? ` — ${r.chunks} chunks added.` : "."}`);
      setUrl("");
      loadStatus(sym);
    } catch (e) {
      setUploadMsg(e instanceof ApiError ? `Ingest failed: ${e.message}` : "Ingest failed — please try again.");
    } finally {
      setIngesting(false);
    }
  };

  if (!sym) {
    return (
      <div className="glass-card rounded-xl p-5 sm:p-10 flex flex-col items-center justify-center gap-3 text-center">
        <FileText className="h-10 w-10 text-muted-foreground" />
        <p className="text-sm text-muted-foreground max-w-md">
          Enter an NSE/BSE ticker above to chat with that company&rsquo;s annual reports, concall
          transcripts and filings.
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* ── DOCUMENTS section ───────────────────────────────────────────────── */}
      <section className="space-y-3">
        <div className="glass-card rounded-xl p-4 flex items-center justify-between gap-3 flex-wrap">
          <div className="flex items-center gap-2 text-sm">
            <FileText className="h-4 w-4 text-primary" />
            {status?.has_docs ? (
              <span>
                <span className="font-semibold">{sym}</span> · {status.doc_count} document
                {status.doc_count === 1 ? "" : "s"} indexed ({status.chunk_count} chunks)
              </span>
            ) : (
              <span className="text-muted-foreground">
                No documents indexed for <span className="font-semibold text-foreground">{sym}</span> yet.
              </span>
            )}
          </div>
          <div className="flex items-center gap-2">
            {docs.length > 0 && (
              <button
                onClick={() => setShowDocs((v) => !v)}
                className="text-xs font-medium rounded-lg border border-border/60 px-3 py-1.5 hover:bg-secondary/40"
              >
                {showDocs ? "Hide documents" : `View documents (${docs.length})`}
              </button>
            )}
            <button onClick={() => { loadStatus(sym); loadDocs(sym); }} className="text-muted-foreground hover:text-foreground" title="Refresh">
              <RefreshCw className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* Document listing (on demand) */}
        {showDocs && docs.length > 0 && (
          <div className="glass-card rounded-xl divide-y divide-border/40">
            {docs.map((d, i) => (
              <div key={d.doc_id || i} className="flex items-center justify-between gap-3 px-4 py-2.5 text-sm">
                <div className="min-w-0">
                  <p className="font-medium truncate">{d.label || d.filename || d.doc_id}</p>
                  <p className="text-[11px] text-muted-foreground">
                    {(d.doc_type || "doc").replace(/_/g, " ")}
                    {d.fiscal_year ? ` · FY${d.fiscal_year}` : ""}
                    {d.pages ? ` · ${d.pages}p` : ""}
                    {d.chunks ? ` · ${d.chunks} chunks` : ""}
                  </p>
                </div>
                {d.url && (
                  <a href={d.url} target="_blank" rel="noopener noreferrer" className="text-primary hover:underline text-xs shrink-0 flex items-center gap-1">
                    open <Link2 className="h-3 w-3" />
                  </a>
                )}
              </div>
            ))}
          </div>
        )}
      </section>

      {/* ── Q&A section ─────────────────────────────────────────────────────── */}
      <section className="space-y-3">
        <h4 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground flex items-center gap-2">
          <MessageSquare className="h-4 w-4" /> Ask the documents
        </h4>
      {/* Ask box */}
      <div className="glass-card rounded-xl p-4 space-y-3">
        <div className="flex gap-2">
          <Input
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && ask()}
            placeholder={`Ask about ${sym}'s filings — e.g. "What did management say about margins?"`}
            className="bg-secondary/50"
            disabled={!status?.has_docs}
          />
          <Button onClick={ask} disabled={asking || !question.trim() || !status?.has_docs}>
            {asking ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />}
          </Button>
        </div>
        {!status?.has_docs && (
          <p className="text-xs text-muted-foreground">
            Q&amp;A unlocks once at least one document is indexed for this company.
          </p>
        )}
      </div>

      {err && (
        <div className="bg-destructive/10 text-destructive border border-destructive/20 rounded-xl p-4 flex items-center gap-3">
          <AlertTriangle className="h-5 w-5 flex-shrink-0" />
          <p className="text-sm font-medium">{err}</p>
        </div>
      )}

      {asking && !answer && (
        <div className="glass-card rounded-xl p-8 flex items-center justify-center">
          <Loader2 className="h-6 w-6 animate-spin text-primary" />
        </div>
      )}

      {answer && (
        <div className="space-y-4 animate-fade-in-up">
          <div className="glass-card rounded-xl p-5">
            <Markdown>{answer.answer}</Markdown>
          </div>
          {answer.sources?.length > 0 && (
            <div className="space-y-2">
              <h4 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                Sources ({answer.sources.length})
              </h4>
              {answer.sources.map((s) => (
                <div key={s.id} className="glass-card rounded-lg p-3 text-xs space-y-1">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-semibold">
                      [{s.id}] {s.label}
                      {s.fiscal_year ? ` · FY${s.fiscal_year}` : ""}
                      {s.page ? ` · p.${s.page}` : ""}
                    </span>
                    {s.url && (
                      <a
                        href={s.url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="text-primary hover:underline shrink-0"
                      >
                        filing ↗
                      </a>
                    )}
                  </div>
                  {s.excerpt && (
                    <details className="group">
                      <summary className="cursor-pointer select-none text-[11px] text-muted-foreground/80 hover:text-foreground list-none flex items-center gap-1">
                        <span className="transition-transform group-open:rotate-90">▸</span> View source excerpt
                      </summary>
                      <p className="mt-1.5 max-h-40 overflow-y-auto rounded-md bg-secondary/30 p-2 font-mono text-[10px] leading-relaxed text-muted-foreground/90 break-words whitespace-pre-wrap">
                        {s.excerpt}
                      </p>
                    </details>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      )}
      </section>

      {/* ── MANAGE DOCUMENTS section — admin-only (server also enforces with 403) ── */}
      {isAdmin && (
      <section className="space-y-3">
        <h4 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground flex items-center gap-2">
          <Upload className="h-4 w-4" /> Manage documents
        </h4>
      <div className="grid md:grid-cols-2 gap-4">
        <div className="glass-card rounded-xl p-4 space-y-3">
          <h4 className="text-sm font-semibold flex items-center gap-2">
            <Upload className="h-4 w-4 text-primary" /> Upload a document
          </h4>
          <select
            value={docType}
            onChange={(e) => setDocType(e.target.value)}
            className="w-full rounded-lg border border-border/60 bg-secondary/50 px-3 py-2 text-sm"
          >
            <option value="annual_report">Annual Report</option>
            <option value="concall">Concall Transcript</option>
            <option value="investor_presentation">Investor Presentation</option>
            <option value="user_upload">Other</option>
          </select>
          <input
            ref={fileRef}
            type="file"
            accept=".pdf,.mp3,.mp4,.m4a,.wav,.webm,.ogg"
            className="w-full text-xs file:mr-3 file:rounded-md file:border-0 file:bg-primary/10 file:px-3 file:py-1.5 file:text-primary file:font-medium"
          />
          <Button onClick={onUpload} disabled={uploading} className="w-full" variant="secondary">
            {uploading ? (
              <span className="flex items-center gap-2"><Loader2 className="h-4 w-4 animate-spin" /> Indexing…</span>
            ) : (
              "Upload & Index"
            )}
          </Button>
          <p className="text-[11px] text-muted-foreground">PDF, or audio/video (transcribed). Large files take longer.</p>
        </div>

        <div className="glass-card rounded-xl p-4 space-y-3">
          <h4 className="text-sm font-semibold flex items-center gap-2">
            <Link2 className="h-4 w-4 text-primary" /> Ingest a URL
          </h4>
          <Input
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            placeholder="YouTube concall / media URL"
            className="bg-secondary/50"
          />
          <Button onClick={onIngestUrl} disabled={ingesting || !url.trim()} className="w-full" variant="secondary">
            {ingesting ? (
              <span className="flex items-center gap-2"><Loader2 className="h-4 w-4 animate-spin" /> Ingesting…</span>
            ) : (
              "Ingest & Index"
            )}
          </Button>
          <p className="text-[11px] text-muted-foreground">YouTube uses a free transcript API; other URLs are downloaded and transcribed.</p>
        </div>
      </div>
      {uploadMsg && (
        <div className="glass-card rounded-xl p-3 text-sm text-muted-foreground">{uploadMsg}</div>
      )}
      </section>
      )}
    </div>
  );
}
