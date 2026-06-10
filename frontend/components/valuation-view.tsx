"use client";

import { useEffect, useState } from "react";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Tabs, TabsList, TabsTrigger, TabsContent } from "@/components/ui/tabs";
import { SectorBenchmarks } from "@/components/sector-benchmarks";
import { SymbolSearch } from "@/components/symbol-search";
import { ScanLoader } from "@/components/scan-loader";
import {
  Calculator, TrendingUp, AlertTriangle, Download, Loader2, History,
} from "lucide-react";

// Module-level cache: keeps the last valuation across route changes within the
// session, so leaving and returning to the page restores it (valuations are
// also cached server-side, so a fresh load is instant anyway).
let _lastValuation: { result: any; ticker: string; rfr: string; erp: string; tg: string } | null = null;
import {
  BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip as RechartsTooltip,
  ResponsiveContainer, ReferenceLine, Cell,
} from "recharts";

const API = process.env.NEXT_PUBLIC_API_URL || "";

// ── helpers ──────────────────────────────────────────────────────────────────

function getVerdictColor(verdict = "") {
  if (verdict.includes("UNDER")) return "bg-green-500/10 text-green-500 border-green-500/20";
  if (verdict.includes("OVER")) return "bg-destructive/10 text-destructive border-destructive/20";
  return "bg-yellow-500/10 text-yellow-500 border-yellow-500/20";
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
        <Row label="Intrinsic value / share" value={`₹${fmt(t.iv)}`} hl />
      </StepBlock>

      <StepBlock n={8} title="Verdict">
        <Row label="Intrinsic value / share" value={`₹${fmt(t.iv)}`} />
        <Row label="Current market price" value={`₹${fmt(t.px)}`} />
        <Row label="Upside / (downside)" value={
          <span className={cn(typeof t.upside === "number" && t.upside >= 0 ? "text-green-500" : "text-destructive")}>
            {typeof t.upside === "number" ? `${t.upside > 0 ? "+" : ""}${t.upside.toFixed(1)}%` : "—"}
          </span>
        } />
        <div className="pt-2">
          <span className={cn("px-2.5 py-1 rounded-full text-xs font-semibold border", getVerdictColor(verdict))}>{verdict}</span>
        </div>
      </StepBlock>
    </div>
  );
}

// Per-model deep-dive (DCF gets the full stepwise walkthrough; others render their working)
function ModelCard({ m }: { m: any }) {
  return (
    <Card>
      <div className="flex items-center justify-between mb-3 flex-wrap gap-2">
        <h3 className="text-lg font-semibold">{m.method}</h3>
        <div className="flex items-center gap-3 text-sm">
          <span className="font-mono">IV ₹{fmt(m.iv)}</span>
          <span className={cn("font-bold", m.upside >= 0 ? "text-green-500" : "text-destructive")}>{m.upside > 0 ? "+" : ""}{fmt(m.upside)}%</span>
          <span className={cn("px-2 py-1 rounded-full text-xs font-semibold border", getVerdictColor(m.verdict))}>{m.verdict}</span>
        </div>
      </div>
      {Array.isArray(m.plain) && m.plain[1] && <p className="text-sm text-muted-foreground mb-4">{m.plain[1]}</p>}
      {typeof m.narrative === "string" && m.narrative && <p className="text-sm text-muted-foreground mb-4">{m.narrative}</p>}

      {m.dcf_trace ? (
        <DcfSteps t={m.dcf_trace} projections={m.projections || []} verdict={m.verdict} />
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
        {asOf && <p className="text-xs text-muted-foreground">Promoter stakes data from NSE disclosures · As of {asOf}</p>}
      </div>

      {typeof upside === "number" && (
        <div className={cn("rounded-xl border p-5", over ? "border-destructive/30 bg-destructive/5" : "border-green-500/30 bg-green-500/5")}>
          <div className="flex items-start justify-between flex-wrap gap-2">
            <div>
              <p className={cn("text-xs font-bold uppercase tracking-wider", over ? "text-destructive" : "text-green-600")}>SOTP Verdict</p>
              <p className={cn("text-xl font-extrabold", over ? "text-destructive" : "text-green-600")}>{over ? "Overvalued" : "Undervalued"}</p>
            </div>
            <div className="flex gap-1.5 text-xs items-center">
              <span className="text-muted-foreground">Methods averaged:</span>
              {typeof fairPb === "number" && <span className="px-2 py-1 rounded-full border border-border/50 bg-card/60">Peer P/B ₹{fmt(fairPb)}</span>}
              {typeof fairPe === "number" && <span className="px-2 py-1 rounded-full border border-border/50 bg-card/60">Peer P/E ₹{fmt(fairPe)}</span>}
            </div>
          </div>
          <div className="mt-3 grid grid-cols-3 gap-4">
            <div><p className="text-[10px] uppercase text-muted-foreground">SOTP Intrinsic Value</p><p className="text-lg font-bold font-mono">₹{fmt(iv)}/share</p></div>
            <div><p className="text-[10px] uppercase text-muted-foreground">Current Price</p><p className="text-lg font-bold font-mono">₹{fmt(px)}/share</p></div>
            <div><p className="text-[10px] uppercase text-muted-foreground">Upside / (Downside)</p><p className={cn("text-lg font-bold font-mono", over ? "text-destructive" : "text-green-600")}>{upside > 0 ? "+" : ""}{upside.toFixed(1)}%</p></div>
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
          <p className={cn("text-xl font-extrabold", good ? "text-green-600" : "text-destructive")}>{v.verdict}</p>
          <div className="mt-3 grid grid-cols-2 md:grid-cols-4 gap-4">
            <div><p className="text-[10px] uppercase text-muted-foreground">Segment SOTP Intrinsic Value</p><p className="text-lg font-bold font-mono">₹{fmt(v.iv_per_share)}/share</p></div>
            <div><p className="text-[10px] uppercase text-muted-foreground">Current Price</p><p className="text-lg font-bold font-mono">₹{fmt(v.current_price)}/share</p></div>
            <div><p className="text-[10px] uppercase text-muted-foreground">Upside / (Downside)</p><p className={cn("text-lg font-bold font-mono", good ? "text-green-600" : "text-destructive")}>{typeof up === "number" ? `${up > 0 ? "+" : ""}${up.toFixed(1)}%` : "—"}</p></div>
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

// ── main ───────────────────────────────────────────────────────────────────

export function ValuationView() {
  const [ticker, setTicker] = useState("");
  const [rfr, setRfr] = useState("7.0");
  const [erp, setErp] = useState("5.5");
  const [tg, setTg] = useState("5.0");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [result, setResult] = useState<any>(null);
  const [errorMsg, setErrorMsg] = useState("");
  const [tab, setTab] = useState("overview");
  const [recents, setRecents] = useState<any[]>([]);

  const loadRecents = () =>
    fetch(`${API}/api/valuations/recent`).then((r) => r.json()).then((d) => setRecents(Array.isArray(d) ? d : [])).catch(() => {});

  // Restore the last valuation (in-session) + load the recents list on mount.
  useEffect(() => {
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
    setTab("overview");
    try {
      const res = await fetch(`${API}/api/valuation`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ticker: tk,
          use_local_db: true,
          risk_free_rate: (parseFloat(rfr) || 7) / 100,
          equity_risk_prem: (parseFloat(erp) || 5.5) / 100,
          terminal_growth: (parseFloat(tg) || 5) / 100,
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
    if (tab === "gap" && !gap.data && !gap.loading) {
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
    if (tab === "forward" && !forward.data && !forward.loading) {
      setForward({ loading: true, data: null });
      fetch(`${API}/api/in-guidance/${encodeURIComponent(sym)}`)
        .then((r) => r.json()).then((d) => setForward({ loading: false, data: d }))
        .catch(() => setForward({ loading: false, data: { error: true } }));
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
  }, [tab, result, sym, gap, forward, sotp]);

  const models: any[] = result?.models || [];
  const hasReverse = result?.reverse_dcf && Object.keys(result.reverse_dcf).length;
  const assumptions = result?.assumptions || {};
  const selection = result?.model_selection || {};
  const gapStory = gap.data && !gap.data.error ? gap.data : null;

  // One tab per selected model + the standard set (mirrors legacy stock_analyzer)
  const modelTabs = models.map((m, i) => ({ id: `model-${i}`, label: shortMethod(m.method), m }));
  const tabs: { id: string; label: string }[] = result ? [
    { id: "overview", label: "Overview" },
    { id: "gap", label: "🔍 Why the gap?" },
    ...modelTabs.map((t) => ({ id: t.id, label: t.label })),
    { id: "financials", label: "Financials" },
    { id: "forward", label: "Forward & Broker" },
    { id: "sector", label: "vs Sector" },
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
        <div className="flex p-10 justify-center">
          <ScanLoader codename={sym || "SUBJECT"} states={["LOCATING SUBJECT", "PULLING FINANCIALS", "MODELLING CASH FLOWS", "RUNNING VALUATION"]} />
        </div>
      )}

      {result && (
        <div className="space-y-6 animate-fade-in-up">
          <div className={cn("rounded-xl border p-6 text-center", getVerdictColor(result.overall_verdict))}>
            <h2 className="text-2xl font-bold mb-2">{result.overall_verdict} — {result.company_name} ({result.ticker})</h2>
            <p className="opacity-80 text-sm">
              IV ₹{fmt(result.iv_low)} – ₹{fmt(result.iv_high)} · Avg ₹{fmt(result.iv_avg)} ·{" "}
              {result.upside >= 0 ? "+" : ""}{fmt(result.upside)}% upside · CMP ₹{fmt(result.current_price)} ·{" "}
              {result.company_type} · {result.sector}
            </p>
          </div>

          <Tabs value={tab} onValueChange={setTab}>
            <TabsList className="flex flex-nowrap h-auto justify-start gap-1 overflow-x-auto no-scrollbar w-full">
              {tabs.map((t) => <TabsTrigger key={t.id} value={t.id} className="text-xs sm:text-sm shrink-0 whitespace-nowrap">{t.label}</TabsTrigger>)}
            </TabsList>

            {/* OVERVIEW */}
            <TabsContent value="overview" className="space-y-6 pt-4">
              <div className="grid lg:grid-cols-2 gap-6">
                <Card title="Intrinsic Value vs Current Price">
                  <div className="h-[300px]">
                    <ResponsiveContainer width="100%" height="100%">
                      <BarChart data={models} margin={{ top: 20, right: 20, left: 10, bottom: 5 }}>
                        <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="var(--border)" />
                        <XAxis dataKey="method" axisLine={false} tickLine={false} tick={{ fill: "var(--muted-foreground)", fontSize: 11 }} interval={0} angle={-20} textAnchor="end" height={60} />
                        <YAxis axisLine={false} tickLine={false} tick={{ fill: "var(--muted-foreground)", fontSize: 12 }} />
                        <RechartsTooltip cursor={{ fill: "var(--muted)", opacity: 0.4 }}
                          contentStyle={{ backgroundColor: "var(--popover)", border: "1px solid var(--border)", borderRadius: "8px" }}
                          formatter={(v: number) => [`₹${v.toLocaleString()}`, "Intrinsic Value"]} />
                        <ReferenceLine y={result.current_price} stroke="oklch(0.80 0.155 82)" strokeDasharray="3 3" />
                        <Bar dataKey="iv" radius={[4, 4, 0, 0]}>
                          {models.map((e: any, i: number) => <Cell key={i} fill={e.upside > 0 ? "oklch(0.62 0.19 160)" : "oklch(0.62 0.19 25)"} />)}
                        </Bar>
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                </Card>
                <Card title="Valuation Models">
                  <div className="overflow-x-auto">
                    <table className="w-full text-sm text-left">
                      <thead className="text-xs text-muted-foreground uppercase border-b border-border/50">
                        <tr><th className="px-3 py-2">Model</th><th className="px-3 py-2">IV</th><th className="px-3 py-2">Upside</th><th className="px-3 py-2">Verdict</th></tr>
                      </thead>
                      <tbody>
                        {models.map((m: any, i: number) => (
                          <tr key={i} className="border-b border-border/40 hover:bg-secondary/20 cursor-pointer" onClick={() => setTab(`model-${i}`)}>
                            <td className="px-3 py-3 font-medium">{m.method}</td>
                            <td className="px-3 py-3 font-mono">₹{fmt(m.iv)}</td>
                            <td className={cn("px-3 py-3 font-bold", m.upside >= 0 ? "text-green-500" : "text-destructive")}>{m.upside > 0 ? "+" : ""}{fmt(m.upside)}%</td>
                            <td className="px-3 py-3"><span className={cn("px-2 py-1 rounded-full text-xs font-semibold border", getVerdictColor(m.verdict))}>{m.verdict}</span></td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </Card>
              </div>
              {Array.isArray(result.risks) && result.risks.length > 0 && (
                <Card title="Key Risks">
                  <ul className="space-y-2 text-sm">
                    {result.risks.map((r: any, i: number) => (
                      <li key={i} className="flex gap-2"><AlertTriangle className="h-4 w-4 text-yellow-500 mt-0.5 shrink-0" /><span>{typeof r === "string" ? r : r.text || JSON.stringify(r)}</span></li>
                    ))}
                  </ul>
                </Card>
              )}
              <div className="flex justify-end">
                <Button variant="outline" className="gap-2" asChild>
                  <a href={`${API}/api/valuation/${encodeURIComponent(sym)}/excel`} target="_blank" rel="noopener noreferrer">
                    <Download className="h-4 w-4" /> Download Excel Report
                  </a>
                </Button>
              </div>
            </TabsContent>

            {/* WHY THE GAP — lazy */}
            <TabsContent value="gap" className="pt-4">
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
            </TabsContent>

            {/* PER-MODEL deep-dive tabs */}
            {modelTabs.map((t) => (
              <TabsContent key={t.id} value={t.id} className="pt-4">
                <div className="max-h-[calc(100vh-240px)] overflow-y-auto pr-1">
                  <ModelCard m={t.m} />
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
                <div className="space-y-6">
                  {forward.data.price_targets && <Card title="Broker price targets"><KeyVals obj={forward.data.price_targets} /></Card>}
                  {forward.data.analyst_estimates && <Card title="Analyst estimates"><KeyVals obj={forward.data.analyst_estimates} /></Card>}
                  {(forward.data.narrative || forward.data.outlook || forward.data.guidance) && (
                    <Card title="Forward outlook"><p className="text-sm leading-relaxed whitespace-pre-wrap">{forward.data.narrative || forward.data.outlook || forward.data.guidance}</p></Card>
                  )}
                  {!forward.data.price_targets && !forward.data.analyst_estimates && !forward.data.narrative && <KeyVals obj={forward.data} />}
                </div>
              ) : (
                <Card><p className="text-sm text-muted-foreground">No forward / broker data available for {sym}.</p></Card>
              )}
            </TabsContent>

            {/* VS SECTOR */}
            <TabsContent value="sector" className="pt-4"><SectorBenchmarks ticker={sym} /></TabsContent>

            {/* REVERSE DCF */}
            {hasReverse && (
              <TabsContent value="reverse" className="pt-4">
                <Card title="Reverse DCF — what the market is pricing in"><KeyVals obj={result.reverse_dcf} /></Card>
              </TabsContent>
            )}

            {/* ASSUMPTIONS */}
            <TabsContent value="assumptions" className="space-y-6 pt-4">
              <Card title="Valuation assumptions"><KeyVals obj={assumptions} /></Card>
              {assumptions.sector_multiples && Object.keys(assumptions.sector_multiples).length > 0 && (
                <Card title="Sector multiples"><KeyVals obj={assumptions.sector_multiples} /></Card>
              )}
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
        </div>
      )}
    </div>
  );
}
