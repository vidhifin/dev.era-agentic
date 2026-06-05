"use client";

import { useState } from "react";
import { cn } from "@/lib/utils";
import { api, ApiError } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  ScrollText,
  Search,
  AlertTriangle,
  Target,
  CheckCircle2,
  XCircle,
  HelpCircle,
  FileQuestion,
} from "lucide-react";

// ── Response shape (from era-server/promise_score_route.py) ───────────────────
// GET /promise-score/{symbol}?promise_year=&delivery_year=
type Verdict = "MET" | "MISSED" | "UNMEASURED";

interface PromiseItem {
  metric: string;
  target_value?: string;
  actual_value?: string;
  promise_text?: string;
  actual_text?: string;
  verdict?: Verdict | string;
  reasoning?: string;
  time_horizon?: string;
  source_year?: number;
  delivery_year?: number;
}

interface PromiseSummary {
  total_promises: number;
  met: number;
  missed: number;
  unmeasured: number;
  measurable: number;
  delivery_rate_pct: number | null;
  label: string;
}

interface PromiseScoreResponse {
  symbol: string;
  promise_year: number;
  delivery_year: number;
  cached?: boolean;
  data_coverage?: Record<string, number>;
  summary: PromiseSummary;
  breakdown: PromiseItem[];
}

const VERDICT_META: Record<
  string,
  { label: string; cls: string; Icon: typeof CheckCircle2 }
> = {
  MET: {
    label: "Met",
    cls: "bg-green-500/10 text-green-500 border-green-500/20",
    Icon: CheckCircle2,
  },
  MISSED: {
    label: "Missed",
    cls: "bg-destructive/10 text-destructive border-destructive/20",
    Icon: XCircle,
  },
  UNMEASURED: {
    label: "Unmeasured",
    cls: "bg-yellow-500/10 text-yellow-500 border-yellow-500/20",
    Icon: HelpCircle,
  },
};

function verdictMeta(v?: string) {
  return VERDICT_META[(v || "UNMEASURED").toUpperCase()] ?? VERDICT_META.UNMEASURED;
}

function labelColor(label: string) {
  if (label === "Excellent") return "text-green-500";
  if (label === "Good") return "text-primary";
  if (label === "Below Expectations") return "text-destructive";
  return "text-muted-foreground";
}

export function ReportAnalysisView() {
  const [ticker, setTicker] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [result, setResult] = useState<PromiseScoreResponse | null>(null);
  const [errorMsg, setErrorMsg] = useState("");

  const handleRun = async () => {
    const symbol = ticker.trim().toUpperCase();
    if (!symbol) return;
    setIsLoading(true);
    setErrorMsg("");
    setResult(null);
    try {
      const data = await api.get<PromiseScoreResponse>(
        `/promise-score/${encodeURIComponent(symbol)}`,
      );
      setResult(data);
    } catch (e) {
      if (e instanceof ApiError) {
        setErrorMsg(e.message || `Request failed (HTTP ${e.status}).`);
      } else {
        setErrorMsg(
          e instanceof Error ? e.message : "An error occurred connecting to the server.",
        );
      }
    } finally {
      setIsLoading(false);
    }
  };

  const summary = result?.summary;
  const rate = summary?.delivery_rate_pct;

  return (
    <div className="space-y-6 animate-fade-in">
      <div>
        <h1 className="text-2xl font-bold flex items-center gap-2">
          <ScrollText className="h-6 w-6 text-primary" />
          Report Analysis · Promise Score
        </h1>
        <p className="text-sm text-muted-foreground mt-1">
          Track what management promised vs. what they delivered, scored from annual
          reports &amp; concalls.
        </p>
      </div>

      {/* Controls */}
      <div className="glass-card rounded-xl p-6 flex flex-wrap gap-4 items-end">
        <div className="space-y-2 flex-1 min-w-[200px]">
          <label className="text-xs font-semibold text-muted-foreground uppercase">
            NSE Ticker
          </label>
          <div className="relative">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
            <Input
              value={ticker}
              onChange={(e) => setTicker(e.target.value)}
              placeholder="e.g. RELIANCE, INFY"
              className="pl-9 bg-secondary/50 uppercase"
              onKeyDown={(e) => e.key === "Enter" && handleRun()}
            />
          </div>
        </div>

        <Button
          onClick={handleRun}
          disabled={!ticker.trim() || isLoading}
          className="bg-primary hover:bg-primary/90 text-primary-foreground font-semibold px-8"
        >
          {isLoading ? (
            <span className="flex items-center gap-2">
              <div className="h-4 w-4 animate-spin rounded-full border-2 border-background border-t-transparent" />
              Scoring...
            </span>
          ) : (
            <span className="flex items-center gap-2">
              <Target className="h-4 w-4" />
              Run Promise Score
            </span>
          )}
        </Button>
      </div>

      {errorMsg && (
        <div className="bg-destructive/10 text-destructive border border-destructive/20 rounded-xl p-4 flex items-center gap-3">
          <AlertTriangle className="h-5 w-5 flex-shrink-0" />
          <p className="text-sm font-medium">{errorMsg}</p>
        </div>
      )}

      {/* Loading skeleton hint */}
      {isLoading && !result && (
        <div className="glass-card rounded-xl p-10 flex flex-col items-center justify-center gap-3 text-center">
          <div className="h-8 w-8 animate-spin rounded-full border-2 border-primary border-t-transparent" />
          <p className="text-sm text-muted-foreground">
            Extracting promises and scoring delivery — this can take a little while on a
            first (uncached) run.
          </p>
        </div>
      )}

      {/* Empty / first-visit state */}
      {!isLoading && !result && !errorMsg && (
        <div className="glass-card rounded-xl p-10 flex flex-col items-center justify-center gap-3 text-center">
          <FileQuestion className="h-10 w-10 text-muted-foreground" />
          <p className="text-sm text-muted-foreground max-w-md">
            Enter an NSE ticker to see how the company performed against its own stated
            targets and guidance.
          </p>
        </div>
      )}

      {/* Results */}
      {result && summary && (
        <div className="space-y-6 animate-fade-in-up">
          {/* Headline */}
          <div className="glass-card rounded-xl p-6 text-center space-y-2">
            <div className="text-xs uppercase tracking-wide text-muted-foreground">
              {result.symbol} · FY{result.promise_year} promises vs FY
              {result.delivery_year} delivery
              {result.cached ? " · cached" : ""}
            </div>
            <div className="flex items-end justify-center gap-3">
              <span className="text-5xl font-bold">
                {rate != null ? `${rate}%` : "—"}
              </span>
              <span className="text-sm text-muted-foreground mb-2">delivery rate</span>
            </div>
            <div className={cn("text-lg font-semibold", labelColor(summary.label))}>
              {summary.label}
            </div>
          </div>

          {/* Summary tiles */}
          <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
            {[
              { k: "Promises", v: summary.total_promises, cls: "text-foreground" },
              { k: "Met", v: summary.met, cls: "text-green-500" },
              { k: "Missed", v: summary.missed, cls: "text-destructive" },
              { k: "Unmeasured", v: summary.unmeasured, cls: "text-yellow-500" },
            ].map((tile) => (
              <div key={tile.k} className="glass-card rounded-xl p-4 text-center">
                <div className={cn("text-3xl font-bold", tile.cls)}>{tile.v}</div>
                <div className="text-xs uppercase tracking-wide text-muted-foreground mt-1">
                  {tile.k}
                </div>
              </div>
            ))}
          </div>

          {/* Breakdown cards */}
          <div className="space-y-4">
            <h3 className="text-lg font-semibold flex items-center gap-2">
              <Target className="h-5 w-5 text-primary" />
              Promise Breakdown
            </h3>

            {result.breakdown.length === 0 && (
              <div className="glass-card rounded-xl p-6 text-sm text-muted-foreground">
                No individual promises were returned for this period.
              </div>
            )}

            {result.breakdown.map((p, i) => {
              const meta = verdictMeta(p.verdict);
              const { Icon } = meta;
              return (
                <div key={i} className="glass-card rounded-xl p-5 space-y-3">
                  <div className="flex items-start justify-between gap-4">
                    <div className="min-w-0">
                      <h4 className="font-semibold truncate">
                        {p.metric || "Promise"}
                      </h4>
                      {p.time_horizon && (
                        <p className="text-xs text-muted-foreground mt-0.5">
                          Horizon: {p.time_horizon}
                        </p>
                      )}
                    </div>
                    <span
                      className={cn(
                        "shrink-0 inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs font-semibold border",
                        meta.cls,
                      )}
                    >
                      <Icon className="h-3.5 w-3.5" />
                      {meta.label}
                    </span>
                  </div>

                  <div className="grid sm:grid-cols-2 gap-4">
                    <div className="rounded-lg border border-border/50 p-3 bg-secondary/20">
                      <div className="text-xs uppercase tracking-wide text-muted-foreground mb-1">
                        Target
                      </div>
                      <div className="text-sm font-medium">
                        {p.target_value || "—"}
                      </div>
                      {p.promise_text && (
                        <p className="text-xs text-muted-foreground mt-2 italic">
                          “{p.promise_text}”
                        </p>
                      )}
                    </div>
                    <div className="rounded-lg border border-border/50 p-3 bg-secondary/20">
                      <div className="text-xs uppercase tracking-wide text-muted-foreground mb-1">
                        Actual
                      </div>
                      <div className="text-sm font-medium">
                        {p.actual_value || "—"}
                      </div>
                      {p.actual_text && (
                        <p className="text-xs text-muted-foreground mt-2 italic">
                          “{p.actual_text}”
                        </p>
                      )}
                    </div>
                  </div>

                  {p.reasoning && (
                    <p className="text-sm text-muted-foreground border-t border-border/50 pt-3">
                      {p.reasoning}
                    </p>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}
