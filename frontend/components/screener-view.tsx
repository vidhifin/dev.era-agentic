"use client";

import { useState, useMemo } from "react";
import Link from "next/link";
import { cn } from "@/lib/utils";
import { Input } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import {
  Search, SlidersHorizontal, Download, TrendingUp, TrendingDown,
  ChevronUp, ChevronDown, ChevronsUpDown, LayoutGrid, LayoutList,
  X, Zap, Target, Star, BarChart3, DollarSign, Activity,
} from "lucide-react";

// ── Data ──────────────────────────────────────────────────────────────────────

const STOCKS = [
  { ticker: "RELIANCE",   name: "Reliance Industries",   sector: "Oil & Gas",      price: 2847.35, pe: 28.4, roe: 9.2,  divYield: 0.35, marketCapCr: 1925000, change: 1.5,  vol: "12.4M" },
  { ticker: "TCS",        name: "Tata Consultancy Svcs", sector: "IT",             price: 4125.50, pe: 32.1, roe: 48.2, divYield: 1.42, marketCapCr: 1492000, change: 1.2,  vol: "4.2M"  },
  { ticker: "HDFCBANK",   name: "HDFC Bank",             sector: "Banking",        price: 1678.90, pe: 19.8, roe: 16.4, divYield: 1.10, marketCapCr: 1280000, change: -0.8, vol: "18.6M" },
  { ticker: "INFY",       name: "Infosys",               sector: "IT",             price: 1892.30, pe: 28.5, roe: 32.1, divYield: 2.34, marketCapCr:  785000, change: 0.5,  vol: "9.1M"  },
  { ticker: "ICICIBANK",  name: "ICICI Bank",            sector: "Banking",        price: 1245.60, pe: 18.2, roe: 18.5, divYield: 0.80, marketCapCr:  872000, change: 2.1,  vol: "22.3M" },
  { ticker: "HINDUNILVR", name: "Hindustan Unilever",    sector: "FMCG",           price: 2456.80, pe: 58.2, roe: 22.4, divYield: 1.60, marketCapCr:  577000, change: -0.3, vol: "3.8M"  },
  { ticker: "BHARTIARTL", name: "Bharti Airtel",         sector: "Telecom",        price: 1567.80, pe: 75.2, roe: 8.5,  divYield: 0.45, marketCapCr:  932000, change: 0.8,  vol: "7.5M"  },
  { ticker: "ITC",        name: "ITC Ltd",               sector: "FMCG",           price: 478.25,  pe: 28.9, roe: 28.5, divYield: 3.10, marketCapCr:  596000, change: 1.1,  vol: "24.8M" },
  { ticker: "KOTAKBANK",  name: "Kotak Mahindra Bank",   sector: "Banking",        price: 1825.40, pe: 22.1, roe: 13.8, divYield: 0.10, marketCapCr:  363000, change: -1.2, vol: "5.2M"  },
  { ticker: "LT",         name: "Larsen & Toubro",       sector: "Industrials",    price: 3425.60, pe: 35.2, roe: 14.2, divYield: 0.90, marketCapCr:  471000, change: 2.5,  vol: "6.7M"  },
  { ticker: "SUNPHARMA",  name: "Sun Pharmaceutical",    sector: "Pharma",         price: 1642.80, pe: 38.4, roe: 15.6, divYield: 0.70, marketCapCr:  394000, change: 0.9,  vol: "5.9M"  },
  { ticker: "WIPRO",      name: "Wipro",                 sector: "IT",             price: 568.40,  pe: 24.8, roe: 17.2, divYield: 0.20, marketCapCr:  296000, change: -0.5, vol: "11.2M" },
  { ticker: "BAJFINANCE", name: "Bajaj Finance",         sector: "NBFC",           price: 7248.50, pe: 36.2, roe: 21.8, divYield: 0.35, marketCapCr:  437000, change: 1.8,  vol: "2.1M"  },
  { ticker: "TITAN",      name: "Titan Company",         sector: "Consumer",       price: 3478.20, pe: 89.4, roe: 32.6, divYield: 0.35, marketCapCr:  308000, change: 0.3,  vol: "1.8M"  },
  { ticker: "ADANIPORTS", name: "Adani Ports & SEZ",     sector: "Industrials",    price: 1298.60, pe: 24.6, roe: 16.9, divYield: 0.60, marketCapCr:  280000, change: 3.2,  vol: "8.4M"  },
];

type Stock = typeof STOCKS[0];
type SortKey = keyof Pick<Stock, "price" | "pe" | "roe" | "divYield" | "marketCapCr" | "change">;

// ── Presets ───────────────────────────────────────────────────────────────────

const PRESETS = [
  { id: "all",      label: "All Stocks",    icon: LayoutList,  filter: (_: Stock) => true },
  { id: "value",    label: "Value Picks",   icon: Target,      filter: (s: Stock) => s.pe < 25 && s.roe > 12 },
  { id: "growth",   label: "Growth Stars",  icon: Zap,         filter: (s: Stock) => s.roe > 20 },
  { id: "dividend", label: "High Dividend", icon: DollarSign,  filter: (s: Stock) => s.divYield > 1.0 },
  { id: "momentum", label: "Momentum",      icon: Activity,    filter: (s: Stock) => s.change > 1 },
  { id: "largecap", label: "Large Cap",     icon: Star,        filter: (s: Stock) => s.marketCapCr > 500000 },
];

const SECTORS = ["All", "IT", "Banking", "FMCG", "Pharma", "Oil & Gas", "Telecom", "NBFC", "Industrials", "Consumer"];

// ── Helpers ───────────────────────────────────────────────────────────────────

function fmtCap(cr: number): string {
  if (cr >= 100000) return `₹${(cr / 100000).toFixed(2)}L Cr`;
  return `₹${(cr / 1000).toFixed(1)}K Cr`;
}

// ── Sort header cell ──────────────────────────────────────────────────────────

function SortTh({
  label, sortKey, current, dir, onSort, className,
}: {
  label: string; sortKey: SortKey;
  current: SortKey; dir: "asc" | "desc";
  onSort: (k: SortKey) => void; className?: string;
}) {
  const active = current === sortKey;
  return (
    <th
      onClick={() => onSort(sortKey)}
      className={cn(
        "cursor-pointer select-none px-4 py-3 text-xs font-semibold uppercase tracking-wider whitespace-nowrap transition-colors hover:text-foreground",
        active ? "text-primary" : "text-muted-foreground",
        className
      )}
    >
      <span className="flex items-center gap-1 justify-end">
        {label}
        {active
          ? dir === "asc"
            ? <ChevronUp className="h-3 w-3" />
            : <ChevronDown className="h-3 w-3" />
          : <ChevronsUpDown className="h-3 w-3 opacity-30" />}
      </span>
    </th>
  );
}

// ── Mobile stock card ─────────────────────────────────────────────────────────

function StockCard({ stock }: { stock: Stock }) {
  const up = stock.change >= 0;
  return (
    <Link
      href={`/dashboard?ticker=${stock.ticker}`}
      className="block rounded-2xl border border-border bg-card/40 p-4 shadow-soft backdrop-blur-sm transition-all hover:border-primary/30 hover:shadow-card active:scale-[0.99]"
    >
      {/* Top row */}
      <div className="flex items-start justify-between gap-3 mb-3">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-primary/10 text-xs font-bold text-primary">
            {stock.ticker.slice(0, 2)}
          </div>
          <div className="min-w-0">
            <p className="font-bold text-sm leading-tight">{stock.ticker}</p>
            <p className="text-[11px] text-muted-foreground truncate">{stock.name}</p>
          </div>
        </div>
        <div className="text-right shrink-0">
          <p className="font-mono font-bold text-sm">₹{stock.price.toLocaleString("en-IN")}</p>
          <span className={cn(
            "inline-flex items-center gap-0.5 rounded-full px-2 py-0.5 text-[10px] font-bold",
            up ? "bg-primary/10 text-primary" : "bg-destructive/10 text-destructive"
          )}>
            {up ? <TrendingUp className="h-2.5 w-2.5" /> : <TrendingDown className="h-2.5 w-2.5" />}
            {up ? "+" : ""}{stock.change}%
          </span>
        </div>
      </div>

      {/* Sector + Cap */}
      <div className="flex items-center justify-between mb-3">
        <Badge variant="outline" className="border-border/50 text-[10px] px-2 py-0.5">
          {stock.sector}
        </Badge>
        <span className="text-[11px] text-muted-foreground font-mono">{fmtCap(stock.marketCapCr)}</span>
      </div>

      {/* Metrics row */}
      <div className="grid grid-cols-3 gap-2 border-t border-border/50 pt-3">
        {[
          { label: "P/E", value: stock.pe.toString() },
          { label: "ROE", value: `${stock.roe}%` },
          { label: "Div", value: `${stock.divYield}%` },
        ].map(({ label, value }) => (
          <div key={label} className="text-center">
            <p className="text-[10px] text-muted-foreground uppercase tracking-wider">{label}</p>
            <p className="font-mono text-xs font-semibold mt-0.5">{value}</p>
          </div>
        ))}
      </div>
    </Link>
  );
}

// ── Main component ─────────────────────────────────────────────────────────────

export function ScreenerView() {
  const [query, setQuery]         = useState("");
  const [preset, setPreset]       = useState("all");
  const [sector, setSector]       = useState("All");
  const [sortKey, setSortKey]     = useState<SortKey>("marketCapCr");
  const [sortDir, setSortDir]     = useState<"asc" | "desc">("desc");
  const [viewMode, setViewMode]   = useState<"table" | "grid">("table");
  const [showFilters, setShowFilters] = useState(false);
  const [peMax, setPeMax]         = useState("");
  const [roeMin, setRoeMin]       = useState("");

  const toggleSort = (key: SortKey) => {
    if (sortKey === key) setSortDir((d) => d === "asc" ? "desc" : "asc");
    else { setSortKey(key); setSortDir("desc"); }
  };

  const activePreset = PRESETS.find((p) => p.id === preset) ?? PRESETS[0];
  const hasActiveFilters = query || sector !== "All" || preset !== "all" || peMax || roeMin;

  const results = useMemo(() => {
    let data = STOCKS.filter(activePreset.filter);
    if (sector !== "All") data = data.filter((s) => s.sector === sector);
    if (query) {
      const q = query.toLowerCase();
      data = data.filter((s) =>
        s.ticker.toLowerCase().includes(q) ||
        s.name.toLowerCase().includes(q) ||
        s.sector.toLowerCase().includes(q)
      );
    }
    if (peMax) data = data.filter((s) => s.pe <= Number(peMax));
    if (roeMin) data = data.filter((s) => s.roe >= Number(roeMin));

    return [...data].sort((a, b) => {
      const diff = a[sortKey] - b[sortKey];
      return sortDir === "asc" ? diff : -diff;
    });
  }, [query, sector, preset, sortKey, sortDir, peMax, roeMin, activePreset]);

  const clearAll = () => {
    setQuery(""); setSector("All"); setPreset("all");
    setPeMax(""); setRoeMin("");
  };

  return (
    <div className="space-y-5">

      {/* ── Page header ── */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-extrabold tracking-tight">Stock Screener</h1>
          <p className="text-sm text-muted-foreground mt-0.5">
            {results.length} stocks &mdash; filter by fundamentals, sector, or preset
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={() => setShowFilters((v) => !v)}
            className={cn(
              "flex items-center gap-1.5 rounded-xl border px-3 py-2 text-sm font-medium transition-all",
              showFilters
                ? "border-primary/40 bg-primary/10 text-primary"
                : "border-border bg-card/40 text-muted-foreground hover:text-foreground"
            )}
          >
            <SlidersHorizontal className="h-4 w-4" />
            Filters
            {(peMax || roeMin) && (
              <span className="flex h-4 w-4 items-center justify-center rounded-full bg-primary text-[9px] font-bold text-primary-foreground">
                {[peMax, roeMin].filter(Boolean).length}
              </span>
            )}
          </button>
          <button
            onClick={() => setViewMode((v) => v === "table" ? "grid" : "table")}
            className="flex items-center gap-1.5 rounded-xl border border-border bg-card/40 px-3 py-2 text-sm font-medium text-muted-foreground transition-colors hover:text-foreground"
            title={viewMode === "table" ? "Switch to card view" : "Switch to table view"}
          >
            {viewMode === "table" ? <LayoutGrid className="h-4 w-4" /> : <LayoutList className="h-4 w-4" />}
          </button>
          <button className="flex items-center gap-1.5 rounded-xl border border-border bg-card/40 px-3 py-2 text-sm font-medium text-muted-foreground transition-colors hover:text-foreground">
            <Download className="h-4 w-4" />
            <span className="hidden sm:inline">Export</span>
          </button>
        </div>
      </div>

      {/* ── Preset chips ── */}
      <div className="flex gap-2 overflow-x-auto pb-1 no-scrollbar">
        {PRESETS.map(({ id, label, icon: Icon }) => (
          <button
            key={id}
            onClick={() => setPreset(id)}
            className={cn(
              "flex shrink-0 items-center gap-1.5 rounded-full border px-3.5 py-1.5 text-xs font-semibold transition-all",
              preset === id
                ? "border-primary/40 bg-primary/10 text-primary shadow-soft"
                : "border-border bg-card/40 text-muted-foreground hover:border-primary/20 hover:text-foreground"
            )}
          >
            <Icon className="h-3.5 w-3.5" />
            {label}
          </button>
        ))}
      </div>

      {/* ── Advanced filter panel ── */}
      {showFilters && (
        <div className="rounded-2xl border border-border bg-card/40 p-4 shadow-soft backdrop-blur-sm">
          <p className="mb-3 text-xs font-semibold uppercase tracking-wider text-muted-foreground">Advanced Filters</p>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div className="space-y-1">
              <label className="text-xs text-muted-foreground">P/E Ratio ≤</label>
              <Input
                type="number" placeholder="e.g. 30" value={peMax}
                onChange={(e) => setPeMax(e.target.value)}
                className="h-9 bg-background/60 border-border/60 text-sm"
              />
            </div>
            <div className="space-y-1">
              <label className="text-xs text-muted-foreground">ROE % ≥</label>
              <Input
                type="number" placeholder="e.g. 15" value={roeMin}
                onChange={(e) => setRoeMin(e.target.value)}
                className="h-9 bg-background/60 border-border/60 text-sm"
              />
            </div>
          </div>
          {(peMax || roeMin) && (
            <button onClick={() => { setPeMax(""); setRoeMin(""); }} className="mt-3 text-xs text-muted-foreground hover:text-foreground transition-colors">
              Clear filters
            </button>
          )}
        </div>
      )}

      {/* ── Search + sector row ── */}
      <div className="flex flex-col gap-3">
        <div className="relative">
          <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground pointer-events-none" />
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search ticker, company, or sector…"
            className="w-full rounded-xl border border-border/60 bg-card/80 backdrop-blur-sm pl-9 pr-4 py-2.5 text-sm placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-primary/30 transition-shadow"
          />
          {query && (
            <button onClick={() => setQuery("")} className="absolute right-3 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground">
              <X className="h-3.5 w-3.5" />
            </button>
          )}
        </div>

        {/* Sector chips */}
        <div className="flex gap-2 overflow-x-auto pb-1 no-scrollbar">
          {SECTORS.map((s) => (
            <button
              key={s}
              onClick={() => setSector(s)}
              className={cn(
                "shrink-0 rounded-full border px-3 py-1 text-xs font-medium transition-all",
                sector === s
                  ? "border-primary/40 bg-primary/10 text-primary"
                  : "border-border/60 bg-card/40 text-muted-foreground hover:text-foreground"
              )}
            >
              {s}
            </button>
          ))}
        </div>
      </div>

      {/* ── Active filter pills ── */}
      {hasActiveFilters && (
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-xs text-muted-foreground">Active:</span>
          {preset !== "all" && (
            <span className="flex items-center gap-1 rounded-full border border-primary/30 bg-primary/10 px-2.5 py-0.5 text-[11px] font-semibold text-primary">
              {activePreset.label}
              <button onClick={() => setPreset("all")}><X className="h-2.5 w-2.5" /></button>
            </span>
          )}
          {sector !== "All" && (
            <span className="flex items-center gap-1 rounded-full border border-border bg-card/60 px-2.5 py-0.5 text-[11px] font-medium">
              {sector}
              <button onClick={() => setSector("All")}><X className="h-2.5 w-2.5 text-muted-foreground" /></button>
            </span>
          )}
          {query && (
            <span className="flex items-center gap-1 rounded-full border border-border bg-card/60 px-2.5 py-0.5 text-[11px] font-medium">
              &ldquo;{query}&rdquo;
              <button onClick={() => setQuery("")}><X className="h-2.5 w-2.5 text-muted-foreground" /></button>
            </span>
          )}
          {peMax && (
            <span className="flex items-center gap-1 rounded-full border border-border bg-card/60 px-2.5 py-0.5 text-[11px] font-medium">
              PE ≤ {peMax}
              <button onClick={() => setPeMax("")}><X className="h-2.5 w-2.5 text-muted-foreground" /></button>
            </span>
          )}
          {roeMin && (
            <span className="flex items-center gap-1 rounded-full border border-border bg-card/60 px-2.5 py-0.5 text-[11px] font-medium">
              ROE ≥ {roeMin}%
              <button onClick={() => setRoeMin("")}><X className="h-2.5 w-2.5 text-muted-foreground" /></button>
            </span>
          )}
          <button onClick={clearAll} className="text-[11px] text-muted-foreground underline-offset-2 hover:text-foreground hover:underline transition-colors">
            Clear all
          </button>
        </div>
      )}

      {/* ── Results ── */}
      {results.length === 0 ? (
        <div className="flex flex-col items-center justify-center py-20 text-center">
          <BarChart3 className="mb-3 h-10 w-10 text-muted-foreground/30" />
          <p className="font-semibold text-muted-foreground">No stocks match your filters</p>
          <button onClick={clearAll} className="mt-3 text-sm text-primary hover:underline underline-offset-2">Clear all filters</button>
        </div>
      ) : viewMode === "grid" ? (
        /* ── Card grid (always on mobile, optional on desktop) ── */
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {results.map((stock) => <StockCard key={stock.ticker} stock={stock} />)}
        </div>
      ) : (
        /* ── Table (desktop default, hidden on small screens with fallback) ── */
        <>
          {/* Table — hidden on xs, shown sm+ */}
          <div className="hidden sm:block glass-card rounded-2xl overflow-hidden shadow-soft">
            <div className="overflow-x-auto">
              <table className="w-full min-w-[700px] text-sm">
                <thead>
                  <tr className="border-b border-border/50 bg-card/60">
                    <th className="px-4 py-3 text-left text-xs font-semibold uppercase tracking-wider text-muted-foreground">Stock</th>
                    <th className="px-4 py-3 text-left text-xs font-semibold uppercase tracking-wider text-muted-foreground">Sector</th>
                    <SortTh label="Price"      sortKey="price"       current={sortKey} dir={sortDir} onSort={toggleSort} />
                    <SortTh label="Change"     sortKey="change"      current={sortKey} dir={sortDir} onSort={toggleSort} />
                    <SortTh label="P/E"        sortKey="pe"          current={sortKey} dir={sortDir} onSort={toggleSort} />
                    <SortTh label="ROE %"      sortKey="roe"         current={sortKey} dir={sortDir} onSort={toggleSort} />
                    <SortTh label="Div Yield"  sortKey="divYield"    current={sortKey} dir={sortDir} onSort={toggleSort} />
                    <SortTh label="Mkt Cap"    sortKey="marketCapCr" current={sortKey} dir={sortDir} onSort={toggleSort} />
                  </tr>
                </thead>
                <tbody>
                  {results.map((stock, i) => {
                    const up = stock.change >= 0;
                    return (
                      <tr
                        key={stock.ticker}
                        className={cn(
                          "border-b border-border/20 transition-colors hover:bg-primary/5 cursor-pointer",
                          i % 2 === 0 ? "" : "bg-muted/[0.03]"
                        )}
                      >
                        <td className="px-4 py-3">
                          <Link href={`/dashboard?ticker=${stock.ticker}`} className="flex items-center gap-3">
                            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-primary/10 text-xs font-bold text-primary">
                              {stock.ticker.slice(0, 2)}
                            </div>
                            <div>
                              <p className="font-semibold">{stock.ticker}</p>
                              <p className="text-xs text-muted-foreground truncate max-w-[140px]">{stock.name}</p>
                            </div>
                          </Link>
                        </td>
                        <td className="px-4 py-3">
                          <Badge variant="outline" className="border-border/50 text-[11px]">{stock.sector}</Badge>
                        </td>
                        <td className="px-4 py-3 text-right font-mono font-medium">
                          ₹{stock.price.toLocaleString("en-IN")}
                        </td>
                        <td className="px-4 py-3 text-right">
                          <span className={cn(
                            "inline-flex items-center justify-end gap-0.5 font-mono text-sm font-semibold",
                            up ? "text-primary" : "text-destructive"
                          )}>
                            {up ? <TrendingUp className="h-3 w-3" /> : <TrendingDown className="h-3 w-3" />}
                            {up ? "+" : ""}{stock.change}%
                          </span>
                        </td>
                        <td className="px-4 py-3 text-right font-mono">{stock.pe}</td>
                        <td className="px-4 py-3 text-right font-mono">{stock.roe}%</td>
                        <td className="px-4 py-3 text-right font-mono">{stock.divYield}%</td>
                        <td className="px-4 py-3 text-right font-mono text-xs">{fmtCap(stock.marketCapCr)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>

          {/* Card grid fallback on xs when in table mode */}
          <div className="grid gap-4 sm:hidden">
            {results.map((stock) => <StockCard key={stock.ticker} stock={stock} />)}
          </div>
        </>
      )}

      {/* ── Footer ── */}
      <p className="text-xs text-muted-foreground text-center pb-2">
        Showing {results.length} of {STOCKS.length} stocks · Data is indicative
      </p>
    </div>
  );
}
