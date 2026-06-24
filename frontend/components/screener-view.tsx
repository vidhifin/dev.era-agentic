"use client";

import { useState, useEffect, useMemo } from "react";
import Link from "next/link";
import { cn } from "@/lib/utils";
import {
  Search, BarChart3, Loader2, AlertTriangle, Sparkles, Download, Code2, X,
} from "lucide-react";
import { api, ApiError } from "@/lib/api";
import { InvestmentDiscovery } from "@/components/investment-discovery";
import { StockActions } from "@/components/stock-actions";
import { Button } from "@/components/ui/button";
import { useViewMode } from "@/components/view-mode-provider";

// Retail-friendly core columns kept in Simple mode (identity + headline metrics).
// Everything else (a dozen+ ratios) is Pro-only to avoid overwhelming new users.
const CORE_COLS = new Set([
  "symbol", "ticker", "company_name", "name", "company",
  "cmp", "price", "close", "ltp",
  "market_cap", "mcap", "market_cap_cr",
  "pe", "pe_ratio", "pb", "roe", "roce",
  "eps", "revenue", "sales", "pat", "net_profit",
  "de_ratio", "debt_to_equity", "dividend_yield", "iv",
]);
const SIMPLE_MAX_COLS = 7;

// ── Types ───────────────────────────────────────────────────────────────────

interface ThemeContext {
  symbol: string;
  line: string;
  source: string | null;
  tier?: "project" | "adoption" | string | null;
}

// How many Simple-mode result cards to show per page.
const CARDS_PER_PAGE = 5;

interface FilterOption { value: string; label: string; }
interface FilterOptions {
  sectors: string[];
  market_cap: FilterOption[];
  benchmarks: FilterOption[];
  styles: FilterOption[];
}

// Filters the user picks in the "narrow down" panel for an abstract theme.
interface ScreenFilters { benchmark?: string; cap?: string; sector?: string; style?: string; }

interface ScreenResponse {
  columns: string[];
  rows: string[][];
  total: number;
  ms: number;
  explanation: string;
  generated_sql?: string;
  where_clause?: string;
  category_match?: string | null;
  theme?: string | null;
  theme_outlook?: string | null;
  theme_context?: Record<string, ThemeContext>;
  doc_context?: Record<string, string>;   // symbol → 1-2 line topic-specific blurb (era_docs/web)
  needs_filters?: boolean;                 // abstract theme → ask user to narrow
  query?: string;                          // echoed query to re-run with the chosen filters
  options?: FilterOptions;                 // choices for the narrow-down panel
}

// Example natural-language queries to seed the box.
const SUGGESTIONS = [
  "IT companies with ROE above 25%",
  "PSU banks under PE of 10",
  "FMCG stocks with low debt and high margins",
  "Stocks that 5x'd in the last 5 years",
  "Pharma companies with PEG below 2",
  "Debt-free companies with ROE over 20%",
];

// Column keys that should be rendered as a ticker link.
const SYMBOL_KEYS = new Set(["symbol", "ticker"]);

// Shared <select> styling for the narrow-down panel.
const SELECT_CLS = "rounded-lg border border-border/60 bg-card/80 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-primary/30";

// Module-level cache: keeps the last screen across tab/route changes within the
// session, so leaving the Screener and coming back restores the query + results
// instead of flushing them (mirrors the valuation page's session cache).
// Module-level screener store — lives outside React, so an in-flight screen keeps
// running when the user navigates away and the result is waiting when they return.
type ScreenState = { query: string; result: ScreenResponse | null; loading: boolean; error: string | null };
const _screenStore: ScreenState & { listeners: Set<() => void>; runId: number } = {
  query: "", result: null, loading: false, error: null, listeners: new Set(), runId: 0,
};
function _emitScreen() { _screenStore.listeners.forEach((l) => l()); }

// Runs the screen at module scope (not tied to the component lifecycle).
async function runScreenGlobal(q: string, filters?: ScreenFilters) {
  const trimmed = q.trim();
  if (!trimmed || _screenStore.loading) return;
  const myRun = ++_screenStore.runId;
  _screenStore.query = trimmed; _screenStore.loading = true; _screenStore.error = null; _emitScreen();
  try {
    const data = await api.post<ScreenResponse>("/api/screen", { query: trimmed, ...(filters || {}) });
    if (myRun !== _screenStore.runId) return;          // superseded by a newer run
    _screenStore.result = data; _screenStore.error = null;
  } catch (err) {
    if (myRun !== _screenStore.runId) return;
    console.error("screen failed:", err);
    _screenStore.error = err instanceof ApiError && err.status === 400 && !/error code|api-key|translation failed/i.test(err.message)
      ? err.message
      : "Couldn't run that screen right now — try rephrasing, or check back in a moment.";
    _screenStore.result = null;
  } finally {
    if (myRun === _screenStore.runId) { _screenStore.loading = false; _emitScreen(); }
  }
}

function prettyHeader(key: string): string {
  return key
    .replace(/_/g, " ")
    .replace(/\bpct\b/gi, "%")
    .replace(/\bpe\b/gi, "P/E")
    .replace(/\bpb\b/gi, "P/B")
    .replace(/\broe\b/gi, "ROE")
    .replace(/\broce\b/gi, "ROCE")
    .replace(/\bbvps\b/gi, "BVPS")
    .replace(/\beps\b/gi, "EPS")
    .replace(/\bcr\b/gi, "Cr")
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

// Plain-English glossary: what each metric means from a "is this a healthy
// company?" point of view, for a retail user. Keyed by normalised column key.
interface MetricInfo { label: string; meaning: string; suffix?: string; prefix?: string; }
const METRIC_INFO: Record<string, MetricInfo> = {
  pe:             { label: "P/E",            meaning: "What you pay for ₹1 of yearly profit. Lower means you pay less per ₹1 of profit.", suffix: "×" },
  pe_ratio:       { label: "P/E",            meaning: "What you pay for ₹1 of yearly profit. Lower means you pay less per ₹1 of profit.", suffix: "×" },
  pb:             { label: "P/B",            meaning: "Price versus the company's net asset (book) value. Under 1× means price is below book value.", suffix: "×" },
  roe:            { label: "Return on Equity", meaning: "Profit earned on shareholders' money. Above ~15% is strong.", suffix: "%" },
  roce:           { label: "Return on Capital", meaning: "Profit on all capital the business uses. Higher is better.", suffix: "%" },
  dividend_yield: { label: "Dividend Yield", meaning: "Yearly dividend as a % of the share price — cash back to you.", suffix: "%" },
  de_ratio:       { label: "Debt / Equity",  meaning: "Borrowed money vs the company's own. Lower is safer (not a worry for banks).", suffix: "×" },
  debt_to_equity: { label: "Debt / Equity",  meaning: "Borrowed money vs the company's own. Lower is safer (not a worry for banks).", suffix: "×" },
  price:          { label: "Price",          meaning: "Current market price for one share.", prefix: "₹" },
  cmp:            { label: "Price",          meaning: "Current market price for one share.", prefix: "₹" },
  close:          { label: "Price",          meaning: "Current market price for one share.", prefix: "₹" },
  ltp:            { label: "Price",          meaning: "Current market price for one share.", prefix: "₹" },
  market_cap:     { label: "Market Cap",     meaning: "The company's total market value.", prefix: "₹", suffix: " Cr" },
  mcap:           { label: "Market Cap",     meaning: "The company's total market value.", prefix: "₹", suffix: " Cr" },
  eps:            { label: "EPS",            meaning: "Profit earned per share over the year.", prefix: "₹" },
  pat_margin:     { label: "Net Margin",     meaning: "Profit kept from every ₹100 of sales.", suffix: "%" },
  revenue:        { label: "Revenue",        meaning: "Total sales for the year.", prefix: "₹", suffix: " Cr" },
  sales:          { label: "Revenue",        meaning: "Total sales for the year.", prefix: "₹", suffix: " Cr" },
  iv:             { label: "Intr. Value",    meaning: "Model-estimated fair value per share.", prefix: "₹" },
};

const _num = (v: unknown): number => {
  const n = Number(String(v ?? "").replace(/[,₹%×x\s]/g, ""));
  return isFinite(n) ? n : NaN;
};

// A plain 1-2 sentence health read of one company from whatever metrics exist.
function buildPlainSummary(name: string, sector: string, get: (k: string) => number): string {
  const isBank = /bank|nbfc|financ|insur/i.test(sector || "");
  const pe = get("pe"), pb = get("pb"), roe = get("roe"), div = get("dividend_yield"), de = get("de_ratio");
  const parts: string[] = [];

  if (isFinite(pe)) {
    parts.push(`${name} trades at ${pe.toFixed(1)}× earnings${isFinite(pb) ? ` and ${pb.toFixed(1)}× book value` : ""}`);
  } else {
    parts.push(name);
  }
  if (isFinite(roe)) {
    const q = roe >= 15 ? "a strong" : roe >= 10 ? "a decent" : "a modest";
    parts[parts.length - 1] += `, and earns ${q} ${roe.toFixed(1)}% return on shareholders' money`;
  }
  let s = parts.join("") + ".";
  if (isFinite(div) && div > 0) s += ` It pays a ${div.toFixed(1)}% dividend yield.`;
  if (isBank) {
    s += " As a lender it funds its loans with customer deposits, so judge it on returns and asset quality rather than its debt level.";
  } else if (isFinite(de)) {
    const lvl = de < 0.5 ? "low" : de < 1.5 ? "moderate" : "high";
    s += ` Debt is ${lvl} (₹${de.toFixed(2)} borrowed per ₹1 of own funds).`;
  }
  return s;
}

// Small tier badge for thematic baskets: "project" vs "adoption".
function TierBadge({ tier }: { tier?: string | null }) {
  if (tier !== "project" && tier !== "adoption") return null;
  const isProject = tier === "project";
  return (
    <span
      className={cn(
        "shrink-0 rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide",
        isProject
          ? "bg-primary/15 text-primary"
          : "bg-secondary/40 text-muted-foreground"
      )}
    >
      {isProject ? "AI project" : "Uses AI"}
    </span>
  );
}

// Simple-mode results: one explanatory card per company instead of a wide table.
// Client-side paginated at CARDS_PER_PAGE; thematic baskets keep their tier order.
function SimpleScreenerCards({
  result, colIdxs, symbolIdx,
}: { result: ScreenResponse; colIdxs: number[]; symbolIdx: number }) {
  const keyOf = (i: number) => result.columns[i].toLowerCase();
  const nameIdx = result.columns.findIndex((c) => /company_name|name|company/i.test(c));

  const [page, setPage] = useState(0);
  const pageCount = Math.max(1, Math.ceil(result.rows.length / CARDS_PER_PAGE));
  // Reset to the first page whenever the underlying result set changes.
  useEffect(() => { setPage(0); }, [result]);
  const safePage = Math.min(page, pageCount - 1);
  const start = safePage * CARDS_PER_PAGE;
  const pageRows = result.rows.slice(start, start + CARDS_PER_PAGE);

  return (
    <div className="space-y-3">
      {pageRows.map((row, pi) => {
        const ri = start + pi;
        const symbol = symbolIdx >= 0 ? row[symbolIdx] : "";
        const name = nameIdx >= 0 ? row[nameIdx] : symbol;
        const sector = (() => {
          const si = result.columns.findIndex((c) => /sector/i.test(c));
          return si >= 0 ? row[si] : "";
        })();
        const get = (k: string) => {
          const i = result.columns.findIndex((c) => c.toLowerCase() === k);
          return i >= 0 ? _num(row[i]) : NaN;
        };
        // Metric chips: the curated columns, minus identity/sector ones.
        const chipIdxs = colIdxs.filter(
          (i) => i !== symbolIdx && i !== nameIdx && !/sector/i.test(result.columns[i]) && METRIC_INFO[keyOf(i)],
        );
        const tc = result.theme_context?.[String(symbol).toUpperCase()];
        return (
          <div key={ri} className="glass-card rounded-2xl p-4 sm:p-5">
            <div className="flex items-start justify-between gap-3">
              <div>
                <div className="flex items-center gap-2">
                  {symbol ? (
                    <Link href={`/dashboard?ticker=${encodeURIComponent(symbol)}`} className="font-bold text-primary hover:underline underline-offset-2">
                      {symbol}
                    </Link>
                  ) : null}
                  <TierBadge tier={tc?.tier} />
                </div>
                {name && name !== symbol && <p className="text-sm text-muted-foreground">{name}</p>}
              </div>
              <StockActions symbol={symbol} />
            </div>

            <p className="mt-2 text-sm leading-relaxed">
              {buildPlainSummary(String(name || symbol), String(sector), get)}
            </p>

            {/* Topic-specific excerpt (era_docs / web fallback) — same styling as
                the theme-context box, no source line, just the blurb. */}
            {(() => {
              const dc = result.doc_context?.[String(symbol)]
                      ?? result.doc_context?.[String(symbol).toUpperCase()];
              if (!dc) return null;
              return (
                <div className="mt-2 rounded-lg border border-primary/20 bg-primary/5 px-3 py-2">
                  <p className="text-xs leading-relaxed text-foreground/90">{dc}</p>
                </div>
              );
            })()}

            {(() => {
              if (!tc?.line) return null;
              return (
                <div className="mt-2 rounded-lg border border-primary/20 bg-primary/5 px-3 py-2">
                  <p className="text-xs leading-relaxed text-foreground/90">{tc.line}</p>
                  {tc.source && (
                    <p className="mt-0.5 text-[11px] text-muted-foreground">Source: {tc.source}</p>
                  )}
                </div>
              );
            })()}

            {chipIdxs.length > 0 && (
              <div className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-2">
                {chipIdxs.map((i) => {
                  const info = METRIC_INFO[keyOf(i)];
                  const raw = row[i];
                  const display = raw == null || raw === "" ? "—" : `${info.prefix ?? ""}${raw}${info.suffix ?? ""}`;
                  return (
                    <div key={i} className="rounded-lg border border-border/40 bg-secondary/20 px-3 py-2">
                      <div className="flex items-baseline justify-between gap-2">
                        <span className="text-xs font-semibold">{info.label}</span>
                        <span className="font-mono text-sm">{display}</span>
                      </div>
                      <p className="mt-0.5 text-[11px] leading-snug text-muted-foreground">{info.meaning}</p>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        );
      })}

      {/* Client-side pagination: 5 cards per page, Prev / numbers / Next. */}
      {pageCount > 1 && (
        <div className="flex items-center justify-center gap-1.5 pt-1">
          <button
            type="button"
            onClick={() => setPage((p) => Math.max(0, p - 1))}
            disabled={safePage === 0}
            className="rounded-lg border border-border/60 bg-card/40 px-3 py-1.5 text-xs font-medium text-muted-foreground transition-all hover:border-primary/30 hover:text-foreground disabled:opacity-40 disabled:cursor-not-allowed"
          >
            Prev
          </button>
          {Array.from({ length: pageCount }, (_, i) => i).map((i) => (
            <button
              key={i}
              type="button"
              onClick={() => setPage(i)}
              className={cn(
                "min-w-8 rounded-lg px-2.5 py-1.5 text-xs font-semibold transition-all",
                i === safePage
                  ? "bg-primary text-primary-foreground"
                  : "border border-border/60 bg-card/40 text-muted-foreground hover:border-primary/30 hover:text-foreground"
              )}
            >
              {i + 1}
            </button>
          ))}
          <button
            type="button"
            onClick={() => setPage((p) => Math.min(pageCount - 1, p + 1))}
            disabled={safePage === pageCount - 1}
            className="rounded-lg border border-border/60 bg-card/40 px-3 py-1.5 text-xs font-medium text-muted-foreground transition-all hover:border-primary/30 hover:text-foreground disabled:opacity-40 disabled:cursor-not-allowed"
          >
            Next
          </button>
        </div>
      )}
    </div>
  );
}

// ── Main component ───────────────────────────────────────────────────────────

export function ScreenerView() {
  const [query, setQuery] = useState(_screenStore.query);
  const { isSimple } = useViewMode();
  const [isAdmin, setIsAdmin] = useState(false);
  const [sqlOpen, setSqlOpen] = useState(false);
  const [, _force] = useState(0);
  // Narrow-down panel selections (shown when the backend returns needs_filters).
  const [fSector, setFSector] = useState("");
  const [fCap, setFCap] = useState("");
  const [fBench, setFBench] = useState("");
  const [fStyle, setFStyle] = useState("");

  // Reflect the module-level store: an in-flight or finished screen shows even
  // after navigating away and back, because the request runs independent of mount.
  useEffect(() => {
    const l = () => _force((n) => n + 1);
    _screenStore.listeners.add(l);
    return () => { _screenStore.listeners.delete(l); };
  }, []);
  const result = _screenStore.result;
  const isLoading = _screenStore.loading;
  const error = _screenStore.error;

  // Admin-only debug: the "How this ran" panel (steps + generated SQL) shows only
  // to admins. Role comes from /api/auth/me (same source as the nav admin links).
  useEffect(() => {
    fetch("/api/auth/me", { credentials: "include" })
      .then((r) => (r.ok ? r.json() : null))
      .then((u) => setIsAdmin(!!u?.is_admin))
      .catch(() => {});
  }, []);

  const runScreen = (q: string) => runScreenGlobal(q);

  // A needs_filters response has no columns/rows — treat it as "not a result set".
  const showResults = !!result && !result.needs_filters && !error;

  const symbolIdx = result?.columns
    ? result.columns.findIndex((c) => SYMBOL_KEYS.has(c.toLowerCase()))
    : -1;

  // Columns to display. Pro = everything; Simple = identity + core headline
  // metrics only, capped, so retail users aren't faced with 15+ ratio columns.
  const colIdxs = useMemo(() => {
    if (!result?.columns) return [];
    const all = result.columns.map((_, i) => i);
    if (!isSimple) return all;
    let keep = all.filter((i) => CORE_COLS.has(result.columns[i].toLowerCase()));
    // If the query used niche metrics that aren't in the core set, fall back to
    // the first few columns (backend orders identity + matched metrics first).
    if (keep.length < 3) keep = all.slice(0, SIMPLE_MAX_COLS);
    if (symbolIdx >= 0 && !keep.includes(symbolIdx)) keep = [symbolIdx, ...keep];
    return keep.slice(0, SIMPLE_MAX_COLS);
  }, [result, isSimple, symbolIdx]);

  // Export the current screen result to a CSV (opens directly in Excel).
  function downloadCsv() {
    if (!result || !result.rows.length) return;
    const esc = (v: unknown) => {
      const s = v == null ? "" : String(v);
      return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
    };
    const header = result.columns.map((c) => esc(prettyHeader(c))).join(",");
    const body = result.rows.map((r) => r.map(esc).join(",")).join("\n");
    const csv = "﻿" + header + "\n" + body;   // BOM → Excel reads UTF-8 cleanly
    const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `era-screener-${new Date().toISOString().slice(0, 10)}.csv`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  }

  return (
    <div className="space-y-5">

      {/* ── Page header ── */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-extrabold tracking-tight">Stock Screener</h1>
          <p className="text-sm text-muted-foreground mt-0.5">
            Ask in plain English &mdash; Intrynsic translates it into a live query.
          </p>
        </div>
        {result && !error && result.total > 0 && (
          <div className="flex gap-2 self-start sm:self-auto">
            {isAdmin && (
              <Button
                type="button"
                variant="outline"
                onClick={() => setSqlOpen(true)}
                className="gap-2 shadow-sm"
              >
                <Code2 className="h-4 w-4" />
                How this ran
              </Button>
            )}
            <Button
              type="button"
              variant="outline"
              onClick={downloadCsv}
              className="gap-2 shadow-sm"
            >
              <Download className="h-4 w-4" />
              Download CSV
            </Button>
          </div>
        )}
      </div>

      {/* Admin-only: how the screener turned this query into SQL (steps + final SQL) */}
      {isAdmin && sqlOpen && result && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-background/70 backdrop-blur-sm p-4"
          onClick={() => setSqlOpen(false)}
        >
          <div
            className="w-full max-w-2xl max-h-[80vh] flex flex-col rounded-xl border border-border bg-popover shadow-float"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between border-b border-border px-4 py-3 shrink-0">
              <div className="flex items-center gap-2 text-sm font-semibold"><Code2 className="h-4 w-4 text-primary" /> How this query ran</div>
              <button onClick={() => setSqlOpen(false)} aria-label="Close" className="flex h-7 w-7 items-center justify-center rounded-lg hover:bg-muted/50"><X className="h-4 w-4" /></button>
            </div>
            <div className="overflow-y-auto px-4 py-3 space-y-3 text-sm">
              <ol className="space-y-2.5">
                <li className="flex gap-2.5">
                  <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-primary/15 text-[11px] font-bold text-primary">1</span>
                  <span><span className="font-medium">Category match</span> — {result.category_match ? `matched "${result.category_match}" → restricted to that symbol list` : "no preset category; ran an open screen"}</span>
                </li>
                <li className="flex gap-2.5">
                  <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-primary/15 text-[11px] font-bold text-primary">2</span>
                  <span><span className="font-medium">Interpreted (NL → filters)</span> — {result.explanation || "—"}</span>
                </li>
                <li className="flex gap-2.5">
                  <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-primary/15 text-[11px] font-bold text-primary">3</span>
                  <span><span className="font-medium">Ran on the screener DB</span> — returned {result.total} rows{typeof (result as any).ms === "number" ? ` in ${(result as any).ms} ms` : ""}{result.theme ? ` · theme filter: ${result.theme}` : ""}. No web search or document reads.</span>
                </li>
                <li className="flex gap-2.5">
                  <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-primary/15 text-[11px] font-bold text-primary">4</span>
                  <span><span className="font-medium">Sorted by intrinsic value</span> — every match is shown (nothing dropped), ranked most-undervalued first by IV upside; far-off valuations sink to the bottom.</span>
                </li>
              </ol>
              <div>
                <p className="mb-1 text-[10px] font-semibold uppercase tracking-wider text-muted-foreground">Generated SQL</p>
                <pre className="overflow-x-auto rounded-lg border border-border bg-secondary/40 p-3 font-mono text-xs leading-relaxed text-foreground whitespace-pre-wrap">{result.generated_sql || result.where_clause || "—"}</pre>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* ── Natural-language search ── */}
      <form
        onSubmit={(e) => { e.preventDefault(); runScreen(query); }}
        className="flex flex-col gap-3"
      >
        <div className="relative">
          <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground pointer-events-none" />
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="e.g. IT companies with ROE above 25% and PE under 30…"
            className="w-full rounded-xl border border-border/60 bg-card/80 backdrop-blur-sm pl-9 pr-28 py-3 text-sm placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-primary/30 transition-shadow"
          />
          <button
            type="submit"
            disabled={!query.trim() || isLoading}
            className={cn(
              "absolute right-2 top-1/2 -translate-y-1/2 flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition-all",
              !query.trim() || isLoading
                ? "bg-muted text-muted-foreground cursor-not-allowed"
                : "bg-primary text-primary-foreground hover:bg-primary/90"
            )}
          >
            {isLoading
              ? <Loader2 className="h-3.5 w-3.5 animate-spin" />
              : <Sparkles className="h-3.5 w-3.5" />}
            Screen
          </button>
        </div>

        {/* Suggestion chips */}
        <div className="flex gap-2 overflow-x-auto pb-1 no-scrollbar">
          {SUGGESTIONS.map((s) => (
            <button
              key={s}
              type="button"
              onClick={() => { setQuery(s); runScreen(s); }}
              disabled={isLoading}
              className="shrink-0 rounded-full border border-border/60 bg-card/40 px-3 py-1 text-xs font-medium text-muted-foreground transition-all hover:border-primary/30 hover:text-foreground disabled:opacity-50"
            >
              {s}
            </button>
          ))}
        </div>
      </form>

      {/* ── Error ── */}
      {error && (
        <div className="flex items-start gap-3 rounded-2xl border border-destructive/30 bg-destructive/10 p-4 text-sm text-destructive">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
          <div>
            <p className="font-semibold">Screen failed</p>
            <p className="mt-0.5 text-destructive/80">{error}</p>
          </div>
        </div>
      )}

      {/* ── Narrow-down panel (abstract theme → ask the user to refine) ── */}
      {result?.needs_filters && !error && !isLoading && (
        <div className="rounded-2xl border border-primary/20 bg-primary/5 p-4 space-y-3">
          <div className="flex items-start gap-2.5">
            <Sparkles className="mt-0.5 h-4 w-4 shrink-0 text-primary" />
            <div>
              <p className="text-sm font-semibold">Narrow down &ldquo;{result.query}&rdquo;</p>
              <p className="mt-0.5 text-xs text-muted-foreground">
                This isn&rsquo;t a preset theme. Pick a sector, market-cap, or benchmark and
                I&rsquo;ll re-run it &mdash; searching filings and the web for matching companies.
              </p>
            </div>
          </div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <select value={fSector} onChange={(e) => setFSector(e.target.value)} className={SELECT_CLS}>
              <option value="">Sector &mdash; any</option>
              {result.options?.sectors.map((s) => <option key={s} value={s}>{s}</option>)}
            </select>
            <select value={fCap} onChange={(e) => setFCap(e.target.value)} className={SELECT_CLS}>
              <option value="">Market cap &mdash; any</option>
              {result.options?.market_cap.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
            </select>
            <select value={fBench} onChange={(e) => setFBench(e.target.value)} className={SELECT_CLS}>
              <option value="">Benchmark &mdash; any</option>
              {result.options?.benchmarks.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
            </select>
            <select value={fStyle} onChange={(e) => setFStyle(e.target.value)} className={SELECT_CLS}>
              <option value="">Style &mdash; any</option>
              {result.options?.styles.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
            </select>
          </div>
          <button
            type="button"
            disabled={!fSector && !fCap && !fBench && !fStyle}
            onClick={() => runScreenGlobal(result.query || query, {
              sector: fSector || undefined, cap: fCap || undefined,
              benchmark: fBench || undefined, style: fStyle || undefined,
            })}
            className={cn(
              "rounded-lg px-4 py-2 text-xs font-semibold transition-all",
              !fSector && !fCap && !fBench && !fStyle
                ? "bg-muted text-muted-foreground cursor-not-allowed"
                : "bg-primary text-primary-foreground hover:bg-primary/90"
            )}
          >
            Apply &amp; search
          </button>
        </div>
      )}

      {/* ── Theme / sector outlook (thematic screens only) ── */}
      {showResults && result.theme_outlook && (
        <div className="rounded-2xl border border-primary/20 bg-primary/5 p-4">
          <div className="flex items-start gap-2.5">
            <Sparkles className="mt-0.5 h-4 w-4 shrink-0 text-primary" />
            <div>
              {result.theme && (
                <p className="text-xs font-semibold uppercase tracking-wider text-primary">
                  {result.theme} outlook
                </p>
              )}
              <p className="mt-0.5 text-sm leading-relaxed text-foreground/90">{result.theme_outlook}</p>
            </div>
          </div>
        </div>
      )}

      {/* ── Explanation + result count ── */}
      {showResults && (
        <div className="flex flex-col gap-1">
          {result.explanation && (
            <p className="text-sm text-muted-foreground">{result.explanation}</p>
          )}
          <p className="text-xs text-muted-foreground">
            {result.theme
              ? `${result.total} ${result.total === 1 ? "company" : "companies"} with ${result.theme} evidence`
              : `${result.total} ${result.total === 1 ? "match" : "matches"}`}
            {typeof result.ms === "number" ? ` · ${result.ms} ms` : ""}
            {result.category_match ? ` · ${result.category_match}` : ""}
            {isSimple && colIdxs.length < result.columns.length
              ? ` · showing key columns — switch to Pro for all ${result.columns.length}`
              : ""}
          </p>
        </div>
      )}

      {/* ── Why these came up: 1-2 line topic-specific blurbs (era_docs / web) ──
          Pro/table mode only — Simple mode shows these as per-card excerpts. ── */}
      {showResults && !isSimple && result.doc_context && Object.keys(result.doc_context).length > 0 && (
        <div className="rounded-2xl border border-border/50 bg-card/40 p-4 text-xs space-y-1.5">
          <p className="font-semibold uppercase tracking-wider text-muted-foreground">
            Why these came up
          </p>
          {Object.entries(result.doc_context).map(([sym, line]) => (
            line ? (
              <p key={sym} className="leading-relaxed text-foreground/90">
                <span className="font-semibold text-primary">{sym}</span> — {line}
              </p>
            ) : null
          ))}
        </div>
      )}

      {/* ── Results ── */}
      {isLoading ? (
        <div className="flex flex-col items-center justify-center py-20 text-center">
          <Loader2 className="mb-3 h-8 w-8 animate-spin text-primary/60" />
          <p className="text-sm text-muted-foreground">Running your screen…</p>
        </div>
      ) : result?.needs_filters ? null : showResults ? (
        result.total === 0 ? (
          <div className="flex flex-col items-center justify-center py-20 text-center">
            <BarChart3 className="mb-3 h-10 w-10 text-muted-foreground/30" />
            <p className="font-semibold text-muted-foreground">No matches</p>
            <p className="mt-1 text-sm text-muted-foreground">
              Try loosening your filters or rephrasing the query.
            </p>
          </div>
        ) : isSimple ? (
          <SimpleScreenerCards result={result} colIdxs={colIdxs} symbolIdx={symbolIdx} />
        ) : (
          <div className="glass-card rounded-2xl overflow-hidden shadow-soft">
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-border/50 bg-card/60">
                    {colIdxs.map((ci) => (
                      <th
                        key={ci}
                        className={cn(
                          "px-4 py-3 text-xs font-semibold uppercase tracking-wider text-muted-foreground whitespace-nowrap",
                          ci === symbolIdx ? "text-left" : "text-right",
                          ci === 0 && "text-left"
                        )}
                      >
                        {prettyHeader(result.columns[ci])}
                      </th>
                    ))}
                    {symbolIdx >= 0 && <th className="px-2 py-3 w-10" aria-label="Actions" />}
                  </tr>
                </thead>
                <tbody>
                  {result.rows.map((row, ri) => {
                    const symbol = symbolIdx >= 0 ? row[symbolIdx] : "";
                    return (
                      <tr
                        key={ri}
                        className={cn(
                          "border-b border-border/20 transition-colors hover:bg-primary/5",
                          ri % 2 === 0 ? "" : "bg-muted/[0.03]"
                        )}
                      >
                        {colIdxs.map((ci) => {
                          const cell = row[ci];
                          const isSymbol = ci === symbolIdx && symbol;
                          return (
                            <td
                              key={ci}
                              className={cn(
                                "px-4 py-3 whitespace-nowrap",
                                ci === symbolIdx || ci === 0 ? "text-left" : "text-right font-mono"
                              )}
                            >
                              {isSymbol ? (
                                <Link
                                  href={`/dashboard?ticker=${encodeURIComponent(symbol)}`}
                                  className="font-semibold text-primary hover:underline underline-offset-2"
                                >
                                  {cell}
                                </Link>
                              ) : (
                                cell
                              )}
                            </td>
                          );
                        })}
                        {symbolIdx >= 0 && (
                          <td className="px-2 py-2 text-right">
                            {symbol && <StockActions symbol={symbol} />}
                          </td>
                        )}
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        )
      ) : (
        /* ── Empty initial state ── */
        <div className="flex flex-col items-center justify-center py-8 text-center">
          <Sparkles className="mb-2 h-8 w-8 text-primary/30" />
          <p className="font-semibold text-muted-foreground">
            Describe the stocks you&rsquo;re looking for
          </p>
          <p className="mt-1 text-sm text-muted-foreground">
            Use plain English, or tap a suggestion above to get started.
          </p>
        </div>
      )}

      {/* Discover strategies & investor styles — loads a query into the screener */}
      <div className="mt-8 border-t border-border/40 pt-6">
        <InvestmentDiscovery
          onRunQuery={(q) => {
            setQuery(q);
            runScreen(q);
            if (typeof window !== "undefined") window.scrollTo({ top: 0, behavior: "smooth" });
          }}
        />
      </div>
    </div>
  );
}
