"use client";

import { Fragment, useEffect, useState } from "react";
import Link from "next/link";
import { cn } from "@/lib/utils";
import { Eye, Loader2, AlertTriangle } from "lucide-react";

const API = process.env.NEXT_PUBLIC_API_URL || "";

interface Peer {
  symbol: string; company_name?: string; price?: number; pe?: number; pb?: number;
  ev_ebitda?: number; roe?: number; pat_margin?: number; market_cap?: number; rev_cagr?: number;
}

const COLS: { key: keyof Peer; label: string; suffix?: string }[] = [
  { key: "price", label: "Price", suffix: "" },
  { key: "pe", label: "P/E" },
  { key: "pb", label: "P/B" },
  { key: "ev_ebitda", label: "EV/EBITDA" },
  { key: "roe", label: "ROE", suffix: "%" },
  { key: "pat_margin", label: "PAT", suffix: "%" },
  { key: "rev_cagr", label: "Rev CAGR", suffix: "%" },
  { key: "market_cap", label: "Mkt Cap (Cr)" },
];

function num(v: any, suffix = "") {
  if (v == null || v === "") return "—";
  const n = Number(v);
  if (Number.isNaN(n)) return "—";
  return n.toLocaleString(undefined, { maximumFractionDigits: 2 }) + suffix;
}

export function PeerLens({ ticker = "RELIANCE" }: { ticker?: string }) {
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [sector, setSector] = useState("");
  const [peers, setPeers] = useState<Peer[]>([]);

  useEffect(() => {
    let alive = true;
    async function load() {
      setLoading(true); setError(null); setPeers([]);
      try {
        const sym = ticker.toUpperCase();
        // 1. sector for this ticker
        const sres = await fetch(`${API}/api/stock/${encodeURIComponent(sym)}`);
        const sd = await sres.json();
        const secName: string = sd.sector || "";
        if (!secName) throw new Error("Sector unknown for this ticker.");
        // 2. resolve sector -> slug
        const secRes = await fetch(`${API}/api/sector-hub/sectors`);
        const secJson = await secRes.json();
        const list = secJson.sectors || [];
        const match = list.find((s: any) => (s.sector || "").toLowerCase() === secName.toLowerCase());
        const slug = match?.slug;
        if (!slug) throw new Error(`No peer group for sector "${secName}".`);
        // 3. peer companies (sorted by composite score on the backend)
        const cres = await fetch(`${API}/api/sector-hub/${encodeURIComponent(slug)}/companies?limit=60`);
        const cd = await cres.json();
        const companies: Peer[] = cd.companies || cd.top || [];
        if (!alive) return;
        setSector(cd.sector || secName);
        setPeers(companies);
      } catch (e: any) {
        if (alive) setError(e.message || "Couldn't load peers.");
      } finally {
        if (alive) setLoading(false);
      }
    }
    load();
    return () => { alive = false; };
  }, [ticker]);

  const cur = ticker.toUpperCase();
  const rankIdx = peers.findIndex((p) => p.symbol === cur);
  const rank = rankIdx + 1;
  const TOP = 15;
  // Always surface the current ticker: show the top N peers, and if the current
  // ticker ranks below the cutoff, append its row with its real rank.
  const entries: { p: Peer; rank: number; gap?: boolean }[] = peers.slice(0, TOP).map((p, i) => ({ p, rank: i + 1 }));
  if (rankIdx >= TOP) entries.push({ p: peers[rankIdx], rank, gap: true });

  if (loading) {
    return <div className="flex items-center gap-2 text-muted-foreground p-10 justify-center"><Loader2 className="h-5 w-5 animate-spin" /> Loading peer lens…</div>;
  }
  if (error) {
    return (
      <div className="bg-destructive/10 text-destructive border border-destructive/20 rounded-xl p-4 flex items-center gap-3">
        <AlertTriangle className="h-5 w-5 shrink-0" /><p className="text-sm font-medium">{error}</p>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between flex-wrap gap-2">
        <h3 className="text-lg font-semibold flex items-center gap-2"><Eye className="h-5 w-5 text-primary" /> Peer Lens — {sector}</h3>
        {rank > 0 && <span className="text-sm text-muted-foreground">{cur} ranks <span className="font-bold text-foreground">#{rank}</span> of {peers.length} peers</span>}
      </div>
      <div className="glass-card rounded-xl overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border/50 bg-card/60 text-xs uppercase tracking-wider text-muted-foreground">
                <th className="px-3 py-3 text-left">#</th>
                <th className="px-3 py-3 text-left">Company</th>
                {COLS.map((c) => <th key={c.key} className="px-3 py-3 text-right whitespace-nowrap">{c.label}</th>)}
              </tr>
            </thead>
            <tbody>
              {entries.map(({ p, rank: r, gap }) => {
                const isCur = p.symbol === cur;
                return (
                  <Fragment key={p.symbol}>
                    {gap && (
                      <tr><td colSpan={2 + COLS.length} className="px-3 py-1.5 text-center text-[11px] text-muted-foreground bg-secondary/20">⋯ your stock — ranked below the top {TOP}</td></tr>
                    )}
                    <tr className={cn("border-b border-border/20 transition-colors", isCur ? "bg-primary/10" : "hover:bg-secondary/20")}>
                      <td className="px-3 py-3 text-muted-foreground">{r}</td>
                      <td className="px-3 py-3">
                        <Link href={`/dashboard?ticker=${encodeURIComponent(p.symbol)}`} className={cn("font-semibold hover:underline underline-offset-2", isCur ? "text-primary" : "text-foreground")}>
                          {p.symbol}
                        </Link>
                        <div className="text-xs text-muted-foreground truncate max-w-[180px]">{p.company_name}</div>
                      </td>
                      {COLS.map((c) => (
                        <td key={c.key} className="px-3 py-3 text-right font-mono whitespace-nowrap">{num(p[c.key], c.suffix)}</td>
                      ))}
                    </tr>
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
      <p className="text-[11px] text-muted-foreground">Peers ranked by a composite quality score (ROE, margins, FCF yield, growth, leverage). Click a symbol to open it.</p>
    </div>
  );
}
