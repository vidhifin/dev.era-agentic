"use client";

import { AppSidebar } from "@/components/app-sidebar";
import { MacroTicker } from "@/components/macro-ticker";
import { StockHeader } from "@/components/stock-header";
import { MetricsCard } from "@/components/metrics-card";
import { StockChart } from "@/components/stock-chart";
import { SectorBenchmarks } from "@/components/sector-benchmarks";
import { EraIntelligence } from "@/components/era-intelligence";
import { AnalystFriend } from "@/components/analyst-friend";
import { PeerLens } from "@/components/peer-lens";
import { ShareholdingChart } from "@/components/shareholding-chart";
import { IndexComparisonChart } from "@/components/index-comparison-chart";
import { SymbolSearch } from "@/components/symbol-search";
import { MarketOverview } from "@/components/market-overview";
import { StatementTable, type RowDef } from "@/components/statement-table";
import { DocumentQA } from "@/components/report-analysis-view";
import { api, ApiError } from "@/lib/api";
import { fmtCrore } from "@/lib/format";

// ── Screener-style statement row configs (driven by /api/financials) ──────────
const _div = (a: any, b: any): number | null =>
  a != null && b != null && Number(b) !== 0 ? (Number(a) / Number(b)) : null;
const _pct = (a: any, b: any): number | null => { const r = _div(a, b); return r == null ? null : r * 100; };

// Compound annual growth rate (%) over `years`, from an ascending-by-year rows array.
const _cagr = (rows: any[], key: string, years: number): number | null => {
  if (!rows || rows.length < years + 1) return null;
  const end = Number(rows[rows.length - 1]?.[key]);
  const start = Number(rows[rows.length - 1 - years]?.[key]);
  if (!isFinite(end) || !isFinite(start) || start <= 0 || end <= 0) return null;
  return (Math.pow(end / start, 1 / years) - 1) * 100;
};

// P&L row order mirrors the main-branch Screener layout:
// Sales → Expenses → Operating Profit → EBITDA → EBITDA Margin % → OPM % →
// Other Income → Interest → Depreciation → EBIT → PBT → Tax % → Net Profit → EPS → Dividend Payout %.
const PL_ROWS: RowDef[] = [
  { label: "Sales", key: "revenue", bold: true },
  { label: "Expenses", derive: (r) =>
      r.revenue != null && r.operating_profit != null ? Number(r.revenue) - Number(r.operating_profit) : null },
  { label: "Operating profit", key: "operating_profit" },
  { label: "EBITDA", key: "ebitda" },
  { label: "EBITDA margin %", derive: (r) => _pct(r.ebitda, r.revenue), fmt: "pct", muted: true },
  { label: "OPM %", derive: (r) => _pct(r.operating_profit, r.revenue), fmt: "pct", muted: true },
  { label: "Other income", key: "other_income" },
  { label: "Interest", key: "interest_expense" },
  { label: "Depreciation", key: "depreciation_amortisation" },
  { label: "EBIT", key: "ebit" },
  { label: "Profit before tax", key: "profit_before_tax" },
  { label: "Tax %", derive: (r) => _pct(r.tax_expense, r.profit_before_tax), fmt: "pct", muted: true },
  { label: "Net profit", key: "net_profit", bold: true },
  { label: "EPS", key: "eps", fmt: "rs" },
  { label: "Dividend payout %", key: "dividend_payout_pct", fmt: "pct", muted: true },
];
// Banks / NBFCs / insurers report "Financing Profit" (not Operating Profit), and
// EBITDA / EBIT / OPM aren't meaningful for them — omit those rows and relabel,
// mirroring the main-branch P&L (commit 0c9b64e, FIN_SKIP).
const _FIN_SECTORS = new Set(["Banks", "Finance", "Insurance"]);
const PL_ROWS_FIN: RowDef[] = [
  { label: "Revenue", key: "revenue", bold: true },
  { label: "Interest", key: "interest_expense" },
  { label: "Expenses", derive: (r) =>
      r.revenue != null && r.operating_profit != null ? Number(r.revenue) - Number(r.operating_profit) : null },
  { label: "Financing profit", key: "operating_profit" },
  { label: "Financing margin %", derive: (r) => _pct(r.operating_profit, r.revenue), fmt: "pct", muted: true },
  { label: "Other income", key: "other_income" },
  { label: "Depreciation", key: "depreciation_amortisation" },
  { label: "Profit before tax", key: "profit_before_tax" },
  { label: "Tax %", derive: (r) => _pct(r.tax_expense, r.profit_before_tax), fmt: "pct", muted: true },
  { label: "Net profit", key: "net_profit", bold: true },
  { label: "EPS", key: "eps", fmt: "rs" },
  { label: "Dividend payout %", key: "dividend_payout_pct", fmt: "pct", muted: true },
];
const plRows = (sector?: string): RowDef[] =>
  sector && _FIN_SECTORS.has(sector) ? PL_ROWS_FIN : PL_ROWS;
const BS_ROWS: RowDef[] = [
  { label: "Equity capital", key: "equity_capital" },
  { label: "Reserves", key: "reserves" },
  { label: "Borrowings", key: "debt" },
  // Other Liabilities = Total Liabilities − Equity (capital+reserves) − Borrowings
  { label: "Other liabilities", derive: (r) =>
      r.liabilities != null && r.equity != null && r.debt != null
        ? Number(r.liabilities) - Number(r.equity) - Number(r.debt) : null },
  { label: "Total liabilities", key: "liabilities", bold: true },
  { label: "Fixed assets", key: "fixed_assets" },
  { label: "CWIP", key: "cwip" },
  { label: "Investments", key: "investments_bs" },
  // Other Assets = Total Assets − Fixed Assets − CWIP − Investments
  { label: "Other assets", derive: (r) =>
      r.assets != null
        ? Number(r.assets) - (Number(r.fixed_assets) || 0) - (Number(r.cwip) || 0) - (Number(r.investments_bs) || 0) : null },
  { label: "Cash & equivalents", key: "cash_equivalents" },
  { label: "Total assets", key: "assets", bold: true },
  { label: "Book value / share", key: "book_value_per_share", fmt: "rs" },
];
const CF_ROWS: RowDef[] = [
  { label: "Cash from operations", key: "operating_cash_flow" },
  { label: "Cash from investing", key: "investing_cf" },
  { label: "Cash from financing", key: "cash_from_financing" },
  { label: "Net cash flow", key: "net_cash_flow", bold: true },
  { label: "Free cash flow", derive: (r) => r.free_cash_flow ?? (r.operating_cash_flow != null && r.capital_expenditure != null ? Number(r.operating_cash_flow) - Number(r.capital_expenditure) : null), bold: true },
  { label: "Capital expenditure", key: "capital_expenditure" },
];
const RATIO_ROWS: RowDef[] = [
  { label: "ROE", derive: (r) => _pct(r.net_profit, r.equity), fmt: "pct", bold: true },
  { label: "ROCE", derive: (r) => _pct((r.profit_before_tax ?? 0) + (r.interest_expense ?? 0), (r.equity ?? 0) + (r.debt ?? 0)), fmt: "pct", bold: true },
  { label: "Debt / Equity", derive: (r) => _div(r.debt, r.equity), fmt: "x" },
  { label: "EBITDA margin", derive: (r) => _pct(r.ebitda, r.revenue), fmt: "pct" },
  { label: "Net margin", derive: (r) => _pct(r.net_profit, r.revenue), fmt: "pct" },
  { label: "Interest coverage", derive: (r) => _div((r.profit_before_tax ?? 0) + (r.interest_expense ?? 0), r.interest_expense), fmt: "x" },
  { label: "Effective tax", derive: (r) => _pct(r.tax_expense, r.profit_before_tax), fmt: "pct" },
  { label: "Dividend payout", key: "dividend_payout_pct", fmt: "pct" },
];
const QUARTER_ROWS: RowDef[] = [
  { label: "Revenue", key: "revenue", bold: true },
  { label: "Net profit", key: "net_profit", bold: true },
  { label: "EPS", key: "eps", fmt: "rs" },
];

// Single-page section navigation (replaces the old tab set). All sections render
// on one scrollable page; the nav sticks to the top, click scrolls to a section,
// and the active item tracks the scroll position (scroll-spy).
const SECTIONS: { id: string; label: string; pro?: boolean }[] = [
  { id: "overview", label: "Overview" },
  { id: "chart", label: "Chart" },
  { id: "analysis", label: "Analysis" },
  { id: "peers", label: "Peers" },
  { id: "quarters", label: "Quarters", pro: true },
  { id: "pnl", label: "Profit & Loss", pro: true },
  { id: "balance", label: "Balance Sheet", pro: true },
  { id: "cashflow", label: "Cash Flow", pro: true },
  { id: "ratios", label: "Ratios", pro: true },
  { id: "investors", label: "Investors" },
  { id: "documents", label: "Documents" },
];

// Mounts its children only once they scroll near the viewport, then keeps them
// mounted. Used for heavy sections (Analysis fires an LLM note, Peers/Documents
// hit several endpoints) so they don't all load at once on page open.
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
  return (
    <div ref={ref} style={shown ? undefined : { minHeight }}>
      {shown ? children : null}
    </div>
  );
}

function SectionHeading({ children }: { children: ReactNode }) {
  return <h2 className="text-lg font-semibold tracking-tight mb-4">{children}</h2>;
}
import { useStockData } from "@/hooks/useStockData";
import { cn } from "@/lib/utils";
import {
  Wallet,
  TrendingUp,
  PiggyBank,
  CircleDollarSign,
  Percent,
  Scale,
  Search,
  LayoutDashboard,
  BarChart3,
  Sparkles,
  Layers,
  Menu,
  AlertTriangle,
  RefreshCw,
  BookmarkPlus,
  Bell,
  ArrowUpRight,
  Filter,
  Bot,
  Eye,
  User,
  MoreHorizontal,
  Coins,
} from "lucide-react";

import { Suspense, useState, useEffect, useRef, useCallback } from "react";
import type { FormEvent, ReactNode } from "react";
import { useSearchParams, useRouter, usePathname } from "next/navigation";

// ---------------------------------------------------------------------------
// Custom hook: reads sidebar collapse state from localStorage and keeps it
// in sync with storage events fired when AppSidebar toggles.
// ---------------------------------------------------------------------------
function useSidebarWidth(): string {
  const [collapsed, setCollapsed] = useState<boolean>(() => {
    if (typeof window === "undefined") return false;
    return localStorage.getItem("era_sidebar_collapsed") === "true";
  });

  useEffect(() => {
    const onStorage = (e: StorageEvent) => {
      if (e.key === "era_sidebar_collapsed") {
        setCollapsed(e.newValue === "true");
      }
    };
    window.addEventListener("storage", onStorage);
    return () => window.removeEventListener("storage", onStorage);
  }, []);

  return collapsed ? "lg:pl-16" : "lg:pl-64";
}

// ---------------------------------------------------------------------------
// Inline toast hook — auto-dismisses after 2 s
// ---------------------------------------------------------------------------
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

// ---------------------------------------------------------------------------
// Skeleton components
// ---------------------------------------------------------------------------
function SkeletonPulse({ className }: { className?: string }) {
  return (
    <div
      className={`animate-pulse rounded-lg bg-muted/50 ${className ?? ""}`}
      aria-hidden="true"
    />
  );
}

function LoadingSkeleton() {
  return (
    <div className="p-4 lg:p-6 space-y-6">
      {/* StockHeader skeleton */}
      <div className="glass-card rounded-xl p-6 flex flex-col lg:flex-row lg:items-center gap-6">
        <div className="flex items-center gap-4">
          <SkeletonPulse className="h-14 w-14 rounded-xl" />
          <div className="space-y-2">
            <SkeletonPulse className="h-6 w-32" />
            <SkeletonPulse className="h-4 w-48" />
          </div>
        </div>
        <div className="flex items-baseline gap-4 lg:ml-auto">
          <SkeletonPulse className="h-10 w-40" />
          <SkeletonPulse className="h-8 w-28 rounded-lg" />
        </div>
        <div className="flex gap-6">
          <SkeletonPulse className="h-10 w-20" />
          <SkeletonPulse className="h-10 w-32" />
          <SkeletonPulse className="h-10 w-20" />
        </div>
      </div>

      {/* 52W range skeleton */}
      <SkeletonPulse className="h-16 w-full rounded-xl" />

      {/* Quick actions skeleton */}
      <div className="flex gap-3">
        <SkeletonPulse className="h-9 w-28 rounded-full" />
        <SkeletonPulse className="h-9 w-28 rounded-full" />
        <SkeletonPulse className="h-9 w-28 rounded-full" />
      </div>

      {/* Metrics grid skeleton */}
      <div className="grid gap-4 grid-cols-2 sm:grid-cols-3 lg:grid-cols-6">
        {Array.from({ length: 6 }).map((_, i) => (
          <SkeletonPulse key={i} className="h-28 rounded-xl" />
        ))}
      </div>

      {/* Chart skeleton */}
      <SkeletonPulse className="h-80 w-full rounded-xl" />
    </div>
  );
}

// ---------------------------------------------------------------------------
// Error state
// ---------------------------------------------------------------------------
function ErrorState({ error }: { error: string }) {
  return (
    <div className="p-4 lg:p-6 flex items-center justify-center min-h-[60vh]">
      <div className="glass-card rounded-xl p-10 flex flex-col items-center gap-4 max-w-sm text-center">
        <div className="flex h-14 w-14 items-center justify-center rounded-full bg-destructive/10">
          <AlertTriangle className="h-7 w-7 text-destructive" />
        </div>
        <h2 className="text-lg font-semibold">Failed to load data</h2>
        <p className="text-sm text-muted-foreground">{error}</p>
        <button
          onClick={() => window.location.reload()}
          className="flex items-center gap-2 rounded-lg bg-primary/10 hover:bg-primary/20 text-primary px-4 py-2 text-sm font-medium transition-colors"
        >
          <RefreshCw className="h-4 w-4" />
          Retry
        </button>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Ticker search bar
// ---------------------------------------------------------------------------
function TickerSearchBar({
  currentTicker,
  isMobile,
}: {
  currentTicker: string;
  isMobile: boolean;
}) {
  const router = useRouter();
  return (
    <div className={isMobile ? "flex-1" : "w-full"}>
      <SymbolSearch
        placeholder="Search any NSE/BSE stock — e.g. INFY, RELIANCE, HDFC Bank…"
        onSelect={(sym) => router.push(`/dashboard?ticker=${encodeURIComponent(sym)}`)}
        inputClassName={isMobile ? undefined : "h-12 text-base"}
      />
    </div>
  );
}

// ---------------------------------------------------------------------------
// 52-week range bar
// ---------------------------------------------------------------------------
function WeekRangeBar({
  low52,
  high52,
  price,
}: {
  low52?: number | null;
  high52?: number | null;
  price?: number | null;
}) {
  const lo = typeof low52 === "number" && isFinite(low52) ? low52 : null;
  const hi = typeof high52 === "number" && isFinite(high52) ? high52 : null;
  const px = typeof price === "number" && isFinite(price) ? price : null;

  // Nothing meaningful to show — don't render (and never crash on null).
  if (lo == null && hi == null) return null;

  const fmt = (n: number | null) =>
    n == null ? "—" : `₹${n.toLocaleString("en-IN", { minimumFractionDigits: 1, maximumFractionDigits: 1 })}`;

  const range = lo != null && hi != null ? hi - lo : 0;
  const pct =
    range > 0 && px != null ? Math.min(100, Math.max(0, ((px - lo!) / range) * 100)) : 50;

  return (
    <div className="glass-card rounded-xl px-5 py-4 flex flex-col sm:flex-row sm:items-center gap-3">
      <span className="text-xs text-muted-foreground font-medium shrink-0 w-20">52W Low</span>
      <div className="flex flex-1 items-center gap-3">
        <span className="text-sm font-mono text-destructive/80 shrink-0">{fmt(lo)}</span>
        <div className="relative flex-1 h-2 rounded-full bg-secondary">
          <div
            className="absolute inset-y-0 left-0 rounded-full bg-gradient-to-r from-destructive/50 via-muted-foreground/40 to-primary/60"
            style={{ width: `${pct}%` }}
          />
          <div
            className="absolute top-1/2 -translate-y-1/2 -translate-x-1/2 h-4 w-4 rounded-full border-2 border-primary bg-card shadow-float"
            style={{ left: `${pct}%` }}
            title={px != null ? `Current: ₹${px.toLocaleString("en-IN")}` : "Current: —"}
          />
        </div>
        <span className="text-sm font-mono text-primary/80 shrink-0">{fmt(hi)}</span>
      </div>
      <span className="text-xs text-muted-foreground font-medium shrink-0 w-20 text-right">52W High</span>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Quick actions row
// ---------------------------------------------------------------------------
function QuickActions({ onAction, onWatchlist, onMarketOverview }: { onAction: (msg: string) => void; onWatchlist: () => void; onMarketOverview: () => void }) {
  return (
    <div className="flex flex-wrap gap-3">
      <button
        onClick={onMarketOverview}
        className="flex items-center gap-1.5 rounded-full border border-border/60 bg-card/60 hover:bg-muted/40 px-4 py-2 text-sm font-medium transition-colors"
      >
        <LayoutDashboard className="h-4 w-4" />
        Market Overview
      </button>
      <button
        onClick={onWatchlist}
        className="flex items-center gap-1.5 rounded-full border border-border/60 bg-card/60 hover:bg-primary/10 hover:border-primary/40 hover:text-primary px-4 py-2 text-sm font-medium transition-colors"
      >
        <BookmarkPlus className="h-4 w-4" />
        Watchlist
      </button>
      <button
        onClick={() => onAction("Alerts feature coming soon")}
        className="flex items-center gap-1.5 rounded-full border border-border/60 bg-card/60 hover:bg-accent/10 hover:border-accent/40 hover:text-accent px-4 py-2 text-sm font-medium transition-colors"
      >
        <Bell className="h-4 w-4" />
        Set Alert
      </button>
      <button
        onClick={() => onAction("Compare feature coming soon")}
        className="flex items-center gap-1.5 rounded-full border border-border/60 bg-card/60 hover:bg-primary/10 hover:border-primary/40 hover:text-primary px-4 py-2 text-sm font-medium transition-colors"
      >
        <ArrowUpRight className="h-4 w-4" />
        Compare
      </button>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Mobile bottom navigation bar
// ---------------------------------------------------------------------------
const BOTTOM_NAV = [
  { label: "Dashboard", href: "/dashboard",   icon: LayoutDashboard },
  { label: "Screener",  href: "/screener",    icon: Filter          },
  { label: "AI",        href: "/ai-research", icon: Bot             },
  { label: "Profile",   href: "/dashboard/profile", icon: User      },
  { label: "More",      href: "#more",        icon: MoreHorizontal  },
] as const;

function MobileBottomNav({ onMore }: { onMore: () => void }) {
  const currentPath = usePathname();
  const nav = useRouter();

  return (
    <nav
      className="fixed bottom-0 left-0 right-0 z-40 flex lg:hidden border-t border-border/50 bg-sidebar/95 backdrop-blur-md"
      aria-label="Mobile navigation"
    >
      {BOTTOM_NAV.map(({ label, href, icon: Icon }) => {
        const isMore = href === "#more";
        const isActive = !isMore && currentPath === href;
        return (
          <button
            key={label}
            onClick={() => {
              if (isMore) { onMore(); return; }
              nav.push(href);
            }}
            className={`relative flex flex-1 flex-col items-center justify-center gap-0.5 py-3 text-[10px] font-medium transition-colors ${
              isActive ? "text-primary" : "text-muted-foreground hover:text-foreground"
            }`}
            aria-current={isActive ? "page" : undefined}
          >
            {isActive && (
              <span className="absolute top-0 left-1/2 -translate-x-1/2 h-0.5 w-8 rounded-b-full bg-primary" />
            )}
            <Icon className={`h-5 w-5 ${isActive ? "text-primary" : ""}`} />
            {label}
          </button>
        );
      })}
    </nav>
  );
}

// ---------------------------------------------------------------------------
// Main dashboard content
// ---------------------------------------------------------------------------
function DashboardContent() {
  const searchParams = useSearchParams();
  const router = useRouter();
  const ticker = searchParams.get("ticker") || "";

  // Persist the selected ticker so switching to another tab and returning to the
  // dashboard restores the stock view instead of flushing back to Market Overview.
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

  // Explicit return to the market home (clears the remembered ticker).
  const goMarketOverview = useCallback(() => {
    try { localStorage.removeItem("era_last_ticker"); } catch {}
    router.push("/dashboard");
  }, [router]);

  const { stockData, priceHistory, financialData, shareholding, isLoading, error } = useStockData(ticker);
  const sidebarPadding = useSidebarWidth();
  const { message: toastMessage, show: showToast } = useToast();

  const openMobileSidebar = useCallback(() => {
    window.dispatchEvent(new Event("era:toggle-sidebar"));
  }, []);

  // Add the active ticker to the user's default watchlist (create one if none yet).
  const addToWatchlist = useCallback(async () => {
    const sym = ticker;
    try {
      const lists = await api.get<{ id: string; is_default?: boolean }[]>("/api/watchlists");
      let def = (Array.isArray(lists) && (lists.find((l) => l.is_default) || lists[0])) || null;
      if (!def) {
        def = await api.post<{ id: string }>("/api/watchlists", { name: "My Watchlist" });
      }
      await api.post(`/api/watchlists/${def.id}/stocks`, { symbol: sym });
      showToast(`${sym} added to your watchlist`);
      window.dispatchEvent(new Event("era:watchlists-changed"));
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) showToast(`${sym} is already in your watchlist`);
      else showToast("Couldn't add to watchlist — please try again.");
    }
  }, [ticker, showToast]);

  // Full financial statements for the P&L / BS / CF / Ratios / Quarters tabs.
  const [fin, setFin] = useState<{ annual: any[]; quarterly: any[] }>({ annual: [], quarterly: [] });
  useEffect(() => {
    if (!ticker) { setFin({ annual: [], quarterly: [] }); return; }
    let alive = true;
    api.get<{ success: boolean; annual: any[]; quarterly: any[] }>(`/api/financials/${encodeURIComponent(ticker)}`)
      .then((d) => { if (alive && d?.success) setFin({ annual: d.annual || [], quarterly: d.quarterly || [] }); })
      .catch(() => {});
    return () => { alive = false; };
  }, [ticker]);

  // ── Section scroll-spy (single-page layout) ──────────────────────────────
  const [activeSection, setActiveSection] = useState("overview");
  const clickScrollingRef = useRef(false);

  const goToSection = useCallback((id: string) => {
    const el = document.getElementById(`sec-${id}`);
    if (!el) return;
    clickScrollingRef.current = true;        // pause spy while the smooth-scroll runs
    setActiveSection(id);
    el.scrollIntoView({ behavior: "smooth", block: "start" });
    window.setTimeout(() => { clickScrollingRef.current = false; }, 800);
  }, []);

  useEffect(() => {
    if (!ticker) return;
    let raf = 0;
    const onScroll = () => {
      if (clickScrollingRef.current) return;
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(() => {
        const offset = 150;                   // ~ sticky bars height
        let current = SECTIONS[0].id;
        for (const s of SECTIONS) {
          const el = document.getElementById(`sec-${s.id}`);
          if (el && el.getBoundingClientRect().top <= offset) current = s.id;
        }
        setActiveSection(current);
      });
    };
    window.addEventListener("scroll", onScroll, { passive: true });
    onScroll();
    return () => { window.removeEventListener("scroll", onScroll); cancelAnimationFrame(raf); };
  }, [ticker]);

  return (
    <div className="min-h-screen bg-background">
      {/* Sidebar — fixed overlay, always rendered */}
      <AppSidebar />

      {/* Mobile bottom nav — "More" opens the sidebar drawer */}
      <MobileBottomNav onMore={openMobileSidebar} />

      {/* Main content area */}
      <main className={`pl-0 ${sidebarPadding} transition-[padding] duration-300`}>
        {/* ── MacroTicker (desktop: below sidebar header; shows above search bar) ── */}
        <div className="hidden lg:block">
          <MacroTicker />
        </div>

        {/* ── Mobile top bar ── */}
        <div className="sticky top-0 z-30 lg:hidden flex items-center gap-3 px-4 py-3 border-b border-border/50 bg-background/90 backdrop-blur-md">
          <button
            onClick={openMobileSidebar}
            className="rounded-lg p-2 hover:bg-muted/50 transition-colors"
            aria-label="Open navigation menu"
          >
            <Menu className="h-5 w-5" />
          </button>
          <div className="flex items-center gap-1.5 shrink-0">
            <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-primary/20">
              <TrendingUp className="h-4 w-4 text-primary" />
            </div>
            <span className="text-base font-semibold tracking-tight">
              Intrynsic<span className="text-primary"> AI</span>
            </span>
          </div>
          <TickerSearchBar currentTicker={ticker} isMobile={true} />
        </div>

        {/* ── Desktop sticky search bar — full-width, prominent ── */}
        <div className="hidden lg:block sticky top-0 z-20 px-6 py-4 border-b border-border/30 bg-background/80 backdrop-blur-md">
          <TickerSearchBar currentTicker={ticker} isMobile={false} />
        </div>

        {/* ── Page content ── */}
        {!ticker ? (
          <div className="p-4 lg:p-6 pb-20 lg:pb-6">
            <MarketOverview />
          </div>
        ) : error ? (
          <ErrorState error={error} />
        ) : isLoading || !stockData ? (
          // `!stockData` guard: on first client-nav from the market-home, the hook
          // state is briefly {stockData:null, isLoading:false} for the new ticker —
          // without this guard the stock view renders and crashes on stockData.ticker.
          <LoadingSkeleton />
        ) : (
          <div className="p-4 lg:p-6 pb-20 lg:pb-6 space-y-4">
            {/* Stock Header */}
            <StockHeader
              ticker={stockData.ticker}
              name={stockData.name}
              sector={stockData.sector}
              price={stockData.price}
              change={stockData.change}
              changePercent={stockData.changePercent}
              volume={stockData.volume}
              dayHigh={stockData.dayHigh}
              dayLow={stockData.dayLow}
              exchange={stockData.exchange}
            />

            {/* 52-week range bar */}
            {stockData.high52Week > 0 && stockData.low52Week > 0 && (
              <WeekRangeBar
                low52={stockData.low52Week}
                high52={stockData.high52Week}
                price={stockData.price}
              />
            )}

            {/* Quick actions */}
            <QuickActions onAction={showToast} onWatchlist={addToWatchlist} onMarketOverview={goMarketOverview} />

            {/* Latest quarter results strip */}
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
                    {/* EBITDA is not available per-quarter in the DB — only show it when present */}
                    {latest.ebitda ? <Chip label="EBITDA" val={latest.ebitda} growth={gr(latest.ebitda, prevY?.ebitda)} /> : null}
                    <Chip label="Revenue QoQ" val={latest.revenue} growth={gr(latest.revenue, prevQ?.revenue)} />
                  </div>
                </div>
              );
            })()}

            {/* Key Metrics Grid */}
            <div className="grid gap-4 grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-7">
              <MetricsCard
                title="Market Cap"
                value={stockData.marketCap || "N/A"}
                subtitle={stockData.capCategory
                  ? `${stockData.capCategory}${/cap/i.test(stockData.capCategory) ? "" : " Cap"}`
                  : "—"}
                icon={<Wallet className="h-4 w-4" />}
                tooltip="Total market value of outstanding shares · AMFI cap category"
                delay={0}
              />
              <MetricsCard
                title="P/E Ratio"
                value={stockData.pe || "N/A"}
                subtitle="TTM Basis"
                icon={<TrendingUp className="h-4 w-4" />}
                tooltip="Price to Earnings ratio (Trailing Twelve Months)"
                delay={1}
              />
              <MetricsCard
                title="ROE"
                value={stockData.roe && stockData.roe !== "-" ? `${stockData.roe}%` : "N/A"}
                subtitle="Return on Equity"
                icon={<Percent className="h-4 w-4" />}
                tooltip="Net income divided by shareholders' equity"
                delay={2}
              />
              <MetricsCard
                title="Book Value"
                value={stockData.bookValue != null ? `₹${Number(stockData.bookValue).toLocaleString("en-IN")}` : "N/A"}
                subtitle="Per Share"
                icon={<PiggyBank className="h-4 w-4" />}
                tooltip="Net asset value per share"
                delay={3}
              />
              <MetricsCard
                title="Debt/Equity"
                value={stockData.debtToEquity || "N/A"}
                subtitle="Leverage Ratio"
                icon={<Scale className="h-4 w-4" />}
                tooltip="Total debt divided by total equity"
                delay={4}
              />
              <MetricsCard
                title="Cash"
                value={stockData.cashEquivalents || "N/A"}
                subtitle="Cash & Equivalents"
                icon={<CircleDollarSign className="h-4 w-4" />}
                tooltip="Liquid assets on balance sheet"
                delay={5}
              />
              <MetricsCard
                title="Dividend Yield"
                value={stockData.dividendYield && stockData.dividendYield !== "-" ? stockData.dividendYield : "N/A"}
                subtitle="Trailing 12M"
                icon={<Coins className="h-4 w-4" />}
                tooltip="Dividends paid over the last 12 months as a % of current price"
                delay={6}
              />
            </div>

            {/* ── Sticky section nav (scroll-spy) ── */}
            <div className="sticky top-14 lg:top-11 z-30 -mx-4 lg:-mx-6 px-4 lg:px-6 bg-background/90 backdrop-blur-md border-b border-border/40">
              <div className="flex gap-1 overflow-x-auto py-2 no-scrollbar">
                {SECTIONS.map((s) => (
                  <button
                    key={s.id}
                    onClick={() => goToSection(s.id)}
                    aria-current={activeSection === s.id ? "true" : undefined}
                    className={cn(
                      "shrink-0 rounded-lg px-3 py-1.5 text-sm font-medium whitespace-nowrap transition-colors",
                      s.pro && "pro-only",
                      activeSection === s.id
                        ? "bg-primary/20 text-primary"
                        : "text-muted-foreground hover:text-foreground hover:bg-muted/50",
                    )}
                  >
                    {s.label}
                  </button>
                ))}
              </div>
            </div>

            {/* ── Stacked sections (all rendered; scroll-spy highlights the nav) ── */}
            <div className="space-y-12 pt-6">
              <section id="sec-overview" className="scroll-mt-[120px] lg:scroll-mt-24 space-y-6">
                <SectionHeading>Overview</SectionHeading>
                <StockChart data={priceHistory} name={ticker} />
                <IndexComparisonChart ticker={ticker} />
                <ShareholdingChart data={shareholding} />
                {/* Proper financials from /api/financials (same source as Valuation) */}
                <div className="glass-card rounded-xl p-6 space-y-4 pro-only">
                  <div>
                    <h3 className="text-lg font-semibold">Financial Results</h3>
                    <p className="text-sm text-muted-foreground">Annual profit &amp; loss (₹ crore)</p>
                  </div>
                  {/* Growth (CAGR) strip — 3-yr & 5-yr compounded growth */}
                  {fin.annual.length > 3 && (
                    <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2">
                      {[
                        ["Revenue 3Y", _cagr(fin.annual, "revenue", 3)],
                        ["Revenue 5Y", _cagr(fin.annual, "revenue", 5)],
                        ["Net Profit 3Y", _cagr(fin.annual, "net_profit", 3)],
                        ["Net Profit 5Y", _cagr(fin.annual, "net_profit", 5)],
                        ["EPS 3Y", _cagr(fin.annual, "eps", 3)],
                        ["EPS 5Y", _cagr(fin.annual, "eps", 5)],
                      ].map(([label, v]) => (
                        <div key={label as string} className="rounded-lg border border-border/50 bg-secondary/20 px-3 py-2 text-center">
                          <p className="text-[10px] uppercase tracking-wider text-muted-foreground">{label} CAGR</p>
                          <p className={"mt-0.5 text-sm font-bold font-mono " + (v == null ? "text-muted-foreground" : (v as number) >= 0 ? "text-green-500" : "text-destructive")}>
                            {v == null ? "—" : ((v as number) >= 0 ? "+" : "") + (v as number).toFixed(1) + "%"}
                          </p>
                        </div>
                      ))}
                    </div>
                  )}
                  <StatementTable periods={fin.annual} rows={plRows(stockData.sector)} />
                </div>
              </section>

              <section id="sec-chart" className="scroll-mt-[120px] lg:scroll-mt-24 space-y-6">
                <SectionHeading>Chart</SectionHeading>
                <StockChart data={priceHistory} name={ticker} />
                <IndexComparisonChart ticker={ticker} />
              </section>

              <section id="sec-analysis" className="scroll-mt-[120px] lg:scroll-mt-24 space-y-6">
                <SectionHeading>Analysis</SectionHeading>
                <MountOnView minHeight={420}>
                  <div className="space-y-6">
                    <EraIntelligence ticker={ticker} />
                    <AnalystFriend ticker={ticker} />
                  </div>
                </MountOnView>
              </section>

              <section id="sec-peers" className="scroll-mt-[120px] lg:scroll-mt-24 space-y-6">
                <SectionHeading>Peers</SectionHeading>
                <MountOnView minHeight={420}>
                  <div className="space-y-6">
                    <PeerLens ticker={ticker} />
                    <SectorBenchmarks ticker={ticker} />
                  </div>
                </MountOnView>
              </section>

              <section id="sec-quarters" className="scroll-mt-[120px] lg:scroll-mt-24 space-y-4 pro-only">
                <SectionHeading>Quarters</SectionHeading>
                <StatementTable periods={fin.quarterly} rows={QUARTER_ROWS} />
              </section>

              <section id="sec-pnl" className="scroll-mt-[120px] lg:scroll-mt-24 space-y-4 pro-only">
                <SectionHeading>Profit &amp; Loss</SectionHeading>
                <StatementTable periods={fin.annual} rows={plRows(stockData.sector)} />
              </section>

              <section id="sec-balance" className="scroll-mt-[120px] lg:scroll-mt-24 space-y-4 pro-only">
                <SectionHeading>Balance Sheet</SectionHeading>
                <StatementTable periods={fin.annual} rows={BS_ROWS} />
              </section>

              <section id="sec-cashflow" className="scroll-mt-[120px] lg:scroll-mt-24 space-y-4 pro-only">
                <SectionHeading>Cash Flow</SectionHeading>
                <StatementTable periods={fin.annual} rows={CF_ROWS} />
              </section>

              <section id="sec-ratios" className="scroll-mt-[120px] lg:scroll-mt-24 space-y-4 pro-only">
                <SectionHeading>Ratios</SectionHeading>
                <StatementTable periods={fin.annual} rows={RATIO_ROWS} />
              </section>

              <section id="sec-investors" className="scroll-mt-[120px] lg:scroll-mt-24 space-y-4">
                <SectionHeading>Investors</SectionHeading>
                <ShareholdingChart data={shareholding} />
              </section>

              <section id="sec-documents" className="scroll-mt-[120px] lg:scroll-mt-24 space-y-4">
                <SectionHeading>Documents</SectionHeading>
                <MountOnView minHeight={320}>
                  <DocumentQA ticker={ticker} />
                </MountOnView>
              </section>
            </div>
          </div>
        )}
      </main>

      {/* ── Inline toast ── */}
      {toastMessage && (
        <div
          role="status"
          aria-live="polite"
          className="fixed bottom-20 lg:bottom-6 left-1/2 -translate-x-1/2 z-50 rounded-full bg-foreground text-background px-5 py-2.5 text-sm font-medium shadow-float transition-opacity duration-300"
        >
          {toastMessage}
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Page export (Suspense boundary required for useSearchParams)
// ---------------------------------------------------------------------------
export default function DashboardPage() {
  return (
    <Suspense
      fallback={
        <div className="min-h-screen bg-background">
          <div className="lg:pl-64">
            <div className="h-10 w-full bg-muted/30 animate-pulse" />
            <LoadingSkeleton />
          </div>
        </div>
      }
    >
      <DashboardContent />
    </Suspense>
  );
}
