"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { cn } from "@/lib/utils";
import { Tabs, TabsList, TabsTrigger, TabsContent } from "@/components/ui/tabs";
import { Compass, ChevronDown, Play, Loader2, Briefcase } from "lucide-react";

const API = process.env.NEXT_PUBLIC_API_URL || "";

export function InvestmentDiscovery({ onRunQuery }: { onRunQuery: (q: string) => void }) {
  const [strategies, setStrategies] = useState<any[]>([]);
  const [investors, setInvestors] = useState<any[]>([]);
  const [openStrat, setOpenStrat] = useState<string | null>(null);
  const [openInv, setOpenInv] = useState<string | null>(null);
  const [portfolios, setPortfolios] = useState<Record<string, any>>({});
  const [loadingPf, setLoadingPf] = useState<string | null>(null);

  useEffect(() => {
    fetch(`${API}/api/strategies`).then((r) => r.json()).then((d) => setStrategies(d.strategies || [])).catch(() => {});
    fetch(`${API}/api/investors`).then((r) => r.json()).then((d) => setInvestors(d.investors || [])).catch(() => {});
  }, []);

  async function runStrategy(id: string) {
    try { const d = await (await fetch(`${API}/api/strategies/${id}/query`)).json(); if (d.query_nl) onRunQuery(d.query_nl); } catch { /* ignore */ }
  }
  async function runInvestor(slug: string) {
    try { const d = await (await fetch(`${API}/api/investors/${slug}/query`)).json(); if (d.query_nl) onRunQuery(d.query_nl); } catch { /* ignore */ }
  }
  async function loadPortfolio(slug: string) {
    if (portfolios[slug]) return;
    setLoadingPf(slug);
    try { const d = await (await fetch(`${API}/api/investors/${slug}/portfolio`)).json(); setPortfolios((p) => ({ ...p, [slug]: d })); }
    catch { setPortfolios((p) => ({ ...p, [slug]: { error: true } })); }
    finally { setLoadingPf(null); }
  }

  const RunBtn = ({ onClick }: { onClick: () => void }) => (
    <button onClick={(e) => { e.stopPropagation(); onClick(); }}
      className="inline-flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-semibold text-primary-foreground hover:bg-primary/90">
      <Play className="h-3 w-3" /> Run this screen
    </button>
  );

  const groups = [
    { label: "Global Legends", list: investors.filter((i) => (i.region || "").toLowerCase() === "global") },
    { label: "Indian Masters", list: investors.filter((i) => (i.region || "").toLowerCase() !== "global") },
  ];

  return (
    <div className="space-y-4 pt-2">
      <h2 className="text-lg font-semibold flex items-center gap-2"><Compass className="h-5 w-5 text-primary" /> Discover — strategies & investor styles</h2>
      <Tabs defaultValue="strategies">
        <TabsList>
          <TabsTrigger value="strategies">Strategies</TabsTrigger>
          <TabsTrigger value="investors">Investor Styles</TabsTrigger>
        </TabsList>

        <TabsContent value="strategies" className="pt-4">
          <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-3">
            {strategies.map((s) => (
              <div key={s.id} className="glass-card rounded-xl p-4 cursor-pointer" onClick={() => setOpenStrat(openStrat === s.id ? null : s.id)}>
                <div className="flex items-start justify-between gap-2">
                  <h3 className="font-semibold text-sm">{s.icon} {s.title}</h3>
                  <ChevronDown className={cn("h-4 w-4 text-muted-foreground transition-transform shrink-0", openStrat === s.id && "rotate-180")} />
                </div>
                <p className="text-xs text-muted-foreground mt-1">{s.description}</p>
                {openStrat === s.id && (
                  <div className="mt-3 space-y-3 border-t border-border/40 pt-3">
                    {s.detail && <p className="text-sm text-muted-foreground leading-relaxed">{s.detail}</p>}
                    {Array.isArray(s.key_metrics) && s.key_metrics.length > 0 && (
                      <div className="flex flex-wrap gap-1.5">{s.key_metrics.map((m: string, i: number) => <span key={i} className="text-[10px] bg-secondary/50 border border-border/40 rounded px-1.5 py-0.5">{m}</span>)}</div>
                    )}
                    {s.championed_by && <p className="text-xs text-muted-foreground">Championed by <span className="font-medium text-foreground">{s.championed_by}</span></p>}
                    <RunBtn onClick={() => runStrategy(s.id)} />
                  </div>
                )}
              </div>
            ))}
          </div>
        </TabsContent>

        <TabsContent value="investors" className="pt-4 space-y-6">
          {groups.map((g) => g.list.length === 0 ? null : (
            <div key={g.label}>
              <h3 className="text-xs uppercase tracking-wider text-muted-foreground mb-2">{g.label}</h3>
              <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-3">
                {g.list.map((inv) => {
                  const open = openInv === inv.slug;
                  const pf = portfolios[inv.slug];
                  return (
                    <div key={inv.slug} className="glass-card rounded-xl p-4 cursor-pointer" onClick={() => setOpenInv(open ? null : inv.slug)}>
                      <div className="flex items-start justify-between gap-2">
                        <div>
                          <h4 className="font-semibold text-sm">{inv.name}</h4>
                          {inv.era && <p className="text-[11px] text-muted-foreground">{inv.era}</p>}
                        </div>
                        <ChevronDown className={cn("h-4 w-4 text-muted-foreground transition-transform shrink-0", open && "rotate-180")} />
                      </div>
                      {Array.isArray(inv.styles) && (
                        <div className="flex flex-wrap gap-1 mt-2">{inv.styles.slice(0, 4).map((st: string, i: number) => <span key={i} className="text-[10px] bg-primary/10 text-primary rounded px-1.5 py-0.5">{st}</span>)}</div>
                      )}
                      {open && (
                        <div className="mt-3 space-y-3 border-t border-border/40 pt-3">
                          {inv.philosophy && <p className="text-sm text-muted-foreground leading-relaxed">{inv.philosophy}</p>}
                          {Array.isArray(inv.books) && inv.books.length > 0 && (
                            <p className="text-xs text-muted-foreground">📚 {inv.books.join(", ")}</p>
                          )}
                          <div className="flex flex-wrap gap-2">
                            <RunBtn onClick={() => runInvestor(inv.slug)} />
                            <button onClick={(e) => { e.stopPropagation(); loadPortfolio(inv.slug); }}
                              className="inline-flex items-center gap-1.5 rounded-lg border border-border/60 px-3 py-1.5 text-xs font-semibold hover:bg-secondary/40">
                              {loadingPf === inv.slug ? <Loader2 className="h-3 w-3 animate-spin" /> : <Briefcase className="h-3 w-3" />} View portfolio
                            </button>
                          </div>
                          {pf && !pf.error && Array.isArray(pf.holdings) && (
                            <div className="mt-2">
                              <p className="text-[11px] text-muted-foreground mb-1">{pf.entity || pf.investor_name} · {pf.as_of || ""}</p>
                              <div className="overflow-x-auto max-h-64 overflow-y-auto rounded-lg border border-border/40">
                                <table className="w-full text-xs">
                                  <thead className="bg-secondary/40 text-muted-foreground"><tr><th className="px-2 py-1.5 text-left">Holding</th><th className="px-2 py-1.5 text-right">Alloc %</th><th className="px-2 py-1.5 text-right">Change</th></tr></thead>
                                  <tbody>
                                    {pf.holdings.slice(0, 20).map((h: any, i: number) => (
                                      <tr key={i} className="border-t border-border/20">
                                        <td className="px-2 py-1.5"><span className="font-semibold">{h.symbol}</span><span className="block text-[10px] text-muted-foreground truncate max-w-[160px]">{h.company_name}</span></td>
                                        <td className="px-2 py-1.5 text-right font-mono">{h.allocation_pct != null && h.allocation_pct > 0 ? `${Number(h.allocation_pct).toFixed(1)}%` : "—"}</td>
                                        <td className={cn("px-2 py-1.5 text-right capitalize", h.change === "increased" || h.change === "new" ? "text-green-500" : h.change === "reduced" || h.change === "exited" ? "text-destructive" : "text-muted-foreground")}>{h.change || "—"}</td>
                                      </tr>
                                    ))}
                                  </tbody>
                                </table>
                              </div>
                              {Array.isArray(pf.key_moves) && pf.key_moves.length > 0 && (
                                <p className="text-[11px] text-muted-foreground mt-2">Key moves: {pf.key_moves.slice(0, 3).map((m: any) => typeof m === "string" ? m : (m.text || m.note || "")).join(" · ")}</p>
                              )}
                              {pf.source_url && <Link href={pf.source_url} target="_blank" className="text-[11px] text-primary hover:underline mt-1 inline-block">Source: {pf.source || "filing"}</Link>}
                            </div>
                          )}
                          {pf?.error && <p className="text-xs text-muted-foreground">Portfolio unavailable for {inv.name}.</p>}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          ))}
        </TabsContent>
      </Tabs>
    </div>
  );
}
