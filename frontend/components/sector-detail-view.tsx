"use client";

import { useEffect, useState, Fragment } from "react";
import { Building2, TrendingUp, TrendingDown, BookOpen, Activity, Calendar, ChevronDown, ChevronUp, ShieldCheck, Download } from "lucide-react";
import Link from "next/link";
import { Badge } from "@/components/ui/badge";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Markdown } from "@/components/markdown";
import { cn } from "@/lib/utils";

interface SectorDetailProps {
  sectorSlug: string;
}

// Parse a synthesis blob (which stores literal "\n" escapes + "## " headers)
// into clean { heading, body } sections. Empty/unfetched sections are dropped.
function parseAnalysisSections(analysis: string): { heading: string; body: string }[] {
  const raw = (analysis || "")
    .replace(/\\r/g, " ").replace(/\\n/g, "\n").replace(/\r\n/g, "\n").trim();
  if (!raw) return [];
  const parts = raw.split(/\n\s*#{1,4}[ \t]*/);
  const out: { heading: string; body: string }[] = [];
  for (const part of parts) {
    let heading: string | null = null;
    const bodyLines: string[] = [];
    for (const ln of part.split("\n")) {
      if (heading === null) { if (ln.trim()) heading = ln.trim().replace(/^#+/, "").trim(); }
      else bodyLines.push(ln);
    }
    const body = bodyLines.join("\n").replace(/\s*\n\s*/g, " ").replace(/[ \t]{2,}/g, " ").trim();
    if (heading && body) out.push({ heading, body });
  }
  return out;
}

// Document-grounded synthesis card (ratings-agency outlook / macro research).
// Renders the analysis text, key points (grouped by india/sector when tagged),
// and a "Sources: … • N docs" footer with clickable links where available.
function MacroDocCard({
  title, subtitle, icon, data, sources, pdfHref,
}: {
  title: string; subtitle?: string; icon?: React.ReactNode;
  data: any; sources?: Record<string, { url?: string; title?: string }>;
  pdfHref?: string;
}) {
  if (!data || (!data.analysis && !(data.key_points || []).length)) return null;
  const kps: any[] = Array.isArray(data.key_points) ? data.key_points : [];
  const hasCat = kps.some((k) => k?.category);
  const groups = hasCat
    ? [{ id: "india", label: "India macro" }, { id: "sector", label: "Sector-specific" }]
        .map((g) => ({ ...g, items: kps.filter((k) => (k.category || "").toLowerCase() === g.id) }))
        .filter((g) => g.items.length)
    : [{ id: "all", label: "", items: kps }];
  const used: string[] = Array.isArray(data.sources_used) ? data.sources_used : [];
  return (
    <div className="glass-card rounded-xl p-6 border-primary/10">
      <h3 className="font-semibold mb-1 flex items-center gap-2">{icon || <BookOpen className="h-4 w-4 text-primary" />} {title}</h3>
      {subtitle && <p className="text-xs text-muted-foreground mb-3">{subtitle}</p>}
      {/* When a PDF is offered, the long analysis lives in the download (not inline).
          Otherwise render it as clean heading + paragraph sections. */}
      {data.analysis && !pdfHref && (() => {
        const secs = parseAnalysisSections(data.analysis);
        if (!secs.length) {
          return <div className="mb-4 text-sm text-muted-foreground"><Markdown>{(data.analysis || "").replace(/\\n/g, "\n")}</Markdown></div>;
        }
        return (
          <div className="mb-4 space-y-3">
            {secs.map((s, i) => (
              <div key={i}>
                <h4 className="mb-1 text-sm font-semibold text-foreground/90">{s.heading}</h4>
                <p className="text-sm leading-relaxed text-muted-foreground">{s.body.replace(/\*\*(.+?)\*\*/g, "$1")}</p>
              </div>
            ))}
          </div>
        );
      })()}
      {data.analysis && pdfHref && (
        <div className="mb-4 flex flex-col gap-3 rounded-lg border border-primary/15 bg-primary/5 p-4 sm:flex-row sm:items-center sm:justify-between">
          <p className="text-sm text-muted-foreground">
            A detailed, document-grounded macro report{data.total_docs ? ` across ${data.total_docs} sources` : ""} is available as a formatted PDF.
          </p>
          <a
            href={pdfHref}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex shrink-0 items-center justify-center gap-2 rounded-lg bg-primary px-4 py-2 text-sm font-semibold text-primary-foreground transition-opacity hover:opacity-90"
          >
            <Download className="h-4 w-4" /> Download full analysis (PDF)
          </a>
        </div>
      )}
      {groups.map((g) => (
        <div key={g.id} className="mb-3 last:mb-0">
          {g.label && <p className="text-[10px] font-semibold uppercase tracking-wider text-muted-foreground mb-1.5">{g.label}</p>}
          <ul className="space-y-1.5 text-sm">
            {g.items.map((k: any, i: number) => (
              <li key={i} className="flex gap-2">
                <span className="text-primary">•</span>
                <span className="text-foreground/90">
                  {typeof k === "string" ? k : k.point}
                  {k?.source && <span className="ml-1.5 text-[10px] uppercase tracking-wider text-muted-foreground">— {k.source}</span>}
                </span>
              </li>
            ))}
          </ul>
        </div>
      ))}
      {(used.length > 0 || data.total_docs) && (
        <div className="mt-4 pt-3 border-t border-border/40 text-xs text-muted-foreground flex flex-wrap items-center gap-x-1.5 gap-y-1">
          <span className="font-semibold">Sources:</span>
          {used.map((s, i) => {
            const link = sources?.[s]?.url;
            const comma = i < used.length - 1 ? "," : "";
            return link
              ? <a key={s} href={link} target="_blank" rel="noopener noreferrer" className="text-primary hover:underline">{s}{comma}</a>
              : <span key={s}>{s}{comma}</span>;
          })}
          {data.total_docs ? <span className="ml-1">• {data.total_docs} docs</span> : null}
          {data.analyzed_at ? <span className="ml-1 opacity-70">· {String(data.analyzed_at).slice(0, 10)}</span> : null}
        </div>
      )}
    </div>
  );
}

export function SectorDetailView({ sectorSlug }: SectorDetailProps) {
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [calFilter, setCalFilter] = useState("");
  const [cmpSel, setCmpSel] = useState<string[]>([]);
  const [cmpData, setCmpData] = useState<any>(null);
  const [cmpLoading, setCmpLoading] = useState(false);
  const [showAllCmp, setShowAllCmp] = useState(false);

  const runCompare = async (syms: string[]) => {
    setCmpLoading(true);
    try {
      const q = syms.length ? `?symbols=${encodeURIComponent(syms.join(","))}` : "";
      const res = await fetch(`/api/sector-hub/${sectorSlug}/compare${q}`);
      setCmpData(res.ok ? await res.json() : null);
    } catch { setCmpData(null); }
    finally { setCmpLoading(false); }
  };

  const toggleCmp = (sym: string) => {
    setCmpSel((prev) => {
      const next = prev.includes(sym) ? prev.filter((s) => s !== sym) : prev.length >= 5 ? prev : [...prev, sym];
      runCompare(next);
      return next;
    });
  };

  const formattedSectorName = sectorSlug
    .split("_")
    .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
    .join(" ");

  const fnum = (v: any) => (v == null || Number.isNaN(Number(v))) ? "—" : Number(v).toLocaleString(undefined, { maximumFractionDigits: 2 });
  const pct = (v: any) => (v == null || Number.isNaN(Number(v))) ? "—" : Number(v).toFixed(1) + "%";
  const x = (v: any) => (v == null || Number.isNaN(Number(v))) ? "—" : fnum(v) + "x";

  const rupee = (v: any) => (v != null ? "₹" + fnum(v) : "—");
  type CmpMetric = { k: string; label: string; fmt: (v: any) => string; better?: "high" | "low"; sig?: string };

  // The 6 headline metrics a retail investor actually reads first, each with a
  // one-line plain-English "why it matters". Shown by default.
  const CORE_METRICS: CmpMetric[] = [
    { k: "market_cap_cr", label: "Market Cap (Cr)", fmt: fnum, sig: "Overall size of the company" },
    { k: "revenue_cr", label: "Revenue (Cr)", fmt: fnum, better: "high", sig: "Annual sales — the top line" },
    { k: "pat_margin", label: "PAT Margin", fmt: pct, better: "high", sig: "Profit kept per ₹100 of sales" },
    { k: "roe", label: "ROE", fmt: pct, better: "high", sig: "Return on shareholders' money" },
    { k: "pe", label: "P/E", fmt: x, better: "low", sig: "Price paid per ₹1 of earnings" },
    { k: "div_yield", label: "Div Yield", fmt: pct, better: "high", sig: "Annual dividend vs share price" },
  ];

  // Everything else, grouped the way a statement is laid out. Revealed on expand.
  const MORE_GROUPS: { group: string; rows: CmpMetric[] }[] = [
    { group: "Profit & Loss", rows: [
      { k: "ebitda_cr", label: "EBITDA (Cr)", fmt: fnum, better: "high" },
      { k: "ebitda_margin", label: "EBITDA Margin", fmt: pct, better: "high" },
      { k: "net_profit_cr", label: "Net Profit (Cr)", fmt: fnum, better: "high" },
      { k: "eps", label: "EPS", fmt: rupee, better: "high" },
      { k: "rev_cagr_3yr", label: "Revenue CAGR (3yr)", fmt: pct, better: "high" },
    ]},
    { group: "Balance Sheet", rows: [
      { k: "equity_cr", label: "Net Worth (Cr)", fmt: fnum, better: "high" },
      { k: "debt_cr", label: "Total Debt (Cr)", fmt: fnum, better: "low" },
      { k: "de_ratio", label: "D/E", fmt: fnum, better: "low" },
      { k: "promoter_pct", label: "Promoter %", fmt: pct },
      { k: "fii_pct", label: "FII %", fmt: pct },
    ]},
    { group: "Cash Flow", rows: [
      { k: "ocf_cr", label: "Operating Cash Flow (Cr)", fmt: fnum, better: "high" },
      { k: "capex_cr", label: "Capex (Cr)", fmt: fnum },
      { k: "fcf_cr", label: "Free Cash Flow (Cr)", fmt: fnum, better: "high" },
    ]},
    { group: "Valuation & Price", rows: [
      { k: "price", label: "Price", fmt: rupee },
      { k: "pb", label: "P/B", fmt: x, better: "low" },
      { k: "ev_ebitda", label: "EV/EBITDA", fmt: x, better: "low" },
    ]},
  ];

  useEffect(() => {
    async function fetchSectorData() {
      setLoading(true);
      setError("");
      try {
        const [companiesRes, compareRes, outlookRes, macroRes, calendarRes, ratingRes, researchRes, sourcesRes] = await Promise.all([
          fetch(`/api/sector-hub/${sectorSlug}/companies`),
          fetch(`/api/sector-hub/${sectorSlug}/compare`),
          fetch(`/api/sector-hub/${sectorSlug}/outlook`),
          fetch(`/api/sector-hub/${sectorSlug}/macro`),
          fetch(`/api/sector-hub/${sectorSlug}/calendar`),
          // Document-grounded synthesis (era_docs.duckdb) — ratings agencies + macro research.
          fetch(`/api/macro/outlook?sector=${encodeURIComponent(sectorSlug)}`),
          fetch(`/api/macro/sector-analysis?sector=${encodeURIComponent(sectorSlug)}`),
          fetch(`/api/macro/source-info?sector=${encodeURIComponent(sectorSlug)}`),
        ]);

        const companies = companiesRes.ok ? await companiesRes.json() : null;
        const compare = compareRes.ok ? await compareRes.json() : null;
        const outlook = outlookRes.ok ? await outlookRes.json() : null;
        const macro = macroRes.ok ? await macroRes.json() : null;
        const calendar = calendarRes.ok ? await calendarRes.json() : null;
        const ratingOutlook = ratingRes.ok ? (await ratingRes.json())?.outlook ?? null : null;
        const macroResearch = researchRes.ok ? ((await researchRes.json())?.sectors || [])[0] ?? null : null;
        const macroSources = sourcesRes.ok ? (await sourcesRes.json())?.sources ?? null : null;

        setData({ companies, compare, outlook, macro, calendar, ratingOutlook, macroResearch, macroSources });
      } catch (err) {
        console.error("Failed to load sector data", err);
        setError("Failed to load live sector data from backend.");
      } finally {
        setLoading(false);
      }
    }
    fetchSectorData();
  }, [sectorSlug]);

  // Seed the Compare picker with the sector's default (top) companies once loaded.
  useEffect(() => {
    const syms = ((data?.compare?.companies as any[]) || []).map((c) => c.symbol).filter(Boolean).slice(0, 4);
    setCmpSel(syms);
    setCmpData(null);
  }, [data]);

  if (loading) {
    return (
      <div className="space-y-6 animate-pulse">
        <div className="h-8 w-24 bg-primary/10 rounded-md"></div>
        <div className="h-16 w-1/3 bg-primary/10 rounded-xl"></div>
        <div className="h-64 bg-primary/5 rounded-xl"></div>
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {[...Array(4)].map((_, i) => (
            <div key={i} className="h-32 bg-primary/5 rounded-xl"></div>
          ))}
        </div>
      </div>
    );
  }

  if (error || !data) {
    return (
      <div className="text-center p-12 border border-destructive/20 rounded-xl bg-destructive/5 text-destructive mt-8">
        <p>{error || "No data available."}</p>
      </div>
    );
  }

  const { companies, compare, outlook, macro, calendar, ratingOutlook, macroResearch, macroSources } = data;
  const cmpCompanies: any[] = ((cmpData?.companies as any[]) || compare?.companies || []).slice(0, 6);
  // Pool of selectable companies for the custom compare picker (the sector's companies).
  const cmpPool: { symbol: string; name?: string }[] = (companies?.companies || compare?.companies || [])
    .map((c: any) => ({ symbol: c.symbol, name: c.company_name }))
    .filter((c: any) => c.symbol);
  const macroIndicators: any[] = outlook?.macro_indicators || macro?.macro_indicators || [];

  const renderMacroOutlook = () => {
    if (!macroIndicators.length) return null;
    const arrow = (d: string) => d === "up" ? <TrendingUp className="h-3.5 w-3.5 text-emerald-500" />
      : d === "down" ? <TrendingDown className="h-3.5 w-3.5 text-rose-500" />
      : <span className="h-3.5 w-3.5 text-muted-foreground">→</span>;
    return (
      <div className="glass-card rounded-xl p-5 border-primary/10">
        <h3 className="font-semibold mb-1 flex items-center gap-2"><Activity className="h-4 w-4 text-primary" /> India Macro Outlook</h3>
        <p className="text-xs text-muted-foreground mb-4">Key macro indicators for the Indian economy</p>
        <div className="grid gap-3 grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
          {macroIndicators.map((m: any, i: number) => (
            <div key={i} className="rounded-lg border border-border/50 bg-secondary/20 p-3">
              <div className="flex items-center justify-between gap-2">
                <p className="text-[10px] uppercase tracking-wider text-muted-foreground truncate">{m.label}</p>
                {arrow(m.direction)}
              </div>
              <p className="mt-1 text-lg font-bold font-mono">
                {m.value != null ? Number(m.value).toLocaleString(undefined, { maximumFractionDigits: 2 }) : "—"}
                <span className="text-xs font-normal text-muted-foreground ml-0.5">{m.unit || ""}</span>
              </p>
              {m.period && <p className="text-[10px] text-muted-foreground mt-0.5 truncate" title={m.period}>{m.period}</p>}
            </div>
          ))}
        </div>
        {macroIndicators[0]?.source && (
          <p className="text-[10px] text-muted-foreground mt-3">Source: {macroIndicators[0].source}</p>
        )}
      </div>
    );
  };
  const aggregates = outlook?.aggregates || null;
  const upcoming: any[] = (calendar?.upcoming_events || []).filter((e: any) => {
    const q = calFilter.trim().toLowerCase();
    return !q || (e.symbol || "").toLowerCase().includes(q) || (e.company_name || "").toLowerCase().includes(q);
  });
  const historical: any[] = calendar?.historical_events || [];

  return (
    <div className="space-y-6 animate-fade-in pb-12 mt-8 border-t border-primary/10 pt-8">
      <div className="flex flex-col md:flex-row md:items-end justify-between gap-4">
        <div>
          <h1 className="text-4xl font-bold tracking-tight text-primary">{formattedSectorName}</h1>
          <p className="text-muted-foreground mt-2 flex items-center gap-2">
            <Building2 className="h-4 w-4" /> {companies?.companies?.length || 0} Companies Found
          </p>
        </div>
      </div>

      <Tabs defaultValue="overview" className="space-y-6">
        <TabsList className="bg-primary/5 p-1 rounded-xl h-auto w-full flex overflow-x-auto no-scrollbar">
          <TabsTrigger value="overview" className="rounded-lg flex-1 whitespace-nowrap">Overview</TabsTrigger>
          <TabsTrigger value="companies" className="rounded-lg flex-1 whitespace-nowrap">Top Companies</TabsTrigger>
          <TabsTrigger value="compare" className="rounded-lg flex-1 whitespace-nowrap pro-only">Compare</TabsTrigger>
          <TabsTrigger value="macro" className="rounded-lg flex-1 whitespace-nowrap pro-only">Macro Correlations</TabsTrigger>
          <TabsTrigger value="calendar" className="rounded-lg flex-1 whitespace-nowrap pro-only">Calendar</TabsTrigger>
        </TabsList>

        <TabsContent value="overview" className="space-y-6">
          {aggregates && (
            <div className="grid gap-4 grid-cols-2 lg:grid-cols-3 xl:grid-cols-6">
              {[
                { label: "Companies", value: `${aggregates.companies ?? "—"} / ${aggregates.total_companies ?? "—"}` },
                { label: "Median PAT Margin", value: pct(aggregates.median_pat_margin) },
                { label: "Median ROE", value: pct(aggregates.median_roe) },
                { label: "Median D/E", value: fnum(aggregates.median_de) },
                { label: "Rev Growth YoY", value: pct(aggregates.median_rev_growth) },
                { label: "PAT Growth YoY", value: pct(aggregates.median_np_growth) },
              ].map((s) => (
                <div key={s.label} className="glass-card rounded-xl p-4 border-primary/10 text-center">
                  <p className="text-[10px] uppercase tracking-wider text-muted-foreground">{s.label}</p>
                  <p className="mt-1 text-xl font-bold font-mono">{s.value}</p>
                </div>
              ))}
            </div>
          )}
          {outlook?.error ? (
            <div className="p-6 glass-card rounded-xl text-center text-muted-foreground">
              No AI outlook available for this sector currently.
            </div>
          ) : (
            <div className="glass-card rounded-xl p-8 relative overflow-hidden border-primary/20 shadow-lg">
              <div className="absolute top-0 left-0 w-1 h-full bg-primary" />
              <div className="flex items-center gap-2 mb-3">
                <BookOpen className="h-4 w-4 text-primary" />
                <h2 className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">AI Sector Outlook</h2>
              </div>
              {outlook?.outlook
                ? <div className="text-foreground/90 text-base leading-relaxed"><Markdown>{outlook.outlook}</Markdown></div>
                : <p className="text-muted-foreground leading-relaxed text-base">AI is currently analyzing the latest news and earnings for this sector...</p>}
            </div>
          )}
          {/* Ratings-agency outlook — CRISIL / ICRA / CARE (era_docs synthesis) */}
          <MacroDocCard
            title="Rating agency outlook"
            subtitle="Synthesised from CRISIL, ICRA & CARE Ratings research"
            icon={<ShieldCheck className="h-4 w-4 text-primary" />}
            data={ratingOutlook}
            sources={macroSources}
          />
          {renderMacroOutlook()}
        </TabsContent>

        <TabsContent value="companies" className="space-y-4">
          {companies?.score_note && (
            <div className="text-xs text-muted-foreground bg-primary/5 border border-primary/10 rounded-lg p-3">{companies.score_note}</div>
          )}
          <div className="glass-card rounded-xl overflow-hidden border-primary/10">
            <div className="p-4 bg-primary/5 font-semibold flex items-center gap-2 border-b border-primary/10">
              <Activity className="h-5 w-5 text-primary" />
              Top Companies by Composite Score
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-sm text-left">
                <thead className="text-xs text-muted-foreground bg-primary/5 uppercase">
                  <tr>
                    <th className="px-4 py-3">#</th>
                    <th className="px-4 py-3">Company</th>
                    <th className="px-4 py-3 text-right">Score</th>
                    <th className="px-4 py-3 text-right">Price</th>
                    <th className="px-4 py-3 text-right">Mkt Cap (Cr)</th>
                    <th className="px-4 py-3 text-right">ROE</th>
                    <th className="px-4 py-3 text-right">PAT</th>
                    <th className="px-4 py-3 text-right">Rev CAGR</th>
                    <th className="px-4 py-3 text-right">D/E</th>
                    <th className="px-4 py-3 text-right">P/E</th>
                    <th className="px-4 py-3 text-right">EV/EBITDA</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-primary/5">
                  {companies?.companies?.map((c: any, i: number) => (
                    <tr key={c.symbol} className="hover:bg-primary/5 transition-colors group">
                      <td className="px-4 py-3 text-muted-foreground">{i + 1}</td>
                      <td className="px-4 py-3">
                        <Link href={`/dashboard?ticker=${encodeURIComponent(c.symbol)}`} className="font-semibold text-primary hover:underline">{c.symbol}</Link>
                        <div className="text-xs text-muted-foreground truncate max-w-[180px]">{c.company_name}</div>
                      </td>
                      <td className="px-4 py-3 text-right font-mono">{fnum(c.score)}</td>
                      <td className="px-4 py-3 text-right font-mono">{c.price != null ? "₹" + fnum(c.price) : "—"}</td>
                      <td className="px-4 py-3 text-right font-mono">{fnum(c.market_cap)}</td>
                      <td className="px-4 py-3 text-right font-mono">{pct(c.roe)}</td>
                      <td className="px-4 py-3 text-right font-mono">{pct(c.pat_margin)}</td>
                      <td className="px-4 py-3 text-right font-mono">{pct(c.rev_cagr)}</td>
                      <td className="px-4 py-3 text-right font-mono">{fnum(c.de_ratio)}</td>
                      <td className="px-4 py-3 text-right font-mono">{c.pe != null ? fnum(c.pe) + "x" : "—"}</td>
                      <td className="px-4 py-3 text-right font-mono">{c.ev_ebitda != null ? fnum(c.ev_ebitda) + "x" : "—"}</td>
                    </tr>
                  ))}
                  {(!companies?.companies || companies.companies.length === 0) && (
                    <tr><td colSpan={11} className="px-6 py-8 text-center text-muted-foreground">No companies found in this sector.</td></tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </TabsContent>

        <TabsContent value="macro" className="space-y-6 pro-only">
          {/* Correlations (when there's enough price history) */}
          {macro?.macro_correlations?.correlations && Object.keys(macro.macro_correlations.correlations).length ? (
            <div className="grid gap-6 sm:grid-cols-2 lg:grid-cols-4">
              {Object.entries(macro.macro_correlations.correlations).map(([label, val]: [string, any]) => {
                const r = typeof val === "number" ? val : val?.r;
                return (
                  <div key={label} className="glass-card rounded-xl p-6 text-center border-primary/10">
                    <h4 className="text-sm font-semibold uppercase tracking-wider text-muted-foreground mb-2">{label}</h4>
                    <div className={`text-4xl font-bold ${Number(r) >= 0 ? "text-emerald-500" : "text-rose-500"}`}>
                      {typeof r === "number" ? r.toFixed(2) : "—"}
                    </div>
                    {val?.interpretation && <p className="text-xs mt-2 opacity-70">{val.interpretation}</p>}
                    {val?.n_days && <p className="text-[10px] mt-1 opacity-50">{val.n_days}-day daily returns</p>}
                  </div>
                );
              })}
            </div>
          ) : (
            <div className="p-6 glass-card rounded-xl text-center text-muted-foreground">
              Not enough historical price data to compute sector–macro correlations.
            </div>
          )}

          {/* Quick AI read of the correlations + indicators above */}
          {macro?.narration && (
            <div className="glass-card rounded-xl p-6 border-primary/10">
              <h3 className="font-semibold mb-2 flex items-center gap-2"><Activity className="h-4 w-4 text-primary" /> What this means for the sector</h3>
              <div className="text-sm text-muted-foreground"><Markdown>{macro.narration}</Markdown></div>
            </div>
          )}

          {/* Document-grounded macro research — Economic Survey / IBEF / RBI / Invest India */}
          <MacroDocCard
            title="Macro analysis — Intrynsic Research"
            subtitle="Grounded in Economic Survey, IBEF, RBI & Invest India publications"
            data={macroResearch}
            sources={macroSources}
            pdfHref={`/api/macro/sector-analysis/pdf?sector=${encodeURIComponent(sectorSlug)}`}
          />

          {/* India Macro Outlook */}
          {renderMacroOutlook()}
        </TabsContent>

        <TabsContent value="compare" className="space-y-4 pro-only">
          {/* Custom company picker — choose up to 5 companies in this sector to compare */}
          <div className="glass-card rounded-xl p-4 border-primary/10 space-y-2">
            <div className="flex items-center justify-between gap-2 flex-wrap">
              <p className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">Choose companies to compare (up to 5)</p>
              <span className="text-[11px] text-muted-foreground">{cmpSel.length}/5 selected{cmpLoading ? " · loading…" : ""}</span>
            </div>
            <div className="flex flex-wrap gap-1.5 max-h-40 overflow-y-auto">
              {cmpPool.map((c) => {
                const on = cmpSel.includes(c.symbol);
                const disabled = !on && cmpSel.length >= 5;
                return (
                  <button
                    key={c.symbol}
                    onClick={() => toggleCmp(c.symbol)}
                    disabled={disabled}
                    title={c.name || c.symbol}
                    className={cn("rounded-full px-3 py-1 text-xs font-medium border transition-colors",
                      on ? "bg-primary/20 border-primary/40 text-primary"
                        : disabled ? "border-border/40 text-muted-foreground/40 cursor-not-allowed"
                          : "border-border/60 text-muted-foreground hover:bg-primary/10 hover:text-primary")}
                  >
                    {c.symbol}
                  </button>
                );
              })}
            </div>
          </div>
          {cmpCompanies.length === 0 ? (
            <div className="p-6 glass-card rounded-xl text-center text-muted-foreground">Select companies above to compare.</div>
          ) : (() => {
            // Renders one metric row with best/worst colouring + optional significance subtitle.
            const renderRow = (m: CmpMetric) => {
              const vals = cmpCompanies.map((c) => c[m.k]).filter((v) => v != null && !Number.isNaN(Number(v))).map(Number);
              const best = m.better === "high" ? Math.max(...vals) : m.better === "low" ? Math.min(...vals) : null;
              const worst = m.better === "high" ? Math.min(...vals) : m.better === "low" ? Math.max(...vals) : null;
              return (
                <tr key={m.k} className="hover:bg-primary/5">
                  <td className="px-4 py-3 whitespace-nowrap">
                    <span className="font-medium text-muted-foreground">{m.label}</span>
                    {m.sig && <span className="block text-[11px] text-muted-foreground/70">{m.sig}</span>}
                  </td>
                  {cmpCompanies.map((c) => {
                    const v = c[m.k];
                    const n = v != null ? Number(v) : null;
                    const cls = vals.length > 1 && best != null && n === best ? "text-primary font-semibold"
                      : vals.length > 1 && worst != null && n === worst ? "text-muted-foreground" : "";
                    return <td key={c.symbol} className={"px-4 py-3 text-right font-mono " + cls}>{m.fmt(v)}</td>;
                  })}
                </tr>
              );
            };
            return (
              <div className="glass-card rounded-xl overflow-hidden border-primary/10">
                <div className="p-4 bg-primary/5 font-semibold border-b border-primary/10 text-sm text-muted-foreground">
                  Comparing {cmpCompanies.length} {cmpData ? "selected" : "top"} companies · green = best, grey = weakest per metric
                </div>
                <div className="overflow-x-auto">
                  <table className="w-full text-sm text-left">
                    <thead className="text-xs text-muted-foreground bg-primary/5 uppercase">
                      <tr>
                        <th className="px-4 py-3">Metric</th>
                        {cmpCompanies.map((c) => <th key={c.symbol} className="px-4 py-3 text-right whitespace-nowrap">{c.symbol}</th>)}
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-primary/5">
                      {CORE_METRICS.map(renderRow)}
                      {showAllCmp && MORE_GROUPS.map((grp) => (
                        <Fragment key={grp.group}>
                          <tr className="bg-primary/5">
                            <td colSpan={cmpCompanies.length + 1} className="px-4 py-2 text-[11px] font-semibold uppercase tracking-wider text-primary/80">{grp.group}</td>
                          </tr>
                          {grp.rows.map(renderRow)}
                        </Fragment>
                      ))}
                    </tbody>
                  </table>
                </div>
                <button
                  onClick={() => setShowAllCmp((s) => !s)}
                  className="w-full flex items-center justify-center gap-1.5 border-t border-primary/10 py-3 text-xs font-semibold text-primary hover:bg-primary/5 transition-colors"
                >
                  {showAllCmp
                    ? <>Show fewer metrics <ChevronUp className="h-3.5 w-3.5" /></>
                    : <>Show all metrics — P&amp;L, Balance Sheet & Cash Flow <ChevronDown className="h-3.5 w-3.5" /></>}
                </button>
              </div>
            );
          })()}
        </TabsContent>

        <TabsContent value="calendar" className="space-y-4 pro-only">
          {calendar?.earnings_cycle && (
            <div className="glass-card rounded-xl p-4 border-primary/10 flex items-center gap-2 text-sm flex-wrap">
              <Calendar className="h-4 w-4 text-primary" />
              <span>{typeof calendar.earnings_cycle === "string" ? calendar.earnings_cycle : (calendar.earnings_cycle.status || calendar.earnings_cycle.quarter || "")}</span>
              {calendar.nse_last_refresh && <span className="ml-auto text-xs text-muted-foreground">NSE updated {calendar.nse_last_refresh}{calendar.nse_stale ? " · stale" : ""}</span>}
            </div>
          )}
          <div className="glass-card rounded-xl overflow-hidden border-primary/10">
            <div className="p-4 bg-primary/5 font-semibold flex items-center justify-between gap-2 border-b border-primary/10 flex-wrap">
              <span className="flex items-center gap-2"><Calendar className="h-5 w-5 text-primary" /> Upcoming Events</span>
              <input value={calFilter} onChange={(e) => setCalFilter(e.target.value)} placeholder="Filter symbol/company…" className="rounded-lg border border-border/60 bg-card/60 px-3 py-1.5 text-xs w-48" />
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-sm text-left">
                <thead className="text-xs text-muted-foreground bg-primary/5 uppercase"><tr>
                  <th className="px-4 py-3">Date</th><th className="px-4 py-3">Symbol</th><th className="px-4 py-3">Company</th><th className="px-4 py-3">Event</th><th className="px-4 py-3">Details</th>
                </tr></thead>
                <tbody className="divide-y divide-primary/5">
                  {upcoming.map((e, i) => (
                    <tr key={i} className="hover:bg-primary/5">
                      <td className="px-4 py-3 whitespace-nowrap">{e.date}</td>
                      <td className="px-4 py-3 font-semibold text-primary">{e.symbol}</td>
                      <td className="px-4 py-3 text-muted-foreground truncate max-w-[180px]">{e.company_name}</td>
                      <td className="px-4 py-3"><Badge variant="outline" className="text-[10px] capitalize">{(e.event_type || "").replace(/_/g, " ")}</Badge></td>
                      <td className="px-4 py-3 text-muted-foreground text-xs">{e.purpose}</td>
                    </tr>
                  ))}
                  {upcoming.length === 0 && <tr><td colSpan={5} className="px-4 py-8 text-center text-muted-foreground">No upcoming events.</td></tr>}
                </tbody>
              </table>
            </div>
          </div>
          {historical.length > 0 && (
            <div className="glass-card rounded-xl overflow-hidden border-primary/10">
              <div className="p-4 bg-primary/5 font-semibold border-b border-primary/10">Historical Corporate Actions</div>
              <div className="overflow-x-auto">
                <table className="w-full text-sm text-left">
                  <thead className="text-xs text-muted-foreground bg-primary/5 uppercase"><tr>
                    <th className="px-4 py-3">Date</th><th className="px-4 py-3">Symbol</th><th className="px-4 py-3">Company</th><th className="px-4 py-3">Action</th><th className="px-4 py-3 text-right">Value</th>
                  </tr></thead>
                  <tbody className="divide-y divide-primary/5">
                    {historical.slice(0, 40).map((e: any, i: number) => (
                      <tr key={i} className="hover:bg-primary/5">
                        <td className="px-4 py-3 whitespace-nowrap">{e.date}</td>
                        <td className="px-4 py-3 font-semibold text-primary">{e.symbol}</td>
                        <td className="px-4 py-3 text-muted-foreground truncate max-w-[160px]">{e.company_name}</td>
                        <td className="px-4 py-3 text-xs">{(e.event_type || e.action || "").replace(/_/g, " ")}{e.remarks ? ` — ${e.remarks}` : ""}</td>
                        <td className="px-4 py-3 text-right font-mono">{e.value != null ? fnum(e.value) : "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </TabsContent>
      </Tabs>
    </div>
  );
}
