"use client";

import { useCallback, useEffect, useState } from "react";
import { api, withStepUp, ApiError } from "@/lib/api";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import {
  HardDrive, RefreshCw, Database, DownloadCloud, UploadCloud, Trash2,
  AlertTriangle, FileText,
} from "lucide-react";

type DbName = "india_market" | "era_docs";

interface DiskDb { db: DbName; path: string; exists: boolean; size_bytes: number | null; }
interface Disk {
  env: string; mount: string;
  total_bytes: number; used_bytes: number; free_bytes: number; used_pct: number | null;
  databases: DiskDb[];
}
interface Backup {
  id: number; db: DbName; env: string; s3_bucket: string; s3_key: string;
  size_bytes: number | null; sha256: string | null; note: string | null;
  created_by: string | null; run_id: string | null; created_at: string | null;
}
interface CovType { exchange: string; doc_type: string; status: string; docs: number; symbols: number; latest: string | null; }
interface CovTotal { exchange: string; ingested: number; failed: number; symbols: number; }
interface Coverage {
  by_exchange_type: CovType[]; totals_by_exchange: CovTotal[];
  total_chunks: number; db: string; error?: string;
}

interface Run {
  id: string; job_type: string; status: string; env: string;
  params: { db?: string } | null;
  started_at: string | null; finished_at: string | null; error?: string | null;
}

const DBS: { key: DbName; label: string }[] = [
  { key: "india_market", label: "Analytics (india_market)" },
  { key: "era_docs", label: "DocRAG corpus (era_docs)" },
];

const DB_JOBS = ["db_backup", "db_restore", "db_reset_empty"];
const DB_JOB_LABEL: Record<string, string> = {
  db_backup: "Backup → S3", db_restore: "Restore from S3", db_reset_empty: "Reset to empty",
};
const IN_FLIGHT = ["queued", "running"];

function fmtBytes(n: number | null | undefined): string {
  if (n == null) return "—";
  if (n >= 1e9) return `${(n / 1e9).toFixed(1)} GB`;
  if (n >= 1e6) return `${(n / 1e6).toFixed(0)} MB`;
  if (n >= 1e3) return `${(n / 1e3).toFixed(0)} KB`;
  return `${n} B`;
}

function fmtTime(s: string | null): string {
  if (!s) return "—";
  try { return new Date(s).toLocaleString(); } catch { return s; }
}

export function DatabaseView() {
  const [disk, setDisk] = useState<Disk | null>(null);
  const [backups, setBackups] = useState<Backup[]>([]);
  const [coverage, setCoverage] = useState<Coverage | null>(null);
  const [dbRuns, setDbRuns] = useState<Run[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<string>("");      // action-in-flight label
  const [msg, setMsg] = useState<string>("");
  const [err, setErr] = useState<string>("");

  const isProd = disk?.env === "prod";

  const load = useCallback(async (spin = true) => {
    if (spin) setLoading(true);
    setErr("");
    try {
      const [d, b, c, r] = await Promise.all([
        api.get<Disk>("/api/admin/data/disk"),
        api.get<{ backups: Backup[] }>("/api/admin/data/backups"),
        api.get<Coverage>("/api/admin/data/doc-coverage"),
        // recent DB-console runs (backup/restore/reset) so the running state shows
        // HERE, in the matching section — not only on the Data Ops page.
        api.get<{ items: Run[] }>("/api/admin/data/runs?limit=50").catch(() => ({ items: [] })),
      ]);
      setDisk(d);
      setBackups(b.backups || []);
      setCoverage(c);
      setDbRuns((r.items || []).filter((x) => DB_JOBS.includes(x.job_type)));
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "Failed to load database console");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  // Poll while any backup/restore/reset is in flight, so the section updates live
  // and the new backup + freed disk appear the moment it completes.
  const anyInFlight = dbRuns.some((r) => IN_FLIGHT.includes(r.status));
  useEffect(() => {
    if (!anyInFlight) return;
    const t = setInterval(() => load(false), 4000);
    return () => clearInterval(t);
  }, [anyInFlight, load]);

  const flash = (m: string) => { setMsg(m); setTimeout(() => setMsg(""), 6000); };

  const createBackup = async (db: DbName) => {
    const note = window.prompt(`Optional note for this ${db} backup:`) ?? undefined;
    setBusy(`backup:${db}`); setErr("");
    try {
      const r = await api.post<{ id: string }>("/api/admin/data/db/backup", { db, note });
      flash(`Backup of ${db} queued (run ${r.id.slice(0, 8)}) — progress shows below.`);
      load(false);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "Backup failed to enqueue");
    } finally { setBusy(""); }
  };

  const restore = async (b: Backup) => {
    if (!window.confirm(
      `Restore ${b.db} from\n${b.s3_key}\n(${fmtBytes(b.size_bytes)}, taken ${fmtTime(b.created_at)})?\n\n` +
      `This REPLACES the current ${disk?.env} ${b.db} DB (a .prev rollback is kept).`)) return;
    setBusy(`restore:${b.id}`); setErr("");
    try {
      await withStepUp((init) => api.post("/api/admin/data/db/restore", {
        db: b.db, s3_key: b.s3_key, expect_sha256: b.sha256 || undefined,
        confirm_prod_write: isProd,
      }, init));
      flash(`Restore of ${b.db} queued — progress shows below.`);
      load(false);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "Restore failed to enqueue");
    } finally { setBusy(""); }
  };

  const resetEmpty = async (db: DbName) => {
    if (isProd) return;   // belt-and-suspenders; UI hides it on prod
    if (!window.confirm(
      `Reset the DEV ${db} DB to an EMPTY schema-only shell?\n\nAll dev ${db} data is discarded ` +
      `(a .prev rollback is kept). This cannot be done on prod.`)) return;
    setBusy(`reset:${db}`); setErr("");
    try {
      await withStepUp((init) => api.post("/api/admin/data/db/reset-empty", { db }, init));
      flash(`Reset-to-empty of dev ${db} queued — progress shows below.`);
      load(false);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "Reset failed to enqueue");
    } finally { setBusy(""); }
  };

  const usedPct = disk?.used_pct ?? 0;
  const gaugeColor = usedPct >= 90 ? "bg-destructive" : usedPct >= 75 ? "bg-yellow-500" : "bg-primary";

  return (
    <div className="space-y-6 animate-fade-in">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold flex items-center gap-2">
            <HardDrive className="h-6 w-6 text-primary" />
            Database &amp; Backups
            {disk && (
              <span className={cn(
                "text-xs font-bold uppercase px-2 py-0.5 rounded-full",
                isProd ? "bg-destructive/10 text-destructive" : "bg-primary/10 text-primary"
              )}>{disk.env}</span>
            )}
          </h1>
          <p className="text-sm text-muted-foreground mt-1">
            Server disk, versioned S3 backups, restore/reset, and DocRAG coverage.
          </p>
        </div>
        <Button variant="outline" size="icon" onClick={() => load()} disabled={loading}>
          <RefreshCw className={cn("h-4 w-4", loading && "animate-spin")} />
        </Button>
      </div>

      {msg && (
        <div className="bg-green-500/10 text-green-600 dark:text-green-400 border border-green-500/20 rounded-xl p-3 text-sm font-medium">
          {msg}
        </div>
      )}
      {err && (
        <div className="bg-destructive/10 text-destructive border border-destructive/20 rounded-xl p-3 flex items-center gap-2 text-sm font-medium">
          <AlertTriangle className="h-4 w-4 shrink-0" /> {err}
        </div>
      )}

      {/* Disk gauge */}
      <div className="glass-card rounded-xl p-5">
        <div className="flex items-center justify-between mb-3">
          <h2 className="font-semibold flex items-center gap-2"><HardDrive className="h-4 w-4 text-primary" /> Server disk</h2>
          {disk && (
            <span className="text-sm text-muted-foreground">
              {fmtBytes(disk.free_bytes)} free of {fmtBytes(disk.total_bytes)} · {disk.mount}
            </span>
          )}
        </div>
        <div className="h-3 w-full rounded-full bg-secondary overflow-hidden">
          <div className={cn("h-full transition-all", gaugeColor)} style={{ width: `${Math.min(usedPct, 100)}%` }} />
        </div>
        <div className="mt-2 text-sm text-muted-foreground">{usedPct}% used</div>
        <div className="grid sm:grid-cols-2 gap-3 mt-4">
          {disk?.databases.map((d) => (
            <div key={d.db} className="bg-secondary/40 rounded-lg p-3 flex items-center gap-3">
              <Database className="h-5 w-5 text-primary/70 shrink-0" />
              <div className="min-w-0">
                <div className="text-sm font-semibold">{d.db}</div>
                <div className="text-xs text-muted-foreground truncate">{d.exists ? fmtBytes(d.size_bytes) : "missing"} · {d.path}</div>
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* Per-DB actions + backups */}
      {DBS.map(({ key, label }) => {
        const rows = backups.filter((b) => b.db === key);
        return (
          <div key={key} className="glass-card rounded-xl p-5">
            <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
              <h2 className="font-semibold flex items-center gap-2"><Database className="h-4 w-4 text-primary" /> {label}</h2>
              <div className="flex items-center gap-2">
                <Button size="sm" className="gap-1" disabled={!!busy} onClick={() => createBackup(key)}>
                  <UploadCloud className="h-4 w-4" /> {busy === `backup:${key}` ? "Queuing…" : "Backup → S3"}
                </Button>
                {!isProd && (
                  <Button size="sm" variant="outline" className="gap-1 text-destructive border-destructive/40 hover:bg-destructive/10"
                          disabled={!!busy} onClick={() => resetEmpty(key)}>
                    <Trash2 className="h-4 w-4" /> Reset dev → empty
                  </Button>
                )}
              </div>
            </div>

            {/* Live backup/restore/reset activity for THIS db — shown here, not only on Data Ops */}
            {(() => {
              const mine = dbRuns.filter((r) => r.params?.db === key);
              const live = mine.filter((r) => IN_FLIGHT.includes(r.status));
              const latest = mine[0];
              return (
                <>
                  {live.map((r) => (
                    <div key={r.id} className="mb-2 flex items-center gap-2 rounded-lg bg-primary/5 border border-primary/20 px-3 py-2 text-sm">
                      <RefreshCw className="h-4 w-4 text-primary animate-spin shrink-0" />
                      <span className="font-medium">{DB_JOB_LABEL[r.job_type] || r.job_type}</span>
                      <span className="text-[10px] font-bold uppercase px-1.5 py-0.5 rounded-full bg-primary/10 text-primary">{r.status}</span>
                      <span className="ml-auto text-xs text-muted-foreground">{r.started_at ? `started ${fmtTime(r.started_at)}` : "queued"}</span>
                    </div>
                  ))}
                  {!live.length && latest?.status === "failed" && (
                    <div className="mb-2 flex items-center gap-2 rounded-lg bg-destructive/10 border border-destructive/20 px-3 py-2 text-sm text-destructive">
                      <AlertTriangle className="h-4 w-4 shrink-0" />
                      <span className="font-medium">{DB_JOB_LABEL[latest.job_type] || latest.job_type} failed</span>
                      <span className="ml-auto text-xs truncate max-w-[260px]" title={latest.error || ""}>{latest.error || "see Data Ops"}</span>
                    </div>
                  )}
                </>
              );
            })()}

            {rows.length === 0 ? (
              <p className="text-sm text-muted-foreground">No backups yet for this DB.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="text-left text-xs uppercase text-muted-foreground border-b border-border/50">
                      <th className="py-2 pr-3">When</th>
                      <th className="py-2 pr-3">Source</th>
                      <th className="py-2 pr-3">Size</th>
                      <th className="py-2 pr-3">By</th>
                      <th className="py-2 pr-3">Note</th>
                      <th className="py-2 pr-3 text-right">Restore</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((b) => (
                      <tr key={b.id} className="border-b border-border/30 last:border-0">
                        <td className="py-2 pr-3 whitespace-nowrap">{fmtTime(b.created_at)}</td>
                        <td className="py-2 pr-3">
                          <span className={cn("text-[10px] font-bold uppercase px-1.5 py-0.5 rounded-full",
                            b.env === "prod" ? "bg-destructive/10 text-destructive" : "bg-primary/10 text-primary")}>{b.env}</span>
                        </td>
                        <td className="py-2 pr-3 whitespace-nowrap">{fmtBytes(b.size_bytes)}</td>
                        <td className="py-2 pr-3 truncate max-w-[140px]" title={b.created_by || ""}>{b.created_by || "—"}</td>
                        <td className="py-2 pr-3 truncate max-w-[180px]" title={b.note || ""}>{b.note || "—"}</td>
                        <td className="py-2 pr-3 text-right">
                          <Button size="sm" variant="outline" className="gap-1" disabled={!!busy} onClick={() => restore(b)}>
                            <DownloadCloud className="h-3.5 w-3.5" /> {busy === `restore:${b.id}` ? "…" : "Restore"}
                          </Button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        );
      })}

      {/* DocRAG coverage */}
      <div className="glass-card rounded-xl p-5">
        <h2 className="font-semibold flex items-center gap-2 mb-4"><FileText className="h-4 w-4 text-primary" /> DocRAG coverage</h2>
        {coverage?.error ? (
          <p className="text-sm text-muted-foreground">{coverage.error}</p>
        ) : coverage ? (
          <>
            <div className="grid sm:grid-cols-3 gap-3 mb-4">
              {coverage.totals_by_exchange.map((t) => (
                <div key={t.exchange} className="bg-secondary/40 rounded-lg p-3">
                  <div className="text-sm font-semibold mb-1">{t.exchange}</div>
                  <div className="text-xs text-muted-foreground">
                    {t.ingested.toLocaleString()} ingested · {t.failed.toLocaleString()} failed · {t.symbols.toLocaleString()} symbols
                  </div>
                </div>
              ))}
              <div className="bg-secondary/40 rounded-lg p-3">
                <div className="text-sm font-semibold mb-1">Chunks</div>
                <div className="text-xs text-muted-foreground">{coverage.total_chunks.toLocaleString()} embedded</div>
              </div>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-left text-xs uppercase text-muted-foreground border-b border-border/50">
                    <th className="py-2 pr-3">Exchange</th>
                    <th className="py-2 pr-3">Doc type</th>
                    <th className="py-2 pr-3">Status</th>
                    <th className="py-2 pr-3 text-right">Docs</th>
                    <th className="py-2 pr-3 text-right">Symbols</th>
                    <th className="py-2 pr-3">Latest</th>
                  </tr>
                </thead>
                <tbody>
                  {coverage.by_exchange_type.map((r, i) => (
                    <tr key={i} className="border-b border-border/30 last:border-0">
                      <td className="py-2 pr-3">{r.exchange}</td>
                      <td className="py-2 pr-3">{r.doc_type}</td>
                      <td className="py-2 pr-3">
                        <span className={cn("text-[10px] font-bold uppercase px-1.5 py-0.5 rounded-full",
                          r.status === "ingested" ? "bg-green-500/10 text-green-500" : "bg-destructive/10 text-destructive")}>{r.status}</span>
                      </td>
                      <td className="py-2 pr-3 text-right">{r.docs.toLocaleString()}</td>
                      <td className="py-2 pr-3 text-right">{r.symbols.toLocaleString()}</td>
                      <td className="py-2 pr-3 whitespace-nowrap">{r.latest || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        ) : (
          <p className="text-sm text-muted-foreground">Loading…</p>
        )}
      </div>
    </div>
  );
}
