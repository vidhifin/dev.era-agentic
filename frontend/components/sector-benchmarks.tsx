"use client";

import { useEffect, useMemo, useState } from "react";
import {
  Radar,
  RadarChart,
  PolarGrid,
  PolarAngleAxis,
  PolarRadiusAxis,
  ResponsiveContainer,
  Legend,
  Tooltip,
  Line,
  LineChart,
  XAxis,
  YAxis,
  CartesianGrid,
} from "recharts";
import { cn } from "@/lib/utils";
import { Badge } from "@/components/ui/badge";
import { api, ApiError } from "@/lib/api";
import { TrendingUp, TrendingDown, Minus } from "lucide-react";

// ── Backend response shape: GET /api/sector-comparison/{ticker} ──────────────
interface StockAnnualRow {
  year: number;
  eps: number | null;
  revenue: number | null;
  bvps: number | null;
  march_close: number | null;
  pe_yearend: number | null;
}
interface SectorAnnualRow {
  year: number;
  wtd_price: number | null;
  agg_eps: number | null;
  agg_pe: number | null;
  n_peers: number;
}
interface SectorComparisonResponse {
  success: boolean;
  error?: string;
  symbol?: string;
  sector?: string;
  industry?: string;
  peer_label?: string;
  stock_annual?: StockAnnualRow[];
  sector_annual?: SectorAnnualRow[];
}

const ACCENT = "oklch(0.72 0.19 160)";
const SECTOR_COLOR = "oklch(0.55 0.22 250)";

const num = (v: number | null | undefined): number | null =>
  typeof v === "number" && isFinite(v) ? v : null;

export function SectorBenchmarks({ ticker = "RELIANCE" }: { ticker?: string }) {
  const [data, setData] = useState<SectorComparisonResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);
    setData(null);

    api
      .get<SectorComparisonResponse>(
        `/api/sector-comparison/${encodeURIComponent(ticker)}`
      )
      .then((res) => {
        if (!active) return;
        if (!res || res.success === false) {
          setError(res?.error || `Sector comparison unavailable for ${ticker}`);
          return;
        }
        if (
          !res.stock_annual?.length ||
          !res.sector_annual?.length
        ) {
          setError(`Sector comparison unavailable for ${ticker}`);
          return;
        }
        setData(res);
      })
      .catch((err) => {
        if (!active) return;
        if (err instanceof ApiError || err instanceof Error) {
          setError(`Sector comparison unavailable for ${ticker}`);
        } else {
          setError(`Sector comparison unavailable for ${ticker}`);
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [ticker]);

  const peerLabel = data?.peer_label || "Sector";

  // ── Latest-year overlapping rows (stock vs sector) for radar + cards ───────
  const latest = useMemo(() => {
    if (!data?.stock_annual?.length || !data?.sector_annual?.length) return null;
    const sectorByYear = new Map(
      data.sector_annual.map((r) => [r.year, r])
    );
    // Walk stock rows newest-first; pick the most recent year present in both.
    const sorted = [...data.stock_annual].sort((a, b) => b.year - a.year);
    for (const s of sorted) {
      const sec = sectorByYear.get(s.year);
      if (sec) return { stock: s, sector: sec };
    }
    return null;
  }, [data]);

  // Radar / card metrics derived from the latest overlapping year.
  // Each metric carries the raw stock + sector value (P/E, EPS, Price).
  const metricRows = useMemo(() => {
    if (!latest) return [];
    const { stock, sector } = latest;
    const rows: { metric: string; stock: number | null; sectorMedian: number | null }[] = [
      { metric: "P/E", stock: num(stock.pe_yearend), sectorMedian: num(sector.agg_pe) },
      { metric: "EPS", stock: num(stock.eps), sectorMedian: num(sector.agg_eps) },
      { metric: "Price", stock: num(stock.march_close), sectorMedian: num(sector.wtd_price) },
    ];
    return rows.filter((r) => r.stock !== null && r.sectorMedian !== null);
  }, [latest]);

  // Radar needs comparable scales — normalise each metric to stock vs sector
  // share (0–100) so axes are on the same footing.
  const radarData = useMemo(
    () =>
      metricRows.map((r) => {
        const total = (r.stock ?? 0) + (r.sectorMedian ?? 0);
        const scale = total > 0 ? 100 / total : 0;
        return {
          metric: r.metric,
          stock: +(((r.stock ?? 0) * scale).toFixed(1)),
          sectorMedian: +(((r.sectorMedian ?? 0) * scale).toFixed(1)),
        };
      }),
    [metricRows]
  );

  // ── P/E trend over time (stock vs sector aggregate) ────────────────────────
  const trendData = useMemo(() => {
    if (!data?.stock_annual?.length || !data?.sector_annual?.length) return [];
    const sectorByYear = new Map(data.sector_annual.map((r) => [r.year, r]));
    return data.stock_annual
      .map((s) => {
        const sec = sectorByYear.get(s.year);
        return {
          year: s.year,
          stockPE: num(s.pe_yearend),
          sectorPE: sec ? num(sec.agg_pe) : null,
        };
      })
      .filter((d) => d.stockPE !== null || d.sectorPE !== null);
  }, [data]);

  const getComparison = (stock: number, median: number) => {
    if (median === 0) return { status: "inline", icon: Minus, color: "text-muted-foreground" };
    const diff = ((stock - median) / median) * 100;
    if (Math.abs(diff) < 5) return { status: "inline", icon: Minus, color: "text-muted-foreground" };
    if (diff > 0) return { status: "above", icon: TrendingUp, color: "text-primary" };
    return { status: "below", icon: TrendingDown, color: "text-destructive" };
  };

  return (
    <div className="glass-card rounded-xl p-6 animate-fade-in-delay-4">
      <div className="mb-6">
        <h3 className="text-lg font-semibold">Sector Benchmarks</h3>
        <p className="text-sm text-muted-foreground">
          {data
            ? `${data.symbol || ticker} vs ${peerLabel} Performance`
            : `${ticker} vs Sector Performance`}
        </p>
      </div>

      {error && (
        <div className="rounded-lg border border-border/50 bg-secondary/20 p-8 text-center text-sm text-muted-foreground">
          {error}
        </div>
      )}

      {!error && (
        <>
          <div className="grid gap-6 lg:grid-cols-2">
            {/* Radar Chart */}
            <div className="rounded-lg border border-border/50 bg-secondary/20 p-4">
              <h4 className="text-sm font-medium mb-4">Multi-Factor Comparison</h4>
              <div className="h-[280px]">
                {loading ? (
                  <div className="h-full w-full animate-pulse rounded-md bg-muted/40" />
                ) : (
                  <ResponsiveContainer width="100%" height="100%">
                    <RadarChart data={radarData}>
                      <PolarGrid stroke="var(--border)" />
                      <PolarAngleAxis
                        dataKey="metric"
                        tick={{ fill: "var(--muted-foreground)", fontSize: 10 }}
                      />
                      <PolarRadiusAxis
                        angle={30}
                        tick={{ fill: "var(--muted-foreground)", fontSize: 10 }}
                      />
                      <Radar
                        name={data?.symbol || ticker}
                        dataKey="stock"
                        stroke={ACCENT}
                        fill={ACCENT}
                        fillOpacity={0.3}
                      />
                      <Radar
                        name={peerLabel}
                        dataKey="sectorMedian"
                        stroke={SECTOR_COLOR}
                        fill={SECTOR_COLOR}
                        fillOpacity={0.2}
                      />
                      <Legend wrapperStyle={{ fontSize: "12px" }} />
                      <Tooltip
                        contentStyle={{
                          backgroundColor: "var(--popover)",
                          border: "1px solid var(--border)",
                          borderRadius: "8px",
                        }}
                        labelStyle={{ color: "var(--popover-foreground)" }}
                      />
                    </RadarChart>
                  </ResponsiveContainer>
                )}
              </div>
            </div>

            {/* Trend Chart — P/E over time */}
            <div className="rounded-lg border border-border/50 bg-secondary/20 p-4">
              <h4 className="text-sm font-medium mb-4">P/E Trend</h4>
              <div className="h-[280px]">
                {loading ? (
                  <div className="h-full w-full animate-pulse rounded-md bg-muted/40" />
                ) : (
                  <ResponsiveContainer width="100%" height="100%">
                    <LineChart data={trendData}>
                      <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
                      <XAxis
                        dataKey="year"
                        axisLine={false}
                        tickLine={false}
                        tick={{ fill: "var(--muted-foreground)", fontSize: 10 }}
                      />
                      <YAxis
                        axisLine={false}
                        tickLine={false}
                        tick={{ fill: "var(--muted-foreground)", fontSize: 10 }}
                        width={40}
                      />
                      <Tooltip
                        contentStyle={{
                          backgroundColor: "var(--popover)",
                          border: "1px solid var(--border)",
                          borderRadius: "8px",
                        }}
                        labelStyle={{ color: "var(--popover-foreground)" }}
                      />
                      <Legend wrapperStyle={{ fontSize: "12px" }} />
                      <Line
                        name={data?.symbol || ticker}
                        type="monotone"
                        dataKey="stockPE"
                        stroke={ACCENT}
                        strokeWidth={2}
                        dot={false}
                        connectNulls
                      />
                      <Line
                        name={peerLabel}
                        type="monotone"
                        dataKey="sectorPE"
                        stroke={SECTOR_COLOR}
                        strokeWidth={2}
                        dot={false}
                        connectNulls
                      />
                    </LineChart>
                  </ResponsiveContainer>
                )}
              </div>
            </div>
          </div>

          {/* Comparison Cards */}
          {!loading && metricRows.length > 0 && (
            <div className="mt-6 grid grid-cols-2 gap-3 sm:grid-cols-3">
              {metricRows.map((row) => {
                const stockVal = row.stock ?? 0;
                const medianVal = row.sectorMedian ?? 0;
                const comparison = getComparison(stockVal, medianVal);
                const Icon = comparison.icon;

                return (
                  <div
                    key={row.metric}
                    className="rounded-lg border border-border/50 bg-secondary/20 p-3"
                  >
                    <p className="text-[10px] text-muted-foreground uppercase tracking-wider truncate">
                      {row.metric}
                    </p>
                    <div className="mt-1 flex items-center justify-between">
                      <span className="font-semibold font-mono">
                        {stockVal.toLocaleString("en-IN", { maximumFractionDigits: 2 })}
                      </span>
                      <div className={cn("flex items-center gap-1", comparison.color)}>
                        <Icon className="h-3 w-3" />
                        <Badge
                          variant="outline"
                          className={cn(
                            "text-[9px] border-current px-1",
                            comparison.color
                          )}
                        >
                          {comparison.status === "above"
                            ? "Above"
                            : comparison.status === "below"
                            ? "Below"
                            : "Inline"}
                        </Badge>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </>
      )}
    </div>
  );
}
