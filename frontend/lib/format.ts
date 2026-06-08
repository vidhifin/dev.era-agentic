// Shared number/currency formatters — use these everywhere so the same value is
// displayed identically across the app (cards, tables, charts, chips).

/** Compact ₹-crore figure: ≥1L Cr → "₹2.08L Cr"; ≥100 Cr → "₹13,402 Cr"; else "₹13.43 Cr". */
export function fmtCrore(v: number | null | undefined): string {
  if (v == null || isNaN(Number(v))) return "—";
  const n = Number(v);
  const a = Math.abs(n);
  const sign = n < 0 ? "-" : "";
  if (a >= 1e5) return `${sign}₹${(a / 1e5).toFixed(2)}L Cr`;
  if (a >= 100) return `${sign}₹${a.toLocaleString("en-IN", { maximumFractionDigits: 0 })} Cr`;
  return `${sign}₹${a.toFixed(2)} Cr`;
}

/** Rupee value (per-share etc.): "₹1,291.00". */
export function fmtRupee(v: number | null | undefined, dp = 2): string {
  if (v == null || isNaN(Number(v))) return "—";
  return `₹${Number(v).toLocaleString("en-IN", { minimumFractionDigits: dp, maximumFractionDigits: dp })}`;
}

/** Share/volume count, compact Indian units: "1.78 Cr", "177.83 L", "9,402". */
export function fmtCount(v: number | null | undefined): string {
  if (v == null || isNaN(Number(v))) return "—";
  const n = Number(v);
  if (n >= 1e7) return `${(n / 1e7).toFixed(2)} Cr`;
  if (n >= 1e5) return `${(n / 1e5).toFixed(2)} L`;
  return n.toLocaleString("en-IN");
}
