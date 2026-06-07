"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { cn } from "@/lib/utils";
import { safeJson, friendlyMessage, toUserMessage } from "@/lib/http";
import { SymbolSearch } from "@/components/symbol-search";
import { Star, Plus, Trash2, X, Loader2, AlertTriangle, Pencil } from "lucide-react";

const API = process.env.NEXT_PUBLIC_API_URL || "";
const MAX_WATCHLISTS = 5;

interface WL { id: string; name: string; created_at: number; is_default?: boolean; }
interface Stock {
  symbol: string; name?: string; cmp?: number; pe?: number; market_cap_cr?: number;
  div_yld?: number; np_qtr?: number; qtr_profit_var?: number; sales_qtr?: number;
  qtr_sales_var?: number; roce?: number;
}

const COLS: { key: keyof Stock; label: string; suffix?: string; signed?: boolean }[] = [
  { key: "cmp", label: "CMP" },
  { key: "pe", label: "P/E" },
  { key: "market_cap_cr", label: "Mkt Cap (Cr)" },
  { key: "div_yld", label: "Div Yld", suffix: "%" },
  { key: "np_qtr", label: "NP (Qtr)" },
  { key: "qtr_profit_var", label: "QoQ Profit", suffix: "%", signed: true },
  { key: "sales_qtr", label: "Sales (Qtr)" },
  { key: "qtr_sales_var", label: "QoQ Sales", suffix: "%", signed: true },
  { key: "roce", label: "ROCE", suffix: "%" },
];

function num(v: any, suffix = "") {
  if (v == null || v === "") return "—";
  const n = Number(v);
  if (Number.isNaN(n)) return "—";
  return n.toLocaleString(undefined, { maximumFractionDigits: 2 }) + suffix;
}

// Identify the user the same way the backend's _get_user_id expects (user_id query):
// logged-in email/id from localStorage, else a stable anonymous UUID.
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

// Tell the sidebar (and anyone else) to re-read watchlists without a page refresh.
function notifyWatchlistsChanged() {
  if (typeof window !== "undefined") window.dispatchEvent(new Event("era:watchlists-changed"));
}

export function WatchlistView() {
  const [uid, setUid] = useState("");
  const [lists, setLists] = useState<WL[]>([]);
  const [activeId, setActiveId] = useState<string>("");
  const [stocks, setStocks] = useState<Stock[]>([]);
  const [loadingLists, setLoadingLists] = useState(true);
  const [loadingStocks, setLoadingStocks] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [newName, setNewName] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => { setUid(getUserId()); }, []);

  // Load the user's watchlists
  async function loadLists(selectId?: string) {
    setLoadingLists(true); setError(null);
    try {
      const res = await fetch(`${API}/api/watchlists?user_id=${encodeURIComponent(uid)}`);
      const data = await safeJson(res);
      if (!res.ok) throw new Error(friendlyMessage(res.status, data, "Couldn't load your watchlists."));
      const arr: WL[] = Array.isArray(data) ? data : [];
      setLists(arr);
      const pick = selectId || (arr.some((w) => w.id === activeId) ? activeId : arr[0]?.id) || "";
      setActiveId(pick);
    } catch (e: any) {
      setError(toUserMessage(e));
    } finally {
      setLoadingLists(false);
    }
  }

  async function loadStocks(id: string) {
    if (!id) { setStocks([]); return; }
    setLoadingStocks(true);
    try {
      const res = await fetch(`${API}/api/watchlists/${encodeURIComponent(id)}/stocks?user_id=${encodeURIComponent(uid)}`);
      const data = await safeJson(res);
      if (!res.ok) throw new Error(friendlyMessage(res.status, data, "Couldn't load this watchlist."));
      setStocks(Array.isArray(data.stocks) ? data.stocks : []);
    } catch (e: any) {
      setError(toUserMessage(e));
    } finally {
      setLoadingStocks(false);
    }
  }

  useEffect(() => { if (uid) loadLists(); /* eslint-disable-next-line */ }, [uid]);
  useEffect(() => { if (activeId) loadStocks(activeId); else setStocks([]); /* eslint-disable-next-line */ }, [activeId]);

  async function createList() {
    const name = newName.trim();
    if (!name || busy) return;
    if (lists.length >= MAX_WATCHLISTS) { setError(`You can have at most ${MAX_WATCHLISTS} watchlists.`); return; }
    setBusy(true); setError(null);
    try {
      const res = await fetch(`${API}/api/watchlists`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ user_id: uid, name }),
      });
      const data = await safeJson(res);
      if (!res.ok) throw new Error(friendlyMessage(res.status, data, "Couldn't create that watchlist."));
      setNewName("");
      await loadLists(data.id);
      notifyWatchlistsChanged();
    } catch (e: any) { setError(toUserMessage(e)); } finally { setBusy(false); }
  }

  async function renameList(w: WL) {
    const name = (typeof window !== "undefined" ? window.prompt("Rename watchlist", w.name) : "")?.trim();
    if (!name || name === w.name) return;
    setBusy(true); setError(null);
    try {
      const res = await fetch(`${API}/api/watchlists/${encodeURIComponent(w.id)}?user_id=${encodeURIComponent(uid)}`, {
        method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name }),
      });
      const data = await safeJson(res);
      if (!res.ok) throw new Error(friendlyMessage(res.status, data, "Couldn't rename that watchlist."));
      await loadLists(w.id);
    } catch (e: any) { setError(toUserMessage(e)); } finally { setBusy(false); }
  }

  async function deleteList(w: WL) {
    if (typeof window !== "undefined" && !window.confirm(`Delete "${w.name}" and its stocks?`)) return;
    setBusy(true); setError(null);
    try {
      const res = await fetch(`${API}/api/watchlists/${encodeURIComponent(w.id)}?user_id=${encodeURIComponent(uid)}`, { method: "DELETE" });
      const data = await safeJson(res);
      if (!res.ok) throw new Error(friendlyMessage(res.status, data, "Couldn't delete that watchlist."));
      const remaining = lists.filter((l) => l.id !== w.id);
      await loadLists(remaining[0]?.id);
      notifyWatchlistsChanged();
    } catch (e: any) { setError(toUserMessage(e)); } finally { setBusy(false); }
  }

  async function addStock(symArg: string) {
    const sym = (symArg || "").toUpperCase().trim();
    if (!sym || !activeId || busy) return;
    setBusy(true); setError(null);
    try {
      const res = await fetch(`${API}/api/watchlists/${encodeURIComponent(activeId)}/stocks?user_id=${encodeURIComponent(uid)}`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ symbol: sym }),
      });
      const data = await safeJson(res);
      if (!res.ok) throw new Error(friendlyMessage(res.status, data, `Couldn't add ${sym}.`));
      await loadStocks(activeId);
      notifyWatchlistsChanged();
    } catch (e: any) { setError(toUserMessage(e)); } finally { setBusy(false); }
  }

  async function setDefault(w: WL) {
    if (w.is_default || busy) return;
    setBusy(true); setError(null);
    try {
      const res = await fetch(`${API}/api/watchlists/${encodeURIComponent(w.id)}/default?user_id=${encodeURIComponent(uid)}`, { method: "POST" });
      const data = await safeJson(res);
      if (!res.ok) throw new Error(friendlyMessage(res.status, data, "Couldn't set as default."));
      await loadLists(activeId);
      notifyWatchlistsChanged();
    } catch (e: any) { setError(toUserMessage(e)); } finally { setBusy(false); }
  }

  async function removeStock(sym: string) {
    setBusy(true); setError(null);
    try {
      const res = await fetch(`${API}/api/watchlists/${encodeURIComponent(activeId)}/stocks/${encodeURIComponent(sym)}?user_id=${encodeURIComponent(uid)}`, { method: "DELETE" });
      if (!res.ok) { const d = await safeJson(res); throw new Error(friendlyMessage(res.status, d, `Couldn't remove ${sym}.`)); }
      setStocks((s) => s.filter((x) => x.symbol !== sym));
      notifyWatchlistsChanged();
    } catch (e: any) { setError(toUserMessage(e)); } finally { setBusy(false); }
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-extrabold tracking-tight flex items-center gap-2"><Star className="h-6 w-6 text-primary" /> Watchlists</h1>
          <p className="text-sm text-muted-foreground mt-0.5">Track stocks with live fundamentals. Up to {MAX_WATCHLISTS} lists.</p>
        </div>
      </div>

      {error && (
        <div className="flex items-start gap-3 rounded-xl border border-destructive/30 bg-destructive/10 p-3 text-sm text-destructive">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" /><p>{error}</p>
        </div>
      )}

      {/* Watchlist pills + create */}
      <div className="flex flex-wrap items-center gap-2">
        {loadingLists ? (
          <span className="text-sm text-muted-foreground flex items-center gap-2"><Loader2 className="h-4 w-4 animate-spin" /> Loading…</span>
        ) : (
          [...lists].sort((a, b) => (b.is_default ? 1 : 0) - (a.is_default ? 1 : 0)).map((w) => (
            <div key={w.id} className={cn("group flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-sm cursor-pointer transition-colors",
              w.id === activeId ? "border-primary/40 bg-primary/10 text-primary" : "border-border/60 hover:bg-secondary/40")}
              onClick={() => setActiveId(w.id)}>
              <button onClick={(e) => { e.stopPropagation(); setDefault(w); }}
                title={w.is_default ? "Default watchlist" : "Set as default"}
                className={cn("transition-opacity", w.is_default ? "text-primary" : "opacity-0 group-hover:opacity-60 hover:!opacity-100")}>
                <Star className={cn("h-3.5 w-3.5", w.is_default && "fill-primary")} />
              </button>
              <span className="font-medium">{w.name}</span>
              <button onClick={(e) => { e.stopPropagation(); renameList(w); }} className="opacity-0 group-hover:opacity-60 hover:!opacity-100" title="Rename"><Pencil className="h-3 w-3" /></button>
              <button onClick={(e) => { e.stopPropagation(); deleteList(w); }} className="opacity-0 group-hover:opacity-60 hover:!opacity-100 hover:text-destructive" title="Delete"><Trash2 className="h-3 w-3" /></button>
            </div>
          ))
        )}
        {!loadingLists && lists.length < MAX_WATCHLISTS && (
          <div className="flex items-center gap-1">
            <input value={newName} onChange={(e) => setNewName(e.target.value)} onKeyDown={(e) => e.key === "Enter" && createList()}
              placeholder="New watchlist…" className="rounded-full border border-border/60 bg-card/60 px-3 py-1.5 text-sm focus:outline-none focus:ring-2 focus:ring-primary/30 w-40" />
            <button onClick={createList} disabled={!newName.trim() || busy} className="rounded-full bg-primary text-primary-foreground p-1.5 disabled:opacity-50"><Plus className="h-4 w-4" /></button>
          </div>
        )}
      </div>

      {/* Active watchlist */}
      {!loadingLists && lists.length === 0 ? (
        <div className="flex flex-col items-center justify-center py-20 text-center text-muted-foreground">
          <Star className="mb-3 h-10 w-10 text-primary/30" />
          <p className="font-semibold">No watchlists yet</p>
          <p className="mt-1 text-sm">Create your first watchlist above to start tracking stocks.</p>
        </div>
      ) : activeId ? (
        <div className="space-y-4">
          {/* Add stock — type-to-search, select-only (real NSE symbols only) */}
          <div className="max-w-sm">
            <SymbolSearch onSelect={(sym) => addStock(sym)} placeholder="Add a stock — type to search…" />
          </div>

          {loadingStocks ? (
            <div className="flex items-center gap-2 text-muted-foreground p-10 justify-center"><Loader2 className="h-5 w-5 animate-spin" /> Loading stocks…</div>
          ) : stocks.length === 0 ? (
            <div className="flex flex-col items-center justify-center py-16 text-center text-muted-foreground">
              <p className="font-semibold">This watchlist is empty</p>
              <p className="mt-1 text-sm">Add a symbol above to track it here.</p>
            </div>
          ) : (
            <div className="glass-card rounded-2xl overflow-hidden">
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b border-border/50 bg-card/60 text-xs uppercase tracking-wider text-muted-foreground">
                      <th className="px-3 py-3 text-left">Stock</th>
                      {COLS.map((c) => <th key={c.key} className="px-3 py-3 text-right whitespace-nowrap">{c.label}</th>)}
                      <th className="px-2 py-3"></th>
                    </tr>
                  </thead>
                  <tbody>
                    {stocks.map((s) => (
                      <tr key={s.symbol} className="border-b border-border/20 hover:bg-primary/5">
                        <td className="px-3 py-3">
                          <Link href={`/dashboard?ticker=${encodeURIComponent(s.symbol)}`} className="font-semibold text-primary hover:underline underline-offset-2">{s.symbol}</Link>
                          <div className="text-xs text-muted-foreground truncate max-w-[200px]">{s.name}</div>
                        </td>
                        {COLS.map((c) => {
                          const v = s[c.key];
                          const cls = c.signed && typeof v === "number" ? (v >= 0 ? "text-green-500" : "text-destructive") : "";
                          return <td key={c.key} className={cn("px-3 py-3 text-right font-mono whitespace-nowrap", cls)}>{(c.signed && typeof v === "number" && v > 0 ? "+" : "") + num(v, c.suffix)}</td>;
                        })}
                        <td className="px-2 py-3 text-right">
                          <button onClick={() => removeStock(s.symbol)} className="text-muted-foreground hover:text-destructive" title="Remove"><X className="h-4 w-4" /></button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      ) : null}
    </div>
  );
}
