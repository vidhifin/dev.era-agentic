"use client";

import { cn } from "@/lib/utils";

export type Fmt = "cr" | "pct" | "x" | "rs" | "num";

export interface RowDef {
  label: string;
  key?: string;                       // read this field off each period record
  derive?: (r: any) => number | null; // ...or compute it
  fmt?: Fmt;
  bold?: boolean;
  muted?: boolean;
}

function fmtVal(v: number | null | undefined, fmt: Fmt = "cr"): string {
  if (v == null || (typeof v === "number" && isNaN(v))) return "—";
  const n = Number(v);
  if (fmt === "pct") return `${n.toFixed(1)}%`;
  if (fmt === "x") return `${n.toFixed(2)}×`;
  if (fmt === "rs") return `₹${n.toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;
  if (fmt === "num") return n.toLocaleString("en-IN", { maximumFractionDigits: 0 });
  // cr — compact ₹ crore
  const sign = n < 0 ? "-" : "";
  const a = Math.abs(n);
  if (a >= 100000) return `${sign}₹${(a / 100000).toFixed(2)}L Cr`;
  return `${sign}₹${a.toLocaleString("en-IN", { maximumFractionDigits: 0 })} Cr`;
}

/** Screener-style statement: row labels down the left, one column per period. */
export function StatementTable({ periods, rows }: { periods: any[]; rows: RowDef[] }) {
  if (!periods?.length) {
    return <p className="text-sm text-muted-foreground py-8 text-center">No data available.</p>;
  }
  return (
    <div className="rounded-lg border border-border/50 overflow-hidden">
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-border/50 bg-secondary text-xs uppercase tracking-wider text-muted-foreground">
              <th className="px-3 py-2 text-left sticky left-0 bg-secondary z-20 border-r border-border/40">Item</th>
              {periods.map((p, i) => (
                <th key={i} className="px-3 py-2 text-right whitespace-nowrap">{p.label}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.label} className="border-b border-border/20 last:border-0 hover:bg-primary/5">
                <td className={cn("px-3 py-1.5 text-left whitespace-nowrap sticky left-0 bg-card z-20 border-r border-border/40",
                  row.bold && "font-semibold", row.muted && "text-muted-foreground")}>
                  {row.label}
                </td>
                {periods.map((p, i) => {
                  const v = row.derive ? row.derive(p) : (row.key ? p[row.key] : null);
                  return (
                    <td key={i} className={cn("px-3 py-1.5 text-right font-mono whitespace-nowrap",
                      row.bold && "font-semibold")}>
                      {fmtVal(v as number, row.fmt)}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
