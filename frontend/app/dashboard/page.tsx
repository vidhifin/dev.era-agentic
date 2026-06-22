"use client";

import { DashboardLayout } from "@/components/dashboard-layout";
import { StockHeader } from "@/components/stock-header";
import { MetricsCard } from "@/components/metrics-card";
import { StockChart } from "@/components/stock-chart";
import { AnalystFriend } from "@/components/analyst-friend";
import { ShareholdingChart } from "@/components/shareholding-chart";
import { IndexComparisonChart } from "@/components/index-comparison-chart";
import { MarketOverview } from "@/components/market-overview";
import { FinancialsView } from "@/components/financials-view";
import { NewsView } from "@/components/news-view";
import { api, ApiError } from "@/lib/api";
import { fmtCrore } from "@/lib/format";
import { useStockData } from "@/hooks/useStockData";
import { useViewMode } from "@/components/view-mode-provider";
import { cn } from "@/lib/utils";
import {
  Wallet, TrendingUp, PiggyBank, CircleDollarSign, Percent, Scale,
  LayoutDashboard, Table2, Newspaper,
  AlertTriangle, RefreshCw, BookmarkPlus, Bell, ArrowUpRight, Coins,
} from "lucide-react";
import { Suspense, useState, useEffect, useRef, useCallback } from "react";
import type { ReactNode } from "react";
import { useSearchParams, useRouter } from "next/navigation";

// ── Mount-on-view: defers heavy children (LLM analyst note) until scrolled near ─
function MountOnView({ minHeight = 360, children }: { minHeight?: number; children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  const [shown, setShown] = useState(false);
  useEffect(() => {
    if (shown) return;
    const el = ref.current;
    if (!el) return;
    const io = new IntersectionObserver(
      (entries) => { if (entries.some((e) => e.isIntersecting)) { setShown(true); io.disconnect(); } },
      { rootMargin: "300px 0px" },
    );
    io.observe(el);
    return () => io.disconnect();
  }, [shown]);
  return <div ref={ref} style={shown ? undefined : { minHeight }}>{shown ? children : null}</div>;
}

// ── Inline toast (auto-dismiss) ──────────────────────────────────────────────
function useToast() {
  const [message, setMessage] = useState<string | null>(null);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const show = useCallback((msg: string) => {
    setMessage(msg);
    if (timerRef.current) clearTimeout(timerRef.current);
    timerRef.current = setTimeout(() => setMessage(null), 2000);
  }, []);
  useEffect(() => () => { if (timerRef.current) clearTimeout(timerRef.current); }, []);
  return { message, show };
}

function SkeletonPulse({ className }: { className?: string }) {
  return <div className={`animate-pulse rounded-lg bg-muted/50 ${className ?? ""}`} aria-hidden="true" />;
}

function LoadingSkeleton() {
  return (
    <div className="space-y-6">
      <div className="glass-card rounded-xl p-6 flex flex-col lg:flex-row lg:items-center gap-6">
        <div className="flex items-center gap-4">
          <SkeletonPulse className="h-14 w-14 rounded-xl" />
          <div className="space-y-2"><SkeletonPulse className="h-6 w-32" /><SkeletonPulse className="h-4 w-48" /></div>
        </div>
        <div className="flex items-baseline gap-4 lg:ml-auto"><SkeletonPulse className="h-10 w-40" /><SkeletonPulse className="h-8 w-28 rounded-lg" /></div>
      </div>
      <div className="grid gap-4 grid-cols-2 sm:grid-cols-3 lg:grid-cols-6">
        {Array.from({ length: 6 }).map((_, i) => <SkeletonPulse key={i} className="h-28 rounded-xl" />)}
      </div>
      <SkeletonPulse className="h-80 w-full rounded-xl" />
    </div>
  );
}

function ErrorState({ error }: { error: string }) {
  return (
    <div className="flex items-center justify-center min-h-[60vh]">
      <div className="glass-card rounded-xl p-5 sm:p-10 flex flex-col items-center gap-4 max-w-sm text-center">
        <div className="flex h-14 w-14 items-center justify-center rounded-full bg-destructive/10">
          <AlertTriangle className="h-7 w-7 text-destructive" />
        </div>
        <h2 className="text-lg font-semibold">Failed to load data</h2>
        <p className="text-sm text-muted-foreground">{error}</p>
        <button onClick={() => window.location.reload()} className="flex items-center gap-2 rounded-lg bg-primary/10 hover:bg-primary/20 text-primary px-4 py-2 text-sm font-medium transition-colors">
          <RefreshCw className="h-4 w-4" /> Retry
        </button>
      </div>
    </div>
  );
}

// ── 52-week range bar ────────────────────────────────────────────────────────
function WeekRangeBar({ low52, high52, price }: { low52?: number | null; high52?: number | null; price?: number | null }) {
  const lo = typeof low52 === "number" && isFinite(low52) ? low52 : null;
  const hi = typeof high52 === "number" && isFinite(high52) ? high52 : null;
  const px = typeof price === "number" && isFinite(price) ? price : null;
  if (lo == null && hi == null) return null;
  const fmt = (n: number | null) => n == null ? "—" : `₹${n.toLocaleString("en-IN", { minimumFractionDigits: 1, maximumFractionDigits: 1 })}`;
  const range = lo != null && hi != null ? hi - lo : 0;
  const pct = range > 0 && px != null ? Math.min(100, Math.max(0, ((px - lo!) / range) * 100)) : 50;
  return (
    <div className="glass-card rounded-xl px-5 py-4 flex flex-col sm:flex-row sm:items-center gap-3">
      <span className="text-xs text-muted-foreground font-medium shrink-0 w-20">52W Low</span>
      <div className="flex flex-1 items-center gap-3">
        <span className="text-sm font-mono text-destructive/80 shrink-0">{fmt(lo)}</span>
        <div className="relative flex-1 h-2 rounded-full bg-secondary">
          <div className="absolute inset-y-0 left-0 rounded-full bg-gradient-to-r from-destructive/50 via-muted-foreground/40 to-primary/60" style={{ width: `${pct}%` }} />
          <div className="absolute top-1/2 -translate-y-1/2 -translate-x-1/2 h-4 w-4 rounded-full border-2 border-primary bg-card shadow-float" style={{ left: `${pct}%` }} title={px != null ? `Current: ₹${px.toLocaleString("en-IN")}` : "Current: —"} />
        </div>
        <span className="text-sm font-mono text-primary/80 shrink-0">{fmt(hi)}</span>
      </div>
      <span className="text-xs text-muted-foreground font-medium shrink-0 w-20 text-right">52W High</span>
    </div>
  );
}

function QuickActions({ onAction, onWatchlist, onMarketOverview }: { onAction: (msg: string) => void; onWatchlist: () => void; onMarketOverview: () => void }) {
  return (
    <div className="flex flex-wrap gap-3">
      <button onClick={onMarketOverview} className="flex items-center gap-1.5 rounded-full border border-border/60 bg-card/60 hover:bg-muted/40 px-4 py-2 text-sm font-medium transition-colors">
        <LayoutDashboard className="h-4 w-4" /> Market Overview
      </button>
      <button onClick={onWatchlist} className="flex items-center gap-1.5 rounded-full border border-border/60 bg-card/60 hover:bg-primary/10 hover:border-primary/40 hover:text-primary px-4 py-2 text-sm font-medium transition-colors">
        <BookmarkPlus className="h-4 w-4" /> Watchlist
      </button>
      <button onClick={() => onAction("Alerts feature coming soon")} className="flex items-center gap-1.5 rounded-full border border-border/60 bg-card/60 hover:bg-accent/10 hover:border-accent/40 hover:text-accent px-4 py-2 text-sm font-medium transition-colors">
        <Bell className="h-4 w-4" /> Set Alert
      </button>
      <button onClick={() => onAction("Compare feature coming soon")} className="flex items-center gap-1.5 rounded-full border border-border/60 bg-card/60 hover:bg-primary/10 hover:border-primary/40 hover:text-primary px-4 py-2 text-sm font-medium transition-colors">
        <ArrowUpRight className="h-4 w-4" /> Compare
      </button>
    </div>
  );
}

// Per-stock sub-navigation (Yahoo-style): switches the section shown below the header.
const STOCK_TABS = [
  { id: "summary",    label: "Summary",    icon: LayoutDashboard },
  { id: "financials", label: "Financials", icon: Table2          },
  { id: "news",       label: "News",       icon: Newspaper       },
] as const;
type StockTab = typeof STOCK_TABS[number]["id"];

function DashboardContent() {
  const searchParams = useSearchParams();
  const router = useRouter();
  const ticker = searchParams.get("ticker") || "";

  const [activeTab, setActiveTab] = useState<StockTab>("summary");
  useEffect(() => { setActiveTab("summary"); }, [ticker]);

  // Persist the selected ticker so returning to the dashboard restores the stock.
  const didRestore = useRef(false);
  useEffect(() => {
    if (ticker) {
      try { localStorage.setItem("era_last_ticker", ticker); } catch {}
      didRestore.current = true;
    } else if (!didRestore.current) {
      didRestore.current = true;
      let last = "";
      try { last = localStorage.getItem("era_last_ticker") || ""; } catch {}
      if (last) router.replace(`/dashboard?ticker=${encodeURIComponent(last)}`);
    }
  }, [ticker, router]);

  const goMarketOverview = useCallback(() => {
    try { localStorage.removeItem("era_last_ticker"); } catch {}
    router.push("/dashboard");
  }, [router]);

  const { stockData, priceHistory, financialData, shareholding, corporateActions, isLoading, error } = useStockData(ticker);
  const { isPro } = useViewMode();   // Pro adds the P/E overlay; Simple (and all phones) = clean price chart
  const { message: toastMessage, show: showToast } = useToast();

  // Log stock view to era_stock_views for morning brief personalisation
  useEffect(() => {
    if (!ticker || !stockData) return;
    api.post("/api/dna/view", {
      ticker,
      price: stockData.price ?? null,
      anon_id: "",
    }).catch(() => {});
  }, [ticker, stockData]);

  const addToWatchlist = useCallback(async () => {
    const sym = ticker;
    try {
      const lists = await api.get<{ id: string; is_default?: boolean }[]>("/api/watchlists");
      let def = (Array.isArray(lists) && (lists.find((l) => l.is_default) || lists[0])) || null;
      if (!def) def = await api.post<{ id: string }>("/api/watchlists", { name: "My Watchlist" });
      await api.post(`/api/watchlists/${def.id}/stocks`, { symbol: sym });
      showToast(`${sym} added to your watchlist`);
      window.dispatchEvent(new Event("era:watchlists-changed"));
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) showToast(`${sym} is already in your watchlist`);
      else showToast("Couldn't add to watchlist — please try again.");
    }
  }, [ticker, showToast]);

  return (
    <DashboardLayout>
      {!ticker ? (
        // ── Market home: overview, then the existing News feed appended below ──
        <div className="space-y-10">
          <MarketOverview />
          <section className="space-y-4">
            <h2 className="text-lg font-semibold flex items-center gap-2"><Newspaper className="h-5 w-5 text-primary" /> Live Market News</h2>
            <NewsView />
          </section>
        </div>
      ) : error ? (
        <ErrorState error={error} />
      ) : isLoading || !stockData ? (
        <LoadingSkeleton />
      ) : (
        <div className="space-y-4">
          <StockHeader
            ticker={stockData.ticker} name={stockData.name} sector={stockData.sector}
            price={stockData.price} change={stockData.change} changePercent={stockData.changePercent}
            volume={stockData.volume} dayHigh={stockData.dayHigh} dayLow={stockData.dayLow} exchange={stockData.exchange}
          />
          {stockData.high52Week > 0 && stockData.low52Week > 0 && (
            <WeekRangeBar low52={stockData.low52Week} high52={stockData.high52Week} price={stockData.price} />
          )}
          <QuickActions onAction={showToast} onWatchlist={addToWatchlist} onMarketOverview={goMarketOverview} />

          <div className="flex flex-col lg:flex-row gap-6 pt-2">
            {/* Stock sub-nav: vertical rail on desktop, horizontal pills on mobile */}
            <nav className="lg:w-40 lg:shrink-0">
              <div className="lg:sticky lg:top-20 flex lg:flex-col gap-1 overflow-x-auto no-scrollbar">
                {STOCK_TABS.map((t) => (
                  <button
                    key={t.id}
                    onClick={() => setActiveTab(t.id)}
                    aria-current={activeTab === t.id ? "page" : undefined}
                    className={cn(
                      "shrink-0 flex items-center gap-2 rounded-lg px-3 py-2 text-sm font-medium whitespace-nowrap transition-colors",
                      activeTab === t.id ? "bg-primary/10 text-primary" : "text-muted-foreground hover:bg-secondary/50 hover:text-foreground",
                    )}
                  >
                    <t.icon className="h-4 w-4" /> {t.label}
                  </button>
                ))}
              </div>
            </nav>

            <div className="flex-1 min-w-0 space-y-6">
              {activeTab === "summary" && (
                <>
                  {/* Latest quarter strip */}
                  {financialData?.quarterly?.length > 0 && (() => {
                    const q = financialData.quarterly;
                    const latest: any = q[q.length - 1];
                    const prevY: any = q.length > 4 ? q[q.length - 5] : null;
                    const prevQ: any = q.length > 1 ? q[q.length - 2] : null;
                    const gr = (cur: number, prev?: number) => (prev != null && prev !== 0 ? ((cur - prev) / Math.abs(prev)) * 100 : null);
                    const Chip = ({ label, val, growth }: { label: string; val: number; growth: number | null }) => (
                      <div className="rounded-lg border border-border/50 bg-secondary/20 px-4 py-2.5">
                        <p className="text-[10px] uppercase tracking-wider text-muted-foreground">{label}</p>
                        <div className="flex items-baseline gap-2">
                          <span className="text-base font-bold font-mono">{fmtCrore(val)}</span>
                          {growth != null && <span className={"text-xs font-mono " + (growth >= 0 ? "text-green-500" : "text-destructive")}>{growth >= 0 ? "+" : ""}{growth.toFixed(1)}%</span>}
                        </div>
                      </div>
                    );
                    return (
                      <div className="space-y-2">
                        <p className="text-xs font-semibold text-muted-foreground">Latest quarter · {latest.quarter} (vs year-ago)</p>
                        <div className="flex flex-wrap gap-3">
                          <Chip label="Revenue" val={latest.revenue} growth={gr(latest.revenue, prevY?.revenue)} />
                          <Chip label="Net Profit" val={latest.netProfit} growth={gr(latest.netProfit, prevY?.netProfit)} />
                          {latest.ebitda ? <Chip label="EBITDA" val={latest.ebitda} growth={gr(latest.ebitda, prevY?.ebitda)} /> : null}
                          <Chip label="Revenue QoQ" val={latest.revenue} growth={gr(latest.revenue, prevQ?.revenue)} />
                        </div>
                      </div>
                    );
                  })()}

                  {/* Key metrics */}
                  <div className="grid gap-4 grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-7">
                    <MetricsCard title="Market Cap" value={stockData.marketCap || "N/A"} subtitle={stockData.capCategory ? `${stockData.capCategory}${/cap/i.test(stockData.capCategory) ? "" : " Cap"}` : "—"} icon={<Wallet className="h-4 w-4" />} tooltip="What the whole company is worth at today's price. Bigger usually means a larger, more established business." delay={0} />
                    <MetricsCard title="P/E Ratio" value={stockData.pe || "N/A"} subtitle="TTM Basis" icon={<TrendingUp className="h-4 w-4" />} tooltip="How many years of current profit you're paying for one share. Lower can mean cheaper." delay={1} />
                    <MetricsCard title="ROE" value={stockData.roe && stockData.roe !== "-" ? `${stockData.roe}%` : "N/A"} subtitle="Return on Equity" icon={<Percent className="h-4 w-4" />} tooltip="How much profit the company earns on shareholders' money. Above ~15% is strong." delay={2} />
                    <MetricsCard title="Book Value" value={stockData.bookValue != null ? `₹${Number(stockData.bookValue).toLocaleString("en-IN")}` : "N/A"} subtitle="Per Share" icon={<PiggyBank className="h-4 w-4" />} tooltip="The company's net worth per share (assets minus debts). Compare it against the share price." delay={3} />
                    <MetricsCard title="Debt/Equity" value={stockData.debtToEquity || "N/A"} subtitle="Leverage Ratio" icon={<Scale className="h-4 w-4" />} tooltip="How much it has borrowed versus its own money. Lower is safer (not a worry for banks)." delay={4} />
                    <MetricsCard title="Cash" value={stockData.cashEquivalents || "N/A"} subtitle="Cash & Equivalents" icon={<CircleDollarSign className="h-4 w-4" />} tooltip="Cash and easily-sold assets it holds — a cushion for tough times and future investment." delay={5} />
                    <MetricsCard title="Dividend Yield" value={stockData.dividendYield && stockData.dividendYield !== "-" ? stockData.dividendYield : "N/A"} subtitle="Trailing 12M" icon={<Coins className="h-4 w-4" />} tooltip="Yearly dividend as a % of the share price — the cash you get back each year just for holding it." delay={6} />
                  </div>

                  {/* Charts stacked: price & fundamentals, shareholding, then index comparison */}
                  <StockChart data={priceHistory} name={ticker} showPE={isPro} marketCap={stockData?.marketCap} beta={stockData?.beta} actions={corporateActions} />
                  <ShareholdingChart data={shareholding} />
                  <IndexComparisonChart ticker={ticker} />

                  <MountOnView minHeight={420}><AnalystFriend ticker={ticker} /></MountOnView>
                </>
              )}

              {activeTab === "financials" && <FinancialsView ticker={ticker} />}

              {activeTab === "news" && <NewsView />}
            </div>
          </div>
        </div>
      )}

      {toastMessage && (
        <div role="status" aria-live="polite" className="fixed bottom-24 left-1/2 -translate-x-1/2 z-50 rounded-full bg-foreground text-background px-5 py-2.5 text-sm font-medium shadow-float transition-opacity duration-300">
          {toastMessage}
        </div>
      )}
    </DashboardLayout>
  );
}

export default function DashboardPage() {
  return (
    <Suspense fallback={<div className="min-h-screen bg-background"><div className="h-14 w-full bg-muted/30 animate-pulse" /><div className="p-6"><LoadingSkeleton /></div></div>}>
      <DashboardContent />
    </Suspense>
  );
}
