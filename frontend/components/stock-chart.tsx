"use client";

import { useState, useMemo } from "react";
import {
  Area,
  Bar,
  BarChart,
  CartesianGrid,
  ComposedChart,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";

const TIME_RANGES = ["1W", "1M", "6M", "YTD", "1Y", "5Y", "MAX"] as const;
type Range = (typeof TIME_RANGES)[number];

const UP = "var(--chart-2)"; // green
const DOWN = "var(--chart-3)"; // red
const PE_COLOR = "#9b8cff"; // violet — P/E overlay (dashboard only)
const CA_COLOR = "#EAC15A"; // gold — corporate-action markers (splits / bonuses)

function downsample<T>(arr: T[], max = 700): T[] {
  if (arr.length <= max) return arr;
  const step = Math.ceil(arr.length / max);
  const out: T[] = [];
  for (let i = 0; i < arr.length; i += step) out.push(arr[i]);
  if (out[out.length - 1] !== arr[arr.length - 1]) out.push(arr[arr.length - 1]);
  return out;
}

function computeTicks(data: any[], range: Range): string[] {
  if (!data.length) return [];
  const seen = new Set<string>();
  const ticks: string[] = [];
  for (const d of data) {
    const dt = new Date(d.date);
    let key: string;
    if (range === "1W" || range === "1M") key = String(d.date).slice(0, 10);
    else if (range === "5Y" || range === "MAX") key = String(dt.getFullYear());
    else key = String(d.date).slice(0, 7);
    if (!seen.has(key)) { seen.add(key); ticks.push(d.date); }
  }
  const MAX_TICKS = 6;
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

const rs = (v: number | null | undefined) =>
  v == null ? "—" : `₹${Number(v).toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;

function ChartTooltip({ active, payload }: any) {
  if (!active || !payload?.length) return null;
  const p = payload[0]?.payload;
  if (!p) return null;
  const d = new Date(p.date);
  const dateStr = d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
  const Row = ({ label, value, accent }: { label: string; value: string; accent?: boolean }) => (
    <div className="flex items-center justify-between gap-6">
      <span className="text-muted-foreground">{label}</span>
      <span className={cn("font-mono font-medium", accent && "text-foreground")}>{value}</span>
    </div>
  );
  return (
    <div className="rounded-lg border border-border bg-popover px-3 py-2 text-xs shadow-lg space-y-0.5 min-w-[170px]">
      <div className="font-semibold text-popover-foreground pb-1">{dateStr}</div>
      <Row label="Close" value={rs(p.price)} accent />
      {p.open != null && <Row label="Open" value={rs(p.open)} />}
      {p.high != null && <Row label="High" value={rs(p.high)} />}
      {p.low != null && <Row label="Low" value={rs(p.low)} />}
      <Row label="Volume" value={fmtVolume(p.volume)} />
      {p.pe != null && <Row label={p.peFallback ? "P/E*" : "P/E"} value={`${p.pe}x`} />}
      {p.eps != null && <Row label="EPS" value={`₹${p.eps}`} />}
      {p.peFallback && (
        <div className="mt-1 border-t border-border pt-1 text-[11px] leading-snug text-muted-foreground">
          *EPS was negative this period — P/E uses the last positive EPS{p.epsForPe != null ? ` (₹${p.epsForPe})` : ""}.
        </div>
      )}
      {p.action && (
        <div className="mt-1 border-t border-border pt-1">
          <Row label="Action" value={p.action.label} accent />
        </div>
      )}
    </div>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-center justify-between gap-3 py-1.5">
      <span className="text-sm text-muted-foreground">{label}</span>
      <span className="text-sm font-medium font-mono tabular-nums">{value}</span>
    </div>
  );
}

export function StockChart({ data, name = "Price", showPE = false, marketCap, beta, actions }: { data?: any[]; name?: string; showPE?: boolean; marketCap?: string | number | null; beta?: string | number | null; actions?: { date: string; type?: string; label?: string; ratio?: number }[] }) {
  const [activeRange, setActiveRange] = useState<Range>("1Y");

  const { chartData, ticks, fmtTick, priceDomain, stats, trendUp, change, changePct, lastPrice } = useMemo(() => {
    const empty = {
      chartData: [] as any[], ticks: [] as string[], fmtTick: (v: string) => v,
      priceDomain: ["auto", "auto"] as any, stats: null as any, trendUp: true,
      change: 0, changePct: 0, lastPrice: null as number | null,
    };
    const raw = data || [];
    if (!raw.length) return empty;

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
    // Clone rows so attaching corporate-action markers doesn't mutate the source data
    // (downsample returns the same object refs, which persist across range switches).
    const sampled = downsample(filtered).map((d: any) => ({ ...d }));

    // Attach each split/bonus to the nearest visible candle (Option 3 — dot on the line).
    const acts = (actions || []).filter((a) => a && a.date);
    if (acts.length && sampled.length) {
      const firstT = new Date(sampled[0].date).getTime();
      const lastT = new Date(sampled[sampled.length - 1].date).getTime();
      for (const a of acts) {
        const at = new Date(a.date).getTime();
        if (isNaN(at) || at < firstT || at > lastT) continue; // only mark in-window actions
        let bestIdx = 0, bestDiff = Infinity;
        for (let i = 0; i < sampled.length; i++) {
          const diff = Math.abs(new Date(sampled[i].date).getTime() - at);
          if (diff < bestDiff) { bestDiff = diff; bestIdx = i; }
        }
        sampled[bestIdx].action = { type: a.type || "split", label: a.label || "Corporate action" };
      }
    }

    // Split the P/E series: solid where P/E is real, dashed where it was computed
    // from the last positive EPS (reported EPS negative). Boundary points are added
    // to both series so the solid and dashed stretches join up.
    for (const d of sampled) {
      const fb = !!d.peFallback && d.pe != null;
      d.peSolid = (!fb && d.pe != null) ? d.pe : null;
      d.peDash = fb ? d.pe : null;
    }
    for (let i = 1; i < sampled.length; i++) {
      const cur = sampled[i], prev = sampled[i - 1];
      if (cur.peFallback && cur.pe != null && !prev.peFallback && prev.pe != null) prev.peDash = prev.pe; // entering loss
      if (!cur.peFallback && cur.pe != null && prev.peFallback) cur.peDash = cur.pe;                       // recovering
    }

    const fmt = (val: string) => {
      const dt = new Date(val);
      if (activeRange === "1W" || activeRange === "1M")
        return dt.toLocaleDateString("en-GB", { day: "numeric", month: "short" });
      if (activeRange === "5Y" || activeRange === "MAX") return String(dt.getFullYear());
      return dt.toLocaleDateString("en-US", { month: "short", year: "2-digit" });
    };

    const prices = sampled.map((d) => d.price).filter((n: any) => typeof n === "number" && !isNaN(n));
    const lo = Math.min(...prices), hi = Math.max(...prices);
    const pad = Math.max((hi - lo) * 0.1, Math.abs(hi) * 0.01, 0.5);
    const priceDomain = [Math.floor((lo - pad) * 100) / 100, Math.ceil((hi + pad) * 100) / 100];

    const firstPrice = prices[0] ?? 0;
    const lastPrice = prices[prices.length - 1] ?? 0;
    const change = lastPrice - firstPrice;
    const changePct = firstPrice ? (change / firstPrice) * 100 : 0;
    const trendUp = change >= 0;

    // 52-week high/low from the last 365 days of the full series.
    const yearAgo = new Date(lastDate); yearAgo.setFullYear(yearAgo.getFullYear() - 1);
    const yr = sorted.filter((d) => new Date(d.date) >= yearAgo).map((d) => d.price).filter((n: any) => typeof n === "number");
    const wk52H = yr.length ? Math.max(...yr) : null;
    const wk52L = yr.length ? Math.min(...yr) : null;
    const vols = sampled.map((d) => d.volume).filter((n: any) => typeof n === "number");
    const avgVol = vols.length ? vols.reduce((a, b) => a + b, 0) / vols.length : null;

    const last = sampled[sampled.length - 1] || {};
    const stats = [
      [["Open", rs(last.open)], ["High", rs(last.high)], ["Low", rs(last.low)]],
      [["Vol", fmtVolume(last.volume)], ["P/E", last.peFallback ? "—" : (last.pe != null && last.pe > 0 ? `${last.pe}x` : "—")], ["Mkt Cap", marketCap != null && marketCap !== "" ? `₹${marketCap}` : "—"]],
      [["52W H", rs(wk52H)], ["52W L", rs(wk52L)], ["Avg Vol", fmtVolume(avgVol)]],
      [["Yield", "—"], ["Beta", beta != null && beta !== "" && beta !== "-" ? Number(beta).toFixed(2) : "—"], ["EPS (FY)", last.eps != null && last.eps > 0 ? `₹${last.eps}` : "—"]],
    ];

    return { chartData: sampled, ticks: computeTicks(sampled, activeRange), fmtTick: fmt, priceDomain, stats, trendUp, change, changePct, lastPrice };
  }, [data, activeRange, marketCap, beta, actions]);

  const accent = trendUp ? UP : DOWN;
  const axisTick = (color: string, size = 11) => ({ fill: color, fontSize: size, fontFamily: "var(--font-geist-mono)" });

  // P/E overlay (dashboard only). Visual-only — uses the per-row `pe` exactly as the
  // backend serves it (same split/bonus-adjusted basis as price), so no phantom peaks.
  const peVals = showPE ? chartData.map((d: any) => d.pe).filter((n: any) => typeof n === "number" && n > 0) : [];
  const hasPe = peVals.length > 1;
  const peDomain = hasPe
    ? (() => { const lo = Math.min(...peVals), hi = Math.max(...peVals); const p = Math.max((hi - lo) * 0.15, 0.5); return [Math.floor(lo - p), Math.ceil(hi + p)]; })()
    : null;

  // Corporate-action markers (Option 3 — ringed dot riding the price line).
  const hasActions = chartData.some((d: any) => d.action);
  const renderActionDot = (props: any) => {
    const { cx, cy, payload, index } = props;
    if (cx == null || cy == null || !payload?.action) return <g key={`ad-${index}`} />;
    return (
      <g key={`ad-${index}`}>
        <circle cx={cx} cy={cy} r={5.5} fill="var(--background)" stroke={CA_COLOR} strokeWidth={2} />
        <circle cx={cx} cy={cy} r={2} fill={CA_COLOR} />
      </g>
    );
  };

  return (
    <div className="glass-card rounded-xl p-4 sm:p-6 animate-fade-in-delay-1">
      {/* Header: name + price/change */}
      <div className="mb-4 flex items-start justify-between gap-4">
        <div className="min-w-0">
          <h3 className="text-lg font-semibold truncate">{name}</h3>
          <p className="text-xs text-muted-foreground">NSE · INR · split/bonus-adjusted</p>
        </div>
        <div className="text-right shrink-0">
          <div className="text-xl font-semibold font-mono tabular-nums">{rs(lastPrice)}</div>
          <div className="text-sm font-medium font-mono" style={{ color: accent }}>
            {change >= 0 ? "+" : ""}{change.toFixed(2)} ({change >= 0 ? "+" : ""}{changePct.toFixed(2)}%)
          </div>
        </div>
      </div>

      {/* Range chips */}
      <div className="mb-3 flex gap-1 rounded-lg bg-secondary/50 p-1 overflow-x-auto no-scrollbar">
        {TIME_RANGES.map((range) => (
          <Button
            key={range}
            variant="ghost"
            size="sm"
            onClick={() => setActiveRange(range)}
            className={cn(
              "h-7 px-3 text-xs font-medium transition-all shrink-0",
              activeRange === range ? "bg-secondary text-foreground" : "text-muted-foreground hover:text-foreground",
            )}
          >
            {range}
          </Button>
        ))}
      </div>

      {/* Legend — P/E overlay keys and/or the corporate-action marker key */}
      {((showPE && hasPe) || hasActions) && (
        <div className="mb-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs">
          {showPE && hasPe && (
            <>
              <span className="flex items-center gap-1.5">
                <span className="h-2.5 w-2.5 rounded-full" style={{ background: accent }} />
                <span className="text-muted-foreground">Price (₹, right)</span>
              </span>
              <span className="flex items-center gap-1.5">
                <span className="h-2.5 w-2.5 rounded-full" style={{ background: PE_COLOR }} />
                <span className="text-muted-foreground">P/E (×, left)</span>
              </span>
            </>
          )}
          {hasActions && (
            <span className="flex items-center gap-1.5">
              <span className="inline-block h-2.5 w-2.5 rounded-full border-2 bg-background" style={{ borderColor: CA_COLOR }} />
              <span className="text-muted-foreground">Split / bonus</span>
            </span>
          )}
        </div>
      )}

      {/* Price area (+ optional P/E line) */}
      <div className="h-[230px] sm:h-[280px] w-full">
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart data={chartData} margin={{ top: 6, right: 0, left: 0, bottom: 0 }}>
            <defs>
              <linearGradient id="priceFill" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor={accent} stopOpacity={0.26} />
                <stop offset="100%" stopColor={accent} stopOpacity={0} />
              </linearGradient>
            </defs>
            <CartesianGrid stroke="var(--border)" strokeOpacity={0.4} />
            <XAxis
              dataKey="date" ticks={ticks} tickFormatter={fmtTick}
              axisLine={false} tickLine={false} tick={axisTick("var(--muted-foreground)")}
              interval="preserveStartEnd" minTickGap={20}
            />
            {showPE && hasPe && (
              <YAxis
                yAxisId="pe" orientation="left" width={42} axisLine={false} tickLine={false}
                tick={axisTick(PE_COLOR)} tickFormatter={(v) => `${Math.round(Number(v))}x`}
                domain={peDomain as any} allowDecimals={false}
              />
            )}
            <YAxis
              yAxisId="price" orientation="right" width={58} axisLine={false} tickLine={false}
              tick={axisTick("var(--muted-foreground)")}
              tickFormatter={(v) => `₹${Number(v).toLocaleString("en-IN")}`}
              domain={priceDomain} tickCount={4}
            />
            <Tooltip content={<ChartTooltip />} cursor={{ stroke: accent, strokeWidth: 1, strokeOpacity: 0.5, strokeDasharray: "3 3" }} />
            <Area
              yAxisId="price" type="monotone" dataKey="price" stroke={accent} strokeWidth={2}
              strokeLinecap="round" strokeLinejoin="round" fill="url(#priceFill)"
              isAnimationActive={false}
              dot={hasActions ? renderActionDot : false}
              activeDot={{ r: 4, fill: accent, stroke: "var(--background)", strokeWidth: 1.5 }}
            />
            {showPE && hasPe && (
              <Line
                yAxisId="pe" type="monotone" dataKey="peSolid" stroke={PE_COLOR} strokeWidth={1.6}
                strokeOpacity={0.9} dot={false} connectNulls={false} isAnimationActive={false}
              />
            )}
            {showPE && hasPe && (
              <Line
                yAxisId="pe" type="monotone" dataKey="peDash" stroke={PE_COLOR} strokeWidth={1.6}
                strokeOpacity={0.9} strokeDasharray="4 4" dot={false} connectNulls={false} isAnimationActive={false}
              />
            )}
          </ComposedChart>
        </ResponsiveContainer>
      </div>

      {/* Thin volume strip */}
      <div className="h-[46px] w-full mt-1">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={chartData} margin={{ top: 2, right: 58, left: 0, bottom: 0 }}>
            <XAxis dataKey="date" hide />
            <YAxis hide domain={[0, "dataMax"]} />
            <Bar dataKey="volume" fill="var(--muted-foreground)" fillOpacity={0.4} isAnimationActive={false} />
          </BarChart>
        </ResponsiveContainer>
      </div>

      {/* P/E read — only with the overlay */}
      {showPE && hasPe && (
        <p className="mt-2 text-xs text-muted-foreground leading-relaxed">
          Where price and P/E track together, the stock is keeping pace with earnings; where they pull apart, price is re-rating relative to EPS. Shown on a split/bonus-adjusted basis.
        </p>
      )}

      {/* Stats grid — keeps P/E, EPS, volume, 52W range, etc. */}
      {stats && (
        <div className="mt-3 grid grid-cols-2 sm:grid-cols-4 gap-x-6 border-t border-border pt-3">
          {stats.map((col: any[], ci: number) => (
            <div key={ci} className={cn(ci > 0 && "sm:border-l sm:border-border sm:pl-6")}>
              {col.map(([label, value]: any) => (
                <Stat key={label} label={label} value={value} />
              ))}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
