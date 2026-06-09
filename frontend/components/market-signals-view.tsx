"use client";

import { useEffect, useMemo, useState } from "react";
import { cn } from "@/lib/utils";
import { Badge } from "@/components/ui/badge";
import { api, ApiError } from "@/lib/api";
import { Activity, TrendingUp, TrendingDown, Gauge } from "lucide-react";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ReferenceArea,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

// ── Backend: GET /api/market/breadth ─────────────────────────────────────────
interface BreadthHistoryRow {
  date: string;
  total: number;
  above: number;
  pct: number;
}
interface BreadthResponse {
  current: {
    total: number;
    above: number;
    pct_above: number;
    as_of: string | null;
  };
  history: BreadthHistoryRow[];
  error?: string;
}

// ── Backend: GET /api/market/ey-spread ───────────────────────────────────────
interface EySpreadRow {
  year: number;
  fy_end: string;
  nifty_start: number;
  nifty_end: number;
  price_return: number;
  div_yield: number;
  total_return: number;
  fd_rate: number | null;
  spread: number | null;
}
interface EySpreadResponse {
  data: EySpreadRow[];
  error?: string;
}

const ACCENT = "oklch(0.72 0.19 160)";
const POSITIVE = "oklch(0.62 0.19 160)";
const NEGATIVE = "oklch(0.62 0.19 25)";

const TOOLTIP_STYLE = {
  backgroundColor: "var(--popover)",
  border: "1px solid var(--border)",
  borderRadius: "8px",
};

function breadthLabel(pct: number): { label: string; color: string } {
  if (pct >= 70) return { label: "Strong / Overbought", color: "text-primary" };
  if (pct >= 50) return { label: "Healthy", color: "text-primary" };
  if (pct >= 30) return { label: "Weak", color: "text-yellow-500" };
  return { label: "Oversold", color: "text-destructive" };
}

export function MarketSignalsView() {
  const [breadth, setBreadth] = useState<BreadthResponse | null>(null);
  const [eySpread, setEySpread] = useState<EySpreadResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [breadthErr, setBreadthErr] = useState<string | null>(null);
  const [eyErr, setEyErr] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setBreadthErr(null);
    setEyErr(null);

    const pBreadth = api
      .get<BreadthResponse>("/api/market/breadth")
      .then((res) => {
        if (!active) return;
        if (!res || res.error) {
          setBreadthErr(res?.error || "Market breadth unavailable");
          return;
        }
        setBreadth(res);
      })
      .catch((err) => {
        if (!active) return;
        setBreadthErr(
          err instanceof ApiError ? err.message : "Market breadth unavailable"
        );
      });

    const pEy = api
      .get<EySpreadResponse>("/api/market/ey-spread")
      .then((res) => {
        if (!active) return;
        if (!res || res.error) {
          setEyErr(res?.error || "Earnings-yield spread unavailable");
          return;
        }
        setEySpread(res);
      })
      .catch((err) => {
        if (!active) return;
        setEyErr(
          err instanceof ApiError ? err.message : "Earnings-yield spread unavailable"
        );
      });

    Promise.allSettled([pBreadth, pEy]).then(() => {
      if (active) setLoading(false);
    });

    return () => {
      active = false;
    };
  }, []);

  const breadthHistory = useMemo(
    () =>
      (breadth?.history || []).map((r) => ({
        date: r.date,
        pct: r.pct,
      })),
    [breadth]
  );

  const eyData = useMemo(
    () =>
      (eySpread?.data || [])
        .filter((r) => r.spread !== null)
        .map((r) => ({
          year: `FY${r.year}`,
          spread: r.spread as number,
          total_return: r.total_return,
          fd_rate: r.fd_rate,
        })),
    [eySpread]
  );

  const current = breadth?.current;
  const headline = current ? breadthLabel(current.pct_above) : null;

  const ey = useMemo(() => {
    const rows = (eySpread?.data || []).filter((r) => r.spread != null);
    const sorted = [...rows].sort((a, b) => a.year - b.year);
    return { latest: sorted[sorted.length - 1] || null, beat: rows.filter((r) => (r.spread as number) > 0).length, totalYears: rows.length };
  }, [eySpread]);

  const eyVerdict = (r: EySpreadRow | null) => {
    if (!r || r.spread == null) return null;
    const s = r.spread as number;
    if (s >= 15) return { label: "Excellent year", color: "text-primary" };
    if (s >= 5) return { label: "Good — equities won", color: "text-primary" };
    if (s > 0) return { label: "Marginal — equities edged FDs", color: "text-yellow-500" };
    if (r.total_return >= 0) return { label: "FDs beat equities", color: "text-yellow-500" };
    return { label: "Bad year for equities", color: "text-destructive" };
  };

  const breadthTakeaway = (pct: number) => {
    if (pct >= 75) return "Euphoria — most stocks are extended above their 200-DMA. Historically a time for caution, not fresh aggressive buying.";
    if (pct >= 50) return "Bull market — the majority of stocks are in uptrends. Broad participation is healthy.";
    if (pct >= 30) return "Caution — breadth is thinning; fewer stocks are holding their long-term trend.";
    return "Bear territory — most stocks are below their 200-DMA. Historically closer to capitulation/value zones than tops.";
  };

  // Rich tooltips: show the value AND a plain-English read of what it means.
  const BreadthTip = ({ active, payload, label }: any) => {
    if (!active || !payload?.length) return null;
    const pct = Number(payload[0].value);
    return (
      <div className="rounded-lg border border-border bg-popover px-3 py-2 text-xs shadow-lg max-w-[260px]">
        <p className="font-semibold text-popover-foreground">{label}</p>
        <p className="mt-0.5"><span className="font-mono font-semibold">{pct}%</span> of stocks above 200-DMA</p>
        <p className="mt-1.5 text-muted-foreground leading-snug">{breadthTakeaway(pct)}</p>
      </div>
    );
  };

  const EyTip = ({ active, payload }: any) => {
    if (!active || !payload?.length) return null;
    const row = payload[0].payload || {};
    const v = eyVerdict(row);
    return (
      <div className="rounded-lg border border-border bg-popover px-3 py-2 text-xs shadow-lg max-w-[260px]">
        <p className="font-semibold text-popover-foreground">{row.year ?? ""}</p>
        <p className="mt-0.5">Equity − FD spread: <span className="font-mono font-semibold">{row.spread != null ? Number(row.spread).toFixed(1) + "%" : "—"}</span></p>
        {row.total_return != null && <p>Equity total return: <span className="font-mono">{Number(row.total_return).toFixed(1)}%</span></p>}
        {v && <p className="mt-1.5 text-muted-foreground leading-snug">{v.label} — a positive spread means equities beat a fixed deposit that year.</p>}
      </div>
    );
  };

  return (
    <div className="space-y-6 animate-fade-in">
      <div>
        <h1 className="text-2xl font-bold flex items-center gap-2">
          <Activity className="h-6 w-6 text-primary" />
          Market Signals
        </h1>
        <p className="text-sm text-muted-foreground mt-1">
          NSE breadth &middot; Equity vs FD earnings-yield spread
        </p>
      </div>

      {/* ── Breadth ─────────────────────────────────────────────────────────── */}
      <div className="glass-card rounded-xl p-6 animate-fade-in-delay-2">
        <div className="mb-6 flex items-center gap-2">
          <Gauge className="h-5 w-5 text-primary" />
          <div>
            <h3 className="text-lg font-semibold">Market Breadth</h3>
            <p className="text-sm text-muted-foreground">
              % of NSE stocks trading above their 200-day moving average
            </p>
          </div>
        </div>

        {breadthErr ? (
          <div className="rounded-lg border border-border/50 bg-secondary/20 p-8 text-center text-sm text-muted-foreground">
            {breadthErr}
          </div>
        ) : loading ? (
          <div className="space-y-6">
            <div className="h-24 w-full animate-pulse rounded-lg bg-muted/40" />
            <div className="h-[280px] w-full animate-pulse rounded-lg bg-muted/40" />
          </div>
        ) : (
          <>
            <div className="grid gap-4 sm:grid-cols-3">
              <div className="rounded-lg border border-border/50 bg-secondary/20 p-5">
                <p className="text-[10px] uppercase tracking-wider text-muted-foreground">
                  Stocks above 200-DMA
                </p>
                <div className="mt-2 flex items-baseline gap-2">
                  <span className="text-4xl font-bold font-mono">
                    {current?.pct_above.toFixed(1)}%
                  </span>
                  {headline && (
                    <Badge
                      variant="outline"
                      className={cn("border-current text-xs", headline.color)}
                    >
                      {headline.label}
                    </Badge>
                  )}
                </div>
                {current?.as_of && (
                  <p className="mt-2 text-xs text-muted-foreground">
                    As of {current.as_of}
                  </p>
                )}
              </div>
              <div className="rounded-lg border border-border/50 bg-secondary/20 p-5">
                <p className="text-[10px] uppercase tracking-wider text-muted-foreground">
                  Above 200-DMA
                </p>
                <p className="mt-2 text-3xl font-bold font-mono text-primary">
                  {current?.above.toLocaleString("en-IN")}
                </p>
              </div>
              <div className="rounded-lg border border-border/50 bg-secondary/20 p-5">
                <p className="text-[10px] uppercase tracking-wider text-muted-foreground">
                  Universe size
                </p>
                <p className="mt-2 text-3xl font-bold font-mono">
                  {current?.total.toLocaleString("en-IN")}
                </p>
              </div>
            </div>

            {current && (
              <p className="mt-4 text-sm text-muted-foreground leading-relaxed">
                {breadthTakeaway(current.pct_above)}
              </p>
            )}

            <div className="mt-6 rounded-lg border border-border/50 bg-secondary/20 p-4">
              <h4 className="mb-4 text-sm font-medium">
                Breadth history (monthly, since 2015) — zones: Bear &lt;30 · Caution 30–50 · Bull 50–75 · Euphoria &gt;75
              </h4>
              <div className="h-[280px]">
                {breadthHistory.length === 0 ? (
                  <div className="flex h-full items-center justify-center text-sm text-muted-foreground">
                    No breadth history available.
                  </div>
                ) : (
                  <ResponsiveContainer width="100%" height="100%">
                    <AreaChart data={breadthHistory}>
                      <defs>
                        <linearGradient id="breadthFill" x1="0" y1="0" x2="0" y2="1">
                          <stop offset="5%" stopColor={ACCENT} stopOpacity={0.35} />
                          <stop offset="95%" stopColor={ACCENT} stopOpacity={0} />
                        </linearGradient>
                      </defs>
                      <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
                      <ReferenceArea y1={75} y2={100} fill={POSITIVE} fillOpacity={0.06} />
                      <ReferenceArea y1={50} y2={75} fill={POSITIVE} fillOpacity={0.03} />
                      <ReferenceArea y1={30} y2={50} fill="oklch(0.8 0.12 90)" fillOpacity={0.05} />
                      <ReferenceArea y1={0} y2={30} fill={NEGATIVE} fillOpacity={0.05} />
                      <XAxis
                        dataKey="date"
                        axisLine={false}
                        tickLine={false}
                        tick={{ fill: "var(--muted-foreground)", fontSize: 10 }}
                        minTickGap={40}
                      />
                      <YAxis
                        domain={[0, 100]}
                        axisLine={false}
                        tickLine={false}
                        tick={{ fill: "var(--muted-foreground)", fontSize: 10 }}
                        width={36}
                        unit="%"
                      />
                      <Tooltip content={<BreadthTip />} />
                      <Area
                        type="monotone"
                        dataKey="pct"
                        stroke={ACCENT}
                        strokeWidth={2}
                        fill="url(#breadthFill)"
                      />
                    </AreaChart>
                  </ResponsiveContainer>
                )}
              </div>
            </div>
          </>
        )}
      </div>

      {/* ── Earnings-yield spread ───────────────────────────────────────────── */}
      <div className="glass-card rounded-xl p-6 animate-fade-in-delay-3">
        <div className="mb-6 flex items-center gap-2">
          <TrendingUp className="h-5 w-5 text-primary" />
          <div>
            <h3 className="text-lg font-semibold">Equity vs FD Spread</h3>
            <p className="text-sm text-muted-foreground">
              Nifty 50 total return minus the prevailing FD (repo) rate, by fiscal
              year. Green = equities beat FDs, red = FDs won.
            </p>
          </div>
        </div>

        {!eyErr && !loading && ey.latest && (
          <div className="mb-6 space-y-3">
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              <div className="rounded-lg border border-border/50 bg-secondary/20 p-4">
                <p className="text-[10px] uppercase tracking-wider text-muted-foreground">FY{ey.latest.year} Nifty price return</p>
                <p className="mt-1 text-2xl font-bold font-mono">{ey.latest.price_return?.toFixed(1)}%</p>
                <p className="text-[11px] text-muted-foreground mt-1">{Math.round(ey.latest.nifty_start)} → {Math.round(ey.latest.nifty_end)}</p>
              </div>
              <div className="rounded-lg border border-border/50 bg-secondary/20 p-4">
                <p className="text-[10px] uppercase tracking-wider text-muted-foreground">Dividend yield</p>
                <p className="mt-1 text-2xl font-bold font-mono">{ey.latest.div_yield?.toFixed(2)}%</p>
              </div>
              <div className="rounded-lg border border-border/50 bg-secondary/20 p-4">
                <p className="text-[10px] uppercase tracking-wider text-muted-foreground">Total equity return</p>
                <p className="mt-1 text-2xl font-bold font-mono text-primary">{ey.latest.total_return?.toFixed(1)}%</p>
                <p className="text-[11px] text-muted-foreground mt-1">vs FD {ey.latest.fd_rate != null ? ey.latest.fd_rate.toFixed(1) + "%" : "—"}</p>
              </div>
              <div className="rounded-lg border border-border/50 bg-secondary/20 p-4">
                <p className="text-[10px] uppercase tracking-wider text-muted-foreground">FY{ey.latest.year} verdict</p>
                <p className={cn("mt-1 text-lg font-bold", eyVerdict(ey.latest)?.color)}>{eyVerdict(ey.latest)?.label}</p>
              </div>
            </div>
            <p className="text-xs text-muted-foreground">
              Equities have beaten FDs in <span className="font-semibold text-foreground">{ey.beat} of {ey.totalYears}</span> fiscal years on record.
            </p>
          </div>
        )}

        {eyErr ? (
          <div className="rounded-lg border border-border/50 bg-secondary/20 p-8 text-center text-sm text-muted-foreground">
            {eyErr}
          </div>
        ) : loading ? (
          <div className="h-[300px] w-full animate-pulse rounded-lg bg-muted/40" />
        ) : eyData.length === 0 ? (
          <div className="rounded-lg border border-border/50 bg-secondary/20 p-8 text-center text-sm text-muted-foreground">
            No earnings-yield spread data available.
          </div>
        ) : (
          <div className="h-[300px]">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={eyData} margin={{ top: 10, right: 20, left: 0, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="var(--border)" />
                <XAxis
                  dataKey="year"
                  axisLine={false}
                  tickLine={false}
                  tick={{ fill: "var(--muted-foreground)", fontSize: 11 }}
                />
                <YAxis
                  axisLine={false}
                  tickLine={false}
                  tick={{ fill: "var(--muted-foreground)", fontSize: 11 }}
                  width={44}
                  unit="%"
                />
                <Tooltip cursor={{ fill: "var(--muted)", opacity: 0.4 }} content={<EyTip />} />
                <Bar dataKey="spread" radius={[4, 4, 0, 0]}>
                  {eyData.map((row, i) => (
                    <Cell
                      key={`cell-${i}`}
                      fill={row.spread >= 0 ? POSITIVE : NEGATIVE}
                    />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        )}

        {!eyErr && !loading && eyData.length > 0 && (
          <div className="mt-4 flex flex-wrap gap-4 text-xs text-muted-foreground">
            <span className="flex items-center gap-1.5">
              <TrendingUp className="h-3.5 w-3.5 text-primary" /> Equities beat FDs
            </span>
            <span className="flex items-center gap-1.5">
              <TrendingDown className="h-3.5 w-3.5 text-destructive" /> FDs beat equities
            </span>
          </div>
        )}
      </div>
    </div>
  );
}
