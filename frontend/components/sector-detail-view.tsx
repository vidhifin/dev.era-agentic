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

        <TabsContent value="companies" className="space-y-6">
          <div className="glass-card rounded-xl overflow-hidden border-primary/10">
            <div className="p-4 bg-primary/5 font-semibold flex items-center gap-2 border-b border-primary/10">
              <Activity className="h-5 w-5 text-primary" />
              Sector Constituents
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-sm text-left">
                <thead className="text-xs text-muted-foreground bg-primary/5 uppercase">
                  <tr>
                    <th className="px-6 py-4">Symbol</th>
                    <th className="px-6 py-4">Name</th>
                    <th className="px-6 py-4 text-right">Market Cap (Cr)</th>
                    <th className="px-6 py-4 text-right">P/E</th>
                    <th className="px-6 py-4 text-right">Return 1Yr</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-primary/5">
                  {companies?.companies?.slice(0, 50).map((c: any) => (
                    <tr key={c.symbol} className="hover:bg-primary/5 transition-colors group">
                      <td className="px-6 py-4 font-semibold text-primary">
                        <Link href={`/dashboard?symbol=${c.symbol}`}>{c.symbol}</Link>
                      </td>
                      <td className="px-6 py-4 font-medium text-foreground">{c.name}</td>
                      <td className="px-6 py-4 text-right">₹{c.market_cap_cr?.toLocaleString()}</td>
                      <td className="px-6 py-4 text-right">{c.pe?.toFixed(1) || "-"}x</td>
                      <td className="px-6 py-4 text-right">
                        <Badge variant="outline" className={c.return_1yr >= 0 ? "text-emerald-500 border-emerald-500/30" : "text-rose-500 border-rose-500/30"}>
                          {c.return_1yr >= 0 ? "+" : ""}{c.return_1yr?.toFixed(1)}%
                        </Badge>
                      </td>
                    </tr>
                  ))}
                  {(!companies?.companies || companies.companies.length === 0) && (
                    <tr><td colSpan={5} className="px-6 py-8 text-center text-muted-foreground">No companies found in this sector.</td></tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </TabsContent>

        <TabsContent value="macro" className="space-y-6">
          {macro?.correlations ? (
            <div className="grid gap-6 sm:grid-cols-2 lg:grid-cols-4">
              {Object.entries(macro.correlations).map(([key, val]: [string, any]) => (
                <div key={key} className="glass-card rounded-xl p-6 text-center border-primary/10">
                  <h4 className="text-sm font-semibold uppercase tracking-wider text-muted-foreground mb-2">{key}</h4>
                  <div className={`text-4xl font-bold ${val >= 0 ? "text-emerald-500" : "text-rose-500"}`}>
                    {val.toFixed(2)}
                  </div>
                  <p className="text-xs mt-2 opacity-70">30-Day Correlation</p>
                </div>
              ))}
            </div>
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
