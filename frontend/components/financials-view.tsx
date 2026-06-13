"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { StatementTable as _StatementTable, type RowDef } from "@/components/statement-table";

// Re-export the shared statement table so dashboard/overview can import it from here.
export const StatementTable = _StatementTable;

// ── Screener-style statement row configs (driven by /api/financials) ──────────
const _div = (a: any, b: any): number | null =>
  a != null && b != null && Number(b) !== 0 ? (Number(a) / Number(b)) : null;
const _pct = (a: any, b: any): number | null => { const r = _div(a, b); return r == null ? null : r * 100; };

// Compound annual growth rate (%) over `years`, from an ascending-by-year rows array.
export const _cagr = (rows: any[], key: string, years: number): number | null => {
  if (!rows || rows.length < years + 1) return null;
  const end = Number(rows[rows.length - 1]?.[key]);
  const start = Number(rows[rows.length - 1 - years]?.[key]);
  if (!isFinite(end) || !isFinite(start) || start <= 0 || end <= 0) return null;
  return (Math.pow(end / start, 1 / years) - 1) * 100;
};

// P&L row order mirrors the main-branch Screener layout:
// Sales → Expenses → Operating Profit → EBITDA → EBITDA Margin % → OPM % →
// Other Income → Interest → Depreciation → EBIT → PBT → Tax % → Net Profit → EPS → Dividend Payout %.
const PL_ROWS: RowDef[] = [
  { label: "Sales", key: "revenue", bold: true },
  { label: "Expenses", derive: (r) =>
      r.revenue != null && r.operating_profit != null ? Number(r.revenue) - Number(r.operating_profit) : null },
  { label: "Operating profit", key: "operating_profit" },
  { label: "EBITDA", key: "ebitda" },
  { label: "EBITDA margin %", derive: (r) => _pct(r.ebitda, r.revenue), fmt: "pct", muted: true },
  { label: "OPM %", derive: (r) => _pct(r.operating_profit, r.revenue), fmt: "pct", muted: true },
  { label: "Other income", key: "other_income" },
  { label: "Interest", key: "interest_expense" },
  { label: "Depreciation", key: "depreciation_amortisation" },
  { label: "EBIT", key: "ebit" },
  { label: "Profit before tax", key: "profit_before_tax" },
  { label: "Tax %", derive: (r) => _pct(r.tax_expense, r.profit_before_tax), fmt: "pct", muted: true },
  { label: "Net profit", key: "net_profit", bold: true },
  { label: "EPS", key: "eps", fmt: "rs" },
  { label: "Dividend payout %", key: "dividend_payout_pct", fmt: "pct", muted: true },
];
// Banks / NBFCs / insurers report "Financing Profit" (not Operating Profit), and
// EBITDA / EBIT / OPM aren't meaningful for them — omit those rows and relabel,
// mirroring the main-branch P&L (commit 0c9b64e, FIN_SKIP).
const _FIN_SECTORS = new Set(["Banks", "Finance", "Insurance"]);
const PL_ROWS_FIN: RowDef[] = [
  { label: "Revenue", key: "revenue", bold: true },
  { label: "Interest", key: "interest_expense" },
  { label: "Expenses", derive: (r) =>
      r.revenue != null && r.operating_profit != null ? Number(r.revenue) - Number(r.operating_profit) : null },
  { label: "Financing profit", key: "operating_profit" },
  { label: "Financing margin %", derive: (r) => _pct(r.operating_profit, r.revenue), fmt: "pct", muted: true },
  { label: "Other income", key: "other_income" },
  { label: "Depreciation", key: "depreciation_amortisation" },
  { label: "Profit before tax", key: "profit_before_tax" },
  { label: "Tax %", derive: (r) => _pct(r.tax_expense, r.profit_before_tax), fmt: "pct", muted: true },
  { label: "Net profit", key: "net_profit", bold: true },
  { label: "EPS", key: "eps", fmt: "rs" },
  { label: "Dividend payout %", key: "dividend_payout_pct", fmt: "pct", muted: true },
];
export const plRows = (sector?: string): RowDef[] =>
  sector && _FIN_SECTORS.has(sector) ? PL_ROWS_FIN : PL_ROWS;
const BS_ROWS: RowDef[] = [
  { label: "Equity capital", key: "equity_capital" },
  { label: "Reserves", key: "reserves" },
  { label: "Borrowings", key: "debt" },
  // Other Liabilities = Total Liabilities − Equity (capital+reserves) − Borrowings
  { label: "Other liabilities", derive: (r) =>
      r.liabilities != null && r.equity != null && r.debt != null
        ? Number(r.liabilities) - Number(r.equity) - Number(r.debt) : null },
  { label: "Total liabilities", key: "liabilities", bold: true },
  { label: "Fixed assets", key: "fixed_assets" },
  { label: "CWIP", key: "cwip" },
  { label: "Investments", key: "investments_bs" },
  // Other Assets = Total Assets − Fixed Assets − CWIP − Investments
  { label: "Other assets", derive: (r) =>
      r.assets != null
        ? Number(r.assets) - (Number(r.fixed_assets) || 0) - (Number(r.cwip) || 0) - (Number(r.investments_bs) || 0) : null },
  { label: "Cash & equivalents", key: "cash_equivalents" },
  { label: "Total assets", key: "assets", bold: true },
  { label: "Book value / share", key: "book_value_per_share", fmt: "rs" },
];
const CF_ROWS: RowDef[] = [
  { label: "Cash from operations", key: "operating_cash_flow" },
  { label: "Cash from investing", key: "investing_cf" },
  { label: "Cash from financing", key: "cash_from_financing" },
  { label: "Net cash flow", key: "net_cash_flow", bold: true },
  { label: "Free cash flow", derive: (r) => r.free_cash_flow ?? (r.operating_cash_flow != null && r.capital_expenditure != null ? Number(r.operating_cash_flow) - Number(r.capital_expenditure) : null), bold: true },
  { label: "Capital expenditure", key: "capital_expenditure" },
];
const RATIO_ROWS: RowDef[] = [
  { label: "ROE", derive: (r) => _pct(r.net_profit, r.equity), fmt: "pct", bold: true },
  { label: "ROCE", derive: (r) => _pct((r.profit_before_tax ?? 0) + (r.interest_expense ?? 0), (r.equity ?? 0) + (r.debt ?? 0)), fmt: "pct", bold: true },
  { label: "Debt / Equity", derive: (r) => _div(r.debt, r.equity), fmt: "x" },
  { label: "EBITDA margin", derive: (r) => _pct(r.ebitda, r.revenue), fmt: "pct" },
  { label: "Net margin", derive: (r) => _pct(r.net_profit, r.revenue), fmt: "pct" },
  { label: "Interest coverage", derive: (r) => _div((r.profit_before_tax ?? 0) + (r.interest_expense ?? 0), r.interest_expense), fmt: "x" },
  { label: "Effective tax", derive: (r) => _pct(r.tax_expense, r.profit_before_tax), fmt: "pct" },
  { label: "Dividend payout", key: "dividend_payout_pct", fmt: "pct" },
];
const QUARTER_ROWS: RowDef[] = [
  { label: "Revenue", key: "revenue", bold: true },
  { label: "Net profit", key: "net_profit", bold: true },
  { label: "EPS", key: "eps", fmt: "rs" },
];

function Section({ title, subtitle, children }: { title: string; subtitle?: string; children: React.ReactNode }) {
  return (
    <div className="glass-card rounded-xl p-6 space-y-4">
      <div>
        <h3 className="text-lg font-semibold">{title}</h3>
        {subtitle && <p className="text-sm text-muted-foreground">{subtitle}</p>}
      </div>
      {children}
    </div>
  );
}

export function FinancialsView({ ticker }: { ticker: string }) {
  const [fin, setFin] = useState<{ annual: any[]; quarterly: any[] }>({ annual: [], quarterly: [] });
  const [sector, setSector] = useState("");
  const [loading, setLoading] = useState(false);

  // Full financial statements — same source as the dashboard.
  useEffect(() => {
    if (!ticker) { setFin({ annual: [], quarterly: [] }); return; }
    let alive = true;
    setLoading(true);
    api.get<{ success: boolean; annual: any[]; quarterly: any[] }>(`/api/financials/${encodeURIComponent(ticker)}`)
      .then((d) => { if (alive && d?.success) setFin({ annual: d.annual || [], quarterly: d.quarterly || [] }); })
      .catch(() => {})
      .finally(() => { if (alive) setLoading(false); });
    return () => { alive = false; };
  }, [ticker]);

  // Best-effort sector (drives the P&L row variant for banks/financials).
  useEffect(() => {
    if (!ticker) { setSector(""); return; }
    let alive = true;
    api.get<{ sector?: string }>(`/api/stock/${encodeURIComponent(ticker)}`)
      .then((d) => { if (alive) setSector(d?.sector || ""); })
      .catch(() => {});
    return () => { alive = false; };
  }, [ticker]);

  if (!ticker) {
    return (
      <div className="glass-card rounded-xl p-10 text-center text-sm text-muted-foreground">
        Enter a ticker to view its financial statements — e.g. open a stock from the dashboard, then click Financials.
      </div>
    );
  }

  if (loading && !fin.annual.length && !fin.quarterly.length) {
    return (
      <div className="glass-card rounded-xl p-10 text-center text-sm text-muted-foreground animate-pulse">
        Loading financials for {ticker}…
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <Section title="Profit & Loss" subtitle="Annual (₹ crore)">
        <StatementTable periods={fin.annual} rows={plRows(sector)} />
      </Section>

      <Section title="Balance Sheet" subtitle="Annual (₹ crore)">
        <StatementTable periods={fin.annual} rows={BS_ROWS} />
      </Section>

      <Section title="Cash Flow" subtitle="Annual (₹ crore)">
        <StatementTable periods={fin.annual} rows={CF_ROWS} />
      </Section>

      <Section title="Ratios" subtitle="Annual">
        <StatementTable periods={fin.annual} rows={RATIO_ROWS} />
      </Section>

      <Section title="Quarterly" subtitle="₹ crore">
        <StatementTable periods={fin.quarterly} rows={QUARTER_ROWS} />
      </Section>
    </div>
  );
}
