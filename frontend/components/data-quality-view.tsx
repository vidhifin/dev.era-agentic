"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";
import { RefreshCw, ShieldAlert, Upload } from "lucide-react";

interface Issue {
  issue_key: string;
  check: string;
  severity: "ERROR" | "WARN" | "INFO";
  scope: string;
  symbol: string | null;
  exchange: string | null;
  detail: string;
  status: "open" | "resolved";
  first_seen: string | null;
  last_seen: string | null;
  resolved_at: string | null;
}

interface Summary {
  open_total: number;
  counts: Record<string, Record<string, number>>;
  last_run: null | {
    run_ts: string; trigger: string; total: number;
    errors: number; warns: number; resolved: number;
  };
}

const SEV_STYLE: Record<string, string> = {
  ERROR: "bg-destructive/10 text-destructive",
  WARN: "bg-yellow-500/10 text-yellow-500",
  INFO: "bg-muted text-muted-foreground",
};

function fmtTs(s: string | null) {
  if (!s) return "—";
  try { return new Date(s).toLocaleString(); } catch { return s; }
}

export function DataQualityView() {
  const [summary, setSummary] = useState<Summary | null>(null);
  const [issues, setIssues] = useState<Issue[]>([]);
  const [loading, setLoading] = useState(true);
  const [rechecking, setRechecking] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const [status, setStatus] = useState("open");
  const [severity, setSeverity] = useState("");
  const [exchange, setExchange] = useState("");
  const [symbol, setSymbol] = useState("");
  const [rowBusy, setRowBusy] = useState<string | null>(null);

  // Upload-to-resolve
  const fileInput = useRef<HTMLInputElement | null>(null);
  const pendingUpload = useRef<string | null>(null);
  const [uploadBusy, setUploadBusy] = useState<string | null>(null);
  const [uploadMsg, setUploadMsg] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true); setErr(null);
    try {
      const qs = new URLSearchParams({ status });
      if (severity) qs.set("severity", severity);
      if (exchange) qs.set("exchange", exchange);
      if (symbol.trim()) qs.set("symbol", symbol.trim());
      const [s, i] = await Promise.all([
        api.get<Summary>("/api/admin/dq/summary"),
        api.get<{ items: Issue[] }>(`/api/admin/dq/issues?${qs.toString()}`),
      ]);
      setSummary(s);
      setIssues(i.items || []);
    } catch (e: any) {
      setErr(e?.message || "Failed to load data-quality data");
    } finally {
      setLoading(false);
    }
  }, [status, severity, exchange, symbol]);

  useEffect(() => { load(); }, [load]);

  const recheck = async () => {
    setRechecking(true); setErr(null);
    try {
      const qs = symbol.trim() ? `?symbol=${encodeURIComponent(symbol.trim())}` : "";
      await api.post(`/api/admin/dq/recheck${qs}`, {});
      await load();
    } catch (e: any) {
      setErr(e?.message || "Re-check failed");
    } finally {
      setRechecking(false);
    }
  };

  // Re-check a single symbol's data (re-runs validation, then refreshes the list).
  const recheckRow = async (sym: string, key: string) => {
    setRowBusy(key); setErr(null);
    try {
      await api.post(`/api/admin/dq/recheck?symbol=${encodeURIComponent(sym)}`, {});
      await load();
    } catch (e: any) {
      setErr(e?.message || "Re-check failed");
    } finally {
      setRowBusy(null);
    }
  };

  const pickUploadFile = (issueKey: string) => {
    pendingUpload.current = issueKey;
    setUploadMsg(null);
    fileInput.current?.click();
  };

  const onFileChosen = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    const key = pendingUpload.current;
    e.target.value = "";  // allow re-selecting the same file later
    if (!f || !key) return;
    setUploadBusy(key); setErr(null); setUploadMsg(null);
    try {
      const fd = new FormData();
      fd.append("file", f);
      fd.append("table", "financials");  // CSV pk+cols target; server validates
      const r = await api.postForm<{ run_id: string }>(`/api/admin/dq/${encodeURIComponent(key)}/upload`, fd);
      setUploadMsg(`Uploaded ${f.name} for ${key.slice(0, 10)} — ingest queued (run ${r.run_id.slice(0, 8)}). It applies via copy-swap + change-log.`);
      setTimeout(load, 5000);
    } catch (e: any) {
      setErr(e?.message || "Upload failed");
    } finally {
      setUploadBusy(null);
    }
  };

  const openErr = summary?.counts?.open?.ERROR ?? 0;
  const openWarn = summary?.counts?.open?.WARN ?? 0;

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between gap-4 flex-wrap">
        <div className="flex items-center gap-3">
          <ShieldAlert className="h-6 w-6 text-primary" />
          <div>
            <h1 className="text-xl font-bold">Data Quality</h1>
            <p className="text-sm text-muted-foreground">
              Validation flags on the market database (prices, financials, shareholding).
            </p>
          </div>
        </div>
        <button
          onClick={recheck}
          disabled={rechecking}
          className="inline-flex items-center gap-2 rounded-lg bg-primary px-4 py-2 text-sm font-bold text-primary-foreground transition hover:opacity-90 disabled:opacity-50"
        >
          <RefreshCw className={cn("h-4 w-4", rechecking && "animate-spin")} />
          {rechecking ? "Re-checking…" : symbol.trim() ? `Re-check ${symbol.trim().toUpperCase()}` : "Re-run all checks"}
        </button>
      </div>

      {/* Stat cards */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
        <Stat label="Open errors" value={openErr} tone="error" />
        <Stat label="Open warnings" value={openWarn} tone="warn" />
        <Stat label="Open total" value={summary?.open_total ?? 0} />
        <Stat
          label="Last run"
          value={summary?.last_run ? `${summary.last_run.resolved} resolved` : "—"}
          sub={summary?.last_run ? `${fmtTs(summary.last_run.run_ts)} · ${summary.last_run.trigger}` : undefined}
        />
      </div>

      {/* Filters */}
      <div className="flex flex-wrap items-center gap-2">
        <select value={status} onChange={(e) => setStatus(e.target.value)} className="rounded-lg border border-border bg-background px-3 py-2 text-sm">
          <option value="open">Open</option>
          <option value="resolved">Resolved</option>
          <option value="all">All</option>
        </select>
        <select value={severity} onChange={(e) => setSeverity(e.target.value)} className="rounded-lg border border-border bg-background px-3 py-2 text-sm">
          <option value="">All severities</option>
          <option value="ERROR">Error</option>
          <option value="WARN">Warning</option>
        </select>
        <select value={exchange} onChange={(e) => setExchange(e.target.value)} className="rounded-lg border border-border bg-background px-3 py-2 text-sm">
          <option value="">All exchanges</option>
          <option value="NSE">NSE</option>
          <option value="BSE">BSE</option>
          <option value="NONE">Not in universe (—)</option>
        </select>
        <input
          value={symbol}
          onChange={(e) => setSymbol(e.target.value)}
          placeholder="Filter by symbol (e.g. RELIANCE)"
          className="rounded-lg border border-border bg-background px-3 py-2 text-sm w-56"
        />
      </div>

      {err && <div className="rounded-lg bg-destructive/10 text-destructive px-4 py-3 text-sm">{err}</div>}
      {uploadMsg && <div className="rounded-lg bg-green-500/10 text-green-500 px-4 py-3 text-sm">{uploadMsg}</div>}
      <input ref={fileInput} type="file" accept=".csv" className="hidden" onChange={onFileChosen} />

      {/* Issues table */}
      <div className="overflow-x-auto rounded-xl border border-border">
        <table className="w-full text-sm">
          <thead className="bg-secondary/40 text-left text-xs uppercase text-muted-foreground">
            <tr>
              <th className="px-3 py-2">Severity</th>
              <th className="px-3 py-2">Check</th>
              <th className="px-3 py-2">Symbol</th>
              <th className="px-3 py-2">Exchange</th>
              <th className="px-3 py-2">Detail</th>
              <th className="px-3 py-2">Status</th>
              <th className="px-3 py-2">Last seen</th>
              <th className="px-3 py-2">Resolved</th>
              <th className="px-3 py-2"></th>
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <tr><td colSpan={9} className="px-3 py-8 text-center text-muted-foreground">Loading…</td></tr>
            ) : issues.length === 0 ? (
              <tr><td colSpan={9} className="px-3 py-8 text-center text-muted-foreground">No issues for this filter 🎉</td></tr>
            ) : (
              issues.map((it) => (
                <tr key={it.issue_key} className="border-t border-border/50 hover:bg-secondary/20">
                  <td className="px-3 py-2">
                    <span className={cn("text-[10px] font-bold uppercase px-2 py-1 rounded-full", SEV_STYLE[it.severity])}>{it.severity}</span>
                  </td>
                  <td className="px-3 py-2 font-mono text-xs">{it.check}</td>
                  <td className="px-3 py-2 font-medium">{it.symbol || it.scope}</td>
                  <td className="px-3 py-2">
                    {it.symbol ? (
                      <span className={cn("text-[10px] font-bold uppercase px-2 py-0.5 rounded",
                        it.exchange === "NSE" ? "bg-blue-500/10 text-blue-400"
                        : it.exchange === "BSE" ? "bg-purple-500/10 text-purple-400"
                        : "bg-muted text-muted-foreground")}>
                        {it.exchange || "—"}
                      </span>
                    ) : <span className="text-muted-foreground">—</span>}
                  </td>
                  <td className="px-3 py-2 text-muted-foreground max-w-md">{it.detail}</td>
                  <td className="px-3 py-2">
                    <span className={cn("text-[10px] font-bold uppercase px-2 py-1 rounded-full",
                      it.status === "resolved" ? "bg-green-500/10 text-green-500" : "bg-secondary text-foreground")}>
                      {it.status}
                    </span>
                  </td>
                  <td className="px-3 py-2 text-xs text-muted-foreground">{fmtTs(it.last_seen)}</td>
                  <td className="px-3 py-2 text-xs text-muted-foreground">{fmtTs(it.resolved_at)}</td>
                  <td className="px-3 py-2">
                    {it.status === "open" && (
                      <div className="flex items-center gap-1">
                        {it.symbol && (
                          <button
                            onClick={() => recheckRow(it.symbol!, it.issue_key)}
                            disabled={rowBusy !== null}
                            title={`Re-validate ${it.symbol} after a fix`}
                            className="inline-flex items-center gap-1 rounded-md border border-border px-2 py-1 text-xs hover:bg-secondary/50 disabled:opacity-50"
                          >
                            <RefreshCw className={cn("h-3 w-3", rowBusy === it.issue_key && "animate-spin")} />
                            Re-check
                          </button>
                        )}
                        <button
                          onClick={() => pickUploadFile(it.issue_key)}
                          disabled={uploadBusy !== null}
                          title="Upload a CSV to fill this gap (financials pk + columns)"
                          className="inline-flex items-center gap-1 rounded-md border border-border px-2 py-1 text-xs hover:bg-secondary/50 disabled:opacity-50"
                        >
                          <Upload className={cn("h-3 w-3", uploadBusy === it.issue_key && "animate-spin")} />
                          Upload
                        </button>
                      </div>
                    )}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function Stat({ label, value, sub, tone }: { label: string; value: React.ReactNode; sub?: string; tone?: "error" | "warn" }) {
  return (
    <div className="rounded-xl border border-border bg-card p-4">
      <div className="text-xs uppercase text-muted-foreground">{label}</div>
      <div className={cn("text-2xl font-bold mt-1",
        tone === "error" && "text-destructive", tone === "warn" && "text-yellow-500")}>{value}</div>
      {sub && <div className="text-[11px] text-muted-foreground mt-1">{sub}</div>}
    </div>
  );
}
