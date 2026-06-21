"use client";

import { useEffect, useMemo, useState } from "react";
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { TrendingUp, Loader2 } from "lucide-react";

const API = process.env.NEXT_PUBLIC_API_URL || "";

interface IndexSummary {
  symbol: string;
  name: string;
  value: number;
  change_pct: number | null;
}

const RANGES = [
  { label: "1Y", years: 1 },
  { label: "3Y", years: 3 },
  { label: "5Y", years: 5 },
] as const;

const CHARTS = [
  { metric: "nifty50", name: "Nifty 50" },
  { metric: "bse_sensex", name: "Sensex" },
] as const;

function fromDate(years: number): string {
  const d = new Date();
  d.setFullYear(d.getFullYear() - years);
  return d.toISOString().slice(0, 10);
}

function IndexChart({ name, series }: { name: string; series: { date: string; value: number }[] }) {
  const last = series[series.length - 1]?.value;
  const first = series[0]?.value;
  const chg = first && last ? ((last - first) / first) * 100 : null;
  const up = (chg ?? 0) >= 0;
  const accent = up ? "var(--chart-2)" : "var(--chart-3)"; // green up / red down
  const gid = `g-${name.replace(/\s+/g, "")}-${up ? "u" : "d"}`;
  return (
    <div className="glass-card rounded-2xl p-4 sm:p-5 shadow-soft">
      <div className="flex items-baseline justify-between mb-3">
        <h3 className="text-base font-semibold">{name}</h3>
        <div className="text-right">
          <div className="font-mono font-semibold">{last != null ? last.toLocaleString("en-IN", { maximumFractionDigits: 2 }) : "—"}</div>
          {chg != null && (
            <div className="text-xs font-medium" style={{ color: accent }}>
              {chg >= 0 ? "+" : ""}{chg.toFixed(1)}% over range
            </div>
          )}
        </div>
      </div>
      <ResponsiveContainer width="100%" height={220}>
        <AreaChart data={series} margin={{ top: 4, right: 8, left: -6, bottom: 0 }}>
          <defs>
            <linearGradient id={gid} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={accent} stopOpacity={0.22} />
              <stop offset="100%" stopColor={accent} stopOpacity={0} />
            </linearGradient>
          </defs>
          <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" strokeOpacity={0.4} />
          <XAxis dataKey="date" tick={{ fontSize: 11, fill: "var(--muted-foreground)" }} stroke="var(--border)" minTickGap={48} tickFormatter={(d: string) => (d || "").slice(0, 7)} />
          <YAxis tick={{ fontSize: 11, fill: "var(--muted-foreground)" }} stroke="var(--border)" width={52} domain={["auto", "auto"]} tickFormatter={(v: number) => v.toLocaleString("en-IN")} />
          <Tooltip
            contentStyle={{ background: "var(--popover)", border: "1px solid var(--border)", borderRadius: 10, fontSize: 12, color: "var(--popover-foreground)" }}
            formatter={(v: number) => [Number(v).toLocaleString("en-IN", { maximumFractionDigits: 2 }), name]}
          />
          <Area type="monotone" dataKey="value" stroke={accent} strokeWidth={2} fill={`url(#${gid})`} dot={false} isAnimationActive={false} />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  );
}

export function MarketOverview() {
  const [indices, setIndices] = useState<IndexSummary[]>([]);
  const [series, setSeries] = useState<Record<string, { date: string; value: number }[]>>({});
  const [range, setRange] = useState<(typeof RANGES)[number]["label"]>("1Y");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    fetch(`${API}/api/indices/summary`).then((r) => r.json()).then((d) => setIndices(Array.isArray(d) ? d : [])).catch(() => {});
  }, []);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    const years = RANGES.find((r) => r.label === range)!.years;
    fetch(`${API}/api/macro?metrics=nifty50,bse_sensex&from_date=${fromDate(years)}`)
      .then((r) => r.json())
      .then((d) => { if (alive) setSeries(d?.metrics || {}); })
      .catch(() => {})
      .finally(() => alive && setLoading(false));
    return () => { alive = false; };
  }, [range]);

  return (
    <div className="space-y-5">
      <div className="flex items-center justify-between gap-3 flex-wrap">
        <h2 className="text-lg font-semibold flex items-center gap-2">
          <TrendingUp className="h-5 w-5 text-primary" /> Market Overview
        </h2>
        <div className="flex gap-1">
          {RANGES.map((r) => (
            <button
              key={r.label}
              onClick={() => setRange(r.label)}
              className={"rounded-md px-2.5 py-1 text-xs font-medium transition-colors " +
                (range === r.label ? "bg-primary text-primary-foreground" : "border border-border/60 text-muted-foreground hover:bg-secondary/40")}
            >
              {r.label}
            </button>
          ))}
        </div>
      </div>

      {/* Index summary strip */}
      {indices.length > 0 && (
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
          {indices.map((ix) => (
            <div key={ix.symbol} className="glass-card rounded-xl px-4 py-3">
              <div className="text-xs text-muted-foreground">{ix.name}</div>
              <div className="mt-0.5 flex items-baseline gap-2">
                <span className="text-lg font-bold font-mono">{ix.value?.toLocaleString("en-IN")}</span>
                {ix.change_pct != null && (
                  <span className={"text-xs font-medium " + (ix.change_pct >= 0 ? "text-green-500" : "text-destructive")}>
                    {ix.change_pct >= 0 ? "+" : ""}{ix.change_pct}%
                  </span>
                )}
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Index charts */}
      {loading ? (
        <div className="flex items-center justify-center py-20 text-muted-foreground"><Loader2 className="h-6 w-6 animate-spin" /></div>
      ) : (
        <div className="grid gap-5 lg:grid-cols-2">
          {CHARTS.map((c) => (
            <IndexChart key={c.metric} name={c.name} color={c.color} series={series[c.metric] || []} />
          ))}
        </div>
      )}

      <p className="text-center text-sm text-muted-foreground pt-2">
        Search a ticker above to open a company&rsquo;s analysis.
      </p>
    </div>
  );
}
