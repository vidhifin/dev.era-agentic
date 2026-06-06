"use client";

import { useEffect, useMemo, useState } from "react";
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { GitCompare, Loader2 } from "lucide-react";

const API = process.env.NEXT_PUBLIC_API_URL || "";

interface IndexCmp {
  success: boolean;
  symbol: string;
  index_symbol: string;
  index_name: string;
  stock_weight_pct: number | null;
  stock_dates: string[];
  stock_close: (number | null)[];
  index_dates: string[];
  index_close: (number | null)[];
}

const RANGES = [
  { label: "1Y", days: 250 },
  { label: "3Y", days: 750 },
  { label: "5Y", days: 1250 },
  { label: "MAX", days: 0 },
] as const;

// Index a numeric series to 100 at its first non-null value.
function rebase(values: (number | null)[]): (number | null)[] {
  const base = values.find((v) => v != null && v > 0);
  if (!base) return values.map(() => null);
  return values.map((v) => (v != null ? (v / base) * 100 : null));
}

export function IndexComparisonChart({ ticker }: { ticker: string }) {
  const [data, setData] = useState<IndexCmp | null>(null);
  const [loading, setLoading] = useState(true);
  const [unavailable, setUnavailable] = useState(false);
  const [range, setRange] = useState<(typeof RANGES)[number]["label"]>("3Y");

  useEffect(() => {
    let alive = true;
    setLoading(true);
    setUnavailable(false);
    fetch(`${API}/api/index-cmp/${encodeURIComponent(ticker)}`)
      .then((r) => (r.ok ? r.json() : Promise.reject(r.status)))
      .then((d) => {
        if (!alive) return;
        if (d?.success) setData(d);
        else setUnavailable(true);
      })
      .catch(() => alive && setUnavailable(true))
      .finally(() => alive && setLoading(false));
    return () => {
      alive = false;
    };
  }, [ticker]);

  const chartData = useMemo(() => {
    if (!data) return [];
    // Align the index series onto the stock's date axis (both are daily, sorted).
    const idxMap = new Map<string, number | null>();
    data.index_dates.forEach((d, i) => idxMap.set(d, data.index_close[i]));

    let dates = data.stock_dates;
    let stock = data.stock_close;
    const cfg = RANGES.find((r) => r.label === range)!;
    if (cfg.days > 0 && dates.length > cfg.days) {
      dates = dates.slice(-cfg.days);
      stock = stock.slice(-cfg.days);
    }
    const idxAligned = dates.map((d) => idxMap.get(d) ?? null);

    const stockR = rebase(stock);
    const idxR = rebase(idxAligned);
    return dates.map((d, i) => ({
      date: d,
      stock: stockR[i] != null ? Number(stockR[i]!.toFixed(1)) : null,
      index: idxR[i] != null ? Number(idxR[i]!.toFixed(1)) : null,
    }));
  }, [data, range]);

  if (loading) {
    return (
      <div className="glass-card rounded-2xl p-5 shadow-soft flex items-center justify-center h-48">
        <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />
      </div>
    );
  }
  if (unavailable || !data) return null; // index data not built — hide silently

  // Final relative performance for the header readout
  const last = chartData[chartData.length - 1];
  const outperf =
    last && last.stock != null && last.index != null ? last.stock - last.index : null;

  return (
    <div className="glass-card rounded-2xl p-5 shadow-soft">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2 mb-4">
        <div>
          <h3 className="text-base font-semibold flex items-center gap-2">
            <GitCompare className="h-4 w-4 text-primary" /> {data.symbol} vs {data.index_name}
          </h3>
          <p className="text-xs text-muted-foreground mt-0.5">
            Both rebased to 100 at start of range
            {data.stock_weight_pct != null
              ? ` · ${data.symbol} is ${data.stock_weight_pct.toFixed(2)}% of the index`
              : ""}
            {outperf != null && (
              <span className={outperf >= 0 ? " text-green-500" : " text-destructive"}>
                {" · "}
                {outperf >= 0 ? "outperformed" : "lagged"} by {Math.abs(outperf).toFixed(1)} pts
              </span>
            )}
          </p>
        </div>
        <div className="flex gap-1">
          {RANGES.map((r) => (
            <button
              key={r.label}
              onClick={() => setRange(r.label)}
              className={
                "rounded-md px-2.5 py-1 text-xs font-medium transition-colors " +
                (range === r.label
                  ? "bg-primary text-primary-foreground"
                  : "border border-border/60 text-muted-foreground hover:bg-secondary/40")
              }
            >
              {r.label}
            </button>
          ))}
        </div>
      </div>
      <ResponsiveContainer width="100%" height={280}>
        <LineChart data={chartData} margin={{ top: 4, right: 8, left: -8, bottom: 0 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="hsl(var(--border))" opacity={0.3} />
          <XAxis
            dataKey="date"
            tick={{ fontSize: 11 }}
            stroke="hsl(var(--muted-foreground))"
            minTickGap={48}
            tickFormatter={(d: string) => (d || "").slice(0, 7)}
          />
          <YAxis tick={{ fontSize: 11 }} stroke="hsl(var(--muted-foreground))" width={44} />
          <Tooltip
            contentStyle={{
              background: "hsl(var(--card))",
              border: "1px solid hsl(var(--border))",
              borderRadius: 12,
              fontSize: 12,
            }}
            formatter={(v: number, name: string) => [
              v != null ? Number(v).toFixed(1) : "—",
              name === "stock" ? data.symbol : data.index_name,
            ]}
          />
          <Line
            type="monotone"
            dataKey="stock"
            stroke="#6366f1"
            dot={false}
            strokeWidth={2}
            connectNulls
            name="stock"
          />
          <Line
            type="monotone"
            dataKey="index"
            stroke="#94a3b8"
            dot={false}
            strokeWidth={1.5}
            connectNulls
            name="index"
          />
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}
