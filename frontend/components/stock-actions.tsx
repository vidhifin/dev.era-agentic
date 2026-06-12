"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import {
  MoreHorizontal, LineChart, Calculator, Sparkles, GitCompareArrows,
  ClipboardCheck, Star, Check, Loader2,
} from "lucide-react";
import { cn } from "@/lib/utils";

const API = process.env.NEXT_PUBLIC_API_URL || "";

// Same user identity the watchlist + backend expect (logged-in email/id, else
// a stable anonymous UUID stored in localStorage).
function getUserId(): string {
  if (typeof window === "undefined") return "anon";
  try {
    const u = JSON.parse(localStorage.getItem("user") || "{}");
    if (u?.email) return u.email;
    if (u?.id) return u.id;
  } catch { /* ignore */ }
  let anon = localStorage.getItem("era_anon_id");
  if (!anon) {
    anon = typeof crypto !== "undefined" && crypto.randomUUID ? crypto.randomUUID() : `anon-${Math.random().toString(36).slice(2)}`;
    localStorage.setItem("era_anon_id", anon);
  }
  return anon;
}

async function addToWatchlist(symbol: string): Promise<"added" | "exists" | "error"> {
  const uid = getUserId();
  try {
    const lr = await fetch(`${API}/api/watchlists?user_id=${encodeURIComponent(uid)}`);
    const lists = lr.ok ? await lr.json() : [];
    const def = Array.isArray(lists) ? (lists.find((l: any) => l.is_default) || lists[0]) : null;
    if (!def?.id) return "error";
    const res = await fetch(`${API}/api/watchlists/${encodeURIComponent(def.id)}/stocks?user_id=${encodeURIComponent(uid)}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ symbol: symbol.toUpperCase() }),
    });
    if (typeof window !== "undefined") window.dispatchEvent(new Event("era:watchlists-changed"));
    if (res.ok) return "added";
    if (res.status === 409) return "exists";
    return "error";
  } catch {
    return "error";
  }
}

/**
 * StockActions — a compact, reusable hover/click action menu for any stock.
 * Drop `<StockActions symbol="RELIANCE" />` anywhere a ticker is shown.
 * Actions deep-link into the pages that already honour a ticker, plus a
 * one-tap "add to watchlist".
 */
export function StockActions({
  symbol, className, align = "right",
}: { symbol: string; className?: string; align?: "left" | "right" }) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [wl, setWl] = useState<"" | "saving" | "added" | "exists" | "error">("");
  const ref = useRef<HTMLDivElement>(null);
  const sym = (symbol || "").toUpperCase();

  useEffect(() => {
    if (!open) return;
    const onDoc = (e: MouseEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false); };
    const onEsc = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", onDoc);
    document.addEventListener("keydown", onEsc);
    return () => { document.removeEventListener("mousedown", onDoc); document.removeEventListener("keydown", onEsc); };
  }, [open]);

  const go = (href: string) => { setOpen(false); router.push(href); };
  const t = encodeURIComponent(sym);

  const items = [
    { label: "Open overview", icon: LineChart, onClick: () => go(`/dashboard?ticker=${t}`) },
    { label: "Run valuation", icon: Calculator, onClick: () => go(`/valuation?ticker=${t}`) },
    { label: "Ask Intrynsic (AI)", icon: Sparkles, onClick: () => go(`/dashboard?ticker=${t}#sec-analysis`) },
    { label: "Compare with benchmark", icon: GitCompareArrows, onClick: () => go(`/dashboard?ticker=${t}#sec-peers`) },
    { label: "Promise vs delivery", icon: ClipboardCheck, onClick: () => go(`/reports?ticker=${t}`) },
  ];

  async function onWatch() {
    if (wl === "saving") return;
    setWl("saving");
    setWl(await addToWatchlist(sym));
    setTimeout(() => setOpen(false), 1100);
  }

  if (!sym) return null;

  return (
    <div ref={ref} className={cn("relative inline-block", className)}>
      <button
        type="button"
        aria-label={`Actions for ${sym}`}
        onClick={(e) => { e.preventDefault(); e.stopPropagation(); setOpen((o) => !o); }}
        className="inline-flex h-7 w-7 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-secondary/60 hover:text-foreground"
      >
        <MoreHorizontal className="h-4 w-4" />
      </button>
      {open && (
        <div
          onClick={(e) => e.stopPropagation()}
          className={cn(
            "absolute z-50 mt-1 w-52 rounded-lg border border-border/60 bg-popover p-1 text-popover-foreground shadow-lg",
            align === "right" ? "right-0" : "left-0",
          )}
        >
          <p className="px-2 py-1.5 text-[10px] font-semibold uppercase tracking-wider text-muted-foreground">{sym}</p>
          {items.map((it) => (
            <button
              key={it.label}
              onClick={it.onClick}
              className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-sm transition-colors hover:bg-secondary/60"
            >
              <it.icon className="h-4 w-4 text-muted-foreground" /> {it.label}
            </button>
          ))}
          <div className="my-1 border-t border-border/40" />
          <button
            onClick={onWatch}
            disabled={wl === "saving"}
            className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-sm transition-colors hover:bg-secondary/60 disabled:opacity-60"
          >
            {wl === "saving"
              ? <Loader2 className="h-4 w-4 animate-spin" />
              : wl === "added" || wl === "exists"
                ? <Check className="h-4 w-4 text-green-500" />
                : <Star className="h-4 w-4 text-muted-foreground" />}
            {wl === "added" ? "Added to watchlist"
              : wl === "exists" ? "Already in watchlist"
              : wl === "error" ? "Couldn't add — retry"
              : "Add to watchlist"}
          </button>
        </div>
      )}
    </div>
  );
}
