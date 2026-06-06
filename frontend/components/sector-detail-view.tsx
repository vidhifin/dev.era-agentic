"use client";

import { useEffect, useState } from "react";
import { ArrowLeft, Building2, TrendingUp, TrendingDown, BookOpen, Activity, Calendar } from "lucide-react";
import Link from "next/link";
import { Badge } from "@/components/ui/badge";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";

interface SectorDetailProps {
  sectorSlug: string;
}

export function SectorDetailView({ sectorSlug }: SectorDetailProps) {
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const formattedSectorName = sectorSlug
    .split("_")
    .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
    .join(" ");

  const fnum = (v: any) => (v == null || Number.isNaN(Number(v))) ? "—" : Number(v).toLocaleString(undefined, { maximumFractionDigits: 2 });
  const pct = (v: any) => (v == null || Number.isNaN(Number(v))) ? "—" : Number(v).toFixed(1) + "%";

  useEffect(() => {
    async function fetchSectorData() {
      setLoading(true);
      setError("");
      try {
        const [companiesRes, compareRes, outlookRes, macroRes] = await Promise.all([
          fetch(`/api/sector-hub/${sectorSlug}/companies`),
          fetch(`/api/sector-hub/${sectorSlug}/compare`),
          fetch(`/api/sector-hub/${sectorSlug}/outlook`),
          fetch(`/api/sector-hub/${sectorSlug}/macro`),
        ]);

        const companies = companiesRes.ok ? await companiesRes.json() : null;
        const compare = compareRes.ok ? await compareRes.json() : null;
        const outlook = outlookRes.ok ? await outlookRes.json() : null;
        const macro = macroRes.ok ? await macroRes.json() : null;

        setData({ companies, compare, outlook, macro });
      } catch (err) {
        console.error("Failed to load sector data", err);
        setError("Failed to load live sector data from backend.");
      } finally {
        setLoading(false);
      }
    }
    fetchSectorData();
  }, [sectorSlug]);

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

  const { companies, outlook, macro } = data;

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
        <TabsList className="bg-primary/5 p-1 rounded-xl">
          <TabsTrigger value="overview" className="rounded-lg">Overview</TabsTrigger>
          <TabsTrigger value="companies" className="rounded-lg">Top Companies</TabsTrigger>
          <TabsTrigger value="macro" className="rounded-lg">Macro Correlations</TabsTrigger>
        </TabsList>

        <TabsContent value="overview" className="space-y-6">
          {outlook?.error ? (
            <div className="p-6 glass-card rounded-xl text-center text-muted-foreground">
              No AI outlook available for this sector currently.
            </div>
          ) : (
            <div className="glass-card rounded-xl p-8 relative overflow-hidden border-primary/20 shadow-lg">
              <div className="absolute top-0 left-0 w-1 h-full bg-primary" />
              <div className="flex items-center gap-3 mb-4">
                <BookOpen className="h-6 w-6 text-primary" />
                <h2 className="text-2xl font-semibold">AI Sector Outlook</h2>
              </div>
              <p className="text-muted-foreground leading-relaxed whitespace-pre-wrap text-lg">
                {outlook?.outlook || "AI is currently analyzing the latest news and earnings for this sector..."}
              </p>
            </div>
          )}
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
                        <Link href={`/?ticker=${encodeURIComponent(c.symbol)}`} className="font-semibold text-primary hover:underline">{c.symbol}</Link>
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

        <TabsContent value="macro" className="space-y-6">
          {macro?.macro_correlations?.correlations && Object.keys(macro.macro_correlations.correlations).length ? (
            <>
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
              {macro?.narration && (
                <div className="glass-card rounded-xl p-6 border-primary/10">
                  <h3 className="font-semibold mb-2 flex items-center gap-2"><Activity className="h-4 w-4 text-primary" /> Macro read</h3>
                  <p className="text-sm text-muted-foreground leading-relaxed whitespace-pre-wrap">{macro.narration}</p>
                </div>
              )}
            </>
          ) : (
            <div className="p-6 glass-card rounded-xl text-center text-muted-foreground">
              Not enough historical price data to compute macro correlations.
            </div>
          )}
        </TabsContent>
      </Tabs>
    </div>
  );
}
