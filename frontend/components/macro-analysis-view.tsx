"use client";

import { useEffect, useMemo, useState } from "react";
import { cn } from "@/lib/utils";
import { Tabs, TabsList, TabsTrigger, TabsContent } from "@/components/ui/tabs";
import {
  LineChart, Line, BarChart, Bar, XAxis, YAxis, CartesianGrid,
  Tooltip as RTooltip, ResponsiveContainer, Cell, Legend,
} from "recharts";
import { Loader2, TrendingUp, Sparkles, AlertTriangle, LineChart as LineIcon, FlaskConical } from "lucide-react";
import { SymbolSearch } from "@/components/symbol-search";

const API = process.env.NEXT_PUBLIC_API_URL || "";

// ── Metric catalogue (matches macro_data) ─────────────────────────────────────
const METRIC_GROUPS: { group: string; items: { key: string; label: string }[] }[] = [
  { group: "Markets", items: [
    { key: "nifty50", label: "Nifty 50" }, { key: "bse_sensex", label: "Sensex" },
    { key: "india_vix", label: "India VIX" }, { key: "usd_inr", label: "USD/INR" },
  ]},
  { group: "Commodities", items: [
    { key: "brent_crude_usd", label: "Brent" }, { key: "wti_crude_usd", label: "WTI" },
    { key: "gold_usd", label: "Gold (USD)" }, { key: "gold_inr", label: "Gold (INR)" },
  ]},
  { group: "India Macro", items: [
    { key: "india_cpi_yoy", label: "CPI YoY" }, { key: "india_gdp_growth_pct", label: "GDP Growth" },
    { key: "india_repo_rate_pct", label: "Repo Rate" }, { key: "india_wpi_proxy_pct", label: "WPI" },
  ]},
  { group: "US / Global", items: [
    { key: "us_fed_rate_pct", label: "Fed Rate" }, { key: "us_cpi_yoy", label: "US CPI" },
    { key: "us_gdp_growth_pct", label: "US GDP" }, { key: "us_unemployment_pct", label: "US Unemp." },
  ]},
];
const LABELS: Record<string, string> = Object.fromEntries(
  METRIC_GROUPS.flatMap((g) => g.items.map((i) => [i.key, i.label]))
);
const COLORS = ["#22c55e", "#3b82f6", "#f59e0b", "#ec4899", "#8b5cf6", "#14b8a6", "#ef4444", "#06b6d4", "#a3a3a3", "#eab308"];
const RANGES = [{ label: "1Y", y: 1 }, { label: "3Y", y: 3 }, { label: "5Y", y: 5 }, { label: "10Y", y: 10 }, { label: "MAX", y: 50 }];

const INDICATOR_METRICS = [
  { key: "nifty50", name: "Nifty 50" }, { key: "bse_sensex", name: "Sensex" },
  { key: "india_repo_rate_pct", name: "Repo Rate", suffix: "%" }, { key: "usd_inr", name: "USD/INR" },
  { key: "india_cpi_yoy", name: "CPI Inflation", suffix: "%" }, { key: "india_gdp_growth_pct", name: "GDP Growth", suffix: "%" },
];

const SCENARIO_TARGETS = [
  { key: "nifty50", label: "Nifty 50" }, { key: "bse_sensex", label: "Sensex" },
  { key: "usd_inr", label: "USD/INR" }, { key: "gold_inr", label: "Gold (INR)" },
  { key: "brent_crude_usd", label: "Brent" }, { key: "india_repo_rate_pct", label: "Repo Rate" },
  { key: "india_cpi_yoy", label: "India CPI" },
];
const COND_OPTIONS = METRIC_GROUPS.flatMap((g) => g.items);

function fromDate(years: number): string {
  const d = new Date();
  d.setFullYear(d.getFullYear() - years);
  return d.toISOString().slice(0, 10);
}
const fnum = (v: any, d = 2) => (v == null || Number.isNaN(Number(v))) ? "—" : Number(v).toLocaleString(undefined, { maximumFractionDigits: d });

export function MacroAnalysisView() {
  const [tab, setTab] = useState("explorer");

  const [ind, setInd] = useState<Record<string, { date: string; value: number }[]>>({});

  // Default to just Nifty 50 (+ the dashboard stock, prefilled below). The user
  // adds any other macro series themselves rather than us preselecting on their behalf.
  const [selected, setSelected] = useState<string[]>(["nifty50"]);
  const [range, setRange] = useState(5);
  const [normalize, setNormalize] = useState(true);
  const [explorer, setExplorer] = useState<Record<string, { date: string; value: number }[]>>({});
  const [explLoading, setExplLoading] = useState(true);

  // Stock overlays — any company's price can be added to the comparison chart.
  const [stockSel, setStockSel] = useState<string[]>([]);
  const [stockSeries, setStockSeries] = useState<Record<string, { date: string; value: number }[]>>({});

  // Prefill with the stock currently selected on the dashboard (if any).
  useEffect(() => {
    try {
      const last = localStorage.getItem("era_last_ticker");
      if (last) setStockSel([last]);
    } catch { /* ignore */ }
  }, []);

  const [target, setTarget] = useState("nifty50");
  const [conds, setConds] = useState<{ metric: string; level: string }[]>([{ metric: "india_repo_rate_pct", level: "high" }]);
  const [scenario, setScenario] = useState<any>(null);
  const [scenLoading, setScenLoading] = useState(false);
  const [surprise, setSurprise] = useState<any>(null);
  const [surpLoading, setSurpLoading] = useState(false);

  useEffect(() => {
    const keys = INDICATOR_METRICS.map((m) => m.key).join(",");
    fetch(`${API}/api/macro?metrics=${keys}`).then((r) => r.json())
      .then((d) => setInd(d.metrics || {})).catch(() => setInd({}));
  }, []);

  useEffect(() => {
    if (!selected.length) { setExplorer({}); setExplLoading(false); return; }
    setExplLoading(true);
    fetch(`${API}/api/macro?metrics=${selected.join(",")}&from_date=${fromDate(range)}`)
      .then((r) => r.json()).then((d) => setExplorer(d.metrics || {}))
      .catch(() => setExplorer({}))
      .finally(() => setExplLoading(false));
  }, [selected, range]);

  // Fetch price history for any overlaid stocks, windowed to the selected range.
  useEffect(() => {
    if (!stockSel.length) { setStockSeries({}); return; }
    let alive = true;
    const from = fromDate(range);
    Promise.all(stockSel.map(async (sym) => {
      try {
        const r = await fetch(`${API}/api/stock/${encodeURIComponent(sym)}`);
        const d = await r.json();
        if (!d?.success || !Array.isArray(d.dates)) return [sym, []] as const;
        const out: { date: string; value: number }[] = [];
        for (let i = 0; i < d.dates.length; i++) {
          const date = d.dates[i];
          if (date < from) continue;
          const px = d.adjclose && d.adjclose[i] != null ? d.adjclose[i] : (d.close ? d.close[i] : null);
          if (px != null) out.push({ date, value: Number(px) });
        }
        return [sym, out] as const;
      } catch { return [sym, []] as const; }
    })).then((entries) => { if (alive) setStockSeries(Object.fromEntries(entries)); });
    return () => { alive = false; };
  }, [stockSel, range]);

  const chartData = useMemo(() => {
    const byDate: Record<string, any> = {};
    const addSeries = (key: string, pts: { date: string; value: number }[]) => {
      const v0 = normalize && pts.length ? pts[0].value : 1;
      for (const p of pts) {
        (byDate[p.date] ||= { date: p.date })[key] =
          normalize ? (v0 ? (p.value / v0) * 100 : null) : p.value;
      }
    };
    for (const key of selected) addSeries(key, explorer[key] || []);
    for (const sym of stockSel) addSeries(`STOCK:${sym}`, stockSeries[sym] || []);
    return Object.values(byDate).sort((a: any, b: any) => a.date.localeCompare(b.date));
  }, [explorer, selected, normalize, stockSel, stockSeries]);

  // All rendered series keys (macro metrics + stock overlays) + a label resolver.
  const allKeys = useMemo(
    () => [...selected, ...stockSel.map((s) => `STOCK:${s}`)],
    [selected, stockSel],
  );
  const keyLabel = (k: string) => (k.startsWith("STOCK:") ? k.slice(6) : (LABELS[k] || k));

  const toggleMetric = (k: string) =>
    setSelected((s) => s.includes(k) ? s.filter((x) => x !== k) : s.length >= 10 ? s : [...s, k]);

  async function analyze() {
    setScenLoading(true); setScenario(null);
    try {
      const c = conds.filter((x) => x.metric && x.level).map((x) => `${x.metric}:${x.level}`).join(",");
      const res = await fetch(`${API}/api/macro/scenario?target=${target}&conditions=${encodeURIComponent(c)}&from_date=2007-01-01`);
      setScenario(await res.json());
    } catch { setScenario({ error: "Scenario analysis failed." }); }
    finally { setScenLoading(false); }
  }

  async function runSurprise() {
    setSurpLoading(true); setSurprise(null);
    try {
      const res = await fetch(`${API}/api/macro/surprise?target=${target}&from_date=2007-01-01`);
      setSurprise(await res.json());
    } catch { setSurprise({ error: "Surprise analysis failed." }); }
    finally { setSurpLoading(false); }
  }

  const indCards = INDICATOR_METRICS.map((m) => {
    const pts = ind[m.key] || [];
    const latest = pts.length ? pts[pts.length - 1].value : null;
    const prev = pts.length > 1 ? pts[pts.length - 2].value : null;
    const chg = latest != null && prev != null && prev !== 0 ? ((latest - prev) / Math.abs(prev)) * 100 : null;
    return { ...m, latest, chg };
  });

  return (
    <div className="space-y-6 animate-fade-in">
      <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-4">
        {indCards.map((c) => (
          <div key={c.key} className="glass-card rounded-xl p-4">
            <p className="text-[10px] uppercase tracking-wider text-muted-foreground">{c.name}</p>
            <p className="mt-1 text-xl font-bold font-mono">{c.latest != null ? fnum(c.latest) + (c.suffix || "") : "—"}</p>
            {c.chg != null && <p className={cn("text-xs font-mono", c.chg >= 0 ? "text-green-500" : "text-destructive")}>{c.chg >= 0 ? "+" : ""}{c.chg.toFixed(2)}%</p>}
          </div>
        ))}
      </div>

      <Tabs value={tab} onValueChange={setTab}>
        <TabsList>
          <TabsTrigger value="explorer" className="gap-1.5"><LineIcon className="h-4 w-4" /> Chart Explorer</TabsTrigger>
          <TabsTrigger value="scenario" className="gap-1.5 pro-only"><FlaskConical className="h-4 w-4" /> Scenario</TabsTrigger>
        </TabsList>

        <TabsContent value="explorer" className="space-y-4 pt-4">
          <div className="glass-card rounded-xl p-4 space-y-3">
            <div className="flex flex-wrap gap-x-6 gap-y-2 pro-only">
              {METRIC_GROUPS.map((g) => (
                <div key={g.group} className="space-y-1.5">
                  <p className="text-[10px] uppercase tracking-wider text-muted-foreground">{g.group}</p>
                  <div className="flex flex-wrap gap-1.5">
                    {g.items.map((m) => (
                      <button key={m.key} onClick={() => toggleMetric(m.key)}
                        className={cn("rounded-full border px-2.5 py-1 text-xs font-medium transition-colors",
                          selected.includes(m.key) ? "border-primary/40 bg-primary/10 text-primary" : "border-border/60 text-muted-foreground hover:bg-secondary/40")}>
                        {m.label}
                      </button>
                    ))}
                  </div>
                </div>
              ))}
            </div>

            {/* Stock overlays — current dashboard stock is prefilled; add any company */}
            <div className="space-y-1.5 pt-2 border-t border-border/40">
              <p className="text-[10px] uppercase tracking-wider text-muted-foreground">Stocks &mdash; overlay any company&rsquo;s price</p>
              <div className="flex flex-wrap items-center gap-2">
                {stockSel.map((s) => (
                  <span key={s} className="inline-flex items-center gap-1 rounded-full border border-primary/40 bg-primary/10 px-2.5 py-1 text-xs font-medium text-primary">
                    {s}
                    <button onClick={() => setStockSel((xs) => xs.filter((x) => x !== s))} className="leading-none hover:text-destructive" aria-label={`Remove ${s}`}>✕</button>
                  </span>
                ))}
                <div className="w-56">
                  <SymbolSearch
                    placeholder="Add a stock…"
                    onSelect={(sym) => setStockSel((xs) => (xs.includes(sym) ? xs : [...xs, sym]))}
                    inputClassName="h-8 text-xs"
                  />
                </div>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-3 pt-2 border-t border-border/40">
              <div className="flex gap-1">
                {RANGES.map((r) => (
                  <button key={r.label} onClick={() => setRange(r.y)}
                    className={cn("rounded-md px-2.5 py-1 text-xs font-semibold", range === r.y ? "bg-primary text-primary-foreground" : "bg-secondary/40 text-muted-foreground hover:bg-secondary")}>
                    {r.label}
                  </button>
                ))}
              </div>
              <label className="flex items-center gap-1.5 text-xs text-muted-foreground cursor-pointer ml-2">
                <input type="checkbox" checked={normalize} onChange={(e) => setNormalize(e.target.checked)} /> Normalize (index to 100)
              </label>
              <span className="text-[11px] text-muted-foreground ml-auto">{selected.length}/10 selected</span>
            </div>
          </div>

          <div className="glass-card rounded-xl p-4">
            <div className="h-[420px]">
              {explLoading ? (
                <div className="flex h-full items-center justify-center text-muted-foreground gap-2"><Loader2 className="h-5 w-5 animate-spin" /> Loading…</div>
              ) : chartData.length === 0 ? (
                <div className="flex h-full items-center justify-center text-muted-foreground">Select at least one metric.</div>
              ) : (
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={chartData} margin={{ top: 10, right: 20, left: 0, bottom: 0 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
                    <XAxis dataKey="date" minTickGap={50} axisLine={false} tickLine={false} tick={{ fill: "var(--muted-foreground)", fontSize: 10 }} />
                    <YAxis axisLine={false} tickLine={false} tick={{ fill: "var(--muted-foreground)", fontSize: 10 }} width={48} />
                    <RTooltip contentStyle={{ backgroundColor: "var(--popover)", border: "1px solid var(--border)", borderRadius: "8px", fontSize: 12 }}
                      formatter={(v: number, name: string) => [fnum(v), keyLabel(name)]} />
                    <Legend formatter={(v) => keyLabel(v as string)} wrapperStyle={{ fontSize: 11 }} />
                    {allKeys.map((k, i) => (
                      <Line key={k} type="monotone" dataKey={k} stroke={COLORS[i % COLORS.length]} dot={false} strokeWidth={1.8} connectNulls />
                    ))}
                  </LineChart>
                </ResponsiveContainer>
              )}
            </div>
            {normalize && <p className="text-[11px] text-muted-foreground mt-2">All series indexed to 100 at the start of the window — compares % moves regardless of scale.</p>}
          </div>
        </TabsContent>

        <TabsContent value="scenario" className="space-y-4 pt-4 pro-only">
          <div className="glass-card rounded-xl p-5 space-y-4">
            <div className="flex flex-wrap items-end gap-4">
              <div className="space-y-1">
                <label className="text-[10px] uppercase tracking-wider text-muted-foreground">Target</label>
                <select value={target} onChange={(e) => setTarget(e.target.value)} className="block rounded-lg border border-border/60 bg-card/60 px-3 py-2 text-sm">
                  {SCENARIO_TARGETS.map((t) => <option key={t.key} value={t.key}>{t.label}</option>)}
                </select>
              </div>
              <p className="text-sm text-muted-foreground pb-2">when, in the same month…</p>
            </div>
            <div className="space-y-2">
              {conds.map((c, i) => (
                <div key={i} className="flex items-center gap-2 flex-wrap">
                  <select value={c.metric} onChange={(e) => setConds((cs) => cs.map((x, j) => j === i ? { ...x, metric: e.target.value } : x))}
                    className="rounded-lg border border-border/60 bg-card/60 px-3 py-2 text-sm flex-1 min-w-[160px]">
                    {COND_OPTIONS.map((o) => <option key={o.key} value={o.key}>{o.label}</option>)}
                  </select>
                  <span className="text-xs text-muted-foreground">is in its</span>
                  <select value={c.level} onChange={(e) => setConds((cs) => cs.map((x, j) => j === i ? { ...x, level: e.target.value } : x))}
                    className="rounded-lg border border-border/60 bg-card/60 px-3 py-2 text-sm">
                    <option value="high">High</option><option value="mid">Mid</option><option value="low">Low</option>
                  </select>
                  <span className="text-xs text-muted-foreground">tercile</span>
                  {conds.length > 1 && <button onClick={() => setConds((cs) => cs.filter((_, j) => j !== i))} className="text-muted-foreground hover:text-destructive text-sm">✕</button>}
                </div>
              ))}
              {conds.length < 4 && <button onClick={() => setConds((cs) => [...cs, { metric: "usd_inr", level: "high" }])} className="text-xs font-semibold text-primary hover:underline">+ Add condition</button>}
            </div>
            <div className="flex gap-2 flex-wrap">
              <button onClick={analyze} disabled={scenLoading} className="rounded-lg bg-primary px-5 py-2 text-sm font-semibold text-primary-foreground disabled:opacity-50 flex items-center gap-2">
                {scenLoading ? <Loader2 className="h-4 w-4 animate-spin" /> : <FlaskConical className="h-4 w-4" />} Analyze
              </button>
              <button onClick={runSurprise} disabled={surpLoading} className="rounded-lg border border-border/60 px-5 py-2 text-sm font-semibold hover:bg-secondary/40 disabled:opacity-50 flex items-center gap-2">
                {surpLoading ? <Loader2 className="h-4 w-4 animate-spin" /> : <Sparkles className="h-4 w-4" />} Surprise Me
              </button>
            </div>
          </div>

          {scenario && (scenario.error ? (
            <div className="glass-card rounded-xl p-4 text-sm text-destructive flex items-center gap-2"><AlertTriangle className="h-4 w-4" />{scenario.error}</div>
          ) : (
            <div className="space-y-4">
              <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
                <Stat label="Matching months" value={`${scenario.stats?.n_matching ?? "—"} / ${scenario.stats?.n_total ?? "—"}`} sub={scenario.stats?.pct_matching != null ? `${scenario.stats.pct_matching}% of months` : ""} />
                <Stat label="Avg return (scenario)" value={scenario.stats?.avg_return_matching != null ? `${scenario.stats.avg_return_matching}%` : "—"} good={scenario.stats?.avg_return_matching} />
                <Stat label="Avg return (all)" value={scenario.stats?.avg_return_all != null ? `${scenario.stats.avg_return_all}%` : "—"} />
                <Stat label="% positive months" value={scenario.stats?.pct_positive_matching != null ? `${scenario.stats.pct_positive_matching}%` : scenario.stats?.pct_positive != null ? `${scenario.stats.pct_positive}%` : "—"} />
              </div>
              {Array.isArray(scenario.timeline) && scenario.timeline.length > 0 && (
                <div className="glass-card rounded-xl p-4">
                  <p className="text-sm font-medium mb-3">Monthly returns — <span className="text-green-500">green = scenario months</span></p>
                  <div className="h-[300px]">
                    <ResponsiveContainer width="100%" height="100%">
                      <BarChart data={scenario.timeline}>
                        <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" vertical={false} />
                        <XAxis dataKey="date" minTickGap={60} axisLine={false} tickLine={false} tick={{ fill: "var(--muted-foreground)", fontSize: 9 }} />
                        <YAxis axisLine={false} tickLine={false} tick={{ fill: "var(--muted-foreground)", fontSize: 10 }} width={40} unit="%" />
                        <RTooltip contentStyle={{ backgroundColor: "var(--popover)", border: "1px solid var(--border)", borderRadius: "8px", fontSize: 12 }}
                          formatter={(v: number) => [`${v}%`, "Return"]} />
                        <Bar dataKey="return">
                          {scenario.timeline.map((r: any, i: number) => (
                            <Cell key={i} fill={r.matches ? "#22c55e" : "var(--muted-foreground)"} fillOpacity={r.matches ? 0.9 : 0.3} />
                          ))}
                        </Bar>
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                </div>
              )}
            </div>
          ))}

          {surprise && (surprise.error ? (
            <div className="glass-card rounded-xl p-4 text-sm text-destructive flex items-center gap-2"><AlertTriangle className="h-4 w-4" />{surprise.error}</div>
          ) : (
            <div className="grid md:grid-cols-2 gap-4">
              <SurpriseCard title="🐂 Most bullish regimes" rows={surprise.bull || surprise.bullish || []} good />
              <SurpriseCard title="🐻 Most bearish regimes" rows={surprise.bear || surprise.bearish || []} />
            </div>
          ))}
        </TabsContent>
      </Tabs>
    </div>
  );
}

function Stat({ label, value, sub, good }: { label: string; value: string; sub?: string; good?: number | null }) {
  const color = good == null ? "" : good >= 0 ? "text-green-500" : "text-destructive";
  return (
    <div className="glass-card rounded-xl p-4">
      <p className="text-[10px] uppercase tracking-wider text-muted-foreground">{label}</p>
      <p className={cn("mt-1 text-2xl font-bold font-mono", color)}>{value}</p>
      {sub && <p className="text-[11px] text-muted-foreground mt-1">{sub}</p>}
    </div>
  );
}

function SurpriseCard({ title, rows, good }: { title: string; rows: any[]; good?: boolean }) {
  return (
    <div className="glass-card rounded-xl p-5">
      <h4 className="font-semibold mb-3">{title}</h4>
      {rows.length === 0 ? <p className="text-sm text-muted-foreground">No data.</p> : (
        <ul className="space-y-2 text-sm">
          {rows.slice(0, 3).map((r, i) => (
            <li key={i} className="flex items-center justify-between gap-2 border-b border-border/30 pb-2">
              <span>{LABELS[r.metric] || r.metric} <span className="text-muted-foreground capitalize">({r.level})</span></span>
              <span className={cn("font-mono font-semibold", (good ?? (r.delta >= 0)) ? "text-green-500" : "text-destructive")}>
                {r.avg_return != null ? `${r.avg_return > 0 ? "+" : ""}${r.avg_return}%/mo` : "—"}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
