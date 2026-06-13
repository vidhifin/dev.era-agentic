"use client";

import { useState, useMemo } from "react";
import {
  Area,
  Bar,
  ComposedChart,
  Line,
  ReferenceLine,
  ResponsiveContainer,
  XAxis,
  YAxis,
  Tooltip,
  CartesianGrid,
} from "recharts";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";

const TIME_RANGES = ["1W", "1M", "6M", "YTD", "1Y", "5Y", "MAX"] as const;
type Range = (typeof TIME_RANGES)[number];

// Keep render cost bounded — sample long ranges down to ~700 points.
function downsample<T>(arr: T[], max = 700): T[] {
  if (arr.length <= max) return arr;
  const step = Math.ceil(arr.length / max);
  const out: T[] = [];
  for (let i = 0; i < arr.length; i += step) out.push(arr[i]);
  if (out[out.length - 1] !== arr[arr.length - 1]) out.push(arr[arr.length - 1]);
  return out;
}

// One tick per natural bucket (day / month / year by range) → no repeated labels.
function computeTicks(data: any[], range: Range): string[] {
  if (!data.length) return [];
  const seen = new Set<string>();
  const ticks: string[] = [];
  for (const d of data) {
    const dt = new Date(d.date);
    let key: string;
    if (range === "1W" || range === "1M") key = String(d.date).slice(0, 10);          // daily
    else if (range === "5Y" || range === "MAX") key = String(dt.getFullYear());        // yearly
    else key = String(d.date).slice(0, 7);                                             // monthly
    if (!seen.has(key)) { seen.add(key); ticks.push(d.date); }
  }
  const MAX_TICKS = 12;
  if (ticks.length > MAX_TICKS) {
    const step = Math.ceil(ticks.length / MAX_TICKS);
    return ticks.filter((_, i) => i % step === 0);
  }
  return ticks;
}

function fmtVolume(v: number | null | undefined): string {
  if (v == null) return "—";
  const n = Number(v);
  if (n >= 1e7) return `${(n / 1e7).toFixed(2)} Cr`;
  if (n >= 1e5) return `${(n / 1e5).toFixed(2)} L`;
  return n.toLocaleString("en-IN");
}

function ChartTooltip({ active, payload }: any) {
  if (!active || !payload?.length) return null;
  const p = payload[0]?.payload;
  if (!p) return null;
  const d = new Date(p.date);
  const dateStr = d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
  const rs = (v: number | null | undefined) =>
    v == null ? "—" : `₹${Number(v).toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;
  const Row = ({ label, value, accent }: { label: string; value: string; accent?: boolean }) => (
    <div className="flex items-center justify-between gap-6">
      <span className="text-muted-foreground">{label}</span>
      <span className={cn("font-mono font-medium", accent && "text-primary")}>{value}</span>
    </div>
  );
  return (
    <div className="rounded-lg border border-border bg-popover px-3 py-2 text-xs shadow-lg space-y-0.5 min-w-[180px]">
      <div className="font-semibold text-popover-foreground pb-1">{dateStr}</div>
      <Row label="Close" value={rs(p.price)} accent />
      {p.open != null && <Row label="Open" value={rs(p.open)} />}
      {p.high != null && <Row label="High" value={rs(p.high)} />}
      {p.low != null && <Row label="Low" value={rs(p.low)} />}
      <Row label="Volume" value={fmtVolume(p.volume)} />
      <Row label="P/E" value={p.pe ? `${p.pe}x` : "—"} />
      <Row label="EPS" value={p.eps ? `₹${p.eps}` : "—"} />
    </div>
  );
}

const LegendDot = ({ color, label }: { color: string; label: string }) => (
  <span className="flex items-center gap-1.5 text-xs text-muted-foreground">
    <span className="h-2.5 w-2.5 rounded-full" style={{ background: color }} />
    {label}
  </span>
);

export function StockChart({ data, name = "Price" }: { data?: any[]; name?: string }) {
  const [activeRange, setActiveRange] = useState<Range>("1Y");

  const { chartData, ticks, fmtTick, priceDomain, peDomain } = useMemo(() => {
    const raw = data || [];
    if (!raw.length) return { chartData: [] as any[], ticks: [] as string[], fmtTick: (v: string) => v, priceDomain: ["auto", "auto"] as any, peDomain: ["auto", "auto"] as any };

    const sorted = [...raw].sort((a, b) => new Date(a.date).getTime() - new Date(b.date).getTime());
    const lastDate = new Date(sorted[sorted.length - 1].date);
    const from = new Date(lastDate);
    switch (activeRange) {
      case "1W": from.setDate(from.getDate() - 7); break;
      case "1M": from.setMonth(from.getMonth() - 1); break;
      case "6M": from.setMonth(from.getMonth() - 6); break;
      case "YTD": from.setMonth(0); from.setDate(1); break;
      case "1Y": from.setFullYear(from.getFullYear() - 1); break;
      case "5Y": from.setFullYear(from.getFullYear() - 5); break;
      case "MAX": default: from.setFullYear(from.getFullYear() - 100); break;
    }
    let filtered = sorted.filter((d) => new Date(d.date) >= from);
    if (filtered.length < 2 && sorted.length >= 2) filtered = sorted.slice(-10);

    const sampled = downsample(filtered).map((d) => ({
      ...d,
      pe: d.pe && d.pe > 0 ? d.pe : null,
      eps: d.eps && d.eps > 0 ? d.eps : null,
    }));

    const fmt = (val: string) => {
      const dt = new Date(val);
      if (activeRange === "1W" || activeRange === "1M")
        return dt.toLocaleDateString("en-GB", { day: "numeric", month: "short" });
      if (activeRange === "5Y" || activeRange === "MAX") return String(dt.getFullYear());
      return dt.toLocaleDateString("en-US", { month: "short", year: "2-digit" });
    };

    // Proportional Y-domains so short ranges (e.g. 1W) aren't flattened by a fixed
    // ±50 pad. Pad = 8% of the value span (with sane floors), rounded to 2 dp.
    const domainFor = (vals: number[], floorAtZero: boolean): any => {
      const v = vals.filter((n) => typeof n === "number" && !isNaN(n));
      if (!v.length) return ["auto", "auto"];
      const lo = Math.min(...v), hi = Math.max(...v);
      const pad = Math.max((hi - lo) * 0.08, Math.abs(hi) * 0.01, 0.5);
      const min = floorAtZero ? Math.max(0, lo - pad) : lo - pad;
      return [Math.floor((min) * 100) / 100, Math.ceil((hi + pad) * 100) / 100];
    };
    const priceDomain = domainFor(sampled.map((d) => d.price), false);
    const peDomain = domainFor(sampled.map((d) => d.pe).filter((x: any) => x != null) as number[], true);

    return { chartData: sampled, ticks: computeTicks(sampled, activeRange), fmtTick: fmt, priceDomain, peDomain };
  }, [data, activeRange]);

  const hasEps = chartData.some((d) => d.eps != null);
  const hasPe = chartData.some((d) => d.pe != null);
  const lastPrice = chartData.length ? chartData[chartData.length - 1].price : null;

  // Monospace axis ticks for the terminal feel.
  const axisTick = (color: string, size = 11) => ({ fill: color, fontSize: size, fontFamily: "var(--font-geist-mono)" });

  return (
    <div className="glass-card rounded-xl p-6 animate-fade-in-delay-1 relative overflow-hidden">
      {/* POI-style corner targeting brackets */}
      <span aria-hidden="true" className="pointer-events-none absolute left-2 top-2 h-4 w-4 border-l-2 border-t-2 border-primary/50 rounded-tl" />
      <span aria-hidden="true" className="pointer-events-none absolute right-2 top-2 h-4 w-4 border-r-2 border-t-2 border-primary/50 rounded-tr" />
      <span aria-hidden="true" className="pointer-events-none absolute left-2 bottom-2 h-4 w-4 border-l-2 border-b-2 border-primary/50 rounded-bl" />
      <span aria-hidden="true" className="pointer-events-none absolute right-2 bottom-2 h-4 w-4 border-r-2 border-b-2 border-primary/50 rounded-br" />
      {/* Header */}
      <div className="mb-4 flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h3 className="text-lg font-semibold">Price &amp; Fundamentals</h3>
          <p className="text-sm text-muted-foreground">Split/bonus-adjusted — price, trailing P/E &amp; annual EPS</p>
        </div>
        <div className="flex gap-1 rounded-lg bg-secondary/50 p-1 overflow-x-auto no-scrollbar">
          {TIME_RANGES.map((range) => (
            <Button
              key={range}
              variant="ghost"
              size="sm"
              onClick={() => setActiveRange(range)}
              className={cn(
                "h-7 px-3 text-xs font-medium transition-all shrink-0",
                activeRange === range ? "bg-primary/20 text-primary" : "text-muted-foreground hover:text-foreground",
              )}
            >
              {range}
            </Button>
          ))}
        </div>
      </div>

      {/* Legend */}
      <div className="mb-3 flex flex-wrap items-center gap-4">
        <LegendDot color="var(--chart-1)" label={name} />
        {hasPe && <LegendDot color="#8b5cf6" label="P/E (trailing)" />}
        {hasEps && <LegendDot color="var(--chart-2)" label="Annual EPS" />}
      </div>

      {/* Main chart: price (right ₹) + P/E (left x) */}
      <div className="h-[290px] w-full">
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart data={chartData} margin={{ top: 5, right: 0, left: 0, bottom: 0 }}>
            <defs>
              <linearGradient id="priceGradient" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor="var(--chart-1)" stopOpacity={0.18} />
                <stop offset="100%" stopColor="var(--chart-1)" stopOpacity={0} />
              </linearGradient>
            </defs>
            <CartesianGrid strokeDasharray="2 6" stroke="var(--border)" strokeOpacity={0.35} vertical={false} />
            <XAxis
              dataKey="date" ticks={ticks} tickFormatter={fmtTick} hide={hasEps}
              axisLine={false} tickLine={false} tick={axisTick("var(--muted-foreground)")}
              interval={0} minTickGap={10}
            />
            <YAxis
              yAxisId="pe"
              orientation="left"
              width={48}
              axisLine={false}
              tickLine={false}
              tick={axisTick("#8b5cf6")}
              tickFormatter={(v) => `${v}x`}
              domain={peDomain}
              allowDecimals={false}
            />
            <YAxis
              yAxisId="price"
              orientation="right"
              width={60}
              axisLine={false}
              tickLine={false}
              tick={axisTick("var(--muted-foreground)")}
              tickFormatter={(v) => `₹${Number(v).toLocaleString("en-IN")}`}
              domain={priceDomain}
            />
            {/* Hidden axis that squeezes volume into the bottom ~20% of the panel. */}
            <YAxis yAxisId="vol" hide domain={[0, (max: number) => (max > 0 ? max * 5 : 1)]} />
            <Tooltip content={<ChartTooltip />} cursor={{ stroke: "var(--chart-1)", strokeWidth: 1, strokeOpacity: 0.5, strokeDasharray: "3 3" }} />
            {/* Volume bars — dim gold, behind the price line */}
            <Bar yAxisId="vol" dataKey="volume" barSize={3} fill="var(--chart-1)" fillOpacity={0.12} isAnimationActive={false} />
            {/* Soft glow: a wide, faint gold underlay beneath the main line */}
            <Line yAxisId="price" type="natural" dataKey="price" stroke="var(--chart-1)" strokeWidth={6} strokeOpacity={0.12} dot={false} isAnimationActive={false} legendType="none" />
            <Area
              yAxisId="price"
              type="natural"
              dataKey="price"
              stroke="var(--chart-1)"
              strokeWidth={2}
              strokeLinecap="round"
              strokeLinejoin="round"
              fill="url(#priceGradient)"
              isAnimationActive={false}
              activeDot={{ r: 4, fill: "var(--chart-1)", stroke: "var(--background)", strokeWidth: 1.5 }}
            />
            {lastPrice != null && (
              <ReferenceLine
                yAxisId="price"
                y={lastPrice}
                stroke="var(--chart-1)"
                strokeDasharray="2 4"
                strokeOpacity={0.5}
                label={{ value: `₹${Number(lastPrice).toLocaleString("en-IN")}`, position: "right", fill: "var(--chart-1)", fontSize: 11, fontWeight: 700, fontFamily: "var(--font-geist-mono)" }}
              />
            )}
            <Line
              yAxisId="pe"
              type="natural"
              dataKey="pe"
              stroke="#8b5cf6"
              strokeWidth={1.5}
              strokeOpacity={0.85}
              strokeLinecap="round"
              dot={false}
              connectNulls
              isAnimationActive={false}
            />
          </ComposedChart>
        </ResponsiveContainer>
      </div>

      {/* Bottom strip: annual EPS bands (shares x-axis layout with the main chart) */}
      {hasEps && (
        <div className="h-[88px] w-full mt-1">
          <ResponsiveContainer width="100%" height="100%">
            <ComposedChart data={chartData} margin={{ top: 4, right: 0, left: 0, bottom: 0 }}>
              <defs>
                <linearGradient id="epsGradient" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor="var(--chart-2)" stopOpacity={0.35} />
                  <stop offset="100%" stopColor="var(--chart-2)" stopOpacity={0.08} />
                </linearGradient>
              </defs>
              <YAxis
                yAxisId="eps"
                orientation="left"
                width={48}
                axisLine={false}
                tickLine={false}
                tick={axisTick("var(--chart-2)", 10)}
                tickFormatter={(v) => `₹${Math.round(v)}`}
                domain={[0, "dataMax + 5"]}
                tickCount={3}
              />
              {/* invisible spacer — reserves the same right width as the main chart's
                  price axis so the strip aligns AND the last x-label isn't clipped */}
              <YAxis yAxisId="spacer" orientation="right" width={60} axisLine={false} tickLine={false} tick={false} />
              <XAxis
                dataKey="date"
                ticks={ticks}
                tickFormatter={fmtTick}
                axisLine={false}
                tickLine={false}
                tick={axisTick("var(--muted-foreground)")}
                interval={0}
                minTickGap={10}
              />
              <Area
                yAxisId="eps"
                type="stepAfter"
                dataKey="eps"
                stroke="var(--chart-2)"
                strokeWidth={1.5}
                fill="url(#epsGradient)"
                connectNulls={false}
                isAnimationActive={false}
              />
            </ComposedChart>
          </ResponsiveContainer>
        </div>
      )}
    </div>
  );
}
