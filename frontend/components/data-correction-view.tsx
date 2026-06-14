"use client";

import { useCallback, useEffect, useState } from "react";
import { api, withStepUp } from "@/lib/api";
import { cn } from "@/lib/utils";
import { Pencil, RefreshCw, Undo2, History } from "lucide-react";

// Editable tables — mirrors apply_edit.ALLOW (server-side is authoritative).
const TABLE_SCHEMA: Record<string, { pk: string[]; cols: string[] }> = {
  financials: {
    pk: ["symbol", "period", "year", "quarter"],
    cols: ["revenue", "net_profit", "ebitda", "eps", "assets", "liabilities", "equity", "debt",
      "operating_cash_flow", "capital_expenditure", "depreciation_amortisation", "shares_outstanding",
      "cash_equivalents", "profit_before_tax", "tax_expense", "book_value_per_share", "operating_profit",
      "ebit", "equity_capital", "reserves"],
  },
  prices: { pk: ["symbol", "date"], cols: ["open", "high", "low", "close", "volume"] },
  shareholding: { pk: ["symbol", "quarter_end"], cols: ["promoter_pct", "fii_pct", "dii_pct", "public_pct", "total_shares"] },
};

interface CL {
  id: number; run_id: string; table: string; pk: string; column: string;
  old_value: string | null; new_value: string | null; reverted: boolean | null;
  reverted_run_id: string | null; s3_path: string | null; ts: string | null;
}

function fmtTs(s: string | null) { if (!s) return "—"; try { return new Date(s).toLocaleString(); } catch { return s; } }

export function DataCorrectionView() {
  // ── edit form ──
  const [table, setTable] = useState("financials");
  const [pk, setPk] = useState<Record<string, string>>({});
  const [column, setColumn] = useState("");
  const [newValue, setNewValue] = useState("");
  const [confirm, setConfirm] = useState(false);
  const [reviewFirst, setReviewFirst] = useState(true);
  const [editBusy, setEditBusy] = useState(false);
  const [editMsg, setEditMsg] = useState<string | null>(null);

  // ── changelog ──
  const [entries, setEntries] = useState<CL[]>([]);
  const [clTable, setClTable] = useState("");
  const [clSymbol, setClSymbol] = useState("");
  const [clBusy, setClBusy] = useState(false);
  const [rowBusy, setRowBusy] = useState<number | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const schema = TABLE_SCHEMA[table];

  const loadChangelog = useCallback(async () => {
    setClBusy(true); setErr(null);
    try {
      const qs = new URLSearchParams();
      if (clTable) qs.set("table", clTable);
      if (clSymbol.trim()) qs.set("symbol", clSymbol.trim());
      const r = await api.get<{ items: CL[] }>(`/api/admin/data/changelog?${qs.toString()}`);
      setEntries(r.items || []);
    } catch (e: any) { setErr(e?.message || "Failed to load change-log"); }
    finally { setClBusy(false); }
  }, [clTable, clSymbol]);

  useEffect(() => { loadChangelog(); }, [loadChangelog]);

  const submitEdit = async () => {
    setEditBusy(true); setEditMsg(null); setErr(null);
    try {
      const pkObj: Record<string, any> = {};
      for (const k of schema.pk) {
        let v: any = (pk[k] ?? "").trim();
        if (["year", "quarter"].includes(k)) v = parseInt(v, 10);
        pkObj[k] = v;
      }
      const nv = newValue.trim() === "" ? null : (isNaN(Number(newValue)) ? newValue : Number(newValue));
      const r = await api.post<{ id: string }>("/api/admin/data/edit",
        { table, pk: pkObj, column, new_value: nv, confirm, review: reviewFirst });
      setEditMsg(reviewFirst
        ? `Queued edit ${table}.${column} (run ${r.id.slice(0, 8)}) for REVIEW — open it in Data Ops → Detail to approve/reject.`
        : `Queued edit ${table}.${column} (run ${r.id.slice(0, 8)}). Applies via copy-swap; revertible.`);
      setConfirm(false);
      setTimeout(loadChangelog, 4000);
    } catch (e: any) { setErr(e?.message || "Edit failed"); }
    finally { setEditBusy(false); }
  };

  const revert = async (id: number) => {
    setRowBusy(id); setErr(null);
    try {
      await withStepUp((init) => api.post("/api/admin/data/changelog/revert", { entry_ids: [id], confirm: true }, init));
      setTimeout(loadChangelog, 4000);
    } catch (e: any) { setErr(e?.message || "Revert failed"); }
    finally { setRowBusy(null); }
  };

  return (
    <div className="space-y-6 mt-8">
      <div className="flex items-center gap-3">
        <Pencil className="h-5 w-5 text-primary" />
        <h2 className="text-lg font-bold">Data correction</h2>
      </div>

      {err && <div className="rounded-lg bg-destructive/10 text-destructive px-4 py-3 text-sm">{err}</div>}

      {/* Edit a value */}
      <div className="rounded-xl border border-border bg-card p-4">
        <h3 className="text-sm font-bold uppercase text-muted-foreground mb-3">Edit a value</h3>
        <div className="flex flex-wrap items-end gap-3">
          <div>
            <label className="block text-[11px] uppercase text-muted-foreground mb-1">Table</label>
            <select value={table} onChange={(e) => { setTable(e.target.value); setColumn(""); setPk({}); }}
              className="rounded-lg border border-border bg-background px-3 py-2 text-sm">
              {Object.keys(TABLE_SCHEMA).map((t) => <option key={t} value={t}>{t}</option>)}
            </select>
          </div>
          {schema.pk.map((k) => (
            <div key={k}>
              <label className="block text-[11px] uppercase text-muted-foreground mb-1">{k}</label>
              <input value={pk[k] ?? ""} onChange={(e) => setPk({ ...pk, [k]: e.target.value })}
                placeholder={k === "symbol" ? "RELIANCE" : k}
                className="rounded-lg border border-border bg-background px-3 py-2 text-sm w-28" />
            </div>
          ))}
          <div>
            <label className="block text-[11px] uppercase text-muted-foreground mb-1">Column</label>
            <select value={column} onChange={(e) => setColumn(e.target.value)}
              className="rounded-lg border border-border bg-background px-3 py-2 text-sm">
              <option value="">Select…</option>
              {schema.cols.map((c) => <option key={c} value={c}>{c}</option>)}
            </select>
          </div>
          <div>
            <label className="block text-[11px] uppercase text-muted-foreground mb-1">New value</label>
            <input value={newValue} onChange={(e) => setNewValue(e.target.value)} placeholder="blank = NULL"
              className="rounded-lg border border-border bg-background px-3 py-2 text-sm w-32" />
          </div>
          <label className="flex items-center gap-2 text-xs text-muted-foreground pb-2">
            <input type="checkbox" checked={reviewFirst} onChange={(e) => setReviewFirst(e.target.checked)} />
            review first
          </label>
          <label className="flex items-center gap-2 text-xs text-yellow-500 pb-2">
            <input type="checkbox" checked={confirm} onChange={(e) => setConfirm(e.target.checked)} />
            confirm (prod)
          </label>
          <button onClick={submitEdit} disabled={!column || schema.pk.some((k) => !(pk[k] ?? "").trim()) || editBusy}
            className="inline-flex items-center gap-2 rounded-lg bg-primary px-4 py-2 text-sm font-bold text-primary-foreground hover:opacity-90 disabled:opacity-50">
            <Pencil className="h-4 w-4" /> {editBusy ? "Queuing…" : "Apply edit"}
          </button>
        </div>
        {editMsg && <p className="text-xs text-green-500 mt-2">{editMsg}</p>}
      </div>

      {/* Change-log */}
      <div>
        <div className="flex items-center justify-between gap-3 mb-2 flex-wrap">
          <h3 className="text-sm font-bold uppercase text-muted-foreground flex items-center gap-2">
            <History className="h-4 w-4" /> Change log
          </h3>
          <div className="flex items-center gap-2">
            <select value={clTable} onChange={(e) => setClTable(e.target.value)} className="rounded-lg border border-border bg-background px-3 py-1.5 text-sm">
              <option value="">All tables</option>
              {Object.keys(TABLE_SCHEMA).map((t) => <option key={t} value={t}>{t}</option>)}
            </select>
            <input value={clSymbol} onChange={(e) => setClSymbol(e.target.value)} placeholder="symbol"
              className="rounded-lg border border-border bg-background px-3 py-1.5 text-sm w-32" />
            <button onClick={loadChangelog} disabled={clBusy} className="inline-flex items-center gap-1 rounded-md border border-border px-2 py-1.5 text-xs hover:bg-secondary/50">
              <RefreshCw className={cn("h-3 w-3", clBusy && "animate-spin")} /> Refresh
            </button>
          </div>
        </div>
        <div className="overflow-x-auto rounded-xl border border-border">
          <table className="w-full text-sm">
            <thead className="bg-secondary/40 text-left text-xs uppercase text-muted-foreground">
              <tr>
                <th className="px-3 py-2">When</th><th className="px-3 py-2">Table</th>
                <th className="px-3 py-2">PK</th><th className="px-3 py-2">Column</th>
                <th className="px-3 py-2">Old → New</th><th className="px-3 py-2"></th>
              </tr>
            </thead>
            <tbody>
              {clBusy ? (
                <tr><td colSpan={6} className="px-3 py-8 text-center text-muted-foreground">Loading…</td></tr>
              ) : entries.length === 0 ? (
                <tr><td colSpan={6} className="px-3 py-8 text-center text-muted-foreground">No changes logged.</td></tr>
              ) : entries.map((e) => (
                <tr key={e.id} className={cn("border-t border-border/50 hover:bg-secondary/20", e.reverted && "opacity-50")}>
                  <td className="px-3 py-2 text-xs text-muted-foreground">{fmtTs(e.ts)}</td>
                  <td className="px-3 py-2 font-mono text-xs">{e.table}</td>
                  <td className="px-3 py-2 font-mono text-[11px] max-w-xs truncate" title={e.pk}>{e.pk}</td>
                  <td className="px-3 py-2 font-mono text-xs">{e.column}</td>
                  <td className="px-3 py-2 text-xs"><span className="text-muted-foreground">{e.old_value ?? "∅"}</span> → <span className="font-medium">{e.new_value ?? "∅"}</span></td>
                  <td className="px-3 py-2">
                    {e.reverted ? <span className="text-[10px] uppercase text-muted-foreground">reverted</span> : (
                      <button onClick={() => revert(e.id)} disabled={rowBusy === e.id}
                        className="inline-flex items-center gap-1 rounded-md border border-border px-2 py-1 text-xs hover:bg-secondary/50 disabled:opacity-50">
                        <Undo2 className={cn("h-3 w-3", rowBusy === e.id && "animate-spin")} /> Revert
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
