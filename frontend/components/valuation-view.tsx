"use client";

import { useEffect, useState } from "react";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Tabs, TabsList, TabsTrigger, TabsContent } from "@/components/ui/tabs";
import { SectorBenchmarks } from "@/components/sector-benchmarks";
import { PeerLens } from "@/components/peer-lens";
import { SymbolSearch } from "@/components/symbol-search";
import { ScanLoader } from "@/components/scan-loader";
import { EraIntelligence } from "@/components/era-intelligence";
import { useViewMode } from "@/components/view-mode-provider";
import {
  Calculator, TrendingUp, AlertTriangle, Download, Loader2, History, Sparkles,
} from "lucide-react";

// Module-level cache: keeps the last valuation across route changes within the
// session, so leaving and returning to the page restores it (valuations are
// also cached server-side, so a fresh load is instant anyway).
let _lastValuation: { result: any; ticker: string; rfr: string; erp: string; tg: string } | null = null;
import {
  BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip as RechartsTooltip,
  ResponsiveContainer, ReferenceLine, Cell, LabelList,
} from "recharts";

const API = process.env.NEXT_PUBLIC_API_URL || "";

// ── helpers ──────────────────────────────────────────────────────────────────

function getVerdictColor(verdict = "") {
  if (verdict.includes("UNDER")) return "bg-green-500/10 text-green-500 border-green-500/20";
  if (verdict.includes("OVER")) return "bg-destructive/10 text-destructive border-destructive/20";
  return "bg-yellow-500/10 text-yellow-500 border-yellow-500/20";
}

// Neutral, factual label for display — Intrynsic is not a SEBI-registered RA/RIA,
// so we never show "overvalued/undervalued". We state the price's relationship to
// the model fair-value estimate as a fact; the colour still encodes direction.
function neutralVerdict(verdict = "") {
  const v = verdict.toUpperCase();
  if (v.includes("UNDER")) return "Below fair-value est.";
  if (v.includes("OVER")) return "Above fair-value est.";
  if (v.includes("FAIR")) return "Near fair-value est.";
  if (v.includes("INSUFFICIENT")) return "Insufficient data";
  return verdict;
}

// Short tab label for a model method
function shortMethod(method = "") {
  return method
    .replace("P/E Multiple", "P/E")
    .replace("Bank FCFE DCF", "Bank DCF")
    .replace("Dividend Discount Model", "DDM");
}

function humanize(k: string) {
  return k.replace(/_/g, " ").replace(/\bpct\b/gi, "%").replace(/\b\w/g, (c) => c.toUpperCase());
}

function fmt(v: any): string {
  if (v == null || v === "") return "—";
  if (typeof v === "number") return Number.isInteger(v) ? v.toLocaleString() : v.toLocaleString(undefined, { maximumFractionDigits: 2 });
  if (typeof v === "boolean") return v ? "Yes" : "No";
  if (Array.isArray(v)) return v.join(", ");
  if (typeof v === "object") return JSON.stringify(v);
  return String(v);
}

function KeyVals({ obj }: { obj: Record<string, any> }) {
  const entries = Object.entries(obj || {}).filter(([, v]) => v == null || typeof v !== "object" || Array.isArray(v));
  if (!entries.length) return <p className="text-sm text-muted-foreground">No data.</p>;
  return (
    <div className="grid sm:grid-cols-2 gap-x-8 gap-y-2">
      {entries.map(([k, v]) => (
        <div key={k} className="flex justify-between gap-4 border-b border-border/30 py-1.5 text-sm">
          <span className="text-muted-foreground">{humanize(k)}</span>
          <span className="font-mono font-medium text-right">{fmt(v)}</span>
        </div>
      ))}
    </div>
  );
}

// Compound annual growth rate (%) over `years`, from an ascending values array.
function _cagr(vals: any[], years: number): number | null {
  if (!Array.isArray(vals) || vals.length < years + 1) return null;
  const end = Number(vals[vals.length - 1]);
  const start = Number(vals[vals.length - 1 - years]);
  if (!isFinite(end) || !isFinite(start) || start <= 0 || end <= 0) return null;
  return (Math.pow(end / start, 1 / years) - 1) * 100;
}
function CagrCell({ v }: { v: number | null }) {
  if (v == null) return <span className="text-muted-foreground">—</span>;
  return <span className={v >= 0 ? "text-green-600 dark:text-green-500" : "text-destructive"}>{v >= 0 ? "+" : ""}{v.toFixed(1)}%</span>;
}

function FinTable({ data }: { data: { headers?: string[]; rows?: Record<string, any[]> } }) {
  const headers = data?.headers || [];
  const rows = data?.rows || {};
  const labels = Object.keys(rows);
  if (!labels.length) return <p className="text-sm text-muted-foreground">Not available.</p>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b border-border/50 text-xs uppercase text-muted-foreground">
            <th className="px-3 py-2 text-left font-semibold sticky left-0 z-20 bg-card border-r border-border/40">Item</th>
            {headers.map((h, i) => <th key={i} className="px-3 py-2 text-right font-semibold whitespace-nowrap">{h}</th>)}
            <th className="px-3 py-2 text-right font-semibold whitespace-nowrap text-primary">3yr CAGR</th>
            <th className="px-3 py-2 text-right font-semibold whitespace-nowrap text-primary">5yr CAGR</th>
          </tr>
        </thead>
        <tbody>
          {labels.map((lbl) => {
            const vals = rows[lbl] || [];
            // CAGR is meaningless for ratio/percentage rows (margins, OPM, Tax %, payout).
            const isPct = /%/.test(lbl);
            return (
              <tr key={lbl} className="border-b border-border/20 hover:bg-secondary/20">
                <td className="px-3 py-2 font-medium whitespace-nowrap sticky left-0 z-10 bg-card border-r border-border/40">{lbl}</td>
                {vals.map((v, i) => <td key={i} className="px-3 py-2 text-right font-mono">{fmt(v)}</td>)}
                <td className="px-3 py-2 text-right font-mono whitespace-nowrap">{isPct ? <span className="text-muted-foreground">—</span> : <CagrCell v={_cagr(vals, 3)} />}</td>
                <td className="px-3 py-2 text-right font-mono whitespace-nowrap">{isPct ? <span className="text-muted-foreground">—</span> : <CagrCell v={_cagr(vals, 5)} />}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function Card({ title, children }: { title?: string; children: React.ReactNode }) {
  return (
    <div className="glass-card rounded-xl p-6">
      {title && <h3 className="text-lg font-semibold mb-4">{title}</h3>}
      {children}
    </div>
  );
}

// ── Stepwise valuation helpers ───────────────────────────────────────────────
const _pctR = (x: any) => (typeof x === "number" && isFinite(x) ? `${(x * 100).toFixed(2)}%` : "—");
const _pct1 = (x: any) => (typeof x === "number" && isFinite(x) ? `${x >= 0 ? "" : ""}${x.toFixed(1)}%` : "—");
const _cr   = (x: any) => (typeof x === "number" && isFinite(x) ? `₹${fmt(x)} Cr` : "—");

function StepBlock({ n, title, children }: { n: number | string; title: string; children: React.ReactNode }) {
  return (
    <div className="rounded-lg border border-border/50 overflow-hidden">
      <div className="bg-primary/10 px-4 py-2 text-xs font-bold uppercase tracking-wider text-primary">
        Step {n} — {title}
      </div>
      <div className="px-4 py-2">{children}</div>
    </div>
  );
}

function Row({ label, value, hl, sub }: { label: string; value: React.ReactNode; hl?: boolean; sub?: boolean }) {
  return (
    <div className={cn(
      "flex items-center justify-between gap-4 py-1.5 border-b border-border/20 last:border-0",
      hl && "-mx-4 px-4 bg-primary/5 font-semibold border-y border-primary/20",
    )}>
      <span className={cn("text-sm", sub && "text-muted-foreground pl-3")}>{label}</span>
      <span className="font-mono text-sm whitespace-nowrap">{value}</span>
    </div>
  );
}

function SubHead({ children }: { children: React.ReactNode }) {
  return <p className="text-[10px] uppercase tracking-wider text-muted-foreground mt-3 first:mt-0 mb-0.5">{children}</p>;
}

// ── Reverse-DCF & Assumptions presentation (restored old-site cards) ──────────
function StatCard({ label, value, sub }: { label: string; value: React.ReactNode; sub?: React.ReactNode }) {
  return (
    <div className="rounded-lg border border-border/50 bg-secondary/20 p-4">
      <p className="text-[10px] font-semibold uppercase tracking-wider text-muted-foreground">{label}</p>
      <p className="mt-1.5 text-2xl font-bold font-mono leading-none">{value}</p>
      {sub != null && <div className="mt-2 text-xs text-muted-foreground">{sub}</div>}
    </div>
  );
}

// signed pp delta between two fractions, coloured (lower implied vs reference = green/cheaper)
function ppDelta(a: any, b: any, label: string) {
  if (typeof a !== "number" || typeof b !== "number" || !isFinite(a) || !isFinite(b)) return null;
  const d = (a - b) * 100;
  const cls = d <= 0 ? "text-green-600 dark:text-green-500" : "text-amber-600 dark:text-amber-500";
  return <span className={cls}>{d >= 0 ? "+" : ""}{d.toFixed(1)}pp vs {label}</span>;
}

function ReverseDcfCards({ rd }: { rd: Record<string, any> }) {
  const implied = rd.implied_growth, fwd = rd.forward_dcf_growth, hist = rd.historical_rev_cagr;
  // Verdict: is the market pricing conservative / fair / aggressive growth?
  let tone = "amber", head = "Roughly fair growth is priced in", dot = "🟡";
  if (typeof implied === "number") {
    const refs = [fwd, hist].filter((x) => typeof x === "number" && isFinite(x)) as number[];
    if (refs.length && refs.every((r) => implied < r - 0.005)) { tone = "green"; head = "Conservative growth is priced in"; dot = "🟢"; }
    else if (refs.length && refs.every((r) => implied > r + 0.005)) { tone = "red"; head = "Aggressive growth is priced in"; dot = "🔴"; }
  }
  const toneCls = tone === "green"
    ? "border-green-500/30 bg-green-500/5"
    : tone === "red" ? "border-destructive/30 bg-destructive/5" : "border-amber-500/30 bg-amber-500/5";
  return (
    <div className="space-y-5">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        <StatCard label="Market-implied FCF growth" value={_pctR(implied)} sub="Growth that makes the DCF fair value equal today's price" />
        <StatCard label="Our forward DCF growth" value={_pctR(fwd)} sub={ppDelta(implied, fwd, "our model") ?? "Growth used in our forward DCF"} />
        <StatCard label="Historical revenue CAGR" value={_pctR(hist)} sub={ppDelta(implied, hist, "history") ?? "Actual multi-year revenue growth"} />
        <StatCard label="Terminal growth (assumed)" value={_pctR(rd.tg)} sub="Long-run perpetuity rate" />
        <StatCard label="WACC" value={_pctR(rd.wacc)} sub="Weighted average cost of capital" />
        <StatCard label="Base FCF" value={_cr(rd.base_fcf)} sub="Year-0 free cash flow for the projection" />
      </div>
      <div className={cn("rounded-lg border p-4", toneCls)}>
        <p className="font-semibold text-sm">{dot} {head}</p>
        <p className="mt-1.5 text-sm text-muted-foreground">
          {typeof rd.current_price === "number" ? `At ₹${fmt(rd.current_price)}/share, the` : "The"} market implies free cash flow must grow about{" "}
          <span className="font-semibold text-foreground">{_pctR(implied)}</span> per year for ten years, then{" "}
          <span className="font-semibold text-foreground">{_pctR(rd.tg)}</span> in perpetuity — to justify today's price at a WACC of{" "}
          <span className="font-semibold text-foreground">{_pctR(rd.wacc)}</span>.
        </p>
      </div>
    </div>
  );
}

// ── Overview presentation (restored old-site chips + receipt cards) ──────────
function MetricChips({ r }: { r: any }) {
  const chips: { label: string; value: string }[] = [];
  const push = (label: string, value: string | null) => { if (value) chips.push({ label, value }); };
  push("P/E", r.pe_ratio != null ? `${fmt(r.pe_ratio)}x` : null);
  push("ROE", r.roe != null ? `${fmt(r.roe)}%` : null);
  push("EPS", r.eps != null ? `₹${fmt(r.eps)}` : null);
  push("Book", r.book_value != null ? `₹${fmt(r.book_value)}` : null);
  push("Mkt Cap", r.market_cap_cr != null ? (r.market_cap_cr >= 1000 ? `₹${(r.market_cap_cr / 1000).toFixed(1)}K Cr` : `₹${fmt(r.market_cap_cr)} Cr`) : null);
  push("52W H", r.high_52w != null ? `₹${fmt(r.high_52w)}` : null);
  push("52W L", r.low_52w != null ? `₹${fmt(r.low_52w)}` : null);
  if (!chips.length) return null;
  return (
    <div className="flex flex-wrap gap-2">
      {chips.map((c) => (
        <span key={c.label} className="inline-flex items-center gap-1.5 rounded-full border border-border/60 bg-secondary/30 px-3 py-1 text-xs">
          <span className="text-muted-foreground">{c.label}:</span>
          <span className="font-mono font-semibold">{c.value}</span>
        </span>
      ))}
    </div>
  );
}

const _verdictAccent = (v = "") => {
  const x = v.toLowerCase();
  if (x.includes("under")) return "border-l-green-500";
  if (x.includes("over")) return "border-l-destructive";
  return "border-l-amber-500";
};

function MethodReceipts({ models, onPick }: { models: any[]; onPick: (i: number) => void }) {
  if (!models?.length) return null;
  return (
    <div className="space-y-3">
      {models.map((m, i) => (
        <button
          key={i}
          onClick={() => onPick(i)}
          className={cn("block w-full rounded-lg border border-l-4 border-border/50 bg-secondary/20 p-4 text-left transition-colors hover:bg-secondary/40", _verdictAccent(m.verdict))}
        >
          <div className="flex items-start justify-between gap-3">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-semibold">{m.plain?.[0] || m.method}</span>
              {m.verdict && <span className={cn("rounded-full border px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider", getVerdictColor(m.verdict))}>{neutralVerdict(m.verdict)}</span>}
            </div>
            <span className={cn("whitespace-nowrap font-mono font-bold", m.upside >= 0 ? "text-green-600 dark:text-green-500" : "text-destructive")}>{m.upside >= 0 ? "+" : ""}{fmt(m.upside)}%</span>
          </div>
          {m.plain?.[1] && <p className="mt-1.5 text-sm leading-relaxed text-muted-foreground">{m.plain[1]}</p>}
        </button>
      ))}
    </div>
  );
}

function ValuationDisclaimer() {
  const lines = [
    "This is an automated analysis, not investment advice.",
    "Models rely on assumptions (WACC, growth rates, multiples) which may be wrong.",
    "Past financial performance does not guarantee future results.",
    "Stock prices are influenced by macro factors not captured here.",
    "Please consult a SEBI-registered investment advisor before investing.",
  ];
  return (
    <div className="rounded-lg border border-amber-500/20 bg-amber-500/5 p-4">
      <ul className="space-y-1 text-xs text-amber-700 dark:text-amber-400/90">
        {lines.map((l, i) => <li key={i}>⚠️ {l}</li>)}
      </ul>
    </div>
  );
}

// ── Fair-value gap: core DCF + new-business leg = fair value (single value) ───
// Reconciles a high market price against a low DCF intrinsic value with ONE clean
// stack, and shows the new-business value derived step-by-step like the DCF.
function FairValueGapBlock({ fvg }: { fvg: any }) {
  if (!fvg || !fvg.applies || !fvg.new_business) return null;
  const nb = fvg.new_business;
  const cmp = Number(fvg.current_price) || 0;
  const core = Number(fvg.core_dcf) || 0;
  const leg = Number(nb.value) || 0;
  const fair = Number(fvg.fair_value) || core + leg;
  const sent = Number(fvg.sentiment_premium);
  const pct = (n: number) => (cmp > 0 ? Math.max(0, Math.min(100, (n / cmp) * 100)) : 0);
  const steps: any[] = Array.isArray(nb.steps) ? nb.steps : [];

  return (
    <Card title="🧮 Intrinsic value = core business + new business">
      <p className="text-sm text-muted-foreground leading-relaxed mb-4">
        A discounted-cash-flow model only values the business as it earns <span className="font-semibold text-foreground">today</span> — it
        can&apos;t see a brand-new business line that hasn&apos;t generated revenue yet.{" "}
        {nb.label ? <span className="font-semibold text-foreground">{nb.label}</span> : "This new business"} is real and disclosed but still{" "}
        {nb.stage ? <span className="lowercase">{nb.stage}</span> : "early-stage"}, so the DCF misses it entirely.
        We value it separately on its own peers and <span className="font-semibold text-foreground">add it to the DCF</span> to get the full intrinsic value.
      </p>

      {/* headline equation — the combined intrinsic value */}
      <div className="rounded-lg border border-primary/30 bg-primary/5 p-4 mb-5">
        <p className="text-[10px] font-semibold uppercase tracking-wider text-primary mb-1">Intrinsic value</p>
        <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1 font-mono">
          <span className="text-2xl font-bold">₹{fmt(fair)}</span>
          <span className="text-sm text-muted-foreground">= ₹{fmt(core)}</span>
          <span className="text-xs text-muted-foreground">core (DCF)</span>
          <span className="text-sm text-muted-foreground">+ ₹{fmt(leg)}</span>
          <span className="text-xs text-muted-foreground">{nb.label}</span>
        </div>
      </div>

      {/* composition bar */}
      <div className="flex h-8 w-full overflow-hidden rounded-md text-[11px] font-semibold">
        <div className="flex items-center justify-center bg-green-500/80 text-green-950" style={{ width: `${pct(core)}%` }} title={`Core DCF ₹${fmt(core)}`}>core</div>
        <div className="flex items-center justify-center bg-amber-500/80 text-amber-950" style={{ width: `${pct(leg)}%` }} title={`${nb.label} ₹${fmt(leg)}`}>new</div>
        <div className="flex items-center justify-center bg-secondary text-muted-foreground" style={{ width: `${pct(sent)}%` }} title={`Sentiment ₹${fmt(sent)}`}>sentiment / multiple</div>
      </div>
      <div className="flex justify-between text-[11px] text-muted-foreground mt-1 mb-5">
        <span>₹0</span><span>fair value ₹{fmt(fair)}</span><span>price ₹{fmt(cmp)}</span>
      </div>

      {/* three-part stack */}
      <div className="grid gap-3 sm:grid-cols-3 mb-5">
        <div className="rounded-lg border border-border/50 border-l-4 border-l-green-500 bg-secondary/20 p-4">
          <p className="text-[10px] font-semibold uppercase tracking-wider text-muted-foreground">{fvg.core_label || "Core business (DCF)"}</p>
          <p className="mt-1.5 text-2xl font-bold font-mono leading-none">₹{fmt(core)}</p>
        </div>
        <div className="rounded-lg border border-border/50 border-l-4 border-l-amber-500 bg-secondary/20 p-4">
          <p className="text-[10px] font-semibold uppercase tracking-wider text-muted-foreground">{nb.label}</p>
          <p className="mt-1.5 text-2xl font-bold font-mono leading-none">+₹{fmt(leg)}</p>
          {nb.stage && <p className="mt-1 text-[11px] text-muted-foreground capitalize">{nb.stage}</p>}
        </div>
        <div className="rounded-lg border border-primary/30 bg-primary/5 p-4">
          <p className="text-[10px] font-semibold uppercase tracking-wider text-primary">Intrinsic value</p>
          <p className="mt-1.5 text-2xl font-bold font-mono leading-none">₹{fmt(fair)}</p>
        </div>
      </div>

      {typeof sent === "number" && isFinite(sent) && (
        <div className="rounded-lg border border-border/50 bg-secondary/20 p-4 mb-6 text-sm leading-relaxed text-muted-foreground">
          At <span className="font-semibold text-foreground font-mono">₹{fmt(cmp)}</span>, the market pays{" "}
          <span className="font-semibold text-foreground font-mono">₹{fmt(sent)}</span>
          {typeof fvg.sentiment_pct === "number" ? <> (~{fvg.sentiment_pct}% of the price)</> : null}{" "}
          above this intrinsic value. That extra is the sector multiple, momentum and optimism the cash flows don&apos;t yet support — not something our models add.
        </div>
      )}

      {/* step-by-step derivation of the new-business value (mirrors the DCF trace) */}
      {steps.length > 0 && (
        <>
          <SubHead>How we get the ₹{fmt(leg)}{nb.method ? ` — ${nb.method}` : ""}</SubHead>
          <div className="space-y-2.5 mt-2">
            {steps.map((s: any, i: number) => (
              <StepBlock key={i} n={i + 1} title={s.label || `Step ${i + 1}`}>
                <Row label={s.formula || ""} value={s.value || ""} hl />
                {s.note && <p className="text-xs text-muted-foreground leading-relaxed pt-1.5">{s.note}</p>}
                {s.source && (
                  <p className="text-[11px] text-muted-foreground/80 leading-relaxed pt-1.5 mt-1.5 border-t border-border/30">
                    <span className="font-semibold uppercase tracking-wider text-[10px]">Source</span> — {s.source}
                  </p>
                )}
              </StepBlock>
            ))}
          </div>
        </>
      )}

      {/* grounding */}
      {(nb.evidence || (Array.isArray(nb.peers) && nb.peers.length)) && (
        <div className="mt-5 pt-4 border-t border-border/40 space-y-2">
          {nb.evidence && <p className="text-xs text-muted-foreground leading-relaxed"><span className="font-semibold text-foreground">From the filings:</span> {nb.evidence}</p>}
          {Array.isArray(nb.peers) && nb.peers.length > 0 && (
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-[11px] text-muted-foreground">Benchmarked against:</span>
              {nb.peers.map((p: string, i: number) => <span key={i} className="text-[11px] bg-secondary/50 border border-border/40 rounded px-1.5 py-0.5 font-mono">{p}</span>)}
            </div>
          )}
        </div>
      )}
    </Card>
  );
}

function GapReceiptCards({ reasons }: { reasons: any[] }) {
  if (!Array.isArray(reasons) || !reasons.length) return null;
  const sevCls = (s: string) =>
    s === "high"   ? "border-destructive/40 text-destructive"
    : s === "medium" ? "border-amber-500/40 text-amber-600 dark:text-amber-500"
    :                  "border-border/60 text-muted-foreground";
  return (
    <Card title="The receipts — data points behind the gap">
      <div className="grid gap-3 sm:grid-cols-2">
        {reasons.map((r, i) => (
          <div key={i} className="rounded-lg border border-border/50 bg-secondary/20 p-4">
            <div className="mb-1.5 flex items-start justify-between gap-2">
              <h4 className="text-sm font-semibold leading-snug">{r.title}</h4>
              {r.severity && (
                <span className={cn("shrink-0 rounded-full border px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider", sevCls(r.severity))}>
                  {r.severity}
                </span>
              )}
            </div>
            {r.detail && <p className="text-sm leading-relaxed text-muted-foreground">{r.detail}</p>}
            {r.data && <p className="mt-2 border-t border-border/30 pt-2 font-mono text-xs text-foreground/80">{r.data}</p>}
            {r.direction && (
              <p className="mt-2 text-[10px] uppercase tracking-wider text-muted-foreground">
                Pushes market {r.direction === "premium" ? "above" : "below"} fair value
              </p>
            )}
          </div>
        ))}
      </div>
    </Card>
  );
}

// ── Forward & Broker (restored rich tables) ──────────────────────────────────
const _METRIC_LABELS: Record<string, string> = { eps: "EPS", revenue: "Revenue", ebitda: "EBITDA", net_income: "Net income" };
const _REV_METRICS = new Set(["revenue", "ebitda", "net_income", "sales"]);

// Friendly column sets — prefer annual (This FY / Next FY); fall back to quarterly.
const _ANNUAL_COLS = [
  { key: "0y", label: "This FY" },
  { key: "+1y", label: "Next FY" },
  { key: "+2y", label: "FY +2" },
];
const _QUARTER_COLS = [
  { key: "0q", label: "This quarter" },
  { key: "+1q", label: "Next quarter" },
];

function _fmtEstVal(metric: string, v: any): string {
  if (typeof v !== "number" || !isFinite(v)) return "—";
  if (_REV_METRICS.has(metric)) return v >= 100000 ? `₹${(v / 100000).toFixed(2)}L Cr` : `₹${fmt(v)} Cr`;
  return `₹${v.toFixed(2)}`; // EPS / per-share
}

function GrowthChip({ g }: { g: any }) {
  if (typeof g !== "number" || !isFinite(g)) return null;
  return <span className={cn("text-xs font-medium", g >= 0 ? "text-green-600 dark:text-green-500" : "text-destructive")}>{g >= 0 ? "+" : ""}{g.toFixed(1)}% YoY</span>;
}

function AnalystEstimates({ est, asOf }: { est: Record<string, any>; asOf?: string }) {
  // Order metrics: revenue, eps, then anything else present.
  const order = ["revenue", "eps", ...Object.keys(est).filter((m) => !["revenue", "eps"].includes(m))].filter((m) => est[m]);
  const has = (cols: { key: string; label: string }[]) => cols.filter((c) => order.some((m) => est[m]?.[c.key]?.avg != null));
  const annual = has(_ANNUAL_COLS);
  const cols = annual.length ? annual : has(_QUARTER_COLS);
  if (!cols.length || !order.length) return null;
  const maxAnalysts = Math.max(0, ...order.flatMap((m) => Object.values(est[m] || {}).map((p: any) => p.analysts || 0)));

  return (
    <Card title="What analysts expect">
      <p className="-mt-2 mb-4 text-xs text-muted-foreground">
        Consensus of up to {maxAnalysts} analyst{maxAnalysts === 1 ? "" : "s"}{asOf ? ` · as of ${asOf}` : ""}
      </p>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-border/50 text-xs uppercase text-muted-foreground">
              <th className="px-3 py-2 text-left font-semibold">Metric</th>
              {cols.map((c) => <th key={c.key} className="px-3 py-2 text-right font-semibold whitespace-nowrap">{c.label}</th>)}
            </tr>
          </thead>
          <tbody>
            {order.map((m) => (
              <tr key={m} className="border-b border-border/20">
                <td className="px-3 py-3 whitespace-nowrap">
                  <span className="font-medium">{_METRIC_LABELS[m] || humanize(m)}</span>
                  <span className="block text-[11px] text-muted-foreground">{_REV_METRICS.has(m) ? "Total annual sales" : "Per share"}</span>
                </td>
                {cols.map((c) => {
                  const p = est[m]?.[c.key] || {};
                  return (
                    <td key={c.key} className="px-3 py-3 text-right align-top">
                      <div className="font-mono font-semibold">{_fmtEstVal(m, p.avg)}</div>
                      <GrowthChip g={p.growth_pct} />
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

function ForwardBroker({ d, cmp }: { d: Record<string, any>; cmp?: number }) {
  const pt = d.price_targets;
  const est = d.analyst_estimates && typeof d.analyst_estimates === "object" ? d.analyst_estimates : {};
  const mg = d.management_guidance;
  const ob = d.order_book;
  const bs = d.broker_summary;
  const calls: any[] = Array.isArray(d.broker_calls) ? d.broker_calls : [];
  const upside = (t: any) => (typeof t === "number" && typeof cmp === "number" && cmp > 0 ? ((t - cmp) / cmp) * 100 : null);
  const recCls = (r: string) => {
    const x = (r || "").toLowerCase();
    if (x.includes("buy") || x.includes("accumulate") || x.includes("add")) return "text-green-600 dark:text-green-500";
    if (x.includes("sell") || x.includes("reduce")) return "text-destructive";
    return "text-amber-600 dark:text-amber-500";
  };
  const hasAny = pt || Object.keys(est).length || mg || ob || calls.length || d.narrative;
  if (!hasAny) return <Card><p className="text-sm text-muted-foreground">No forward guidance or broker coverage available.</p></Card>;

  const guidanceChip = (x: any): string => {
    if (typeof x === "string") return x;
    const metric = x?.metric != null ? humanize(String(x.metric)) : "";
    const value = x?.value ?? x?.target ?? "";
    const period = x?.period ? ` (${x.period})` : "";
    return [metric, value !== "" ? `: ${value}` : "", period].join("");
  };
  const sentiment = typeof mg?.outlook === "string" ? mg.outlook.trim() : "";
  const sentimentIsBadge = sentiment && sentiment.split(/\s+/).length <= 2;
  const sentCls = /bull|positive|strong|upbeat/i.test(sentiment) ? "border-green-500/40 text-green-600 dark:text-green-500"
    : /bear|negative|weak|cautious/i.test(sentiment) ? "border-destructive/40 text-destructive"
    : "border-amber-500/40 text-amber-600 dark:text-amber-500";

  return (
    <div className="space-y-6">
      {d.narrative && (
        <Card title="Forward outlook">
          <p className="text-sm leading-relaxed whitespace-pre-wrap">{d.narrative}</p>
          {d.data_as_of && <p className="mt-3 text-xs text-muted-foreground">Consensus data as of {d.data_as_of}</p>}
        </Card>
      )}

      {mg && (sentiment || (mg.guidance || []).length || (mg.highlights || []).length) && (
        <Card title="What management said">
          <div className="-mt-2 mb-4 flex items-center gap-2 text-xs text-muted-foreground">
            <span>Latest earnings call{mg.transcript_date ? ` · ${mg.transcript_date}` : ""}</span>
            {sentimentIsBadge && <span className={cn("rounded-full border px-2 py-0.5 font-bold uppercase tracking-wider", sentCls)}>{sentiment}</span>}
          </div>
          {sentiment && !sentimentIsBadge && <p className="mb-4 text-sm leading-relaxed whitespace-pre-wrap">{sentiment}</p>}
          {Array.isArray(mg.guidance) && mg.guidance.length > 0 && (
            <div className="mb-4 flex flex-wrap gap-2">
              {mg.guidance.map((x: any, i: number) => (
                <span key={i} className="rounded-full border border-primary/30 bg-primary/5 px-3 py-1 text-xs font-medium">{guidanceChip(x)}</span>
              ))}
            </div>
          )}
          {Array.isArray(mg.highlights) && mg.highlights.length > 0 && (
            <ul className="space-y-1 text-sm">
              {mg.highlights.map((x: any, i: number) => <li key={i} className="text-muted-foreground">• {typeof x === "string" ? x : guidanceChip(x)}</li>)}
            </ul>
          )}
          {mg.source_url && (
            <p className="mt-3 text-xs">
              <a href={mg.source_url} target="_blank" rel="noopener noreferrer" className="text-primary hover:underline">View transcript ↗</a>
            </p>
          )}
        </Card>
      )}

      {Object.keys(est).length > 0 && <AnalystEstimates est={est} asOf={d.data_as_of} />}

      {pt && (
        <Card title="Broker price targets">
          <div className="grid gap-3 sm:grid-cols-3">
            <StatCard label="Mean target" value={pt.mean != null ? `₹${fmt(pt.mean)}` : "—"} sub={upside(pt.mean) != null ? <span className={upside(pt.mean)! >= 0 ? "text-green-600 dark:text-green-500" : "text-destructive"}>{upside(pt.mean)! >= 0 ? "+" : ""}{upside(pt.mean)!.toFixed(1)}% vs CMP</span> : undefined} />
            <StatCard label="Median target" value={pt.median != null ? `₹${fmt(pt.median)}` : "—"} />
            <StatCard label="Range (low → high)" value={`₹${fmt(pt.low)} → ₹${fmt(pt.high)}`} sub={pt.analysts != null ? `${pt.analysts} analysts` : undefined} />
          </div>
        </Card>
      )}

      {ob && (ob.order_book_cr != null || ob.inflow_2025_cr != null) && (
        <Card title="Order book">
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <StatCard label="Order book" value={_cr(ob.order_book_cr)} sub={ob.book_date ? `As of ${ob.book_date}` : undefined} />
            <StatCard label="FY25 inflows" value={_cr(ob.inflow_2025_cr)} />
            <StatCard label="Book / revenue" value={ob.book_x_revenue != null ? `${ob.book_x_revenue}x` : "—"} />
            <StatCard label="Book / m-cap" value={ob.book_pct_mcap != null ? `${ob.book_pct_mcap}%` : "—"} />
          </div>
          {Array.isArray(ob.sources) && ob.sources.length > 0 && (
            <div className="mt-3 flex flex-wrap gap-1.5">
              {ob.sources.map((s: any, i: number) => (
                <a key={i} href={s.url} target="_blank" rel="noopener noreferrer" className="text-[11px] rounded border border-border/40 bg-secondary/50 px-1.5 py-0.5 hover:border-primary/40">{s.date} ↗</a>
              ))}
            </div>
          )}
        </Card>
      )}

      {calls.length > 0 && (
        <Card title="Recent broker calls">
          {bs && (
            <div className="mb-3 flex flex-wrap gap-2 text-xs">
              <span className="rounded-full border border-green-500/40 px-2.5 py-0.5 font-semibold text-green-600 dark:text-green-500">Buy {bs.buy}</span>
              <span className="rounded-full border border-amber-500/40 px-2.5 py-0.5 font-semibold text-amber-600 dark:text-amber-500">Hold {bs.hold}</span>
              <span className="rounded-full border border-destructive/40 px-2.5 py-0.5 font-semibold text-destructive">Sell {bs.sell}</span>
              {bs.avg_target != null && <span className="rounded-full border border-border/60 px-2.5 py-0.5 font-semibold">Avg target ₹{fmt(bs.avg_target)}</span>}
            </div>
          )}
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border/50 text-xs uppercase text-muted-foreground">
                  <th className="px-3 py-2 text-left font-semibold">Date</th>
                  <th className="px-3 py-2 text-left font-semibold">Broker</th>
                  <th className="px-3 py-2 text-left font-semibold">Call</th>
                  <th className="px-3 py-2 text-right font-semibold">Target</th>
                  <th className="px-3 py-2 text-right font-semibold">Upside</th>
                </tr>
              </thead>
              <tbody>
                {[...calls].reverse().map((c, i) => {
                  const u = c.upside_pct ?? upside(c.target_price);
                  return (
                    <tr key={i} className="border-b border-border/20 hover:bg-secondary/20">
                      <td className="px-3 py-2 whitespace-nowrap text-muted-foreground">{c.date}</td>
                      <td className="px-3 py-2 whitespace-nowrap">{c.broker}</td>
                      <td className={cn("px-3 py-2 whitespace-nowrap font-semibold", recCls(c.recommendation))}>{c.recommendation || "—"}</td>
                      <td className="px-3 py-2 text-right font-mono">{c.target_price != null ? `₹${fmt(c.target_price)}` : "—"}</td>
                      <td className="px-3 py-2 text-right font-mono">
                        {typeof u === "number" && isFinite(u)
                          ? <span className={u >= 0 ? "text-green-600 dark:text-green-500" : "text-destructive"}>{u >= 0 ? "+" : ""}{u.toFixed(1)}%</span>
                          : <span className="text-muted-foreground">—</span>}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </Card>
      )}
    </div>
  );
}

const _MULT_LABELS: Record<string, string> = {
  pe: "P/E multiple", ev_ebitda: "EV / EBITDA", ev_revenue: "EV / Revenue", ev_rev: "EV / Revenue",
  pb: "P/B ratio", ps: "P/S ratio", ev_sales: "EV / Sales",
};
function _multX(v: any) { return typeof v === "number" && isFinite(v) ? `${v.toFixed(v >= 10 ? 0 : 1)}x` : "—"; }

function AssumptionsCards({ a, ctype, methods }: { a: Record<string, any>; ctype?: string; methods?: any }) {
  const mults = a.sector_multiples && typeof a.sector_multiples === "object" ? a.sector_multiples : {};
  const methodList = Array.isArray(methods) ? methods : (typeof methods === "string" ? [methods] : []);
  return (
    <div className="space-y-6">
      {/* Classification */}
      <Card title="Company classification">
        <div className="grid gap-3 sm:grid-cols-2">
          <StatCard label="Type" value={<span className="text-xl">{ctype || "—"}</span>} />
          <StatCard label="Models run" value={<span className="text-base">{methodList.length ? methodList.join(", ") : "—"}</span>} />
        </div>
      </Card>

      {/* Macro assumptions */}
      <Card title="Macro assumptions">
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          <StatCard label="Risk-free rate" value={_pctR(a.risk_free_rate)} sub="10-yr G-Sec yield" />
          <StatCard label="Equity risk premium" value={_pctR(a.equity_risk_prem)} sub="India market premium" />
          <StatCard label="Beta" value={typeof a.beta === "number" ? a.beta.toFixed(2) : "—"} sub="Levered, 5-yr" />
          <StatCard label="Cost of equity (Ke)" value={_pctR(a.ke)} sub="Rf + β × ERP" />
          <StatCard label="Terminal growth" value={_pctR(a.terminal_growth)} sub="Long-run nominal GDP" />
          <StatCard label="Corporate tax rate" value={_pctR(a.corporate_tax)} sub="India statutory rate" />
        </div>
      </Card>

      {/* Sector multiples */}
      {Object.keys(mults).length > 0 && (
        <Card title="Sector benchmark multiples">
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {Object.entries(mults).map(([k, v]) => (
              <StatCard key={k} label={_MULT_LABELS[k.toLowerCase()] || humanize(k)} value={_multX(v)} />
            ))}
          </div>
          <p className="mt-3 text-xs text-muted-foreground">Peer-group medians for {ctype || "this sector"}, used as relative-value cross-checks.</p>
        </Card>
      )}

      {/* How these are used */}
      <div className="rounded-lg border border-border/50 bg-secondary/20 p-4">
        <p className="text-[10px] font-semibold uppercase tracking-wider text-muted-foreground mb-2">How these are used</p>
        <ul className="space-y-1.5 text-sm text-muted-foreground">
          <li>• <span className="font-mono">Ke = Rf + β × ERP = {_pctR(a.risk_free_rate)} + {typeof a.beta === "number" ? a.beta.toFixed(2) : "β"} × {_pctR(a.equity_risk_prem)} = {_pctR(a.ke)}</span></li>
          <li>• Terminal value in the DCF uses g = {_pctR(a.terminal_growth)} (India long-run nominal GDP).</li>
          <li>• Sector multiples are peer-group medians applied as relative-valuation cross-checks against the intrinsic estimate.</li>
        </ul>
      </div>
    </div>
  );
}

// Top-to-bottom DCF walkthrough: WACC → FCF/base → projection → terminal → EV → equity bridge → IV → verdict.
function DcfSteps({ t, projections, verdict }: { t: any; projections: any[]; verdict: string }) {
  const lastProj = Array.isArray(projections) && projections.length ? projections[projections.length - 1] : null;
  const lastFcf  = lastProj ? lastProj.fcf : null;
  const lastDisc = lastProj ? lastProj.discount : null;
  const termFcf  = (typeof lastFcf === "number" && typeof t.tg === "number") ? lastFcf * (1 + t.tg) : null;
  return (
    <div className="space-y-4">
      <StepBlock n={1} title="WACC (discount rate)">
        <SubHead>Cost of equity — CAPM</SubHead>
        <Row label="Risk-free rate (Rf)" value={_pctR(t.rf)} />
        <Row label="Beta (β)" value={typeof t.beta === "number" ? t.beta.toFixed(2) : "—"} />
        <Row label="Equity risk premium (ERP)" value={_pctR(t.erp)} />
        <Row label="Ke = Rf + β × ERP" value={_pctR(t.ke)} hl />
        <SubHead>Cost of debt</SubHead>
        <Row label="Interest expense" value={_cr(t.interest)} sub />
        <Row label="Total debt" value={_cr(t.debt)} sub />
        <Row label="Pre-tax Kd = Interest ÷ Debt" value={_pctR(t.kd_pre)} />
        <Row label="Tax rate" value={_pctR(t.tax)} />
        <Row label="Kd (after-tax) = Kd × (1 − Tax)" value={_pctR(t.kd_aft)} hl />
        <SubHead>Capital structure</SubHead>
        <Row label="Market capitalisation" value={_cr(t.mkt_cap)} sub />
        <Row label="Equity weight (Ew)" value={_pctR(t.ew)} />
        <Row label="Debt weight (Dw)" value={_pctR(t.dw)} />
        <Row label="WACC = Ke×Ew + Kd×Dw" value={_pctR(t.wacc)} hl />
      </StepBlock>

      <StepBlock n={2} title="FCF history & base FCF">
        {Array.isArray(t.fcf_history) && t.fcf_history.length > 0 && (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <tbody>
                <tr>
                  <td className="py-1.5 pr-3 text-xs font-medium text-muted-foreground whitespace-nowrap">FCF (₹ Cr)</td>
                  {t.fcf_history.map((f: number, i: number) => (
                    <td key={i} className="py-1.5 px-2 text-right font-mono">{fmt(f)}</td>
                  ))}
                </tr>
              </tbody>
            </table>
          </div>
        )}
        <Row label={`Base FCF${t.base_method ? ` — ${t.base_method}` : ""}`} value={_cr(t.base_fcf)} hl />
        <Row label="High-growth rate (yr 1–10)" value={_pct1(t.h_grow)} />
        {typeof t.rev_cagr === "number" && <Row label="Historical revenue CAGR" value={_pct1(t.rev_cagr)} sub />}
      </StepBlock>

      {Array.isArray(projections) && projections.length > 0 && (
        <StepBlock n={3} title="10-year FCF projection">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead><tr className="border-b border-border/50 text-xs uppercase text-muted-foreground">
                <th className="px-2 py-2 text-left">Year</th><th className="px-2 py-2 text-right">Growth %</th><th className="px-2 py-2 text-right">FCF</th><th className="px-2 py-2 text-right">Discount</th><th className="px-2 py-2 text-right">PV FCF</th><th className="px-2 py-2 text-right">Cum PV</th>
              </tr></thead>
              <tbody>
                {projections.map((p: any, j: number) => (
                  <tr key={j} className="border-b border-border/20"><td className="px-2 py-1.5">{p.year}</td><td className="px-2 py-1.5 text-right font-mono">{fmt(p.growth_pct)}%</td><td className="px-2 py-1.5 text-right font-mono">{fmt(p.fcf)}</td><td className="px-2 py-1.5 text-right font-mono">{fmt(p.discount)}</td><td className="px-2 py-1.5 text-right font-mono">{fmt(p.pv_fcf)}</td><td className="px-2 py-1.5 text-right font-mono">{fmt(p.cum_pv)}</td></tr>
                ))}
              </tbody>
              <tfoot>
                <tr className="border-t-2 border-primary/30 bg-primary/5 font-semibold">
                  <td className="px-2 py-2" colSpan={4}>★ Sum of PV of FCFs</td>
                  <td className="px-2 py-2 text-right font-mono text-primary" colSpan={2}>{_cr(t.pv_fcfs)}</td>
                </tr>
              </tfoot>
            </table>
          </div>
        </StepBlock>
      )}

      <StepBlock n={4} title="Terminal value">
        <Row label="Terminal growth rate (g)" value={_pctR(t.tg)} />
        <Row label="Year-10 projected FCF" value={_cr(lastFcf)} />
        <Row label="Terminal FCF (Year 11) = FCF × (1 + g)" value={_cr(termFcf)} />
        <Row label="Terminal value = Term. FCF ÷ (WACC − g)" value={_cr(t.tv)} />
        <Row label="PV discount factor (Year 10)" value={typeof lastDisc === "number" ? lastDisc.toFixed(4) : "—"} />
        <Row label="PV of terminal value" value={_cr(t.pv_t)} hl />
      </StepBlock>

      <StepBlock n={5} title="Enterprise value">
        <Row label="PV of 10-yr FCFs" value={_cr(t.pv_fcfs)} />
        <Row label="+ PV of terminal value" value={_cr(t.pv_t)} />
        <Row label="Enterprise value (EV)" value={_cr(t.ev)} hl />
      </StepBlock>

      <StepBlock n={6} title="Equity bridge">
        <Row label="Enterprise value" value={_cr(t.ev)} />
        <Row label="− Total debt" value={_cr(t.debt)} />
        <Row label="+ Cash & equivalents" value={_cr(t.cash)} />
        <Row label="Equity value" value={_cr(t.equity_val)} hl />
      </StepBlock>

      <StepBlock n={7} title="Intrinsic value per share">
        <Row label="Equity value" value={_cr(t.equity_val)} />
        <Row label="÷ Shares outstanding (Cr)" value={typeof t.shares === "number" ? fmt(t.shares) : "—"} />
        <Row label={t.new_business ? "Core DCF value / share" : "Intrinsic value / share"} value={`₹${fmt(t.iv)}`} hl />
      </StepBlock>

      {t.new_business && (
        <StepBlock n={8} title="Add new business (not yet in the cash flows)">
          <Row label="Core DCF value / share" value={`₹${fmt(t.core_iv ?? t.iv)}`} />
          <Row label={`+ ${t.new_business.label}`} value={`₹${fmt(t.new_business.value)}`} />
          <Row label="Intrinsic value / share" value={`₹${fmt(t.total_iv)}`} hl />
          <p className="text-xs text-muted-foreground leading-relaxed pt-1.5">
            A DCF only values the business as it earns today. {t.new_business.label} is disclosed but pre-revenue, so its peer-based value is added on top here. Full working in the panel below.
          </p>
        </StepBlock>
      )}

      <StepBlock n={t.new_business ? 9 : 8} title="Verdict">
        <Row label="Intrinsic value / share" value={`₹${fmt(t.new_business ? t.total_iv : t.iv)}`} />
        <Row label="Current market price" value={`₹${fmt(t.px)}`} />
        <Row label="Gap to fair-value est." value={(() => {
          const u = t.new_business && typeof t.total_upside === "number" ? t.total_upside : t.upside;
          return (
            <span className={cn(typeof u === "number" && u >= 0 ? "text-green-500" : "text-destructive")}>
              {typeof u === "number" ? `${u > 0 ? "+" : ""}${u.toFixed(1)}%` : "—"}
            </span>
          );
        })()} />
        <div className="pt-2">
          <span className={cn("px-2.5 py-1 rounded-full text-xs font-semibold border", getVerdictColor(verdict))}>{neutralVerdict(verdict)}</span>
        </div>
      </StepBlock>
    </div>
  );
}

// EV/EBITDA stepwise walkthrough (mirrors the old site: STEP 1→5 + sensitivity).
function EvEbitdaSteps({ t, iv, px, verdict }: { t: any; iv: number; px: number; verdict: string }) {
  const rs = (v: any) => `₹${fmt(v)}`;
  const Row = ({ l, v, bold, accent }: { l: string; v: React.ReactNode; bold?: boolean; accent?: boolean }) => (
    <div className="flex items-center justify-between gap-3 py-1.5 text-sm border-b border-border/15 last:border-0">
      <span className={cn(bold ? "font-semibold text-foreground" : "text-muted-foreground")}>{l}</span>
      <span className={cn("font-mono", bold && "font-bold", accent && "text-primary font-bold text-base")}>{v}</span>
    </div>
  );
  const mos = px ? ((iv - px) / px) * 100 : 0;
  const SENS = [6, 8, 10, 12, 15, 18, 20, 25];
  const ivAt = (mult: number) => (t.sh ? (t.ebitda * mult - t.debt + t.cash) / t.sh : 0);
  const nearest = SENS.reduce((a, b) => (Math.abs(b - t.mult) < Math.abs(a - t.mult) ? b : a), SENS[0]);
  return (
    <div className="space-y-3">
      <StepBlock n={1} title="EBITDA (operating profit + other income)">
        <Row l="EBITDA (₹ Cr)" v={`${rs(t.ebitda)} Cr`} bold />
        {t.other_inc_note ? <p className="mt-1 text-xs text-amber-500/90">{t.other_inc_note}</p> : null}
      </StepBlock>
      <StepBlock n={2} title="Current Enterprise Value">
        <Row l="Market Capitalisation" v={`${rs(t.mkt)} Cr`} />
        <Row l="Add: Total Debt" v={`+ ${rs(t.debt)} Cr`} />
        <Row l="Less: Cash & Equivalents" v={`− ${rs(t.cash)} Cr`} />
        <Row l="★ Current EV = Mkt Cap + Debt − Cash" v={`${rs(t.cur_ev)} Cr`} bold />
        <Row l="Current EV / EBITDA" v={`${fmt(t.cur_mult)}x`} />
      </StepBlock>
      <StepBlock n={3} title="Target EV (Sector Multiple)">
        <Row l="EBITDA" v={`${rs(t.ebitda)} Cr`} />
        <Row l="Sector Benchmark EV/EBITDA" v={`${fmt(t.mult)}x`} />
        <Row l="★ Target EV = EBITDA × Sector Multiple" v={`${rs(t.tgt_ev)} Cr`} bold />
      </StepBlock>
      <StepBlock n={4} title="Equity Bridge & IV/Share">
        <Row l="Target EV" v={`${rs(t.tgt_ev)} Cr`} />
        <Row l="Less: Total Debt" v={`− ${rs(t.debt)} Cr`} />
        <Row l="Add: Cash & Equivalents" v={`+ ${rs(t.cash)} Cr`} />
        <Row l="Equity Value = EV − Debt + Cash" v={`${rs(t.eq_cr)} Cr`} bold />
        <Row l="Shares Outstanding (Cr)" v={fmt(t.sh)} />
        <Row l="★★ IV / Share = Equity Value ÷ Shares" v={rs(t.iv)} accent />
      </StepBlock>
      <StepBlock n={5} title="Verdict">
        <Row l="Current Market Price (CMP)" v={rs(px)} />
        <Row l="Intrinsic Value / Share" v={rs(iv)} />
        <Row l="Margin of Safety" v={`${mos >= 0 ? "+" : ""}${fmt(mos)}%`} />
        <div className="pt-2">
          <span className={cn("px-2.5 py-1 rounded-full text-xs font-semibold border", getVerdictColor(verdict))}>{neutralVerdict(verdict)}</span>
        </div>
      </StepBlock>
      <div className="rounded-lg border border-border/50 overflow-hidden">
        <div className="px-4 py-2 text-xs font-semibold uppercase tracking-wider text-muted-foreground border-b border-border/40">Sensitivity — IV at different EV/EBITDA multiples</div>
        <p className="px-4 py-1.5 text-[11px] text-muted-foreground">EBITDA: {rs(t.ebitda)} Cr · Debt: {rs(t.debt)} Cr · Cash: {rs(t.cash)} Cr</p>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-xs text-muted-foreground border-b border-border/30">
                <th className="px-3 py-2 text-left">EV/EBITDA</th>
                {SENS.map((m) => <th key={m} className="px-3 py-2 text-right">{m}x</th>)}
              </tr>
            </thead>
            <tbody>
              <tr>
                <td className="px-3 py-2 text-left text-muted-foreground">IV/Share</td>
                {SENS.map((m) => {
                  const v = ivAt(m); const pc = px ? ((v - px) / px) * 100 : 0;
                  return (
                    <td key={m} className={cn("px-3 py-2 text-right font-mono", m === nearest && "bg-primary/10 font-bold")}>
                      <div>{rs(Math.round(v))}</div>
                      <div className={cn("text-[10px]", pc >= 0 ? "text-green-500" : "text-destructive")}>{pc >= 0 ? "+" : ""}{Math.round(pc)}%</div>
                    </td>
                  );
                })}
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

// P/E Multiple stepwise walkthrough (mirrors the old site: STEP 1→4 + sensitivity).
function PeSteps({ t, details, iv, px, verdict }: { t: any; details: any; iv: number; px: number; verdict: string }) {
  const Row = ({ l, v, bold, accent }: { l: string; v: React.ReactNode; bold?: boolean; accent?: boolean }) => (
    <div className="flex items-center justify-between gap-3 py-1.5 text-sm border-b border-border/15 last:border-0">
      <span className={cn(bold ? "font-semibold text-foreground" : "text-muted-foreground")}>{l}</span>
      <span className={cn("font-mono", bold && "font-bold", accent && "text-primary font-bold text-base")}>{v}</span>
    </div>
  );
  const screenerEps = details?.["Screener EPS (TTM)"] ?? "—";
  const curPe = t.cur_pe > 0 ? `${fmt(t.cur_pe)}x` : "—";
  const mos = px ? ((iv - px) / px) * 100 : 0;
  const SENS = [10, 15, 20, 25, 30, 35, 40, 50];
  const nearest = SENS.reduce((a, b) => (Math.abs(b - t.target_pe) < Math.abs(a - t.target_pe) ? b : a), SENS[0]);
  return (
    <div className="space-y-3">
      <StepBlock n={1} title="Earnings Base">
        <Row l="Latest EPS (TTM)" v={screenerEps} />
        <Row l="★ Normalized EPS (3-yr avg, excl one-offs)" v={`₹${fmt(t.eps)}`} bold />
        <Row l="Current Market P/E" v={curPe} />
      </StepBlock>
      <StepBlock n={2} title="Target P/E Multiple">
        <Row l="Sector Benchmark P/E" v={`${fmt(t.target_pe)}x`} />
        <Row l="Current Market P/E" v={curPe} />
        <Row l="Premium / Discount to Sector" v="—" />
        <Row l="★ Target P/E (sector benchmark)" v={`${fmt(t.target_pe)}x`} bold />
      </StepBlock>
      <StepBlock n={3} title="Intrinsic Value">
        <Row l="Normalized EPS" v={`₹${fmt(t.eps)}`} />
        <Row l="Target P/E" v={`${fmt(t.target_pe)}x`} />
        <Row l="★★ IV / Share = EPS × Target P/E" v={`₹${fmt(t.iv)}`} accent />
      </StepBlock>
      <StepBlock n={4} title="Verdict">
        <Row l="Current Market Price (CMP)" v={`₹${fmt(px)}`} />
        <Row l="Intrinsic Value / Share" v={`₹${fmt(iv)}`} />
        <Row l="Margin of Safety" v={`${mos >= 0 ? "+" : ""}${fmt(mos)}%`} />
        <div className="pt-2"><span className={cn("px-2.5 py-1 rounded-full text-xs font-semibold border", getVerdictColor(verdict))}>{neutralVerdict(verdict)}</span></div>
      </StepBlock>
      <div className="rounded-lg border border-border/50 overflow-hidden">
        <div className="px-4 py-2 text-xs font-semibold uppercase tracking-wider text-muted-foreground border-b border-border/40">Sensitivity — IV at different P/E multiples</div>
        <p className="px-4 py-1.5 text-[11px] text-muted-foreground">Base EPS: ₹{fmt(t.eps)} · CMP: ₹{fmt(px)} · target highlighted</p>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-xs text-muted-foreground border-b border-border/30">
                <th className="px-3 py-2 text-left">P/E Multiple</th>
                {SENS.map((m) => <th key={m} className="px-3 py-2 text-right">{m}x</th>)}
              </tr>
            </thead>
            <tbody>
              <tr>
                <td className="px-3 py-2 text-left text-muted-foreground">Intrinsic Value</td>
                {SENS.map((m) => {
                  const v = t.eps * m; const pc = px ? ((v - px) / px) * 100 : 0;
                  return (
                    <td key={m} className={cn("px-3 py-2 text-right font-mono", m === nearest && "bg-primary/10 font-bold")}>
                      <div>₹{fmt(Math.round(v))}</div>
                      <div className={cn("text-[10px]", pc >= 0 ? "text-green-500" : "text-destructive")}>{pc >= 0 ? "+" : ""}{Math.round(pc)}%</div>
                    </td>
                  );
                })}
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

// Dividend Discount / Gordon Growth — step-by-step (mirrors the old site's DDM trace).
// Backend strips _-prefixed raw keys, so we read the formatted detail strings; Rf/ERP
// come from the shared assumptions block.
function DdmSteps({ t, a, iv, px, verdict }: { t: any; a: any; iv: number; px: number; verdict: string }) {
  const Row = ({ l, v, bold, accent }: { l: string; v: React.ReactNode; bold?: boolean; accent?: boolean }) => (
    <div className="flex items-center justify-between gap-3 py-1.5 text-sm border-b border-border/15 last:border-0">
      <span className={cn(bold ? "font-semibold text-foreground" : "text-muted-foreground")}>{l}</span>
      <span className={cn("font-mono", bold && "font-bold", accent && "text-primary font-bold text-base")}>{v}</span>
    </div>
  );
  // Robust lookup — keys use en-dash/minus variants ("D1 – Expected DPS", "Ke − g").
  const norm = (s: string) => s.replace(/[−–—]/g, "-").toLowerCase();
  const pick = (sub: string): any => {
    const k = Object.keys(t || {}).find((k) => norm(k).includes(sub));
    return k != null ? t[k] : undefined;
  };
  const pct = (x: any) => (typeof x === "number" ? `${(x * 100).toFixed(1)}%` : "—");
  const dash = "—";
  const dpsSource = pick("dps source") ?? dash;
  const dps       = pick("dps (") ?? dash;
  const d1        = pick("d1") ?? dash;
  const gMethod   = pick("method") ?? dash;
  const g         = pick("growth (g)") ?? dash;
  const ke        = pick("cost of equity") ?? dash;
  const keMinusG  = pick("ke - g") ?? dash;
  const mos = px ? ((iv - px) / px) * 100 : 0;
  return (
    <div className="space-y-3">
      <StepBlock n={1} title="Dividend Per Share">
        <Row l="DPS Source" v={dpsSource} />
        <Row l="★ Latest DPS (₹)" v={dps} bold />
      </StepBlock>
      <StepBlock n={2} title="Cost of Equity & Growth">
        <Row l="Risk-free Rate (Rf)" v={pct(a?.risk_free_rate)} />
        <Row l="Equity Risk Premium (ERP)" v={pct(a?.equity_risk_prem)} />
        <Row l="★ Cost of Equity (Ke) = Rf + β × ERP" v={ke} bold />
        <Row l="Growth Method" v={gMethod} />
        <Row l="Dividend Growth Rate (g)" v={g} />
        <Row l="Ke − g spread" v={keMinusG} />
      </StepBlock>
      <StepBlock n={3} title="Gordon Growth Model (GGM)">
        <Row l="DPS (current year)" v={dps} />
        <Row l="Dividend Growth Rate (g)" v={g} />
        <Row l="★ D1 = DPS × (1 + g)  [next year dividend]" v={d1} bold />
        <Row l="Ke − g" v={keMinusG} />
        <Row l="★★ IV = D1 ÷ (Ke − g)" v={`₹${fmt(iv)}`} accent />
      </StepBlock>
      <StepBlock n={4} title="Verdict">
        <Row l="Current Market Price (CMP)" v={`₹${fmt(px)}`} />
        <Row l="Intrinsic Value / Share" v={`₹${fmt(iv)}`} />
        <Row l="Margin of Safety" v={`${mos >= 0 ? "+" : ""}${fmt(mos)}%`} />
        <div className="pt-2"><span className={cn("px-2.5 py-1 rounded-full text-xs font-semibold border", getVerdictColor(verdict))}>{neutralVerdict(verdict)}</span></div>
      </StepBlock>
    </div>
  );
}

// Per-model deep-dive (DCF gets the full stepwise walkthrough; others render their working)
function ModelCard({ m, a }: { m: any; a?: any }) {
  return (
    <Card>
      <div className="flex items-center justify-between mb-3 flex-wrap gap-2">
        <h3 className="text-lg font-semibold">{m.method}</h3>
        <div className="flex items-center gap-3 text-sm">
          <span className="font-mono">IV ₹{fmt(m.iv)}</span>
          <span className={cn("font-bold", m.upside >= 0 ? "text-green-500" : "text-destructive")}>{m.upside > 0 ? "+" : ""}{fmt(m.upside)}%</span>
          <span className={cn("px-2 py-1 rounded-full text-xs font-semibold border", getVerdictColor(m.verdict))}>{neutralVerdict(m.verdict)}</span>
        </div>
      </div>
      {Array.isArray(m.plain) && m.plain[1] && <p className="text-sm text-muted-foreground mb-4">{m.plain[1]}</p>}
      {typeof m.narrative === "string" && m.narrative && <p className="text-sm text-muted-foreground mb-4">{m.narrative}</p>}

      {m.dcf_trace ? (
        <DcfSteps t={m.dcf_trace} projections={m.projections || []} verdict={m.verdict} />
      ) : m.method === "EV/EBITDA" && m.model_trace ? (
        <EvEbitdaSteps t={m.model_trace} iv={m.iv} px={m.px} verdict={m.verdict} />
      ) : m.method === "P/E Multiple" && m.model_trace ? (
        <PeSteps t={m.model_trace} details={m.details} iv={m.iv} px={m.px} verdict={m.verdict} />
      ) : /DDM|Dividend Discount/i.test(m.method || "") && m.details ? (
        <DdmSteps t={m.details} a={a} iv={m.iv} px={m.px} verdict={m.verdict} />
      ) : (
        m.details && <KeyVals obj={m.details} />
      )}
    </Card>
  );
}

// Listed-subsidiary-stakes (holding-company) SOTP — mirrors the old site's layout.
function SotpStakes({ d }: { d: any }) {
  const stakes: any[] = Array.isArray(d.listed_stakes) ? d.listed_stakes : [];
  const total = d.total_stake_value_cr || stakes.reduce((a: number, s: any) => a + (s.stake_value_cr || 0), 0);
  const pm = d.peer_metrics || {};
  const fairPb = pm.sotp_fair_pb, fairPe = pm.sotp_fair_pe;
  const fairs = [fairPb, fairPe].filter((x: any) => typeof x === "number") as number[];
  const iv = fairs.length ? fairs.reduce((a, b) => a + b, 0) / fairs.length : null;
  const px = d.current_price;
  const upside = (typeof iv === "number" && typeof px === "number" && px) ? (iv - px) / px * 100 : null;
  const over = typeof upside === "number" && upside < 0;
  const asOf = stakes[0]?.quarter_end;
  const stakePctMc = (total && d.market_cap_cr) ? (total / d.market_cap_cr * 100) : null;

  const MCard = ({ label, value, sub }: { label: string; value: React.ReactNode; sub?: string }) => (
    <div className="rounded-xl border border-border/50 bg-card/50 p-4">
      <p className="text-[10px] uppercase tracking-wider text-muted-foreground">{label}</p>
      <p className="mt-1 text-base font-bold font-mono">{value}</p>
      {sub && <p className="text-[11px] text-muted-foreground">{sub}</p>}
    </div>
  );

  return (
    <div className="space-y-5">
      <div>
        <h3 className="text-lg font-semibold">🏛 Sum-of-the-Parts — {d.company_name || d.symbol}</h3>
        {asOf && <p className="text-xs text-muted-foreground">Promoter holdings · As of {asOf}</p>}
      </div>

      {typeof upside === "number" && (
        <div className={cn("rounded-xl border p-5", over ? "border-destructive/30 bg-destructive/5" : "border-green-500/30 bg-green-500/5")}>
          <div className="flex items-start justify-between flex-wrap gap-2">
            <div>
              <p className={cn("text-xs font-bold uppercase tracking-wider", over ? "text-destructive" : "text-green-600")}>SOTP Verdict</p>
              <p className={cn("text-xl font-extrabold", over ? "text-destructive" : "text-green-600")}>{over ? "Above fair-value est." : "Below fair-value est."}</p>
            </div>
            <div className="flex gap-1.5 text-xs items-center">
              <span className="text-muted-foreground">Methods averaged:</span>
              {typeof fairPb === "number" && <span className="px-2 py-1 rounded-full border border-border/50 bg-card/60">Peer P/B ₹{fmt(fairPb)}</span>}
              {typeof fairPe === "number" && <span className="px-2 py-1 rounded-full border border-border/50 bg-card/60">Peer P/E ₹{fmt(fairPe)}</span>}
            </div>
          </div>
          <div className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-3 sm:gap-4">
            <div><p className="text-[10px] uppercase text-muted-foreground">SOTP Intrinsic Value</p><p className="text-lg font-bold font-mono">₹{fmt(iv)}/share</p></div>
            <div><p className="text-[10px] uppercase text-muted-foreground">Current Price</p><p className="text-lg font-bold font-mono">₹{fmt(px)}/share</p></div>
            <div><p className="text-[10px] uppercase text-muted-foreground">Gap to fair-value est.</p><p className={cn("text-lg font-bold font-mono", over ? "text-destructive" : "text-green-600")}>{upside > 0 ? "+" : ""}{upside.toFixed(1)}%</p></div>
          </div>
        </div>
      )}

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <MCard label="Listed Stakes Value" value={`₹${fmt(total)} Cr`} sub={typeof d.sotp_listed_per_share === "number" ? `₹${fmt(d.sotp_listed_per_share)}/share` : undefined} />
        <MCard label="Implied Core Business" value={`₹${fmt(d.implied_core_value_cr)} Cr`} sub={typeof d.implied_core_per_share === "number" ? `₹${fmt(d.implied_core_per_share)}/share` : undefined} />
        <MCard label="Parent Market Cap" value={`₹${fmt(d.market_cap_cr)} Cr`} />
        <MCard label="Stakes / Mkt Cap" value={typeof stakePctMc === "number" ? `${stakePctMc.toFixed(1)}%` : "—"} sub="Listed sub exposure" />
      </div>

      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead><tr className="border-b border-border/50 text-xs uppercase text-muted-foreground">
            <th className="px-3 py-2 text-left">Subsidiary</th><th className="px-3 py-2 text-right">Stake</th><th className="px-3 py-2 text-right">Sub. Mkt Cap</th><th className="px-3 py-2 text-right">Stake Value</th><th className="px-3 py-2 text-right">% of Total</th>
          </tr></thead>
          <tbody>
            {stakes.map((s: any, i: number) => (
              <tr key={i} className="border-b border-border/20 hover:bg-secondary/20">
                <td className="px-3 py-2"><span className="font-semibold">{s.subsidiary_symbol}</span><span className="block text-[11px] text-muted-foreground">{s.subsidiary_name}</span></td>
                <td className="px-3 py-2 text-right font-mono text-primary">{typeof s.stake_pct === "number" ? `${s.stake_pct.toFixed(2)}%` : "—"}</td>
                <td className="px-3 py-2 text-right font-mono">₹{fmt(s.subsidiary_mktcap_cr)} Cr</td>
                <td className="px-3 py-2 text-right font-mono text-green-600">₹{fmt(s.stake_value_cr)} Cr</td>
                <td className="px-3 py-2 text-right font-mono text-muted-foreground">{total ? ((s.stake_value_cr || 0) / total * 100).toFixed(1) : "—"}%</td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr className="border-t-2 border-primary/30 bg-primary/5 font-semibold">
              <td className="px-3 py-2" colSpan={3}>Total Listed Stakes</td>
              <td className="px-3 py-2 text-right font-mono text-primary">₹{fmt(total)} Cr</td>
              <td className="px-3 py-2 text-right font-mono">100%</td>
            </tr>
          </tfoot>
        </table>
      </div>

      {typeof d.market_cap_cr === "number" && (
        <div className="rounded-lg border border-border/40 bg-secondary/20 p-4 text-xs text-muted-foreground">
          <span className="font-semibold text-foreground">How to read this:</span> {d.company_name || d.symbol} trades at ₹{fmt(d.market_cap_cr)} Cr market cap. Its listed stakes alone are worth ₹{fmt(total)} Cr, implying the market values its core standalone business at ₹{fmt(d.implied_core_value_cr)} Cr — listed stakes cover {typeof stakePctMc === "number" ? stakePctMc.toFixed(1) : "—"}% of market cap.
        </div>
      )}

      {pm && (typeof pm.sotp_fair_pb === "number" || typeof pm.sotp_fair_pe === "number") && (
        <div className="rounded-lg border border-border/40 p-4">
          <h4 className="text-sm font-semibold mb-2">📊 Sector Benchmark — {pm.name || "Sector Median"}{pm.n_companies ? ` · ${pm.n_companies} companies` : ""}</h4>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead><tr className="text-[11px] uppercase text-muted-foreground border-b border-border/30"><th className="text-left py-1">SOTP Fair Value (sector median × core + stakes)</th><th className="text-right py-1">IV / share</th><th className="text-right py-1">vs CMP ₹{fmt(d.current_price)}</th></tr></thead>
              <tbody>
                {typeof pm.sotp_fair_pb === "number" && (
                  <tr className="border-b border-border/20"><td className="py-1.5">P/B approach (Peer P/B {fmt(pm.pb)}×)</td><td className="py-1.5 text-right font-mono">₹{fmt(pm.sotp_fair_pb)}</td><td className={cn("py-1.5 text-right font-mono", (pm.upside_pb ?? 0) >= 0 ? "text-green-600" : "text-destructive")}>{typeof pm.upside_pb === "number" ? `${pm.upside_pb > 0 ? "+" : ""}${pm.upside_pb.toFixed(1)}%` : "—"}</td></tr>
                )}
                {typeof pm.sotp_fair_pe === "number" && (
                  <tr><td className="py-1.5">P/E approach (Peer P/E {fmt(pm.pe)}×)</td><td className="py-1.5 text-right font-mono">₹{fmt(pm.sotp_fair_pe)}</td><td className={cn("py-1.5 text-right font-mono", (pm.upside_pe ?? 0) >= 0 ? "text-green-600" : "text-destructive")}>{typeof pm.upside_pe === "number" ? `${pm.upside_pe > 0 ? "+" : ""}${pm.upside_pe.toFixed(1)}%` : "—"}</td></tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}

// Segment-based (operating-business) SOTP — the rich layout from the old site.
function SegmentSotp({ d }: { d: any }) {
  // The verdict + EV→Equity bridge are nested under `valuation` (and `market_data`);
  // only `segments` is top-level. Fall back to `d` for older response shapes.
  const v = d.valuation || d;
  const segs: any[] = Array.isArray(d.segments) ? d.segments : [];
  const totalEv = v.total_segment_ev_cr || segs.reduce((a: number, s: any) => a + (s.ev_cr || 0), 0);
  const up = v.upside_pct;
  const good = (typeof up === "number" && up >= 0) || /under/i.test(v.verdict || "");
  return (
    <div className="space-y-5">
      <div>
        <h3 className="text-lg font-semibold">📑 Segment-Based SOTP{d.fiscal_year ? ` (FY${d.fiscal_year} Annual Report)` : ""}</h3>
        <p className="text-xs text-muted-foreground">Each segment valued at its sector-median multiple — EV/EBIT where margins are disclosed, else EV/Sales. Extracted from the annual report.</p>
      </div>

      {typeof v.iv_per_share === "number" && (
        <div className={cn("rounded-xl border p-5", good ? "border-green-500/30 bg-green-500/5" : "border-destructive/30 bg-destructive/5")}>
          <p className={cn("text-xs font-bold uppercase tracking-wider", good ? "text-green-600" : "text-destructive")}>Segment SOTP Verdict</p>
          <p className={cn("text-xl font-extrabold", good ? "text-green-600" : "text-destructive")}>{neutralVerdict(v.verdict)}</p>
          <div className="mt-3 grid grid-cols-2 md:grid-cols-4 gap-4">
            <div><p className="text-[10px] uppercase text-muted-foreground">Segment SOTP Intrinsic Value</p><p className="text-lg font-bold font-mono">₹{fmt(v.iv_per_share)}/share</p></div>
            <div><p className="text-[10px] uppercase text-muted-foreground">Current Price</p><p className="text-lg font-bold font-mono">₹{fmt(v.current_price)}/share</p></div>
            <div><p className="text-[10px] uppercase text-muted-foreground">Gap to fair-value est.</p><p className={cn("text-lg font-bold font-mono", good ? "text-green-600" : "text-destructive")}>{typeof up === "number" ? `${up > 0 ? "+" : ""}${up.toFixed(1)}%` : "—"}</p></div>
            <div><p className="text-[10px] uppercase text-muted-foreground">Total Segment EV</p><p className="text-lg font-bold font-mono">₹{fmt(totalEv)} Cr</p></div>
          </div>
        </div>
      )}

      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead><tr className="border-b border-border/50 text-xs uppercase text-muted-foreground">
            <th className="px-3 py-2 text-left">Segment</th><th className="px-3 py-2 text-right">Revenue</th><th className="px-3 py-2 text-right">EBIT</th><th className="px-3 py-2 text-right">Margin</th><th className="px-3 py-2 text-right">Multiple</th><th className="px-3 py-2 text-right">Segment EV</th><th className="px-3 py-2 text-right">% of EV</th>
          </tr></thead>
          <tbody>
            {segs.map((s: any, i: number) => (
              <tr key={i} className="border-b border-border/20 hover:bg-secondary/20">
                <td className="px-3 py-2"><span className="font-medium">{s.segment_name}</span>{s.segment_type ? <span className="block text-[11px] text-muted-foreground">{s.segment_type}</span> : null}</td>
                <td className="px-3 py-2 text-right font-mono">₹{fmt(s.revenue_cr)} Cr</td>
                <td className="px-3 py-2 text-right font-mono">₹{fmt(s.ebit_cr)} Cr</td>
                <td className="px-3 py-2 text-right font-mono">{typeof s.ebit_margin_pct === "number" ? `${s.ebit_margin_pct.toFixed(1)}%` : "—"}</td>
                <td className="px-3 py-2 text-right font-mono text-primary">{fmt(s.ev_multiple)}×<span className="block text-[10px] text-muted-foreground">{s.ev_basis}</span></td>
                <td className="px-3 py-2 text-right font-mono text-green-600">₹{fmt(s.ev_cr)} Cr</td>
                <td className="px-3 py-2 text-right font-mono text-muted-foreground">{totalEv ? ((s.ev_cr || 0) / totalEv * 100).toFixed(1) : "—"}%</td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr className="border-t-2 border-primary/30 bg-primary/5 font-semibold">
              <td className="px-3 py-2" colSpan={5}>Total Segment EV</td>
              <td className="px-3 py-2 text-right font-mono text-primary">₹{fmt(totalEv)} Cr</td>
              <td className="px-3 py-2 text-right font-mono">100%</td>
            </tr>
          </tfoot>
        </table>
      </div>

      <div className="rounded-lg border border-border/50 overflow-hidden">
        <div className="bg-primary/10 px-4 py-2 text-xs font-bold uppercase tracking-wider text-primary">EV → Equity Bridge</div>
        <div className="px-4 py-2">
          <Row label="Total Segment EV" value={_cr(v.total_segment_ev_cr ?? totalEv)} />
          <Row label="(−) Net Debt" value={_cr(v.net_debt_cr)} />
          <Row label="Equity Value" value={_cr(v.equity_value_cr)} hl />
          <Row label="Shares Outstanding (Cr)" value={typeof v.shares_cr === "number" ? fmt(v.shares_cr) : "—"} />
          <Row label="Intrinsic Value / Share" value={`₹${fmt(v.iv_per_share)}`} hl />
        </div>
      </div>

      {d.notes && <p className="text-[11px] text-muted-foreground italic">Note: {d.notes}</p>}
      {d.methodology && <p className="text-[11px] text-muted-foreground">Methodology: {d.methodology}</p>}
    </div>
  );
}

// ── Simple-mode valuation summary (beginner view) ────────────────────────────
function SimpleValuation({ result, gapStory, forward, intelNote, onSeeFull, onWhy }: { result: any; gapStory?: any; forward?: any; intelNote?: string; onSeeFull: () => void; onWhy: () => void }) {
  const cmp = Number(result.current_price) || 0;
  const lo = Number(result.iv_low), hi = Number(result.iv_high), avg = Number(result.iv_avg);
  const up = Number(result.upside);
  const name = result.company_name || result.ticker;

  // Plain-English takeaway from the upside.
  const takeaway =
    up >= 15 ? `In plain terms: the models put ${name}'s fair value above today's price, so the market price sits below our estimate. These are model outputs, not advice.`
    : up <= -15 ? `In plain terms: the models put ${name}'s fair value below today's price — the market price reflects more future growth than the fundamentals support today. These are model outputs, not advice.`
    : `In plain terms: ${name} looks about right — trading close to what the numbers say it's worth, with no big mispricing either way.`;

  // Fair-value bar domain (pad around the range + current price).
  const dLo = Math.min(lo, cmp), dHi = Math.max(hi, cmp);
  const pad = Math.max((dHi - dLo) * 0.15, 1);
  const a = dLo - pad, b = dHi + pad;
  const pos = (x: number) => (b > a ? Math.max(0, Math.min(100, ((x - a) / (b - a)) * 100)) : 50);
  const bandL = pos(lo), bandW = Math.max(2, pos(hi) - pos(lo)), cmpP = pos(cmp);

  const sym = result.ticker;
  const models: any[] = Array.isArray(result.models) ? result.models : [];
  const agree = models.filter((m) => (m.verdict || "").toUpperCase() === (result.overall_verdict || "").toUpperCase()).length;

  // Top plain-English reasons behind the gap.
  const reasons: any[] = Array.isArray(result.gap_analysis) ? result.gap_analysis.slice(0, 3) : [];

  // Growth from the P&L (oldest→newest series).
  const pl = result.financials?.profit_loss?.rows || {};
  const salesRow = pl["Sales"] || pl["Revenue"] || pl["Total Revenue"] || pl["Net Sales"] || [];
  const patRow = pl["Net Profit"] || pl["Net profit"] || pl["PAT"] || pl["Profit after tax"] || [];
  const revCagr = _cagr(salesRow, 3);
  const patCagr = _cagr(patRow, 3);

  // What the market is implicitly betting on (reverse DCF).
  const rd = result.reverse_dcf || {};
  const impG = typeof rd.implied_growth === "number" ? rd.implied_growth * 100 : null;
  const histG = typeof rd.historical_rev_cagr === "number" ? rd.historical_rev_cagr * 100 : null;

  // Banks/NBFCs run on deposits — D/E and operating cash flow are misleading for them,
  // so we judge them on returns (ROE) and growth instead.
  const isBank = /bank|nbfc|financ|insur/i.test(`${result.company_type || ""} ${result.sector || ""}`);

  // Cheap or pricey vs peers (P/E and, for asset-heavy/financials, P/B).
  const myPE = result.pe_ratio, secPE = result.assumptions?.sector_multiples?.pe;
  const myPB = (result.book_value && cmp) ? cmp / Number(result.book_value) : null;
  const secPB = result.assumptions?.sector_multiples?.pb;

  // The plain-English "story" behind the gap (from the gap-story RAG note).
  const thesis: string | null = (gapStory && typeof gapStory.thesis === "string" && gapStory.thesis.trim()) ? gapStory.thesis.trim() : null;
  const bottomLine: string | null = (gapStory && typeof gapStory.bottom_line === "string" && gapStory.bottom_line.trim()) ? gapStory.bottom_line.trim() : null;

  // What analysts expect (forward / broker consensus).
  const pt = forward && !forward.error ? forward.price_targets : null;
  const ptMean = pt && typeof pt.mean === "number" ? pt.mean : null;
  const ptLo = pt && typeof pt.low === "number" ? pt.low : null;
  const ptHi = pt && typeof pt.high === "number" ? pt.high : null;
  const ptN = pt && pt.analysts != null ? pt.analysts
    : forward?.analyst_estimates?.eps?.["0y"]?.analysts ?? null;
  const ptUp = (ptMean != null && cmp > 0) ? ((ptMean - cmp) / cmp) * 100 : null;
  const epsNextG = forward?.analyst_estimates?.eps?.["+1y"]?.growth_pct ?? null;
  const revNextG = forward?.analyst_estimates?.revenue?.["+1y"]?.growth_pct ?? null;

  // Key insights mined from the statements — metric choice depends on company type.
  const _rows = (k: string): Record<string, any[]> => (result.financials?.[k]?.rows || {});
  const _find = (rows: Record<string, any[]>, re: RegExp) => { const k = Object.keys(rows).find((x) => re.test(x)); return k ? rows[k] : null; };
  const _last = (arr: any): number | null => { if (!Array.isArray(arr)) return null; for (let i = arr.length - 1; i >= 0; i--) { const n = Number(arr[i]); if (isFinite(n)) return n; } return null; };
  const plR = _rows("profit_loss"), bsR = _rows("balance_sheet"), cfR = _rows("cash_flow");
  const _sales = _last(_find(plR, /^(sales|revenue|net sales|total revenue|total income|interest earned)/i));
  const _np = _last(_find(plR, /net profit|^pat$|profit after tax|profit for the/i));
  const _margin = (_sales && _np != null && _sales > 0) ? (_np / _sales) * 100 : null;
  const insights: string[] = [];
  if (isBank) {
    if (result.roe != null) insights.push(`Earns about ${fmt(result.roe)}% on shareholders' money (ROE) — for a lender, 15%+ is strong, 12–15% is decent.`);
    if (patCagr != null) insights.push(`Profit has ${patCagr >= 0 ? "grown" : "shrunk"} about ${Math.abs(patCagr).toFixed(0)}% a year over the last 3 years.`);
    if (_margin != null) insights.push(`Keeps about ₹${_margin.toFixed(0)} of profit from every ₹100 of income (${_margin.toFixed(1)}% net margin).`);
    insights.push("It's a bank — lenders fund loans with customer deposits, so the usual debt ratios (D/E) don't apply. Judge it on returns (ROE) and bad-loan trends, not leverage.");
  } else {
    const _debt = _last(_find(bsR, /borrowing|^debt$|total debt/i));
    const _res = _last(_find(bsR, /reserves/i));
    const _eqcap = _last(_find(bsR, /equity capital|share capital/i));
    const _nw = (_res != null || _eqcap != null) ? (Number(_res || 0) + Number(_eqcap || 0)) : null;
    const _de = (_debt != null && _nw && _nw > 0) ? _debt / _nw : null;
    const _ocf = _last(_find(cfR, /cash from operating|operating activities|cash from operation/i));
    if (_margin != null) insights.push(`Keeps about ₹${_margin.toFixed(0)} of profit out of every ₹100 of sales (${_margin.toFixed(1)}% net margin).`);
    if (_de != null) insights.push(_de < 0.3 ? `Low debt — borrowings are small versus its own funds (D/E ${_de.toFixed(2)}).` : _de > 1 ? `Carries meaningful debt (D/E ${_de.toFixed(2)}) — keep an eye on interest costs.` : `Moderate debt load (D/E ${_de.toFixed(2)}).`);
    if (_ocf != null) insights.push(_ocf > 0 ? `Generates positive cash from operations (₹${fmt(Math.round(_ocf))} cr last year) — it largely funds itself.` : `Operating cash flow was negative last year — worth watching.`);
  }

  // Intelligence equity note → "what it does" + "what's new".
  const _note = (intelNote || "").replace(/\r/g, "");
  const _section = (re: RegExp): string | null => {
    if (!_note) return null;
    let want = false; const buf: string[] = [];
    for (const ln of _note.split("\n")) {
      const isHead = /^\s*#{1,4}\s+/.test(ln) || /^\s*\*\*[^*]+\*\*\s*:?\s*$/.test(ln);
      const isHr = /^\s*([-*_=])\1{2,}\s*$/.test(ln);   // markdown horizontal rule
      if (isHr) { if (want) break; continue; }          // ends the section; never include it
      if (isHead) { if (want) break; want = re.test(ln.replace(/[#*:]/g, "").trim()); }
      else if (want && ln.trim()) buf.push(ln.trim());
    }
    const out = buf.join(" ").replace(/\*\*/g, "").replace(/\s+/g, " ").trim();
    return out || null;
  };
  // Trim to a length but ALWAYS end on a complete sentence (never mid-sentence "…").
  const clip = (s: string | null, n: number): string | null => {
    if (!s) return null;
    s = s.replace(/[-*_]{3,}/g, " ").replace(/\s+/g, " ").trim();   // strip stray rules
    if (!s) return null;
    if (s.length <= n) return s;
    const slice = s.slice(0, n);
    const end = Math.max(slice.lastIndexOf(". "), slice.lastIndexOf("! "), slice.lastIndexOf("? "));
    if (end > n * 0.5) return slice.slice(0, end + 1).trim();        // cut at the last full sentence
    return slice.replace(/\s+\S*$/, "").trim() + "…";                // fallback: word boundary
  };
  const bizText = clip(_section(/business|company|what.*does|overview/i), 480);
  const newsText = clip(_section(/news|catalyst|recent/i), 480);

  const chatHref = `/ai-research?ticker=${encodeURIComponent(sym)}&q=${encodeURIComponent(`Explain me the valuation and growth potential of ${sym} in simple easy to consume chunks.`)}`;

  return (
    <div className="space-y-5 max-w-2xl mx-auto">
      <div className="text-center">
        <p className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">Price vs fair-value estimate</p>
        <h2 className={cn("mt-1 text-3xl font-extrabold", up <= -15 ? "text-destructive" : up >= 15 ? "text-green-600 dark:text-green-500" : "text-primary")}>
          {neutralVerdict(result.overall_verdict)}
        </h2>
        <p className="mt-1 text-sm text-muted-foreground">
          {name} ({sym}) · {up >= 0 ? "+" : ""}{fmt(up)}% vs today's price{models.length ? ` · ${agree}/${models.length} methods agree` : ""}
        </p>
      </div>

      {/* Fair value vs price */}
      <Card>
        <div className="flex items-center justify-between text-xs text-muted-foreground mb-2">
          <span>What the numbers say it&apos;s worth</span>
          <span>Today: ₹{fmt(cmp)}</span>
        </div>
        <div className="relative h-4 rounded-full bg-secondary/40 border border-border/40">
          <div className="absolute top-0 bottom-0 rounded-full bg-primary/25 border-x border-primary" style={{ left: `${bandL}%`, width: `${bandW}%` }} />
          <div className="absolute -top-1 -bottom-1 w-0.5 bg-foreground" style={{ left: `${cmpP}%` }} />
        </div>
        <div className="mt-1.5 flex justify-between text-[11px] text-muted-foreground">
          <span>Fair: ₹{fmt(lo)}</span><span>₹{fmt(hi)}</span>
        </div>
      </Card>

      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
        <StatCard label="Today's price" value={`₹${fmt(cmp)}`} />
        <StatCard label="Looks worth" value={`₹${fmt(avg)}`} sub={`₹${fmt(lo)}–₹${fmt(hi)}`} />
        <StatCard label="Upside" value={<span className={up >= 0 ? "text-green-600 dark:text-green-500" : "text-destructive"}>{up >= 0 ? "+" : ""}{fmt(up)}%</span>} />
      </div>

      {(bizText || newsText) && (
        <Card title="The company at a glance">
          {bizText && <p className="text-sm leading-relaxed text-foreground/90">{bizText}</p>}
          {newsText && (
            <div className="mt-3">
              <p className="text-[10px] font-semibold uppercase tracking-wider text-muted-foreground mb-1">What&apos;s new</p>
              <p className="text-sm leading-relaxed text-muted-foreground">{newsText}</p>
            </div>
          )}
        </Card>
      )}

      {result.fair_value_gap?.applies && result.fair_value_gap?.new_business && (
        <Card title="Where the value comes from">
          <p className="text-sm leading-relaxed text-foreground/90 mb-4">
            {result.fair_value_gap.new_business.simple
              || `Our model values the core business at ₹${fmt(result.fair_value_gap.core_dcf)}. Its new ${result.fair_value_gap.new_business.label} business adds about ₹${fmt(result.fair_value_gap.new_business.value)} per share on top — an intrinsic value near ₹${fmt(result.fair_value_gap.fair_value)}.`}
          </p>
          <div className="flex items-stretch gap-2 text-center">
            <div className="flex-1 rounded-lg border border-border/50 bg-secondary/20 p-3">
              <p className="text-[10px] font-semibold uppercase tracking-wider text-muted-foreground">Core business</p>
              <p className="mt-1 text-lg font-bold font-mono">₹{fmt(result.fair_value_gap.core_dcf)}</p>
            </div>
            <div className="flex items-center text-muted-foreground font-bold">+</div>
            <div className="flex-1 rounded-lg border border-border/50 bg-secondary/20 p-3">
              <p className="text-[10px] font-semibold uppercase tracking-wider text-muted-foreground">{result.fair_value_gap.new_business.label}</p>
              <p className="mt-1 text-lg font-bold font-mono">₹{fmt(result.fair_value_gap.new_business.value)}</p>
            </div>
            <div className="flex items-center text-muted-foreground font-bold">=</div>
            <div className="flex-1 rounded-lg border border-primary/30 bg-primary/5 p-3">
              <p className="text-[10px] font-semibold uppercase tracking-wider text-primary">Intrinsic value</p>
              <p className="mt-1 text-lg font-bold font-mono">₹{fmt(result.fair_value_gap.fair_value)}</p>
            </div>
          </div>
          {typeof result.fair_value_gap.sentiment_pct === "number" && (
            <p className="mt-3 text-xs text-muted-foreground leading-relaxed">
              Today&apos;s price of ₹{fmt(result.fair_value_gap.current_price)} is about {result.fair_value_gap.sentiment_pct}% above this — that extra is market optimism, not something the numbers prove yet.
            </p>
          )}
        </Card>
      )}

      {(reasons.length > 0 || thesis) && (
        <Card title="Why the gap?">
          {thesis && <p className="mb-3 text-sm leading-relaxed text-foreground/90">{thesis}</p>}
          {reasons.length > 0 && (
            <ul className="space-y-2">
              {reasons.map((r, i) => (
                <li key={i} className="flex gap-2 text-sm">
                  <span className="text-primary">•</span>
                  <span><span className="font-medium">{r.title}</span>{r.detail ? ` — ${r.detail}` : ""}</span>
                </li>
              ))}
            </ul>
          )}
          {bottomLine && <p className="mt-3 border-t border-border/40 pt-3 text-sm font-medium text-foreground/90">{bottomLine}</p>}
        </Card>
      )}

      {(revCagr != null || patCagr != null || result.roe != null || result.dividend_yield != null) && (
        <Card title="Is it a good business?">
          <div className="grid sm:grid-cols-2 gap-x-8 gap-y-1.5">
            {revCagr != null && <Row label="Sales growth (3-yr)" value={<CagrCell v={revCagr} />} />}
            {patCagr != null && <Row label="Profit growth (3-yr)" value={<CagrCell v={patCagr} />} />}
            {result.roe != null && <Row label="Return on equity" value={`${fmt(result.roe)}%`} />}
            {result.dividend_yield != null && <Row label="Dividend yield" value={`${fmt(result.dividend_yield)}%`} />}
          </div>
        </Card>
      )}

      {insights.length > 0 && (
        <Card title="Financial health">
          <ul className="space-y-2">
            {insights.map((t, i) => (
              <li key={i} className="flex gap-2 text-sm text-foreground/90"><span className="text-primary">•</span><span>{t}</span></li>
            ))}
          </ul>
        </Card>
      )}

      {ptMean != null && (
        <Card title="What analysts expect">
          <p className="text-sm leading-relaxed text-foreground/90">
            <span className="font-semibold">{ptN != null ? `${ptN} analysts` : "Analysts"} expect about ₹{fmt(ptMean)} within a year</span>
            {ptUp != null ? <> — <span className={ptUp >= 0 ? "text-green-600 dark:text-green-500" : "text-destructive"}>{ptUp >= 0 ? "+" : ""}{ptUp.toFixed(0)}%</span> from today</> : null}.
            {typeof revNextG === "number" && isFinite(revNextG) ? ` They see sales about ${Math.abs(revNextG).toFixed(0)}% ${revNextG >= 0 ? "higher" : "lower"}` : ""}
            {typeof epsNextG === "number" && isFinite(epsNextG) ? `${typeof revNextG === "number" ? " and" : " They expect"} profit about ${Math.abs(epsNextG).toFixed(0)}% ${epsNextG >= 0 ? "higher" : "lower"} next year.` : (typeof revNextG === "number" ? " next year." : "")}
          </p>
        </Card>
      )}

      {impG != null && histG != null && (
        <Card title="What the market is betting on">
          <p className="text-sm leading-relaxed text-foreground/90">
            <span className="font-semibold">Today&apos;s price only makes sense if it grows about {impG.toFixed(0)}% a year.</span> {name} has actually grown ~{histG.toFixed(0)}% a year so far — {impG > histG + 2 ? "so the price is betting it speeds up, which is ambitious." : impG < histG - 2 ? "so that bar looks modest versus its track record." : "roughly in line with its past."}
          </p>
        </Card>
      )}

      {((typeof myPE === "number" && typeof secPE === "number" && secPE > 0) || (typeof myPB === "number" && typeof secPB === "number" && secPB > 0)) && (
        <Card title="Versus its peers">
          {typeof myPE === "number" && typeof secPE === "number" && secPE > 0 && (
            <p className="text-sm text-foreground/90">
              <span className="font-semibold">{myPE > secPE * 1.1 ? "Pricier than its peers." : myPE < secPE * 0.9 ? "Cheaper than its peers." : "Priced in line with peers."}</span> You pay ₹{fmt(myPE)} for every ₹1 of yearly profit; similar companies cost about ₹{fmt(secPE)}.
            </p>
          )}
          {typeof myPB === "number" && typeof secPB === "number" && secPB > 0 && (
            <p className="mt-1.5 text-sm text-foreground/90">
              It&apos;s also at <span className="font-semibold">{myPB.toFixed(1)}×</span> its book value vs about <span className="font-semibold">{fmt(secPB)}×</span> for peers{isBank ? " — the key yardstick for banks" : ""}.
            </p>
          )}
        </Card>
      )}

      <Card>
        <p className="text-sm leading-relaxed text-foreground/90">{takeaway}</p>
        <p className="mt-2 text-xs text-muted-foreground">Automated estimate, not investment advice. Models rely on assumptions that may be wrong.</p>
      </Card>

      <div className="flex flex-wrap justify-center gap-3">
        <Button asChild className="gap-2"><a href={chatHref}><Sparkles className="h-4 w-4" /> Ask Intrynsic to explain</a></Button>
        <Button variant="outline" onClick={onWhy} className="gap-2"><Calculator className="h-4 w-4" /> Why the gap?</Button>
        <Button variant="ghost" onClick={onSeeFull}>See the full analysis →</Button>
      </div>
    </div>
  );
}

// ── main ───────────────────────────────────────────────────────────────────

export function ValuationView() {
  const { isSimple, setMode } = useViewMode();
  const [ticker, setTicker] = useState("");
  const [rfr, setRfr] = useState("7.0");
  const [erp, setErp] = useState("5.0");
  const [tg, setTg] = useState("6.0");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [result, setResult] = useState<any>(null);
  const [errorMsg, setErrorMsg] = useState("");
  const [tab, setTab] = useState("overview");
  const [recents, setRecents] = useState<any[]>([]);

  const loadRecents = () =>
    fetch(`${API}/api/valuations/recent`).then((r) => r.json()).then((d) => setRecents(Array.isArray(d) ? d : [])).catch(() => {});

  // Restore the last valuation (in-session) + load the recents list on mount.
  useEffect(() => {
    // Deep-link support: /valuation?ticker=SYM auto-runs the valuation (used by
    // the global stock-actions menu). Takes precedence over the session cache.
    const urlTicker = typeof window !== "undefined"
      ? (new URLSearchParams(window.location.search).get("ticker") || "").toUpperCase().trim()
      : "";
    if (urlTicker) {
      setTicker(urlTicker);
      if (!_lastValuation || _lastValuation.ticker !== urlTicker) {
        handleRunValuation(urlTicker);
        loadRecents();
        return;
      }
    }
    if (_lastValuation && !result) {
      setResult(_lastValuation.result);
      setTicker(_lastValuation.ticker);
      setRfr(_lastValuation.rfr); setErp(_lastValuation.erp); setTg(_lastValuation.tg);
      const gs = _lastValuation.result?.gap_story;
      if (gs && Object.keys(gs).length) setGap({ loading: false, data: gs });
    }
    loadRecents();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // lazily-fetched, tab-scoped data
  const [gap, setGap] = useState<{ loading: boolean; data: any | null }>({ loading: false, data: null });
  const [forward, setForward] = useState<{ loading: boolean; data: any | null }>({ loading: false, data: null });
  const [sotp, setSotp] = useState<{ loading: boolean; data: any | null }>({ loading: false, data: null });
  const [intel, setIntel] = useState<{ loading: boolean; data: any | null }>({ loading: false, data: null });

  const handleRunValuation = async (overrideTicker?: string) => {
    const tk = (overrideTicker || ticker).toUpperCase().trim();
    if (!tk) return;
    if (overrideTicker) setTicker(tk);
    const started = Date.now();   // for minimum scan-loader display time
    setIsSubmitting(true);
    setErrorMsg("");
    setResult(null);
    setGap({ loading: false, data: null });
    setForward({ loading: false, data: null });
    setSotp({ loading: false, data: null });
    setIntel({ loading: false, data: null });
    setTab("overview");
    try {
      const res = await fetch(`${API}/api/valuation`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ticker: tk,
          use_local_db: true,
          risk_free_rate: (parseFloat(rfr) || 7) / 100,
          equity_risk_prem: (parseFloat(erp) || 5.0) / 100,
          terminal_growth: (parseFloat(tg) || 6) / 100,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || data.detail || "Failed to fetch valuation");
      // keep the scan loader on screen for at least 2s so the animation is always seen
      const elapsed = Date.now() - started;
      if (elapsed < 2000) await new Promise((r) => setTimeout(r, 2000 - elapsed));
      setResult(data);
      _lastValuation = { result: data, ticker: tk, rfr, erp, tg };   // persist across page switches
      loadRecents();
      // seed gap story if the response already carried one
      if (data.gap_story && Object.keys(data.gap_story).length) setGap({ loading: false, data: data.gap_story });
    } catch (e: any) {
      setErrorMsg(e.message || "An error occurred connecting to the server.");
    } finally {
      setIsSubmitting(false);
    }
  };

  const sym = result?.ticker || ticker.toUpperCase();

  // Lazy fetches when their tab first opens
  useEffect(() => {
    if (!result) return;
    if ((tab === "gap" || isSimple) && !gap.data && !gap.loading) {
      setGap({ loading: true, data: null });
      fetch(`${API}/api/valuation/gap-story`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ticker: sym, company_name: result.company_name || sym, sector: result.sector || "",
          numbers: { iv_avg: result.iv_avg, iv_low: result.iv_low, iv_high: result.iv_high, current_price: result.current_price, upside: result.upside },
        }),
      }).then((r) => r.json()).then((d) => setGap({ loading: false, data: d.story || {} }))
        .catch(() => setGap({ loading: false, data: { error: true } }));
    }
    if ((tab === "forward" || isSimple) && !forward.data && !forward.loading) {
      setForward({ loading: true, data: null });
      fetch(`${API}/api/in-guidance/${encodeURIComponent(sym)}`)
        .then((r) => r.json()).then((d) => setForward({ loading: false, data: d }))
        .catch(() => setForward({ loading: false, data: { error: true } }));
    }
    // Day-cached equity note (Intelligence) — Simple view summarises its business + news.
    if (isSimple && !intel.data && !intel.loading) {
      setIntel({ loading: true, data: null });
      fetch(`${API}/api/era/intelligence/${encodeURIComponent(sym)}`)
        .then((r) => r.json()).then((d) => setIntel({ loading: false, data: d }))
        .catch(() => setIntel({ loading: false, data: { error: true } }));
    }
    if (tab === "sotp" && !sotp.data && !sotp.loading) {
      setSotp({ loading: true, data: null });
      // Fetch BOTH SOTP methods (like the old site): listed-subsidiary stakes +
      // operating-segment SOTP. Render whichever are available, stacked.
      Promise.allSettled([
        fetch(`${API}/api/sotp/${encodeURIComponent(sym)}`).then((r) => r.json()),
        fetch(`${API}/api/sotp-segments/${encodeURIComponent(sym)}`).then((r) => r.json()),
      ]).then(([st, sg]: any[]) => {
        const stakes = st.status === "fulfilled" && st.value && !st.value.error
          && Array.isArray(st.value.listed_stakes) && st.value.listed_stakes.length ? st.value : null;
        const segments = sg.status === "fulfilled" && sg.value && !sg.value.error
          && Array.isArray(sg.value.segments) && sg.value.segments.length ? sg.value : null;
        setSotp({ loading: false, data: { stakes, segments } });
      }).catch(() => setSotp({ loading: false, data: { error: true } }));
    }
  }, [tab, result, sym, gap, forward, sotp, intel, isSimple]);

  const models: any[] = result?.models || [];
  const hasReverse = result?.reverse_dcf && Object.keys(result.reverse_dcf).length;
  const assumptions = result?.assumptions || {};
  const selection = result?.model_selection || {};
  const gapStory = gap.data && !gap.data.error ? gap.data : null;

  // One tab per selected model + the standard set (mirrors legacy stock_analyzer)
  const modelTabs = models.map((m, i) => ({ id: `model-${i}`, label: shortMethod(m.method), m }));
  const tabs: { id: string; label: string }[] = result ? [
    { id: "overview", label: "Overview" },
    { id: "intelligence", label: "🧠 Intelligence" },
    { id: "gap", label: "🔍 Why the gap?" },
    ...modelTabs.map((t) => ({ id: t.id, label: t.label })),
    { id: "financials", label: "Financials" },
    { id: "forward", label: "Forward & Broker" },
    { id: "sector", label: "vs Sector" },
    { id: "peers", label: "Peer Lens" },
    ...(hasReverse ? [{ id: "reverse", label: "Reverse DCF" }] : []),
    { id: "assumptions", label: "Assumptions" },
    { id: "sotp", label: "SOTP" },
  ] : [];

  return (
    <div className="space-y-5 animate-fade-in">

      {/* Controls */}
      <div className="glass-card rounded-xl p-6 flex flex-wrap gap-4 items-end">
        <div className="space-y-2 flex-1 min-w-[220px]">
          <label className="text-xs font-semibold text-muted-foreground uppercase">NSE/BSE Ticker</label>
          <SymbolSearch
            placeholder={ticker ? `${ticker} — change stock…` : "Type to search a stock…"}
            onSelect={(s) => handleRunValuation(s)}
          />
        </div>
        <div className="space-y-2 w-28">
          <label className="text-xs font-semibold text-muted-foreground uppercase">RFR (%)</label>
          <Input value={rfr} onChange={(e) => setRfr(e.target.value)} className="bg-secondary/50" type="number" />
        </div>
        <div className="space-y-2 w-28">
          <label className="text-xs font-semibold text-muted-foreground uppercase">ERP (%)</label>
          <Input value={erp} onChange={(e) => setErp(e.target.value)} className="bg-secondary/50" type="number" />
        </div>
        <div className="space-y-2 w-32">
          <label className="text-xs font-semibold text-muted-foreground uppercase">Term. Growth</label>
          <Input value={tg} onChange={(e) => setTg(e.target.value)} className="bg-secondary/50" type="number" />
        </div>
        <Button onClick={() => handleRunValuation()} disabled={!ticker || isSubmitting}
          className="bg-primary hover:bg-primary/90 text-primary-foreground font-semibold px-8">
          {isSubmitting
            ? <span className="flex items-center gap-2"><Loader2 className="h-4 w-4 animate-spin" /> Running...</span>
            : <span className="flex items-center gap-2"><TrendingUp className="h-4 w-4" /> Run Valuation</span>}
        </Button>
      </div>

      {/* Recent valuations — instant re-open (served from the shared cache) */}
      {recents.length > 0 && (
        <div className="flex flex-wrap items-center gap-2">
          <span className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-muted-foreground">
            <History className="h-3.5 w-3.5" /> Recent
          </span>
          {recents.map((r) => (
            <button
              key={r.symbol}
              onClick={() => handleRunValuation(r.symbol)}
              title={r.name || r.symbol}
              className="flex items-center gap-1.5 rounded-full border border-border/60 px-3 py-1 text-xs font-medium hover:bg-secondary/40 transition-colors"
            >
              <span className="font-semibold">{r.symbol}</span>
              {r.upside != null && (
                <span className={r.upside >= 0 ? "text-green-500" : "text-destructive"}>
                  {r.upside >= 0 ? "+" : ""}{Math.round(r.upside)}%
                </span>
              )}
            </button>
          ))}
        </div>
      )}

      {errorMsg && (
        <div className="bg-destructive/10 text-destructive border border-destructive/20 rounded-xl p-4 flex items-center gap-3">
          <AlertTriangle className="h-5 w-5 flex-shrink-0" /><p className="text-sm font-medium">{errorMsg}</p>
        </div>
      )}

      {isSubmitting && !result && (
        <div className="flex p-5 sm:p-10 justify-center">
          <ScanLoader codename={sym || "SUBJECT"} states={["LOCATING SUBJECT", "PULLING FINANCIALS", "MODELLING CASH FLOWS", "RUNNING VALUATION"]} />
        </div>
      )}

      {result && (
        <div className="space-y-6 animate-fade-in-up">
          {isSimple ? (
            <SimpleValuation
              result={result}
              gapStory={gapStory}
              forward={forward.data}
              intelNote={intel.data && !intel.data.error ? intel.data.note : ""}
              onSeeFull={() => setMode("pro")}
              onWhy={() => { setMode("pro"); setTab("gap"); }}
            />
          ) : (
          <>
          <div className={cn("rounded-xl border p-6 text-center", getVerdictColor(result.overall_verdict))}>
            <h2 className="text-2xl font-bold mb-2">{result.company_name} ({result.ticker}) — {neutralVerdict(result.overall_verdict)}</h2>
            <p className="opacity-80 text-sm">
              IV ₹{fmt(result.iv_low)} – ₹{fmt(result.iv_high)} · Avg ₹{fmt(result.iv_avg)} ·{" "}
              {result.upside >= 0 ? "+" : ""}{fmt(result.upside)}% vs fair-value est. · CMP ₹{fmt(result.current_price)} ·{" "}
              {result.company_type} · {result.sector}
            </p>
          </div>

          <Tabs value={tab} onValueChange={setTab}>
            <TabsList className="flex flex-nowrap h-auto justify-start gap-1 overflow-x-auto no-scrollbar w-full">
              {tabs.map((t) => <TabsTrigger key={t.id} value={t.id} className="text-xs sm:text-sm shrink-0 whitespace-nowrap">{t.label}</TabsTrigger>)}
            </TabsList>

            {/* OVERVIEW */}
            <TabsContent value="overview" className="space-y-6 pt-4">
              <MetricChips r={result} />

              <Card title="Intrinsic value vs current price">
                <div className="h-[320px] text-muted-foreground">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={models.map((m: any) => ({ ...m, label: shortMethod(m.method) }))} margin={{ top: 28, right: 16, left: 8, bottom: 8 }}>
                      <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="currentColor" strokeOpacity={0.18} />
                      <XAxis dataKey="label" axisLine={false} tickLine={false} tick={{ fill: "currentColor", fontSize: 12 }} interval={0} height={28} />
                      <YAxis axisLine={false} tickLine={false} tick={{ fill: "currentColor", fontSize: 12 }} width={48} />
                      <RechartsTooltip cursor={{ fill: "var(--muted)", opacity: 0.3 }}
                        contentStyle={{ backgroundColor: "var(--popover)", border: "1px solid var(--border)", borderRadius: "8px" }}
                        labelStyle={{ color: "var(--popover-foreground)" }}
                        itemStyle={{ color: "var(--popover-foreground)" }}
                        formatter={(v: number) => [`₹${v.toLocaleString()}`, "Intrinsic value"]} />
                      <ReferenceLine y={result.current_price} stroke="oklch(0.80 0.155 82)" strokeDasharray="5 4"
                        label={{ value: `CMP ₹${fmt(result.current_price)}`, position: "insideTopRight", fill: "oklch(0.80 0.155 82)", fontSize: 11, fontWeight: 600 }} />
                      <Bar dataKey="iv" radius={[6, 6, 0, 0]} maxBarSize={84}>
                        <LabelList dataKey="iv" position="top" formatter={(v: number) => `₹${Math.round(v).toLocaleString()}`}
                          style={{ fill: "currentColor", fontSize: 11, fontWeight: 600 }} />
                        {models.map((e: any, i: number) => <Cell key={i} fill={e.upside > 0 ? "oklch(0.62 0.19 160)" : "oklch(0.62 0.19 25)"} />)}
                      </Bar>
                    </BarChart>
                  </ResponsiveContainer>
                </div>
                <p className="mt-2 text-center text-xs text-muted-foreground">
                  Green bars sit above the current price (undervalued by that method); red bars sit below (overvalued). Dashed line = current market price.
                </p>
              </Card>

              <Card title="How each method sees it">
                <p className="-mt-2 mb-4 text-xs text-muted-foreground">Tap any method to see the full working.</p>
                <MethodReceipts models={models} onPick={(i) => setTab(`model-${i}`)} />
              </Card>

              {Array.isArray(result.risks) && result.risks.length > 0 && (
                <Card title="Key Risks">
                  <ul className="space-y-2 text-sm">
                    {result.risks.map((r: any, i: number) => (
                      <li key={i} className="flex gap-2"><AlertTriangle className="h-4 w-4 text-yellow-500 mt-0.5 shrink-0" /><span>{typeof r === "string" ? r : r.text || JSON.stringify(r)}</span></li>
                    ))}
                  </ul>
                </Card>
              )}

              <ValuationDisclaimer />

              <div className="flex justify-end">
                <Button variant="outline" className="gap-2" asChild>
                  <a href={`${API}/api/valuation/${encodeURIComponent(sym)}/excel`} target="_blank" rel="noopener noreferrer">
                    <Download className="h-4 w-4" /> Download Excel Report
                  </a>
                </Button>
              </div>
            </TabsContent>

            {/* WHY THE GAP — lazy */}
            <TabsContent value="gap" className="space-y-6 pt-4">
              {gap.loading ? (
                <div className="flex p-8 justify-center"><ScanLoader codename={sym} states={["RETRIEVING FILINGS", "CROSS-EXAMINING DOCS", "BUILDING THE NARRATIVE"]} /></div>
              ) : gapStory && (gapStory.thesis || (gapStory.sections || []).length) ? (
                <Card title="🔍 Why the gap? — grounded narrative">
                  {gapStory.thesis && <p className="text-sm leading-relaxed whitespace-pre-wrap mb-5">{gapStory.thesis}</p>}
                  {Array.isArray(gapStory.sections) && gapStory.sections.map((s: any, i: number) => (
                    <div key={i} className="mb-5">
                      <h4 className="font-semibold text-sm mb-1.5">{s.heading}</h4>
                      <p className="text-sm text-muted-foreground leading-relaxed whitespace-pre-wrap">{s.body}</p>
                      {Array.isArray(s.sources) && s.sources.length > 0 && (
                        <div className="flex flex-wrap gap-1.5 mt-2">
                          {s.sources.map((src: any, j: number) => <span key={j} className="text-[11px] bg-secondary/50 border border-border/40 rounded px-1.5 py-0.5">{typeof src === "string" ? src : src.title || src.doc || JSON.stringify(src)}</span>)}
                        </div>
                      )}
                    </div>
                  ))}
                  {gapStory.risks && (
                    <div className="mb-4 rounded-lg border border-yellow-500/20 bg-yellow-500/5 p-4">
                      <h4 className="font-semibold text-sm mb-1.5 text-yellow-600 dark:text-yellow-500">Risks / counterpoints</h4>
                      {Array.isArray(gapStory.risks)
                        ? <ul className="space-y-1 text-sm">{gapStory.risks.map((r: any, i: number) => <li key={i}>• {typeof r === "string" ? r : JSON.stringify(r)}</li>)}</ul>
                        : <p className="text-sm leading-relaxed whitespace-pre-wrap">{gapStory.risks}</p>}
                    </div>
                  )}
                  {gapStory.bottom_line && (
                    <div className="rounded-lg border border-primary/20 bg-primary/5 p-4">
                      <h4 className="font-semibold text-sm mb-1.5">Bottom line</h4>
                      <p className="text-sm leading-relaxed whitespace-pre-wrap">{gapStory.bottom_line}</p>
                    </div>
                  )}
                  {Array.isArray(gapStory.evidence_counts?.sample_sources) && gapStory.evidence_counts.sample_sources.length > 0 && (
                    <div className="mt-4 pt-4 border-t border-border/40">
                      <h4 className="font-semibold text-xs uppercase text-muted-foreground mb-2">Sources{gapStory.evidence_counts.chunks ? ` · ${gapStory.evidence_counts.chunks} evidence chunks` : ""}</h4>
                      <div className="flex flex-wrap gap-1.5">{gapStory.evidence_counts.sample_sources.map((s: any, i: number) => <span key={i} className="text-[11px] bg-secondary/50 border border-border/40 rounded px-1.5 py-0.5">{s}</span>)}</div>
                    </div>
                  )}
                </Card>
              ) : (
                <Card><p className="text-sm text-muted-foreground">No grounded gap narrative available for {sym} (insufficient document evidence, or IV ≈ market price).</p></Card>
              )}
              <GapReceiptCards reasons={result.gap_analysis} />
            </TabsContent>

            {/* INTRYNSIC INTELLIGENCE — day-cached equity note + RAG chat */}
            <TabsContent value="intelligence" className="pt-4">
              <EraIntelligence ticker={sym} />
            </TabsContent>

            {/* PER-MODEL deep-dive tabs */}
            {modelTabs.map((t) => (
              <TabsContent key={t.id} value={t.id} className="pt-4">
                <div className="max-h-[calc(100vh-240px)] overflow-y-auto pr-1 space-y-6">
                  <ModelCard m={t.m} a={assumptions} />
                  {result.fair_value_gap?.applies && /DCF/i.test(t.m?.method || "") && (
                    <FairValueGapBlock fvg={result.fair_value_gap} />
                  )}
                </div>
              </TabsContent>
            ))}

            {/* FINANCIALS — always present */}
            <TabsContent value="financials" className="space-y-6 pt-4">
              <Card title="Profit & Loss"><FinTable data={result.financials?.profit_loss} /></Card>
              <Card title="Balance Sheet"><FinTable data={result.financials?.balance_sheet} /></Card>
              <Card title="Cash Flow"><FinTable data={result.financials?.cash_flow} /></Card>
            </TabsContent>

            {/* FORWARD & BROKER — lazy */}
            <TabsContent value="forward" className="pt-4">
              {forward.loading ? (
                <div className="flex p-8 justify-center"><ScanLoader codename={sym} states={["PULLING ESTIMATES", "PROJECTING FORWARD", "COMPILING"]} /></div>
              ) : forward.data && !forward.data.error ? (
                <ForwardBroker d={forward.data} cmp={result.current_price} />
              ) : (
                <Card><p className="text-sm text-muted-foreground">No forward / broker data available for {sym}.</p></Card>
              )}
            </TabsContent>

            {/* VS SECTOR */}
            <TabsContent value="sector" className="pt-4"><SectorBenchmarks ticker={sym} /></TabsContent>

            {/* PEER LENS */}
            <TabsContent value="peers" className="pt-4"><PeerLens ticker={sym} /></TabsContent>

            {/* REVERSE DCF */}
            {hasReverse && (
              <TabsContent value="reverse" className="pt-4">
                <Card title="Reverse DCF — what the market is pricing in">
                  <ReverseDcfCards rd={result.reverse_dcf} />
                </Card>
              </TabsContent>
            )}

            {/* ASSUMPTIONS */}
            <TabsContent value="assumptions" className="space-y-6 pt-4">
              <AssumptionsCards a={assumptions} ctype={result.company_type} methods={assumptions.valuation_methods} />
              {selection.rationale && Object.keys(selection.rationale).length > 0 && (
                <Card title="Why these models were chosen"><KeyVals obj={selection.rationale} />
                  {Array.isArray(selection.warnings) && selection.warnings.length > 0 && <p className="text-xs text-yellow-500 mt-3">{selection.warnings.join(" · ")}</p>}
                </Card>
              )}
              {Array.isArray(selection.decision_steps) && selection.decision_steps.length > 0 && (
                <Card title="Model-selection decision tree">
                  <ol className="space-y-1.5 text-sm list-decimal list-inside text-muted-foreground">
                    {selection.decision_steps.map((s: any, i: number) => <li key={i}>{typeof s === "string" ? s : JSON.stringify(s)}</li>)}
                  </ol>
                </Card>
              )}
            </TabsContent>

            {/* SOTP — lazy */}
            <TabsContent value="sotp" className="pt-4">
              {sotp.loading ? (
                <div className="flex p-8 justify-center"><ScanLoader codename={sym} states={["MAPPING SUBSIDIARIES", "VALUING STAKES", "SUMMING THE PARTS"]} /></div>
              ) : sotp.data && (sotp.data.stakes || sotp.data.segments) ? (
                <div className="space-y-6">
                  {sotp.data.stakes && <Card><SotpStakes d={sotp.data.stakes} /></Card>}
                  {sotp.data.segments && <Card><SegmentSotp d={sotp.data.segments} /></Card>}
                </div>
              ) : (
                <Card><p className="text-sm text-muted-foreground">SOTP applies to conglomerates with listed subsidiaries or reported segments — none available for {sym}.</p></Card>
              )}
            </TabsContent>
          </Tabs>
          </>
          )}
        </div>
      )}
    </div>
  );
}
