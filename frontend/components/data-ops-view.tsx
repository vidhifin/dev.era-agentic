"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api, withStepUp } from "@/lib/api";
import { cn } from "@/lib/utils";
import { RefreshCw, Database, X, Play, Ban } from "lucide-react";

interface Run {
  id: string;
  job_type: string;
  label: string;
  status: string;
  trigger: string | null;
  host: string | null;
  env: string | null;
  triggered_by_email: string | null;
  params: Record<string, any> | null;
  result: Record<string, any> | null;
  symbols_count: number | null;
  rows_fetched: number | null;
  rows_affected: number | null;
  s3_uploaded: boolean | null;
  s3_path: string | null;
  changelog_path: string | null;
  error: string | null;
  exit_code: number | null;
  queued_at: string | null;
  started_at: string | null;
  finished_at: string | null;
}

interface Section {
  key: string;
  label: string;
  description: string;
  schedule: string | null;
  needs_write_lock: boolean;
  last_run: Run | null;
}

interface RunDetail extends Run {
  log_excerpt: string | null;
  log_path: string | null;
}

// Short "what was this run for" summary from the trigger params (company/symbols,
// or scope/sector/exchange/db) — shown in the list row + detail so a run is
// identifiable without opening the log.
function targetSummary(p: Record<string, any> | null | undefined): string {
  if (!p) return "";
  const syms = p.symbols;
  if (Array.isArray(syms) && syms.length) {
    return syms.length <= 4 ? syms.join(", ") : `${syms.slice(0, 4).join(", ")} +${syms.length - 4} more`;
  }
  const bits: string[] = [];
  if (p.scope && p.scope !== "company") bits.push(`scope: ${p.scope}`);
  if (p.exchange) bits.push(String(p.exchange));
  if (p.sector) bits.push(String(p.sector));
  if (p.db) bits.push(`db: ${p.db}`);
  if (p.date_from || p.date_to) bits.push(`${p.date_from || "…"}→${p.date_to || "…"}`);
  return bits.join(" · ");
}

// Friendly labels for the per-run result keys (the job's --result-json).
const RESULT_LABELS: Record<string, string> = {
  rows_fetched: "Rows fetched", rows_affected: "Rows affected",
  docs_ok: "Docs ingested", docs_failed: "Docs failed", docs_skipped: "Docs skipped (already had)",
  embed_cost: "Embedding cost ($)", companies_ok: "Companies updated",
  companies_none: "Companies with no data", symbols_scraped: "Symbols scraped",
  symbols_requested: "Symbols requested", newest_date: "Newest date",
  target: "Targeted", eligible: "Eligible", done: "Completed", pending: "Pending",
  merge_mode: "Merge mode", size_bytes: "Size (bytes)", s3_key: "S3 key", sha256: "SHA-256",
};
const RESULT_HIDE = new Set(["run_id", "diff", "symbols", "ok", "action", "companies", "companies_capped"]);

const COMPANY_STATUS_STYLE: Record<string, string> = {
  ok: "text-green-500", failed: "text-destructive", none: "text-muted-foreground",
  skipped: "text-muted-foreground",
};

function resultEntries(result: Record<string, any> | null | undefined): [string, string][] {
  if (!result) return [];
  return Object.entries(result)
    .filter(([k, v]) => !RESULT_HIDE.has(k) && v !== null && v !== undefined && v !== "")
    .map(([k, v]) => [RESULT_LABELS[k] || k, typeof v === "number" ? v.toLocaleString() : String(v)]);
}

interface JobSpec {
  key: string;
  label: string;
  needs_write_lock: boolean;
  supports_symbols: boolean;
  supports_date_range: boolean;
  supports_merge_mode: boolean;
  supports_scope?: boolean;     // doc_ingest: company | sector | all
}

const STATUS_STYLE: Record<string, string> = {
  success: "bg-green-500/10 text-green-500",
  failed: "bg-destructive/10 text-destructive",
  running: "bg-blue-500/10 text-blue-400",
  queued: "bg-muted text-muted-foreground",
  cancelled: "bg-muted text-muted-foreground",
  needs_review: "bg-yellow-500/10 text-yellow-500",
  applied: "bg-green-500/10 text-green-500",
};

function fmtTs(s: string | null) {
  if (!s) return "—";
  try { return new Date(s).toLocaleString(); } catch { return s; }
}

function StatusPill({ status }: { status: string }) {
  return (
    <span className={cn("text-[10px] font-bold uppercase px-2 py-1 rounded-full",
      STATUS_STYLE[status] || "bg-secondary text-foreground")}>
      {status === "running" && <RefreshCw className="inline h-3 w-3 mr-1 animate-spin" />}
      {status}
    </span>
  );
}

function EnvBadge({ env }: { env: string | null }) {
  if (!env) return <span className="text-muted-foreground">—</span>;
  return (
    <span className={cn("text-[10px] font-bold uppercase px-2 py-0.5 rounded",
      env === "prod" ? "bg-red-500/10 text-red-400" : "bg-blue-500/10 text-blue-400")}>
      {env}
    </span>
  );
}

export function DataOpsView() {
  const [sections, setSections] = useState<Section[]>([]);
  const [runs, setRuns] = useState<Run[]>([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState<string | null>(null);

  const [jobType, setJobType] = useState("");
  const [status, setStatus] = useState("");
  const [trigger, setTrigger] = useState("");
  const [env, setEnv] = useState("");

  const [detail, setDetail] = useState<RunDetail | null>(null);
  const [log, setLog] = useState<string>("");
  const [detailLoading, setDetailLoading] = useState(false);

  // Trigger panel
  const [triggerJob, setTriggerJob] = useState("");
  const [confirmProd, setConfirmProd] = useState(false);
  const [triggering, setTriggering] = useState(false);
  const [triggerMsg, setTriggerMsg] = useState<string | null>(null);
  const [rowBusy, setRowBusy] = useState<string | null>(null);

  // Conditional inputs (Phase 3) — driven by each job's supports_* flags
  const [specs, setSpecs] = useState<Record<string, JobSpec>>({});
  const [allSymbols, setAllSymbols] = useState<{ symbol: string; name?: string }[]>([]);
  const [symQuery, setSymQuery] = useState("");
  const [selectedSyms, setSelectedSyms] = useState<string[]>([]);
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [mergeMode, setMergeMode] = useState("coalesce");
  // doc_ingest scoping
  const [scope, setScope] = useState("company");      // company | sector | all
  const [docSector, setDocSector] = useState("");
  const [sectors, setSectors] = useState<string[]>([]);

  const load = useCallback(async (showSpinner = true) => {
    if (showSpinner) setLoading(true);
    setErr(null);
    try {
      const qs = new URLSearchParams();
      if (jobType) qs.set("job_type", jobType);
      if (status) qs.set("status", status);
      if (trigger) qs.set("trigger", trigger);
      if (env) qs.set("env", env);
      const [sec, r] = await Promise.all([
        api.get<{ sections: Section[] }>("/api/admin/data/sections"),
        api.get<{ items: Run[] }>(`/api/admin/data/runs?${qs.toString()}`),
      ]);
      setSections(sec.sections || []);
      setRuns(r.items || []);
    } catch (e: any) {
      setErr(e?.message || "Failed to load data-ops history");
    } finally {
      setLoading(false);
    }
  }, [jobType, status, trigger, env]);

  useEffect(() => { load(); }, [load]);

  // Auto-refresh every 10s (no spinner) so running jobs update live.
  useEffect(() => {
    const t = setInterval(() => load(false), 10_000);
    return () => clearInterval(t);
  }, [load]);

  // Job specs (supports_* flags) — fetched once; drive which inputs to show.
  useEffect(() => {
    api.get<{ job_types: JobSpec[] }>("/api/admin/data/job-types")
      .then((r) => {
        const m: Record<string, JobSpec> = {};
        (r.job_types || []).forEach((s) => { m[s.key] = s; });
        setSpecs(m);
      }).catch(() => {});
  }, []);

  const selSpec = specs[triggerJob];

  // Lazy-load the symbol universe the first time a symbol-aware job is picked.
  useEffect(() => {
    if (selSpec?.supports_symbols && allSymbols.length === 0) {
      api.get<any>("/api/symbols").then((r) => {
        const arr = Array.isArray(r) ? r : (r.symbols || r.items || []);
        setAllSymbols(arr.map((x: any) =>
          typeof x === "string" ? { symbol: x } : { symbol: x.symbol, name: x.company_name || x.name }));
      }).catch(() => {});
    }
  }, [selSpec, allSymbols.length]);

  // Lazy-load sector list the first time a scope-aware job is picked.
  useEffect(() => {
    if (selSpec?.supports_scope && sectors.length === 0) {
      api.get<any>("/api/sector-hub/sectors").then((r) => {
        const arr = Array.isArray(r) ? r : (r.sectors || r.items || []);
        setSectors(arr.map((x: any) => (typeof x === "string" ? x : x.sector || x.name)).filter(Boolean));
      }).catch(() => {});
    }
  }, [selSpec, sectors.length]);

  const symMatches = symQuery.trim().length >= 1
    ? allSymbols.filter((s) =>
        s.symbol.toLowerCase().includes(symQuery.toLowerCase()) ||
        (s.name || "").toLowerCase().includes(symQuery.toLowerCase()))
        .filter((s) => !selectedSyms.includes(s.symbol)).slice(0, 8)
    : [];

  const selectedSection = sections.find((s) => s.key === triggerJob);
  const needsWrite = !!selectedSection?.needs_write_lock;

  const runJob = async () => {
    if (!triggerJob) return;
    setTriggering(true); setTriggerMsg(null); setErr(null);
    try {
      const body: Record<string, any> = { job_type: triggerJob, confirm_prod_write: confirmProd };
      if (selSpec?.supports_symbols && selectedSyms.length) body.symbols = selectedSyms;
      if (selSpec?.supports_date_range) {
        if (dateFrom) body.date_from = dateFrom;
        if (dateTo) body.date_to = dateTo;
      }
      if (selSpec?.supports_merge_mode) body.merge_mode = mergeMode;
      if (selSpec?.supports_scope) {
        body.scope = scope;
        if (scope === "sector" && docSector) body.sector = docSector;
      }
      const r = await api.post<{ id: string; status: string; env: string; queue_depth: number }>(
        "/api/admin/data/run", body);
      setTriggerMsg(`Queued ${selectedSection?.label || triggerJob} on ${r.env} (queue depth ${r.queue_depth})`
        + (body.symbols ? ` for ${body.symbols.length} symbols` : "") + ".");
      setConfirmProd(false); setSelectedSyms([]); setSymQuery("");
      await load(false);
    } catch (e: any) {
      setErr(e?.message || "Failed to queue job");
    } finally {
      setTriggering(false);
    }
  };

  const cancelRun = async (id: string) => {
    setRowBusy(id); setErr(null);
    try {
      await api.post(`/api/admin/data/runs/${id}/cancel`, {});
      await load(false);
    } catch (e: any) {
      setErr(e?.message || "Cancel failed");
    } finally {
      setRowBusy(null);
    }
  };

  const reviewFile = useRef<HTMLInputElement | null>(null);
  const reviewFileRun = useRef<string | null>(null);

  const applyReview = async (id: string) => {
    try {
      await withStepUp((init) => api.post(`/api/admin/data/runs/${id}/apply`, {}, init));
      setDetail(null); setLog(""); await load(false);
    } catch (e: any) { setErr(e?.message || "Apply failed"); }
  };

  const exportReview = (id: string) => {
    if (typeof window !== "undefined") window.open(`/api/admin/data/runs/${id}/review.csv`, "_blank");
  };
  const pickReviewFile = (id: string) => { reviewFileRun.current = id; reviewFile.current?.click(); };
  const onReviewFileChosen = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0]; const id = reviewFileRun.current; e.target.value = "";
    if (!f || !id) return;
    try {
      const fd = new FormData(); fd.append("file", f);
      await withStepUp((init) => api.postForm(`/api/admin/data/runs/${id}/review-apply`, fd, init));
      setDetail(null); setLog(""); await load(false);
    } catch (e: any) { setErr(e?.message || "Apply-from-file failed"); }
  };
  const rejectReview = async (id: string) => {
    try { await api.post(`/api/admin/data/runs/${id}/reject`, {}); setDetail(null); setLog(""); await load(false); }
    catch (e: any) { setErr(e?.message || "Reject failed"); }
  };

  const openRun = async (id: string) => {
    setDetailLoading(true); setLog(""); setDetail(null);
    try {
      const d = await api.get<RunDetail>(`/api/admin/data/runs/${id}`);
      setDetail(d);
      const l = await api.get<{ tail: string }>(`/api/admin/data/runs/${id}/log`);
      setLog(l.tail || "");
    } catch (e: any) {
      setErr(e?.message || "Failed to load run detail");
    } finally {
      setDetailLoading(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between gap-4 flex-wrap">
        <div className="flex items-center gap-3">
          <Database className="h-6 w-6 text-primary" />
          <div>
            <h1 className="text-xl font-bold">Data Operations</h1>
            <p className="text-sm text-muted-foreground">
              Every market-data fetch — cron or manual, dev or prod — with status, rows, S3 and errors.
            </p>
          </div>
        </div>
        <button
          onClick={() => load()}
          disabled={loading}
          className="inline-flex items-center gap-2 rounded-lg border border-border px-4 py-2 text-sm font-bold transition hover:bg-secondary/50 disabled:opacity-50"
        >
          <RefreshCw className={cn("h-4 w-4", loading && "animate-spin")} />
          Refresh
        </button>
      </div>

      {err && <div className="rounded-lg bg-destructive/10 text-destructive px-4 py-3 text-sm">{err}</div>}
      <input ref={reviewFile} type="file" accept=".csv" className="hidden" onChange={onReviewFileChosen} />

      {/* Sections overview — last run per job type */}
      <div>
        <h2 className="text-sm font-bold uppercase text-muted-foreground mb-2">Sections — last run</h2>
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
          {sections.map((sec) => (
            <div key={sec.key} className="rounded-xl border border-border bg-card p-4">
              <div className="flex items-center justify-between gap-2">
                <div className="font-semibold text-sm">{sec.label}</div>
                {sec.last_run
                  ? <StatusPill status={sec.last_run.status} />
                  : <span className="text-[10px] uppercase text-muted-foreground">never run</span>}
              </div>
              <div className="text-[11px] text-muted-foreground mt-1">
                {sec.schedule ? `cron: ${sec.schedule}` : "on-demand"}
              </div>
              {sec.last_run && (
                <button
                  onClick={() => openRun(sec.last_run!.id)}
                  className="text-[11px] text-primary hover:underline mt-2 block text-left"
                >
                  {fmtTs(sec.last_run.finished_at || sec.last_run.started_at || sec.last_run.queued_at)}
                  {" · "}{sec.last_run.trigger || "—"}
                  {sec.last_run.env ? ` · ${sec.last_run.env}` : ""}
                </button>
              )}
            </div>
          ))}
        </div>
      </div>

      {/* Trigger a job */}
      <div className="rounded-xl border border-border bg-card p-4">
        <h2 className="text-sm font-bold uppercase text-muted-foreground mb-3">Trigger a fetch</h2>
        <div className="flex flex-wrap items-end gap-3">
          <div>
            <label className="block text-[11px] uppercase text-muted-foreground mb-1">Job</label>
            <select
              value={triggerJob}
              onChange={(e) => { setTriggerJob(e.target.value); setConfirmProd(false); setTriggerMsg(null); }}
              className="rounded-lg border border-border bg-background px-3 py-2 text-sm min-w-56"
            >
              <option value="">Select a job…</option>
              {sections.map((s) => (
                <option key={s.key} value={s.key}>{s.label}{s.needs_write_lock ? " (writes DB)" : ""}</option>
              ))}
            </select>
          </div>
          {needsWrite && (
            <label className="flex items-center gap-2 text-xs text-yellow-500 pb-2">
              <input type="checkbox" checked={confirmProd} onChange={(e) => setConfirmProd(e.target.checked)} />
              I understand this writes the market DB (prod confirms required)
            </label>
          )}
          <button
            onClick={runJob}
            disabled={!triggerJob || triggering}
            className="inline-flex items-center gap-2 rounded-lg bg-primary px-4 py-2 text-sm font-bold text-primary-foreground transition hover:opacity-90 disabled:opacity-50"
          >
            <Play className={cn("h-4 w-4", triggering && "animate-pulse")} />
            {triggering ? "Queuing…" : "Run"}
          </button>
        </div>
        {/* Conditional inputs, driven by the job's supports_* flags */}
        {(selSpec?.supports_symbols || selSpec?.supports_date_range || selSpec?.supports_merge_mode || selSpec?.supports_scope) && (
          <div className="mt-3 flex flex-wrap items-start gap-4 border-t border-border/50 pt-3">
            {selSpec?.supports_scope && (
              <div>
                <label className="block text-[11px] uppercase text-muted-foreground mb-1">Scope</label>
                <select value={scope} onChange={(e) => setScope(e.target.value)}
                        className="rounded-lg border border-border bg-background px-3 py-2 text-sm">
                  <option value="company">Single / multiple companies</option>
                  <option value="sector">A sector (NSE only)</option>
                  <option value="all">All companies (bulk)</option>
                </select>
                {scope === "sector" && (
                  <select value={docSector} onChange={(e) => setDocSector(e.target.value)}
                          className="mt-2 block rounded-lg border border-border bg-background px-3 py-2 text-sm max-w-60">
                    <option value="">Select sector…</option>
                    {sectors.map((s) => <option key={s} value={s}>{s}</option>)}
                  </select>
                )}
                {scope === "all" && (
                  <p className="mt-1 text-[11px] text-muted-foreground max-w-52">Ingests the whole NSE universe — long-running.</p>
                )}
              </div>
            )}
            {selSpec?.supports_symbols && (!selSpec?.supports_scope || scope === "company") && (
              <div className="min-w-72">
                <label className="block text-[11px] uppercase text-muted-foreground mb-1">
                  Companies <span className="normal-case">(blank = whole universe)</span>
                </label>
                <input
                  value={symQuery}
                  onChange={(e) => setSymQuery(e.target.value)}
                  placeholder="Search symbol / name…"
                  className="rounded-lg border border-border bg-background px-3 py-2 text-sm w-full"
                />
                {symMatches.length > 0 && (
                  <div className="mt-1 rounded-lg border border-border bg-popover text-sm max-h-40 overflow-y-auto">
                    {symMatches.map((m) => (
                      <button
                        key={m.symbol}
                        onClick={() => { setSelectedSyms([...selectedSyms, m.symbol]); setSymQuery(""); }}
                        className="block w-full text-left px-3 py-1.5 hover:bg-secondary/50"
                      >
                        <span className="font-medium">{m.symbol}</span>
                        {m.name && <span className="text-muted-foreground text-xs"> · {m.name}</span>}
                      </button>
                    ))}
                  </div>
                )}
                {selectedSyms.length > 0 && (
                  <div className="mt-2 flex flex-wrap gap-1">
                    {selectedSyms.map((s) => (
                      <span key={s} className="inline-flex items-center gap-1 rounded-full bg-secondary px-2 py-0.5 text-xs">
                        {s}
                        <button onClick={() => setSelectedSyms(selectedSyms.filter((x) => x !== s))} className="text-muted-foreground hover:text-destructive">×</button>
                      </span>
                    ))}
                    <button onClick={() => setSelectedSyms([])} className="text-[11px] text-muted-foreground hover:underline ml-1">clear</button>
                  </div>
                )}
              </div>
            )}
            {selSpec?.supports_date_range && (
              <div>
                <label className="block text-[11px] uppercase text-muted-foreground mb-1">Date range</label>
                <div className="flex items-center gap-1">
                  <input type="date" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} className="rounded-lg border border-border bg-background px-2 py-2 text-sm" />
                  <span className="text-muted-foreground text-xs">→</span>
                  <input type="date" value={dateTo} onChange={(e) => setDateTo(e.target.value)} className="rounded-lg border border-border bg-background px-2 py-2 text-sm" />
                </div>
              </div>
            )}
            {selSpec?.supports_merge_mode && (
              <div>
                <label className="block text-[11px] uppercase text-muted-foreground mb-1">Merge mode</label>
                <select value={mergeMode} onChange={(e) => setMergeMode(e.target.value)} className="rounded-lg border border-border bg-background px-3 py-2 text-sm">
                  <option value="coalesce">coalesce (fill nulls only)</option>
                  <option value="overwrite">overwrite (replace all)</option>
                  <option value="append">append (new rows only)</option>
                </select>
              </div>
            )}
          </div>
        )}
        {needsWrite && (
          <p className="text-[11px] text-yellow-600/80 mt-2">
            ⚠ Write jobs run via copy-swap (no downtime) and are revertible. On prod they require the confirm checkbox.
          </p>
        )}
        {triggerMsg && <p className="text-xs text-green-500 mt-2">{triggerMsg}</p>}
      </div>

      {/* Filters */}
      <div className="flex flex-wrap items-center gap-2">
        <select value={jobType} onChange={(e) => setJobType(e.target.value)} className="rounded-lg border border-border bg-background px-3 py-2 text-sm">
          <option value="">All jobs</option>
          {sections.map((s) => <option key={s.key} value={s.key}>{s.label}</option>)}
        </select>
        <select value={status} onChange={(e) => setStatus(e.target.value)} className="rounded-lg border border-border bg-background px-3 py-2 text-sm">
          <option value="">All statuses</option>
          <option value="success">Success</option>
          <option value="failed">Failed</option>
          <option value="running">Running</option>
          <option value="queued">Queued</option>
        </select>
        <select value={trigger} onChange={(e) => setTrigger(e.target.value)} className="rounded-lg border border-border bg-background px-3 py-2 text-sm">
          <option value="">Manual + cron</option>
          <option value="manual">Manual</option>
          <option value="cron">Cron</option>
        </select>
        <select value={env} onChange={(e) => setEnv(e.target.value)} className="rounded-lg border border-border bg-background px-3 py-2 text-sm">
          <option value="">dev + prod</option>
          <option value="prod">prod</option>
          <option value="dev">dev</option>
        </select>
      </div>

      {/* Runs history */}
      <div className="overflow-x-auto rounded-xl border border-border">
        <table className="w-full text-sm">
          <thead className="bg-secondary/40 text-left text-xs uppercase text-muted-foreground">
            <tr>
              <th className="px-3 py-2">Status</th>
              <th className="px-3 py-2">Job</th>
              <th className="px-3 py-2">Trigger</th>
              <th className="px-3 py-2">Env</th>
              <th className="px-3 py-2">Rows</th>
              <th className="px-3 py-2">S3</th>
              <th className="px-3 py-2">Started</th>
              <th className="px-3 py-2">Finished</th>
              <th className="px-3 py-2"></th>
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <tr><td colSpan={9} className="px-3 py-8 text-center text-muted-foreground">Loading…</td></tr>
            ) : runs.length === 0 ? (
              <tr><td colSpan={9} className="px-3 py-8 text-center text-muted-foreground">No runs recorded yet.</td></tr>
            ) : (
              runs.map((r) => (
                <tr key={r.id} className="border-t border-border/50 hover:bg-secondary/20">
                  <td className="px-3 py-2"><StatusPill status={r.status} /></td>
                  <td className="px-3 py-2 font-medium">
                    {r.label}
                    {(targetSummary(r.params) || r.symbols_count) && (
                      <div className="text-[11px] font-normal text-muted-foreground truncate max-w-[20rem]"
                           title={targetSummary(r.params)}>
                        {targetSummary(r.params) || `${r.symbols_count} symbol(s)`}
                      </div>
                    )}
                  </td>
                  <td className="px-3 py-2 text-xs">{r.trigger || "—"}</td>
                  <td className="px-3 py-2"><EnvBadge env={r.env} /></td>
                  <td className="px-3 py-2 text-xs">{r.rows_fetched ?? "—"}</td>
                  <td className="px-3 py-2">
                    {r.s3_uploaded
                      ? <span className="text-[10px] text-green-500" title={r.s3_path || ""}>✓ S3</span>
                      : <span className="text-muted-foreground text-xs">—</span>}
                  </td>
                  <td className="px-3 py-2 text-xs text-muted-foreground">{fmtTs(r.started_at)}</td>
                  <td className="px-3 py-2 text-xs text-muted-foreground">{fmtTs(r.finished_at)}</td>
                  <td className="px-3 py-2">
                    <div className="flex items-center gap-1">
                      <button
                        onClick={() => openRun(r.id)}
                        className="inline-flex items-center gap-1 rounded-md border border-border px-2 py-1 text-xs hover:bg-secondary/50"
                      >
                        Detail
                      </button>
                      {(r.status === "queued" || r.status === "running") && (
                        <button
                          onClick={() => cancelRun(r.id)}
                          disabled={rowBusy === r.id}
                          title="Cancel this run"
                          className="inline-flex items-center gap-1 rounded-md border border-border px-2 py-1 text-xs text-destructive hover:bg-destructive/10 disabled:opacity-50"
                        >
                          <Ban className="h-3 w-3" /> Cancel
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      {/* Detail drawer */}
      {(detail || detailLoading) && (
        <div className="fixed inset-0 z-50 flex justify-end bg-black/40" onClick={() => { setDetail(null); setLog(""); }}>
          <div className="h-full w-full max-w-2xl overflow-y-auto bg-background border-l border-border p-5" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between mb-4">
              <h3 className="text-lg font-bold">{detail?.label || "Run detail"}</h3>
              <button onClick={() => { setDetail(null); setLog(""); }} className="rounded-md p-1 hover:bg-secondary/50"><X className="h-5 w-5" /></button>
            </div>
            {detailLoading ? (
              <div className="text-muted-foreground text-sm">Loading…</div>
            ) : detail ? (
              <div className="space-y-3 text-sm">
                <div className="grid grid-cols-2 gap-2">
                  <Field label="Status"><StatusPill status={detail.status} /></Field>
                  <Field label="Env"><EnvBadge env={detail.env} /></Field>
                  <Field label="Trigger" value={detail.trigger} />
                  <Field label="By" value={detail.triggered_by_email || detail.trigger} />
                  <Field label="Host" value={detail.host} />
                  <Field label="Exit code" value={detail.exit_code != null ? String(detail.exit_code) : "—"} />
                  <Field label="Rows fetched" value={detail.rows_fetched != null ? String(detail.rows_fetched) : "—"} />
                  <Field label="Rows affected" value={detail.rows_affected != null ? String(detail.rows_affected) : "—"} />
                  <Field label="Started" value={fmtTs(detail.started_at)} />
                  <Field label="Finished" value={fmtTs(detail.finished_at)} />
                </div>
                {/* Target — what this run was for (company/symbols or scope) */}
                {(targetSummary(detail.params) || (Array.isArray(detail.params?.symbols) && detail.params!.symbols.length)) && (
                  <div>
                    <div className="text-xs uppercase text-muted-foreground mb-1">Target</div>
                    <div className="rounded-lg bg-secondary/40 p-3 text-sm break-words">
                      {Array.isArray(detail.params?.symbols) && detail.params!.symbols.length
                        ? <><span className="text-muted-foreground">Companies ({detail.params!.symbols.length}): </span>{detail.params!.symbols.join(", ")}</>
                        : targetSummary(detail.params)}
                    </div>
                  </div>
                )}
                {/* Results — what this specific run produced (the job's result, not global DB stats) */}
                {resultEntries(detail.result).length > 0 && (
                  <div>
                    <div className="text-xs uppercase text-muted-foreground mb-1">Results (this run)</div>
                    <div className="grid grid-cols-2 gap-x-4 gap-y-1 rounded-lg bg-secondary/40 p-3 text-sm">
                      {resultEntries(detail.result).map(([k, v]) => (
                        <div key={k} className="flex justify-between gap-2">
                          <span className="text-muted-foreground">{k}</span><span className="font-medium text-right">{v}</span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
                {/* Per-company outcomes — which companies succeeded / failed / had no new data */}
                {Array.isArray(detail.result?.companies) && detail.result!.companies.length > 0 && (() => {
                  const cos = detail.result!.companies as Array<{ symbol: string; status: string; rows?: number; error?: string }>;
                  const n = (s: string) => cos.filter((c) => c.status === s).length;
                  const ordered = [...cos].sort((a, b) =>
                    (a.status === "failed" ? 0 : a.status === "ok" ? 1 : 2) - (b.status === "failed" ? 0 : b.status === "ok" ? 1 : 2));
                  return (
                    <div>
                      <div className="text-xs uppercase text-muted-foreground mb-1">
                        Companies — {cos.length}{detail.result!.companies_capped ? "+" : ""}
                        <span className="ml-2 normal-case">
                          <span className="text-green-500">{n("ok")} ok</span> · <span className="text-destructive">{n("failed")} failed</span> · <span className="text-muted-foreground">{n("none") + n("skipped")} no-new-data</span>
                        </span>
                      </div>
                      <div className="rounded-lg bg-secondary/40 max-h-60 overflow-y-auto">
                        <table className="w-full text-xs">
                          <tbody>
                            {ordered.map((c, i) => (
                              <tr key={i} className="border-b border-border/30 last:border-0">
                                <td className="px-3 py-1 font-medium">{c.symbol}</td>
                                <td className={cn("px-3 py-1 uppercase text-[10px] font-bold", COMPANY_STATUS_STYLE[c.status] || "")}>{c.status}</td>
                                <td className="px-3 py-1 text-right text-muted-foreground">{c.rows != null ? `${c.rows} rows` : ""}</td>
                                <td className="px-3 py-1 text-muted-foreground truncate max-w-[16rem]" title={c.error || ""}>{c.error || ""}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  );
                })()}
                {detail.s3_path && <Field label="S3" value={detail.s3_path} />}
                {detail.changelog_path && <Field label="Change-log" value={detail.changelog_path} />}
                {detail.status === "needs_review" && (() => {
                  let diff: any[] = [];
                  try { diff = JSON.parse(detail.log_excerpt || "{}").review_diff || []; } catch {}
                  return (
                    <div className="rounded-lg border border-yellow-500/40 bg-yellow-500/5 p-3">
                      <div className="flex items-center justify-between mb-2">
                        <div className="text-xs uppercase font-bold text-yellow-500">Review — {diff.length} proposed change(s)</div>
                        <div className="flex gap-2">
                          <button onClick={() => applyReview(detail.id)} className="rounded-md bg-primary px-3 py-1 text-xs font-bold text-primary-foreground hover:opacity-90">Apply</button>
                          <button onClick={() => rejectReview(detail.id)} className="rounded-md border border-border px-3 py-1 text-xs hover:bg-secondary/50">Reject</button>
                          <button onClick={() => exportReview(detail.id)} title="Download proposed changes as CSV for offline review" className="rounded-md border border-border px-3 py-1 text-xs hover:bg-secondary/50">Export CSV</button>
                          <button onClick={() => pickReviewFile(detail.id)} title="Apply an edited review CSV" className="rounded-md border border-border px-3 py-1 text-xs hover:bg-secondary/50">Apply edited…</button>
                        </div>
                      </div>
                      <div className="max-h-64 overflow-y-auto">
                        <table className="w-full text-xs">
                          <thead className="text-left text-muted-foreground"><tr><th className="py-1">PK</th><th>Column</th><th>Old → New</th></tr></thead>
                          <tbody>
                            {diff.map((d, i) => (
                              <tr key={i} className="border-t border-border/40">
                                <td className="py-1 font-mono text-[10px] max-w-[14rem] truncate" title={JSON.stringify(d.pk)}>{JSON.stringify(d.pk)}</td>
                                <td className="font-mono">{d.column}</td>
                                <td><span className="text-muted-foreground">{d.old_value ?? "∅"}</span> → <span className="font-medium">{d.new_value ?? "∅"}</span></td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  );
                })()}
                {detail.error && (
                  <div>
                    <div className="text-xs uppercase text-muted-foreground mb-1">Error</div>
                    <pre className="rounded-lg bg-destructive/10 text-destructive p-3 text-xs whitespace-pre-wrap">{detail.error}</pre>
                  </div>
                )}
                <details>
                  <summary className="text-xs uppercase text-muted-foreground mb-1 cursor-pointer select-none">Raw log (job stdout) — verbose</summary>
                  <pre className="mt-1 rounded-lg bg-secondary/40 p-3 text-xs whitespace-pre-wrap overflow-x-auto max-h-[50vh] overflow-y-auto">{log || "—"}</pre>
                </details>
              </div>
            ) : null}
          </div>
        </div>
      )}
    </div>
  );
}

function Field({ label, value, children }: { label: string; value?: string | null; children?: React.ReactNode }) {
  return (
    <div>
      <div className="text-[11px] uppercase text-muted-foreground">{label}</div>
      <div className="font-medium break-words">{children ?? value ?? "—"}</div>
    </div>
  );
}
