"use client";

import { Fragment, useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";
import { RefreshCw, ClipboardCheck, ChevronDown, ChevronRight } from "lucide-react";

interface StockRow {
  symbol: string;
  score: number | null;
  expected: number;
  present: number;
  missing_count: number;
  missing: string[];
  first_fy: number | null;
  last_active_fy: number | null;
  is_dead: boolean;
  exchange: string | null;
  cap_category: string | null;
  computed_at: string | null;
}

interface Summary {
  total: number;
  computed_at: string | null;
  live: number;
  dead: number;
  never_loaded: number;
  avg_score: number | null;
  missing_years: number;
  buckets: Record<string, number>;
}

const BUCKET_ORDER = ["100", "90-99", "75-90", "50-75", "<50"];
const BUCKET_STYLE: Record<string, string> = {
  "100": "bg-green-500/10 text-green-500",
  "90-99": "bg-emerald-500/10 text-emerald-500",
  "75-90": "bg-yellow-500/10 text-yellow-500",
  "50-75": "bg-orange-500/10 text-orange-500",
  "<50": "bg-destructive/10 text-destructive",
};

function fmtTs(s: string | null) {
  if (!s) return "—";
  try { return new Date(s).toLocaleString(); } catch { return s; }
}

function scoreColor(score: number | null): string {
  if (score === null) return "text-muted-foreground";
  if (score >= 99.999) return "text-green-500";
  if (score >= 90) return "text-emerald-500";
  if (score >= 75) return "text-yellow-500";
  if (score >= 50) return "text-orange-500";
  return "text-destructive";
}

export function CompletenessView() {
  const [summary, setSummary] = useState<Summary | null>(null);
  const [rows, setRows] = useState<StockRow[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [rechecking, setRechecking] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [expanded, setExpanded] = useState<string | null>(null);

  const [status, setStatus] = useState("live");
  const [exchange, setExchange] = useState("");
  const [cap, setCap] = useState("");
  const [hasMissing, setHasMissing] = useState(false);
  const [symbol, setSymbol] = useState("");

  const load = useCallback(async () => {
    setLoading(true); setErr(null);
    try {
      const qs = new URLSearchParams({ status, sort: "score", order: "asc", limit: "500" });
      if (exchange) qs.set("exchange", exchange);
      if (cap) qs.set("cap_category", cap);
      if (hasMissing) qs.set("has_missing", "true");
      if (symbol.trim()) qs.set("symbol", symbol.trim());
      const [s, r] = await Promise.all([
        api.get<Summary>("/api/admin/completeness/summary"),
        api.get<{ total: number; items: StockRow[] }>(`/api/admin/completeness/stocks?${qs.toString()}`),
      ]);
      setSummary(s);
      setRows(r.items || []);
      setTotal(r.total || 0);
    } catch (e: any) {
      setErr(e?.message || "Failed to load completeness data");
    } finally {
      setLoading(false);
    }
  }, [status, exchange, cap, hasMissing, symbol]);

  useEffect(() => { load(); }, [load]);

  const recheck = async () => {
    setRechecking(true); setErr(null);
    try {
      // Reuses the DQ recheck endpoint — check_stock_completeness runs in the same pass.
      await api.post(`/api/admin/dq/recheck`, {});
      await load();
    } catch (e: any) {
      setErr(e?.message || "Recompute failed");
    } finally {
      setRechecking(false);
    }
  };

  return (
    <div className="space-y-6 animate-fade-in">
      <div className="flex items-center justify-between flex-wrap gap-3">
        <div>
          <h1 className="text-2xl font-bold flex items-center gap-2">
            <ClipboardCheck className="h-6 w-6 text-primary" />
            Data Completeness
          </h1>
          <p className="text-sm text-muted-foreground mt-1">
            Per-stock coverage across financials, price &amp; shareholding — all active FY years, dead-stock-aware.
            {summary?.computed_at && <> Computed {fmtTs(summary.computed_at)}.</>}
          </p>
        </div>
        <button
          onClick={recheck}
          disabled={rechecking}
          className="flex items-center gap-2 rounded-lg bg-primary px-4 py-2 text-sm font-semibold text-primary-foreground shadow-lg shadow-primary/20 disabled:opacity-60"
        >
          <RefreshCw className={cn("h-4 w-4", rechecking && "animate-spin")} />
          {rechecking ? "Recomputing…" : "Recompute now"}
        </button>
      </div>

      {err && (
        <div className="bg-destructive/10 text-destructive border border-destructive/20 rounded-xl p-4 text-sm font-medium">
          {err}
        </div>
      )}

      {/* Summary cards */}
      {summary && (
        <div className="grid grid-cols-2 lg:grid-cols-5 gap-4">
          <div className="glass-card rounded-xl p-5">
            <p className="text-xs text-muted-foreground font-medium uppercase tracking-wider mb-1">Avg score (live)</p>
            <h3 className={cn("text-3xl font-bold", scoreColor(summary.avg_score))}>
              {summary.avg_score === null ? "—" : `${summary.avg_score}%`}
            </h3>
          </div>
          <div className="glass-card rounded-xl p-5">
            <p className="text-xs text-muted-foreground font-medium uppercase tracking-wider mb-1">Live stocks</p>
            <h3 className="text-3xl font-bold text-primary">{summary.live}</h3>
          </div>
          <div className="glass-card rounded-xl p-5">
            <p className="text-xs text-muted-foreground font-medium uppercase tracking-wider mb-1">Missing ≥1 item</p>
            <h3 className="text-3xl font-bold text-yellow-500">{summary.missing_years}</h3>
          </div>
          <div className="glass-card rounded-xl p-5">
            <p className="text-xs text-muted-foreground font-medium uppercase tracking-wider mb-1">Dead / delisted</p>
            <h3 className="text-3xl font-bold text-muted-foreground">{summary.dead}</h3>
          </div>
          <div className="glass-card rounded-xl p-5">
            <p className="text-xs text-muted-foreground font-medium uppercase tracking-wider mb-1">Never loaded</p>
            <h3 className="text-3xl font-bold text-muted-foreground">{summary.never_loaded}</h3>
          </div>
        </div>
      )}

      {/* Score-bucket histogram (live) */}
      {summary && (
        <div className="glass-card rounded-xl p-4 flex flex-wrap gap-2">
          <span className="text-xs text-muted-foreground self-center mr-1">Live distribution:</span>
          {BUCKET_ORDER.map((b) => (
            <span key={b} className={cn("text-xs font-semibold px-2.5 py-1 rounded-full", BUCKET_STYLE[b])}>
              {b === "100" ? "100%" : `${b}%`}: {summary.buckets[b] || 0}
            </span>
          ))}
        </div>
      )}

      {/* Filters */}
      <div className="flex items-center gap-3 flex-wrap">
        <input
          value={symbol}
          onChange={(e) => setSymbol(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && load()}
          placeholder="Search symbol…"
          className="bg-secondary/50 rounded-lg px-3 py-2 text-sm w-44 border border-border/50 focus:outline-none focus:ring-1 focus:ring-primary"
        />
        <select value={status} onChange={(e) => setStatus(e.target.value)}
          className="bg-secondary/50 rounded-lg px-3 py-2 text-sm border border-border/50">
          <option value="live">Live</option>
          <option value="dead">Dead / delisted</option>
          <option value="never">Never loaded</option>
          <option value="all">All</option>
        </select>
        <select value={exchange} onChange={(e) => setExchange(e.target.value)}
          className="bg-secondary/50 rounded-lg px-3 py-2 text-sm border border-border/50">
          <option value="">All exchanges</option>
          <option value="NSE">NSE</option>
          <option value="BSE">BSE</option>
        </select>
        <select value={cap} onChange={(e) => setCap(e.target.value)}
          className="bg-secondary/50 rounded-lg px-3 py-2 text-sm border border-border/50">
          <option value="">All caps</option>
          <option value="Large Cap">Large Cap</option>
          <option value="Mid Cap">Mid Cap</option>
          <option value="Small Cap">Small Cap</option>
          <option value="Micro Cap">Micro Cap</option>
        </select>
        <label className="flex items-center gap-2 text-sm text-muted-foreground">
          <input type="checkbox" checked={hasMissing} onChange={(e) => setHasMissing(e.target.checked)} />
          Has missing items
        </label>
        <span className="text-xs text-muted-foreground ml-auto">
          {total.toLocaleString()} match{total === 1 ? "" : "es"}{rows.length < total && ` · showing ${rows.length}`}
        </span>
      </div>

      {/* Table */}
      <div className="glass-card rounded-xl overflow-hidden">
        {loading ? (
          <div className="text-center p-12">
            <RefreshCw className="h-8 w-8 text-primary animate-spin mx-auto mb-4" />
            <p className="text-muted-foreground font-medium">Loading…</p>
          </div>
        ) : rows.length === 0 ? (
          <div className="text-center p-12">
            <ClipboardCheck className="h-12 w-12 text-muted-foreground opacity-50 mx-auto mb-4" />
            <p className="text-muted-foreground font-medium">No stocks match this filter.</p>
          </div>
        ) : (
          <table className="w-full text-sm">
            <thead className="bg-secondary/40 text-muted-foreground text-xs uppercase tracking-wider">
              <tr>
                <th className="text-left font-medium px-4 py-3">Symbol</th>
                <th className="text-left font-medium px-4 py-3">Exch</th>
                <th className="text-left font-medium px-4 py-3">Cap</th>
                <th className="text-right font-medium px-4 py-3">Score</th>
                <th className="text-right font-medium px-4 py-3">Present / Exp</th>
                <th className="text-right font-medium px-4 py-3">Missing</th>
                <th className="text-left font-medium px-4 py-3">FY range</th>
                <th className="px-4 py-3"></th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => {
                const open = expanded === r.symbol;
                return (
                  <Fragment key={r.symbol}>
                    <tr
                      onClick={() => r.missing_count > 0 && setExpanded(open ? null : r.symbol)}
                      className={cn("border-t border-border/40",
                        r.missing_count > 0 && "cursor-pointer hover:bg-secondary/30")}
                    >
                      <td className="px-4 py-2.5 font-semibold">{r.symbol}</td>
                      <td className="px-4 py-2.5 text-muted-foreground">{r.exchange || "—"}</td>
                      <td className="px-4 py-2.5 text-muted-foreground">{r.cap_category || "—"}</td>
                      <td className={cn("px-4 py-2.5 text-right font-bold tabular-nums", scoreColor(r.score))}>
                        {r.score === null ? "—" : `${r.score}%`}
                      </td>
                      <td className="px-4 py-2.5 text-right tabular-nums text-muted-foreground">
                        {r.present} / {r.expected}
                      </td>
                      <td className="px-4 py-2.5 text-right tabular-nums">
                        {r.missing_count > 0
                          ? <span className="text-yellow-500 font-semibold">{r.missing_count}</span>
                          : <span className="text-muted-foreground">0</span>}
                      </td>
                      <td className="px-4 py-2.5 text-muted-foreground tabular-nums">
                        {r.first_fy ?? "—"}–{r.last_active_fy ?? "—"}{r.is_dead && " ·dead"}
                      </td>
                      <td className="px-4 py-2.5 text-right">
                        {r.missing_count > 0 && (open
                          ? <ChevronDown className="h-4 w-4 text-muted-foreground inline" />
                          : <ChevronRight className="h-4 w-4 text-muted-foreground inline" />)}
                      </td>
                    </tr>
                    {open && (
                      <tr key={`${r.symbol}-detail`} className="bg-secondary/20">
                        <td colSpan={8} className="px-4 py-3">
                          <div className="flex flex-wrap gap-1.5">
                            {r.missing.map((m, i) => (
                              <span key={i} className="text-xs font-mono bg-destructive/10 text-destructive rounded px-2 py-0.5">
                                {m}
                              </span>
                            ))}
                            {r.missing_count > r.missing.length && (
                              <span className="text-xs text-muted-foreground self-center">
                                +{r.missing_count - r.missing.length} more
                              </span>
                            )}
                          </div>
                        </td>
                      </tr>
                    )}
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
