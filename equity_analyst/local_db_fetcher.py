#!/usr/bin/env python3
"""
LocalDBFetcher
==============
Drop-in replacement for ScreenerFetcher that reads from india_market.duckdb
instead of scraping Screener.in live.

Returns the EXACT same dict structure as ScreenerFetcher.fetch() so the rest
of equity_analyst.py (FinancialDataExtractor, run_all_models, generate_excel)
works unchanged.

Usage:
    from local_db_fetcher import LocalDBFetcher
    raw = LocalDBFetcher("TCS").fetch()
    # raw has the same shape as ScreenerFetcher("TCS").fetch()
"""

import os
import sys
import math
from datetime import datetime, timedelta
from typing import Optional

# ── Optional duckdb import ───────────────────────────────────────────────────
try:
    import duckdb
    _DUCKDB = True
except ImportError:
    _DUCKDB = False

# ── Shared DB config (supports local DuckDB and MotherDuck) ──────────────────
_PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)
try:
    import db_config
except Exception:
    db_config = None


# ── DB search paths (relative to this file and common locations) ─────────────
_DB_SEARCH = [
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "india_market.duckdb"),
    os.path.expanduser("~/Desktop/ERA/india_market.duckdb"),
    os.path.join(os.getcwd(), "india_market.duckdb"),
]


def find_db(hint: str = None) -> Optional[str]:
    """
    Return the connection string for india_market data:
      - explicit hint, if it exists on disk
      - db_config.connection_string() (online MotherDuck or configured local path)
      - first existing path in _DB_SEARCH (legacy fallback)
      - None if nothing matches
    """
    if hint and os.path.exists(hint):
        return os.path.abspath(hint)

    if db_config is not None:
        if db_config.DB_MODE == "online":
            return db_config.connection_string()
        if os.path.exists(db_config.LOCAL_DB_PATH):
            return db_config.LOCAL_DB_PATH

    for p in _DB_SEARCH:
        if p and os.path.exists(p):
            return os.path.abspath(p)
    return None


def _sf(v, nd: int = 2):
    """Safe float — returns None for NaN/inf/bad values."""
    try:
        f = float(v)
        return None if math.isnan(f) or math.isinf(f) else round(f, nd)
    except Exception:
        return None


class LocalDBFetcher:
    """
    Reads india_market.duckdb and returns the same dict as ScreenerFetcher.fetch().

    Mapping from DB columns → Screener.in table rows:
      profit_loss rows:
        'Sales'             ← revenue
        'Net Profit'        ← net_profit
        'Operating Profit'  ← ebitda
        'OPM %'             ← ebitda / revenue * 100
        'EPS in Rs'         ← eps
        'Depreciation'      ← depreciation_amortisation
        'Profit before tax' ← profit_before_tax
        'Tax %'             ← tax_expense / profit_before_tax * 100

      balance_sheet rows:
        'Borrowings'        ← debt
        'Total Assets'      ← assets
        'Total Liabilities' ← liabilities
        'Reserves'          ← equity  (equity = Share Capital + Reserves)
        'Cash'              ← cash_equivalents

      cash_flow rows:
        'Cash from Operations'  ← operating_cash_flow
        'Capital Expenditure'   ← capital_expenditure (positive = outflow)
        'Cash from Investing'   ← -capital_expenditure (proxy; negative = outflow)
        'Net Cash Flow'         ← operating_cash_flow - capital_expenditure

      key_metrics:
        current_price    ← latest close from prices table
        market_cap_cr    ← shares_outstanding * price / 1e7
        pe_ratio         ← price / eps
        eps              ← latest annual EPS
        debt_cr          ← latest annual debt
        roe              ← from sector_benchmarks or net_profit / equity
        high_52w, low_52w← from prices over last 365 trading days

      shareholding:
        Promoters ← promoter_pct
        FIIs      ← fii_pct
        DIIs      ← dii_pct
        Public    ← public_pct
    """

    def __init__(self, ticker: str, db_path: str = None):
        self.ticker  = ticker.upper().strip().replace(".NS", "").replace(".BO", "")
        self.db_path = find_db(db_path)
        if not self.db_path:
            raise FileNotFoundError(
                "india_market.duckdb not found. "
                "Run: python3 india_market.py --status  to verify."
            )
        if not _DUCKDB:
            raise ImportError("duckdb not installed. Run: pip install duckdb")

    # ── Public interface (same as ScreenerFetcher) ───────────────────────────

    def fetch(self) -> dict:
        con = duckdb.connect(self.db_path, read_only=True)
        try:
            result = self._build_raw(con)
        finally:
            con.close()
        return result

    # ── Internal builders ────────────────────────────────────────────────────

    def _build_raw(self, con) -> dict:
        sym = self.ticker

        company_info = self._company_info(con, sym)
        key_metrics  = self._key_metrics(con, sym)
        fin_tables   = self._financial_tables(con, sym)
        shareholding = self._shareholding(con, sym)

        return {
            "ticker":       sym,
            "url":          f"local://india_market.duckdb/{sym}",
            "fetch_date":   datetime.now().strftime("%Y-%m-%d"),
            "company_info": company_info,
            "key_metrics":  key_metrics,
            "profit_loss":  fin_tables["profit_loss"],
            "balance_sheet":fin_tables["balance_sheet"],
            "cash_flow":    fin_tables["cash_flow"],
            "ratios":       fin_tables["ratios"],
            "shareholding": shareholding,
        }

    def _company_info(self, con, sym: str) -> dict:
        rows = con.execute(
            "SELECT company_name, sector, industry FROM companies WHERE symbol = ?",
            [sym]
        ).fetchall()
        if rows:
            name, sector, industry = rows[0]
        else:
            name, sector, industry = sym, None, None
        return {
            "name":    name or sym,
            "sector":  sector or industry or "",
            "about":   f"{name or sym} — data sourced from india_market.duckdb",
        }

    def _key_metrics(self, con, sym: str) -> dict:
        metrics = {}

        # ── Latest price + 52-week range ─────────────────────────────────────
        price_row = con.execute("""
            SELECT close FROM prices
            WHERE symbol = ? ORDER BY date DESC LIMIT 1
        """, [sym]).fetchone()
        if price_row:
            metrics["current_price"] = _sf(price_row[0])

        cutoff = (datetime.now() - timedelta(days=365)).strftime("%Y-%m-%d")
        range_row = con.execute("""
            SELECT MAX(high), MIN(low)
            FROM prices WHERE symbol = ? AND date >= ?
        """, [sym, cutoff]).fetchone()
        if range_row and range_row[0]:
            metrics["high_52w"] = _sf(range_row[0])
            metrics["low_52w"]  = _sf(range_row[1])

        # ── Latest annual financials ──────────────────────────────────────────
        fin = con.execute("""
            SELECT year, eps, net_profit, debt, equity, assets,
                   shares_outstanding, cash_equivalents
            FROM financials
            WHERE symbol = ? AND period = 'annual' AND eps IS NOT NULL
            ORDER BY year DESC LIMIT 1
        """, [sym]).fetchone()

        if fin:
            yr, eps, pat, debt, eq, assets, shares, cash = fin
            price = metrics.get("current_price")

            if eps:
                metrics["eps"] = _sf(eps)
            if debt:
                metrics["debt_cr"] = _sf(debt)
            if price and eps and eps > 0:
                metrics["pe_ratio"] = _sf(price / eps)
            if eq and eq > 0:
                # book value per share = equity_crores * 1e7 / shares
                if shares and shares > 0:
                    metrics["book_value"] = _sf(eq * 1e7 / shares)
            if shares and price and shares > 0:
                metrics["market_cap_cr"] = _sf(shares * price / 1e7)
            elif pat and eps and eps > 0:
                # fallback: derive shares from PAT / EPS, compute market cap
                shares_est = pat * 1e7 / eps
                if price:
                    metrics["market_cap_cr"] = _sf(shares_est * price / 1e7)

            # ROE proxy: net_profit / equity
            if pat and eq and eq > 0:
                metrics["roe"] = _sf(pat / eq * 100, nd=1)

        # ── ROCE from sector_benchmarks (median for sector) ──────────────────
        sb = con.execute("""
            SELECT sb.value
            FROM sector_benchmarks sb
            JOIN companies c ON c.sector = sb.sector
            WHERE c.symbol = ? AND sb.metric = 'roe_median'
        """, [sym]).fetchone()
        if sb and not metrics.get("roe"):
            metrics["roe"] = _sf(sb[0] * 100, nd=1)

        return metrics

    def _financial_tables(self, con, sym: str) -> dict:
        """Build profit_loss, balance_sheet, cash_flow, ratios dicts."""

        rows = con.execute("""
            SELECT year,
                   revenue, net_profit, ebitda, eps,
                   assets, liabilities, equity, debt,
                   operating_cash_flow, capital_expenditure,
                   depreciation_amortisation, shares_outstanding,
                   cash_equivalents, profit_before_tax, tax_expense
            FROM financials
            WHERE symbol = ? AND period = 'annual'
            ORDER BY year ASC
        """, [sym]).fetchall()

        if not rows:
            return self._empty_tables()

        # Build year-label headers: FY year → "Mar YYYY"
        headers = [f"Mar {r[0]}" for r in rows]

        # Helper: extract column as list
        def col(idx):
            return [_sf(r[idx]) for r in rows]

        rev   = col(1)
        pat   = col(2)
        ebitda= col(3)
        eps   = col(4)
        assets= col(5)
        liab  = col(6)
        eq    = col(7)
        debt  = col(8)
        ocf   = col(9)
        capex = col(10)
        dep   = col(11)
        # shares = col(12)
        cash  = col(13)
        pbt   = col(14)
        tax_e = col(15)

        # Derived series (with None safety)
        def safe_div(a, b, scale=1.0):
            if a is None or b is None or b == 0:
                return None
            return _sf(a / b * scale)

        opm_pct  = [safe_div(e, r, 100) for e, r in zip(ebitda, rev)]
        tax_pct  = [safe_div(t, p, 100) for t, p in zip(tax_e, pbt)]
        # Capex as negative cash flow (investing outflow)
        capex_cf = [(-c if c is not None else None) for c in capex]
        ncf      = [
            (_sf((o or 0) - (c or 0)) if (o is not None or c is not None) else None)
            for o, c in zip(ocf, capex)
        ]

        profit_loss = {
            "headers": headers,
            "rows": {
                "Sales":             rev,
                "Operating Profit":  ebitda,
                "OPM %":             opm_pct,
                "Depreciation":      dep,
                "Profit before tax": pbt,
                "Tax %":             tax_pct,
                "Net Profit":        pat,
                "EPS in Rs":         eps,
            }
        }

        balance_sheet = {
            "headers": headers,
            "rows": {
                "Reserves":          eq,      # equity ≈ share capital + reserves
                "Borrowings":        debt,
                "Total Liabilities": liab,
                "Total Assets":      assets,
                "Cash":              cash,
            }
        }

        cash_flow = {
            "headers": headers,
            "rows": {
                "Cash from Operations": ocf,
                "Capital Expenditure":  capex,      # positive = outflow
                "Cash from Investing":  capex_cf,   # negative = outflow (proxy)
                "Net Cash Flow":        ncf,
            }
        }

        # Ratios: only what we can derive
        ratios = {"headers": headers, "rows": {}}

        return {
            "profit_loss":   profit_loss,
            "balance_sheet": balance_sheet,
            "cash_flow":     cash_flow,
            "ratios":        ratios,
        }

    def _shareholding(self, con, sym: str) -> dict:
        row = con.execute("""
            SELECT promoter_pct, fii_pct, dii_pct, public_pct
            FROM shareholding WHERE symbol = ?
            ORDER BY quarter_end DESC LIMIT 1
        """, [sym]).fetchone()
        if not row:
            return {}
        promoter, fii, dii, public = row
        result = {}
        if promoter is not None: result["Promoters"] = _sf(promoter)
        if fii      is not None: result["FIIs"]      = _sf(fii)
        if dii      is not None: result["DIIs"]       = _sf(dii)
        if public   is not None: result["Public"]     = _sf(public)
        return result

    @staticmethod
    def _empty_tables() -> dict:
        empty = {"headers": [], "rows": {}}
        return {
            "profit_loss":   empty,
            "balance_sheet": empty,
            "cash_flow":     empty,
            "ratios":        empty,
        }


# ── Convenience function matching ScreenerFetcher.fetch() call pattern ───────

def fetch_from_db(ticker: str, db_path: str = None) -> dict:
    """Shorthand: LocalDBFetcher(ticker, db_path).fetch()"""
    return LocalDBFetcher(ticker, db_path).fetch()


# ── Quick sanity check ───────────────────────────────────────────────────────

if __name__ == "__main__":
    import sys, json
    sym = sys.argv[1] if len(sys.argv) > 1 else "TCS"
    print(f"Testing LocalDBFetcher for {sym}…")
    try:
        raw = fetch_from_db(sym)
        km  = raw["key_metrics"]
        pl  = raw["profit_loss"]
        ci  = raw["company_info"]
        print(f"  Company:       {ci['name']}  ({ci['sector']})")
        print(f"  Current price: ₹{km.get('current_price')}")
        print(f"  Market cap:    ₹{km.get('market_cap_cr')} Cr")
        print(f"  P/E:           {km.get('pe_ratio')}")
        print(f"  EPS:           {km.get('eps')}")
        print(f"  52w H/L:       {km.get('high_52w')} / {km.get('low_52w')}")
        print(f"  Shareholding:  {raw['shareholding']}")
        print(f"  P&L years:     {pl['headers']}")
        rev = pl["rows"].get("Sales", [])
        print(f"  Revenue series ({len(rev)} yrs): {rev[-3:]}…")
        print("✅  LocalDBFetcher working correctly.")
    except Exception as e:
        import traceback; traceback.print_exc()
        print(f"❌  Error: {e}")
