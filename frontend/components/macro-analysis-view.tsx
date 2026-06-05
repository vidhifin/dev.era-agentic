"use client";

import { useEffect, useMemo, useState } from "react";
import { cn } from "@/lib/utils";
import { Badge } from "@/components/ui/badge";
import { api } from "@/lib/api";
import {
  TrendingUp,
  TrendingDown,
  Activity,
  DollarSign,
  Percent,
  BarChart3,
  Globe,
  Building,
} from "lucide-react";
import {
  Line,
  LineChart,
  ResponsiveContainer,
  XAxis,
  YAxis,
  Tooltip,
  CartesianGrid,
  Area,
  AreaChart,
} from "recharts";

// Macro metrics surfaced as indicator cards. `key` matches macro_data.metric.
const INDICATOR_METRICS: { key: string; name: string; format: (v: number) => string; inverse?: boolean }[] = [
  { key: "nifty50",             name: "Nifty 50",   format: (v) => v.toLocaleString("en-IN", { maximumFractionDigits: 2 }) },
  { key: "bse_sensex",          name: "Sensex",     format: (v) => v.toLocaleString("en-IN", { maximumFractionDigits: 2 }) },
  { key: "india_vix",           name: "India VIX",  format: (v) => v.toFixed(2), inverse: true },
  { key: "usd_inr",             name: "USD/INR",    format: (v) => v.toFixed(2), inverse: true },
  { key: "india_repo_rate_pct", name: "Repo Rate",  format: (v) => `${v.toFixed(2)}%`, inverse: true },
  { key: "brent_crude_usd",     name: "Brent Crude", format: (v) => `$${v.toFixed(2)}`, inverse: true },
];

type MacroSeries = Record<string, { date: string; value: number }[]>;

const fiiData = [
  { month: "Jul", fii: -2500, dii: 3200 },
  { month: "Aug", fii: -1800, dii: 2900 },
  { month: "Sep", fii: -3200, dii: 4100 },
  { month: "Oct", fii: -4500, dii: 5200 },
  { month: "Nov", fii: -2100, dii: 3500 },
  { month: "Dec", fii: -1245, dii: 2800 },
];

const getIcon = (name: string) => {
  if (name.includes("Nifty") || name.includes("Sensex")) return BarChart3;
  if (name.includes("VIX")) return Activity;
  if (name.includes("USD") || name.includes("INR")) return DollarSign;
  if (name.includes("G-Sec") || name.includes("%")) return Percent;
  if (name.includes("FII")) return Globe;
  return Building;
};

export function MacroAnalysisView() {
  const [series, setSeries] = useState<MacroSeries>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let mounted = true;
    const metrics = INDICATOR_METRICS.map((m) => m.key).join(",");
    setLoading(true);
    setError(null);
    api
      .get<{ metrics: MacroSeries }>(`/api/macro?metrics=${metrics}`)
      .then((res) => {
        if (mounted) setSeries(res.metrics || {});
      })
      .catch((e) => {
        if (mounted) setError(e?.message || "Failed to load macro data");
      })
      .finally(() => {
        if (mounted) setLoading(false);
      });
    return () => {
      mounted = false;
    };
  }, []);

  // Derive indicator cards: latest value + % change vs previous data point.
  const indicators = useMemo(() => {
    return INDICATOR_METRICS.map((m) => {
      const points = series[m.key] || [];
      const last = points.length > 0 ? points[points.length - 1] : null;
      const prev = points.length > 1 ? points[points.length - 2] : null;
      const value = last ? m.format(last.value) : "—";
      let change = "";
      let isPositive = true;
      if (last && prev && prev.value !== 0) {
        const pct = ((last.value - prev.value) / Math.abs(prev.value)) * 100;
        const up = pct >= 0;
        change = `${up ? "+" : ""}${pct.toFixed(2)}%`;
        // For "inverse" metrics (VIX, USD/INR, rates, crude) a rise is unfavourable.
        isPositive = m.inverse ? !up : up;
      }
      return { name: m.name, value, change, isPositive };
    });
  }, [series]);

  // Nifty chart: live time series (date + value) downsampled for readability.
  const niftyData = useMemo(() => {
    const points = series["nifty50"] || [];
    if (points.length === 0) return [];
    const step = Math.max(1, Math.floor(points.length / 60));
    return points
      .filter((_, i) => i % step === 0 || i === points.length - 1)
      .map((p) => ({ date: p.date, value: p.value }));
  }, [series]);

  return (
    <div className="space-y-6 animate-fade-in">
      {/* Header */}
      <div>
        <h1 className="text-2xl font-bold">Macro Analysis</h1>
        <p className="text-sm text-muted-foreground">
          Market-wide indicators and economic data
        </p>
      </div>

      {error && (
        <div className="glass-card rounded-xl border border-destructive/30 p-4 text-sm text-destructive">
          {error}
        </div>
      )}
      {loading && !error && (
        <div className="glass-card rounded-xl p-4 text-sm text-muted-foreground">
          Loading macro data…
        </div>
      )}

      {/* Key Indicators Grid */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {indicators.map((indicator, index) => {
          const Icon = getIcon(indicator.name);
          return (
            <div
              key={indicator.name}
              className={cn(
                "glass-card rounded-xl p-5 transition-all duration-300 hover:border-primary/30",
                `animate-fade-in-delay-${Math.min(index, 4)}`
              )}
            >
              <div className="flex items-start justify-between">
                <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-secondary/50">
                  <Icon className="h-5 w-5 text-muted-foreground" />
                </div>
                {indicator.change && (
                  <Badge
                    variant="outline"
                    className={cn(
                      "text-xs",
                      indicator.isPositive
                        ? "border-primary/30 text-primary"
                        : "border-destructive/30 text-destructive"
                    )}
                  >
                    {indicator.isPositive ? (
                      <TrendingUp className="h-3 w-3 mr-1" />
                    ) : (
                      <TrendingDown className="h-3 w-3 mr-1" />
                    )}
                    {indicator.change}
                  </Badge>
                )}
              </div>
              <p className="mt-3 text-sm text-muted-foreground">{indicator.name}</p>
              <p className="mt-1 text-2xl font-bold font-mono">{indicator.value}</p>
            </div>
          );
        })}
      </div>

      {/* Charts */}
      <div className="grid gap-6 lg:grid-cols-2">
        {/* Nifty 50 Chart */}
        <div className="glass-card rounded-xl p-6">
          <h3 className="text-lg font-semibold mb-4">Nifty 50 - YTD Performance</h3>
          <div className="h-[250px]">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={niftyData}>
                <defs>
                  <linearGradient id="niftyGradient" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor="oklch(0.72 0.19 160)" stopOpacity={0.3} />
                    <stop offset="100%" stopColor="oklch(0.72 0.19 160)" stopOpacity={0} />
                  </linearGradient>
                </defs>
                <CartesianGrid
                  strokeDasharray="3 3"
                  stroke="var(--border)"
                  vertical={false}
                />
                <XAxis
                  dataKey="date"
                  axisLine={false}
                  tickLine={false}
                  tick={{ fill: "var(--muted-foreground)", fontSize: 12 }}
                  tickFormatter={(val: string) =>
                    val && val.length >= 7
                      ? new Date(val).toLocaleDateString("en-US", { month: "short", year: "2-digit" })
                      : val
                  }
                  minTickGap={32}
                />
                <YAxis
                  axisLine={false}
                  tickLine={false}
                  tick={{ fill: "var(--muted-foreground)", fontSize: 12 }}
                  domain={["dataMin - 500", "dataMax + 500"]}
                />
                <Tooltip
                  contentStyle={{
                    backgroundColor: "var(--popover)",
                    border: "1px solid var(--border)",
                    borderRadius: "8px",
                  }}
                  labelStyle={{ color: "var(--popover-foreground)" }}
                  formatter={(value: number) => [value.toLocaleString("en-IN"), "Nifty 50"]}
                />
                <Area
                  type="monotone"
                  dataKey="value"
                  stroke="oklch(0.72 0.19 160)"
                  strokeWidth={2}
                  fill="url(#niftyGradient)"
                />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </div>

        {/* FII/DII Flow Chart */}
        <div className="glass-card rounded-xl p-6">
          <h3 className="text-lg font-semibold mb-4">FII/DII Monthly Flows (₹ Cr)</h3>
          <div className="h-[250px]">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={fiiData}>
                <CartesianGrid
                  strokeDasharray="3 3"
                  stroke="var(--border)"
                  vertical={false}
                />
                <XAxis
                  dataKey="month"
                  axisLine={false}
                  tickLine={false}
                  tick={{ fill: "var(--muted-foreground)", fontSize: 12 }}
                />
                <YAxis
                  axisLine={false}
                  tickLine={false}
                  tick={{ fill: "var(--muted-foreground)", fontSize: 12 }}
                />
                <Tooltip
                  contentStyle={{
                    backgroundColor: "var(--popover)",
                    border: "1px solid var(--border)",
                    borderRadius: "8px",
                  }}
                  labelStyle={{ color: "var(--popover-foreground)" }}
                />
                <Line
                  type="monotone"
                  dataKey="fii"
                  name="FII"
                  stroke="oklch(0.65 0.22 15)"
                  strokeWidth={2}
                  dot={{ fill: "oklch(0.65 0.22 15)", strokeWidth: 0 }}
                />
                <Line
                  type="monotone"
                  dataKey="dii"
                  name="DII"
                  stroke="oklch(0.72 0.19 160)"
                  strokeWidth={2}
                  dot={{ fill: "oklch(0.72 0.19 160)", strokeWidth: 0 }}
                />
              </LineChart>
            </ResponsiveContainer>
          </div>
          <div className="mt-4 flex justify-center gap-6 text-sm">
            <div className="flex items-center gap-2">
              <div className="h-3 w-3 rounded-full bg-[oklch(0.65_0.22_15)]" />
              <span className="text-muted-foreground">FII (Foreign)</span>
            </div>
            <div className="flex items-center gap-2">
              <div className="h-3 w-3 rounded-full bg-[oklch(0.72_0.19_160)]" />
              <span className="text-muted-foreground">DII (Domestic)</span>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
