"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { cn } from "@/lib/utils";
import { Badge } from "@/components/ui/badge";
import { api, ApiError } from "@/lib/api";
import {
  Lightbulb,
  TrendingUp,
  TrendingDown,
  ListChecks,
  ArrowUpDown,
  RefreshCw,
  Trash2,
  Loader2,
} from "lucide-react";

const API = process.env.NEXT_PUBLIC_API_URL || "";

// ── Backend: GET /api/recommendations ────────────────────────────────────────
interface Recommendation {
  id: string;
  ticker: string;
  company_name: string | null;
  sector: string | null;
  reason: string | null;
  source: string | null;
  recommended_at_price: number | null;
  iv_estimate: number | null;
  iv_low: number | null;
  iv_high: number | null;
  recommended_date: string | null;
  analyst_note: string | null;
  created_at: string | null;
  // enriched at list time:
  price_now: number | null;
  return_pct: number | null;
  days_held: number | null;
  upside_to_iv: number | null;
}
interface RecStats {
  total?: number;
  positive?: number;
  avg_return_pct?: number | null;
  best?: { ticker: string; return_pct: number | null } | null;
  worst?: { ticker: string; return_pct: number | null } | null;
}
interface RecommendationsResponse {
  recommendations: Recommendation[];
  stats: RecStats;
  error?: string;
}

type SortKey =
  | "ticker"
  | "source"
  | "recommended_date"
  | "recommended_at_price"
  | "price_now"
  | "return_pct"
  | "days_held";

const fmtNum = (v: number | null | undefined, digits = 2): string =>
  typeof v === "number" && isFinite(v)
    ? v.toLocaleString("en-IN", { maximumFractionDigits: digits })
    : "—";

const fmtPct = (v: number | null | undefined): string =>
  typeof v === "number" && isFinite(v) ? `${v >= 0 ? "+" : ""}${v.toFixed(2)}%` : "—";

export function RecommendationsView() {
  const [data, setData] = useState<RecommendationsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [sortKey, setSortKey] = useState<SortKey>("recommended_date");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("desc");
  const [refreshing, setRefreshing] = useState(false);

  const load = async () => {
    setError(null);
    try {
      const res = await api.get<RecommendationsResponse>("/api/recommendations");
      if (!res || res.error) { setError(res?.error || "Recommendations unavailable"); return; }
      setData(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Recommendations unavailable");
    }
  };

  useEffect(() => {
    setLoading(true);
    load().finally(() => setLoading(false));
  }, []);

  // Generate fresh weekly picks (FCF>0 + Graham + IV screen), then reload.
  const refreshPicks = async () => {
    setRefreshing(true); setError(null);
    try {
      await fetch(`${API}/api/recommendations/sync-picks?force=true`, { method: "POST" });
      await load();
    } catch {
      setError("Couldn't refresh picks right now. Please try again.");
    } finally {
      setRefreshing(false);
    }
  };

  const deleteRec = async (id: string) => {
    if (typeof window !== "undefined" && !window.confirm("Remove this recommendation?")) return;
    setData((d) => d ? { ...d, recommendations: d.recommendations.filter((r) => r.id !== id) } : d);
    try {
      await fetch(`${API}/api/recommendations/${encodeURIComponent(id)}`, { method: "DELETE" });
    } catch {
      await load(); // restore on failure
    }
  };

  const toggleSort = (key: SortKey) => {
    if (key === sortKey) {
      setSortDir((d) => (d === "asc" ? "desc" : "asc"));
    } else {
      setSortKey(key);
      setSortDir(key === "ticker" || key === "source" ? "asc" : "desc");
    }
  };

  const rows = useMemo(() => {
    const list = [...(data?.recommendations || [])];
    const dir = sortDir === "asc" ? 1 : -1;
    list.sort((a, b) => {
      const av = a[sortKey];
      const bv = b[sortKey];
      // Nulls always sort last.
      if (av == null && bv == null) return 0;
      if (av == null) return 1;
      if (bv == null) return -1;
      if (typeof av === "string" && typeof bv === "string") {
        return av.localeCompare(bv) * dir;
      }
      return ((av as number) - (bv as number)) * dir;
    });
    return list;
  }, [data, sortKey, sortDir]);

  const stats = data?.stats || {};

  const statCards = [
    {
      label: "Total Picks",
      value: typeof stats.total === "number" ? stats.total.toString() : "—",
      icon: ListChecks,
      color: "text-primary",
    },
    {
      label: "Positive",
      value:
        typeof stats.positive === "number" && typeof stats.total === "number"
          ? `${stats.positive} / ${stats.total}`
          : typeof stats.positive === "number"
          ? stats.positive.toString()
          : "—",
      icon: TrendingUp,
      color: "text-primary",
    },
    {
      label: "Avg Return",
      value: fmtPct(stats.avg_return_pct),
      icon: ArrowUpDown,
      color:
        typeof stats.avg_return_pct === "number" && stats.avg_return_pct < 0
          ? "text-destructive"
          : "text-primary",
    },
    {
      label: "Best / Worst",
      value:
        stats.best || stats.worst
          ? `${stats.best?.ticker ?? "—"} / ${stats.worst?.ticker ?? "—"}`
          : "—",
      icon: TrendingDown,
      color: "text-foreground",
    },
  ];

  const SortHeader = ({ label, k }: { label: string; k: SortKey }) => (
    <th
      className="px-4 py-3 font-semibold cursor-pointer select-none whitespace-nowrap"
      onClick={() => toggleSort(k)}
    >
      <span className="inline-flex items-center gap-1">
        {label}
        <ArrowUpDown
          className={cn(
            "h-3 w-3",
            sortKey === k ? "text-primary" : "text-muted-foreground/50"
          )}
        />
      </span>
    </th>
  );

  return (
    <div className="space-y-6 animate-fade-in">
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <h1 className="text-2xl font-bold flex items-center gap-2">
            <Lightbulb className="h-6 w-6 text-primary" />
            Recommendations
          </h1>
          <p className="text-sm text-muted-foreground mt-1">
            ERA stock picks tracked against live prices
          </p>
        </div>
        <button
          onClick={refreshPicks}
          disabled={refreshing}
          className="flex items-center gap-2 rounded-lg border border-border/60 bg-card/60 px-4 py-2 text-sm font-semibold hover:bg-secondary/40 disabled:opacity-50"
        >
          {refreshing
            ? <><Loader2 className="h-4 w-4 animate-spin" /> Refreshing…</>
            : <><RefreshCw className="h-4 w-4" /> Refresh Picks</>}
        </button>
      </div>

      {error ? (
        <div className="glass-card rounded-xl p-8 text-center text-sm text-muted-foreground">
          {error}
        </div>
      ) : (
        <>
          {/* Stats */}
          <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
            {statCards.map((s) => {
              const Icon = s.icon;
              return (
                <div key={s.label} className="glass-card rounded-xl p-5">
                  <div className="flex items-center justify-between">
                    <p className="text-[10px] uppercase tracking-wider text-muted-foreground">
                      {s.label}
                    </p>
                    <Icon className={cn("h-4 w-4", s.color)} />
                  </div>
                  {loading ? (
                    <div className="mt-3 h-7 w-20 animate-pulse rounded bg-muted/40" />
                  ) : (
                    <p className={cn("mt-2 text-2xl font-bold font-mono", s.color)}>
                      {s.value}
                    </p>
                  )}
                </div>
              );
            })}
          </div>

          {/* Table */}
          <div className="glass-card rounded-xl p-6">
            <h3 className="mb-4 text-lg font-semibold flex items-center gap-2">
              <ListChecks className="h-5 w-5 text-primary" />
              Tracked Picks
            </h3>

            {loading ? (
              <div className="space-y-2">
                {Array.from({ length: 5 }).map((_, i) => (
                  <div
                    key={i}
                    className="h-12 w-full animate-pulse rounded bg-muted/40"
                  />
                ))}
              </div>
            ) : rows.length === 0 ? (
              <div className="rounded-lg border border-border/50 bg-secondary/20 p-8 text-center text-sm text-muted-foreground">
                No recommendations logged yet.
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm text-left">
                  <thead className="text-xs text-muted-foreground uppercase border-b border-border/50">
                    <tr>
                      <SortHeader label="Ticker" k="ticker" />
                      <SortHeader label="Source" k="source" />
                      <SortHeader label="Date" k="recommended_date" />
                      <SortHeader label="Reco Price" k="recommended_at_price" />
                      <SortHeader label="Price Now" k="price_now" />
                      <SortHeader label="Return" k="return_pct" />
                      <th className="px-4 py-3 font-semibold whitespace-nowrap">IV</th>
                      <th className="px-4 py-3 font-semibold whitespace-nowrap" title="Margin of safety vs intrinsic value">MOS</th>
                      <SortHeader label="Days" k="days_held" />
                      <th className="px-4 py-3 font-semibold">Reason</th>
                      <th className="px-2 py-3"></th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((r) => {
                      const ret = r.return_pct;
                      const retColor =
                        ret == null
                          ? "text-muted-foreground"
                          : ret >= 0
                          ? "text-primary"
                          : "text-destructive";
                      return (
                        <tr
                          key={r.id}
                          className="border-b border-border/50 hover:bg-secondary/20 transition-colors"
                        >
                          <td className="px-4 py-3">
                            <Link
                              href={`/dashboard?ticker=${encodeURIComponent(r.ticker)}`}
                              className="font-semibold text-primary hover:underline"
                            >
                              {r.ticker}
                            </Link>
                            {r.company_name && (
                              <p className="text-[11px] text-muted-foreground truncate max-w-[180px]">
                                {r.company_name}
                              </p>
                            )}
                          </td>
                          <td className="px-4 py-3">
                            <Badge variant="outline" className="text-[10px] capitalize">
                              {(r.source || "manual").replace(/_/g, " ")}
                            </Badge>
                          </td>
                          <td className="px-4 py-3 whitespace-nowrap text-muted-foreground">
                            {r.recommended_date || "—"}
                          </td>
                          <td className="px-4 py-3 font-mono">
                            {r.recommended_at_price != null
                              ? `₹${fmtNum(r.recommended_at_price)}`
                              : "—"}
                          </td>
                          <td className="px-4 py-3 font-mono">
                            {r.price_now != null ? `₹${fmtNum(r.price_now)}` : "—"}
                          </td>
                          <td className={cn("px-4 py-3 font-mono font-bold", retColor)}>
                            {fmtPct(ret)}
                          </td>
                          <td className="px-4 py-3 font-mono whitespace-nowrap">
                            {r.iv_low != null && r.iv_high != null
                              ? `₹${fmtNum(r.iv_low, 0)}–${fmtNum(r.iv_high, 0)}`
                              : r.iv_estimate != null ? `₹${fmtNum(r.iv_estimate, 0)}` : "—"}
                          </td>
                          <td className={cn("px-4 py-3 font-mono", r.upside_to_iv == null ? "text-muted-foreground" : r.upside_to_iv >= 0 ? "text-primary" : "text-destructive")}>
                            {fmtPct(r.upside_to_iv)}
                          </td>
                          <td className="px-4 py-3 font-mono text-muted-foreground">
                            {r.days_held != null ? r.days_held : "—"}
                          </td>
                          <td className="px-4 py-3 text-xs text-muted-foreground max-w-[280px]">
                            {r.reason || "—"}
                            {r.analyst_note ? <span className="block italic opacity-80 mt-0.5">{r.analyst_note}</span> : null}
                          </td>
                          <td className="px-2 py-3 text-right">
                            <button onClick={() => deleteRec(r.id)} className="text-muted-foreground hover:text-destructive" title="Remove">
                              <Trash2 className="h-4 w-4" />
                            </button>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </>
      )}
    </div>
  );
}
