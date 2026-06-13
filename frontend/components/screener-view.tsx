"use client";

import { useState, useEffect, useMemo } from "react";
import Link from "next/link";
import { cn } from "@/lib/utils";
import {
  Search, BarChart3, Loader2, AlertTriangle, Sparkles, Download,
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
  "de_ratio", "debt_to_equity", "dividend_yield",
]);
const SIMPLE_MAX_COLS = 7;

// ── Types ───────────────────────────────────────────────────────────────────

interface ScreenResponse {
  columns: string[];
  rows: string[][];
  total: number;
  ms: number;
  explanation: string;
  generated_sql?: string;
  where_clause?: string;
  category_match?: string | null;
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

// Module-level cache: keeps the last screen across tab/route changes within the
// session, so leaving the Screener and coming back restores the query + results
// instead of flushing them (mirrors the valuation page's session cache).
let _screenCache: { query: string; result: ScreenResponse | null } = { query: "", result: null };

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

// ── Main component ───────────────────────────────────────────────────────────

export function ScreenerView() {
  const [query, setQuery] = useState(_screenCache.query);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<ScreenResponse | null>(_screenCache.result);
  const { isSimple } = useViewMode();

  // Persist the latest query + result so they survive unmount (tab switches).
  useEffect(() => { _screenCache = { query, result }; }, [query, result]);

  const runScreen = async (q: string) => {
    const trimmed = q.trim();
    if (!trimmed || isLoading) return;
    setIsLoading(true);
    setError(null);
    try {
      const data = await api.post<ScreenResponse>("/api/screen", { query: trimmed });
      setResult(data);
    } catch (err) {
      // Never surface raw backend/LLM errors (e.g. provider 401s) to the user.
      console.error("screen failed:", err);
      const msg =
        err instanceof ApiError && err.status === 400 && !/error code|api-key|translation failed/i.test(err.message)
          ? err.message
          : "Couldn't run that screen right now — try rephrasing, or check back in a moment.";
      setError(msg);
      setResult(null);
    } finally {
      setIsLoading(false);
    }
  };

  const symbolIdx = result
    ? result.columns.findIndex((c) => SYMBOL_KEYS.has(c.toLowerCase()))
    : -1;

  // Columns to display. Pro = everything; Simple = identity + core headline
  // metrics only, capped, so retail users aren't faced with 15+ ratio columns.
  const colIdxs = useMemo(() => {
    if (!result) return [];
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
          <Button
            type="button"
            variant="outline"
            onClick={downloadCsv}
            className="gap-2 self-start sm:self-auto shadow-sm"
          >
            <Download className="h-4 w-4" />
            Download CSV
          </Button>
        )}
      </div>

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

      {/* ── Explanation + result count ── */}
      {result && !error && (
        <div className="flex flex-col gap-1">
          {result.explanation && (
            <p className="text-sm text-muted-foreground">{result.explanation}</p>
          )}
          <p className="text-xs text-muted-foreground">
            {result.total} {result.total === 1 ? "match" : "matches"}
            {typeof result.ms === "number" ? ` · ${result.ms} ms` : ""}
            {result.category_match ? ` · ${result.category_match}` : ""}
            {isSimple && colIdxs.length < result.columns.length
              ? ` · showing key columns — switch to Pro for all ${result.columns.length}`
              : ""}
          </p>
        </div>
      )}

      {/* ── Results ── */}
      {isLoading ? (
        <div className="flex flex-col items-center justify-center py-20 text-center">
          <Loader2 className="mb-3 h-8 w-8 animate-spin text-primary/60" />
          <p className="text-sm text-muted-foreground">Running your screen…</p>
        </div>
      ) : result && !error ? (
        result.total === 0 ? (
          <div className="flex flex-col items-center justify-center py-20 text-center">
            <BarChart3 className="mb-3 h-10 w-10 text-muted-foreground/30" />
            <p className="font-semibold text-muted-foreground">No matches</p>
            <p className="mt-1 text-sm text-muted-foreground">
              Try loosening your filters or rephrasing the query.
            </p>
          </div>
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
