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
    Return the connection string for india_market data.
    Priority:
      1. explicit hint (local path)
      2. MOTHERDUCK_TOKEN in env → MotherDuck cloud DB
      3. db_config module (legacy)
      4. _DB_SEARCH local file scan
    """
    if hint and os.path.exists(hint):
        return os.path.abspath(hint)

    # ── MotherDuck: load .env from era-server if not already loaded ───────────
    _env_path = os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", "era-server", ".env"
    )
    try:
        from dotenv import load_dotenv as _ldenv
        _ldenv(_env_path, override=False)   # override=False: don't stomp existing env
    except Exception:
        pass

    # ── Prefer the explicit local DuckDB the rest of the app uses ─────────────
    # The API (db_connection) reads LOCAL_DB_PATH; honour it here too so this
    # fetcher never silently diverges to a stale MotherDuck snapshot. Without this
    # the valuation page read a months-old MotherDuck DB (pre-financials-overhaul).
    _local = os.getenv("LOCAL_DB_PATH", "").strip()
    if _local and os.path.exists(_local):
        return os.path.abspath(_local)

    token = os.getenv("MOTHERDUCK_TOKEN", "").strip()
    if token:
        db_name = os.getenv("MOTHERDUCK_DB", "india_market_updated_07052026").strip()
        os.environ["MOTHERDUCK_TOKEN"] = token   # ensure child processes see it
        return f"md:{db_name}"

    # ── Legacy db_config module ───────────────────────────────────────────────
    if db_config is not None:
        if getattr(db_config, "DB_MODE", "") == "online":
            return db_config.connection_string()
        local = getattr(db_config, "LOCAL_DB_PATH", "")
        if local and os.path.exists(local):
            return local

    # ── Local file scan ───────────────────────────────────────────────────────
    for p in _DB_SEARCH:
        if p and os.path.exists(p) and os.path.getsize(p) > 1_000_000:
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
        'Expenses'          ← revenue - operating_profit  (derived)
        'Operating Profit'  ← operating_profit  (Sales − Expenses)
        'OPM %'             ← operating_profit / revenue * 100
        'EBITDA (₹ Cr)'     ← ebitda  (= operating_profit + other_income, Yahoo-matched)
        'Other Income'      ← other_income
        'Interest'          ← interest_expense
        'Depreciation'      ← depreciation_amortisation
        'EBIT'              ← ebit  (= EBITDA − depreciation_amortisation)
        'Profit before tax' ← profit_before_tax
        'Tax %'             ← tax_expense / profit_before_tax * 100
        'Net Profit'        ← net_profit
        'EPS in Rs'         ← eps

      balance_sheet rows:
        'Share Capital + Reserves' ← equity
        'Borrowings'               ← debt
        'Other Liabilities'        ← liabilities - debt - equity  (derived)
        'Total Liabilities'        ← liabilities
        'Fixed Assets'             ← N/A (not in DB)
        'Investments'              ← N/A (not in DB)
        'Other Assets'             ← assets - cash_equivalents  (derived)
        'Cash & Equivalents'       ← cash_equivalents
        'Total Assets'             ← assets

      cash_flow rows:
        'Cash from Operations'  ← operating_cash_flow
        'Cash from Investing'   ← -capital_expenditure (proxy; negative = outflow)
        'Cash from Financing'   ← cash_from_financing (from Screener.in; populated by rescrape_nulls.py)
        'Net Cash Flow'         ← OCF + Investing + Financing (all three when available)
        'Free Cash Flow'        ← operating_cash_flow - capital_expenditure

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
        # MotherDuck doesn't support read_only=True; local files do
        is_remote = self.db_path.startswith("md:")
        con = duckdb.connect(self.db_path) if is_remote else duckdb.connect(self.db_path, read_only=True)
        try:
            result = self._build_raw(con)
        finally:
            con.close()
        return result

    # ── Schema introspection ─────────────────────────────────────────────────

    def _fin_columns(self, con) -> set:
        """Return the set of column names actually present in the financials table."""
        rows = con.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_name = 'financials'"
        ).fetchall()
        return {r[0] for r in rows}

    def _col(self, name: str, available: set) -> str:
        """Return 'name' if column exists, else 'NULL AS name' — safe for any schema."""
        return name if name in available else f"NULL AS {name}"

    # ── Internal builders ────────────────────────────────────────────────────

    def _build_raw(self, con) -> dict:
        sym = self.ticker

        # Discover schema once — guards against missing columns in any DB version
        fin_cols = self._fin_columns(con)

        company_info = self._company_info(con, sym)
        key_metrics  = self._key_metrics(con, sym, fin_cols)
        fin_tables   = self._financial_tables(con, sym, fin_cols)
        shareholding = self._shareholding(con, sym)
        dividends    = self._dividends(con, sym)

        return {
            "ticker":            sym,
            "url":               f"local://india_market.duckdb/{sym}",
            "fetch_date":        datetime.now().strftime("%Y-%m-%d"),
            "company_info":      company_info,
            "key_metrics":       key_metrics,
            # Expose shares_outstanding at top level for shares_cr() to use directly.
            # This avoids the face_value bug (Screener km often stores wrong face_value,
            # e.g. Asian Paints: fv=₹0.05 instead of ₹1 → 20× inflated share count).
            "shares_outstanding": key_metrics.get("shares_outstanding"),
            "profit_loss":       fin_tables["profit_loss"],
            "balance_sheet":     fin_tables["balance_sheet"],
            "cash_flow":         fin_tables["cash_flow"],
            "ratios":            fin_tables["ratios"],
            "shareholding": shareholding,
            "dividends":    dividends,   # { fiscal_year: declared_dps } from corporate_actions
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

    def _key_metrics(self, con, sym: str, fin_cols: set = None) -> dict:
        if fin_cols is None:
            fin_cols = self._fin_columns(con)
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

        # ── Latest annual financials (schema-safe) ────────────────────────────
        # Use NULL AS col for any columns absent from this DB version
        c = self._col
        fin = con.execute(f"""
            SELECT year, eps, net_profit, debt, equity, assets,
                   {c('shares_outstanding', fin_cols)},
                   {c('cash_equivalents', fin_cols)},
                   {c('dividend_payout_pct', fin_cols)}
            FROM financials
            WHERE symbol = ? AND period = 'annual' AND eps IS NOT NULL
            ORDER BY year DESC LIMIT 1
        """, [sym]).fetchone()

        if fin:
            yr, eps, pat, debt, eq, assets, shares, cash, div_payout = fin
            price = metrics.get("current_price")

            if eps:
                metrics["eps"] = _sf(eps)
            if debt:
                metrics["debt_cr"] = _sf(debt)
            if price and eps and eps > 0:
                metrics["pe_ratio"] = _sf(price / eps)
            if eq and eq > 0 and shares and shares > 0:
                metrics["book_value"] = _sf(eq * 1e7 / shares)
            if shares and shares > 0:
                metrics["shares_outstanding"] = shares
            if shares and price and shares > 0:
                metrics["market_cap_cr"] = _sf(shares * price / 1e7)
            elif pat and eps and eps > 0:
                shares_est = pat * 1e7 / eps
                if price:
                    metrics["market_cap_cr"] = _sf(shares_est * price / 1e7)

            # ROE proxy
            if pat and eq and eq > 0:
                metrics["roe"] = _sf(pat / eq * 100, nd=1)

            # Dividend payout % (column may not exist — div_payout will be None)
            if div_payout and div_payout > 0 and eps and eps > 0:
                dps = eps * div_payout / 100
                metrics["dividend_payout_pct"] = _sf(div_payout, nd=2)
                if price and price > 0:
                    metrics["dividend_yield"] = _sf(dps / price * 100, nd=2)

        # ── Dividend yield from corporate_actions (fallback / supplement) ─────
        if not metrics.get("dividend_yield"):
            try:
                div_row = con.execute("""
                    SELECT SUM(value)
                    FROM corporate_actions
                    WHERE symbol = ? AND action_type = 'dividend'
                      AND YEAR(date) >= YEAR(current_date) - 1
                """, [sym]).fetchone()
                if div_row and div_row[0] and metrics.get("current_price", 0) > 0:
                    metrics["dividend_yield"] = _sf(
                        div_row[0] / metrics["current_price"] * 100, nd=2
                    )
            except Exception:
                pass

        # ── ROE from sector_benchmarks fallback ───────────────────────────────
        sb = con.execute("""
            SELECT sb.value
            FROM sector_benchmarks sb
            JOIN companies c ON c.sector = sb.sector
            WHERE c.symbol = ? AND sb.metric = 'roe_median'
        """, [sym]).fetchone()
        if sb and not metrics.get("roe"):
            metrics["roe"] = _sf(sb[0] * 100, nd=1)

        return metrics

    def _financial_tables(self, con, sym: str, fin_cols: set = None) -> dict:
        """Build profit_loss, balance_sheet, cash_flow, ratios dicts."""
        if fin_cols is None:
            fin_cols = self._fin_columns(con)

        c = self._col   # schema-safe column selector
        rows = con.execute(f"""
            SELECT year,
                   revenue, net_profit, ebitda, eps,
                   assets, liabilities, equity, debt,
                   {c('operating_cash_flow',       fin_cols)},
                   {c('capital_expenditure',        fin_cols)},
                   {c('depreciation_amortisation',  fin_cols)},
                   {c('shares_outstanding',         fin_cols)},
                   {c('cash_equivalents',           fin_cols)},
                   {c('profit_before_tax',          fin_cols)},
                   {c('tax_expense',                fin_cols)},
                   {c('cash_from_financing',        fin_cols)},
                   {c('interest_expense',           fin_cols)},
                   {c('other_income',               fin_cols)},
                   {c('fixed_assets',               fin_cols)},
                   {c('investments_bs',             fin_cols)},
                   {c('investing_cf',               fin_cols)},
                   {c('net_cash_flow',              fin_cols)},
                   {c('free_cash_flow',             fin_cols)},
                   {c('dividend_payout_pct',        fin_cols)},
                   {c('operating_profit',           fin_cols)},
                   {c('ebit',                       fin_cols)},
                   {c('equity_capital',             fin_cols)},
                   {c('reserves',                   fin_cols)},
                   {c('cwip',                       fin_cols)}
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
        fin_cf_db   = col(16)   # cash_from_financing
        int_exp     = col(17)   # interest_expense
        oth_inc     = col(18)   # other_income
        fixed_ast   = col(19)   # fixed_assets
        inv_bs      = col(20)   # investments_bs
        investing_cf= col(21)   # signed investing CF from Screener
        ncf_db      = col(22)   # net_cash_flow from Screener
        fcf_db      = col(23)   # free_cash_flow from Screener
        div_payout  = col(24)   # dividend payout %
        op_profit   = col(25)   # operating_profit (Sales − Expenses = Screener "Operating Profit")
        ebit_col    = col(26)   # ebit (= EBITDA − D&A), Yahoo-matched
        eqcap       = col(27)   # equity_capital (Screener BS row)
        reserves_c  = col(28)   # reserves       (Screener BS row)
        cwip_c      = col(29)   # cwip           (Screener BS row)
        # Total equity = Equity Capital + Reserves; fall back to the combined
        # `equity` column for rows not yet backfilled with the split.
        equity_total = [
            (_sf((ec or 0) + (rs or 0)) if (ec is not None or rs is not None) else e)
            for ec, rs, e in zip(eqcap, reserves_c, eq)
        ]

        # Back-compat: pre-migration rows have NULL operating_profit. There the
        # `ebitda` column still holds the old Operating-Profit value, so fall back
        # to it (these rows also have ebitda == operating_profit, so it's exact).
        op_profit = [
            (o if o is not None else e)
            for o, e in zip(op_profit, ebitda)
        ]

        # Derived series (with None safety)
        def safe_div(a, b, scale=1.0):
            if a is None or b is None or b == 0:
                return None
            return _sf(a / b * scale)

        # OPM % and Expenses are based on Operating Profit (Sales − Expenses),
        # NOT EBITDA. (ebitda column now = Operating Profit + Other Income.)
        opm_pct  = [safe_div(o, r, 100) for o, r in zip(op_profit, rev)]
        tax_pct  = [safe_div(t, p, 100) for t, p in zip(tax_e, pbt)]
        # Expenses = Sales − Operating Profit; only when both are non-null.
        # For banks/NBFCs, op_profit is null → Expenses is null (avoids Expenses = Revenue bug).
        expenses = [
            (_sf(r - o) if (r is not None and o is not None) else None)
            for r, o in zip(rev, op_profit)
        ]
        # EBIT = EBITDA − Depreciation (Yahoo-matched). Prefer the migrated `ebit`
        # column; fall back to (ebitda − D&A) for any unmigrated row.
        ebit = [
            (b if b is not None
             else (_sf(e - (d or 0)) if e is not None else None))
            for b, e, d in zip(ebit_col, ebitda, dep)
        ]
        # Cash from Investing: use Screener's signed value when available,
        # fall back to -capex (abs proxy, negated) for older records
        cash_investing = [
            inv if inv is not None else (-c if c is not None else None)
            for inv, c in zip(investing_cf, capex)
        ]
        # Free Cash Flow: use Screener's own FCF when available,
        # fall back to OCF − CapEx
        fcf = [
            (fdb if fdb is not None
             else (_sf((o or 0) - (c or 0)) if (o is not None or c is not None) else None))
            for fdb, o, c in zip(fcf_db, ocf, capex)
        ]
        # Financing CF
        fin_cf = fin_cf_db
        # Net Cash Flow: use Screener's own value when available,
        # fall back to OCF + Investing + Financing
        ncf_est = [
            (ndb if ndb is not None
             else (_sf((o or 0) + (ci or 0) + (f or 0))
                   if (o is not None or ci is not None or f is not None) else None))
            for ndb, o, ci, f in zip(ncf_db, ocf, cash_investing, fin_cf)
        ]

        # True capex (gross PP&E additions) reconstructed from balance-sheet movement:
        #   capex_t ≈ (Fixed Assets_t − Fixed Assets_{t-1}) + Depreciation_t
        # This avoids the Cash-from-Investing pollution (which also includes purchases
        # of financial investments / treasury and overstates capex by several multiples).
        # Clamped at ≥0; first year has no prior period → None.
        capex_true = []
        for i in range(len(fixed_ast)):
            if i == 0 or fixed_ast[i] is None or fixed_ast[i - 1] is None:
                capex_true.append(None)
            else:
                _cx = (fixed_ast[i] - fixed_ast[i - 1]) + (dep[i] or 0)
                capex_true.append(_sf(_cx) if (_cx and _cx > 0) else 0.0)

        # EBITDA Margin % = EBITDA / Sales × 100 (shown alongside OPM %, matching the
        # main-site Screener layout).
        ebitda_margin = [
            (_sf((e or 0) / s * 100) if s else None)
            for e, s in zip(ebitda, rev)
        ]
        profit_loss = {
            "headers": headers,
            "rows": {
                "Sales":             rev,
                "Expenses":          expenses,      # derived: Sales − Operating Profit (null for banks)
                "Operating Profit":  op_profit,     # Sales − Expenses (Financing Profit for banks)
                "EBITDA (₹ Cr)":     ebitda,        # = Operating Profit + Other Income (Yahoo-matched)
                "EBITDA Margin %":   ebitda_margin,
                "OPM %":             opm_pct,
                "Other Income":      oth_inc,       # from DB
                "Interest":          int_exp,       # from DB
                "Depreciation":      dep,
                "EBIT":              ebit,          # = EBITDA − D&A (null for banks)
                "Profit before tax": pbt,
                "Tax %":             tax_pct,
                "Net Profit":        pat,
                "EPS in Rs":         eps,
                "Dividend Payout %": div_payout,
            }
        }

        # Balance Sheet — mirrors Screener.in's exact top-level rows:
        #   Equity Capital | Reserves | Borrowings | Other Liabilities |
        #   Total Liabilities | Fixed Assets | CWIP | Investments |
        #   Other Assets | (Cash & Equivalents) | Total Assets
        balance_sheet = {
            "headers": headers,
            "rows": {
                "Equity Capital":    eqcap,
                "Reserves":          reserves_c,
                "Borrowings":        debt,
                # Other Liabilities = Total Liabilities − Equity (cap+reserves) − Borrowings
                "Other Liabilities": [
                    (_sf((l or 0) - (et or 0) - (d or 0)) if (l is not None) else None)
                    for l, et, d in zip(liab, equity_total, debt)
                ],
                "Total Liabilities": liab,           # = Total Assets (Screener convention)
                "Fixed Assets":      fixed_ast,
                "CWIP":              cwip_c,
                "Investments":       inv_bs,
                # Other Assets = Total Assets − Fixed Assets − CWIP − Investments
                # (this INCLUDES cash, matching Screener; cash also shown below)
                "Other Assets":      [
                    (_sf((a or 0) - (fa or 0) - (cw or 0) - (ib or 0))
                     if (a is not None) else None)
                    for a, fa, cw, ib in zip(assets, fixed_ast, cwip_c, inv_bs)
                ],
                "Cash & Equivalents":cash,
                "Total Assets":      assets,
            }
        }

        cash_flow = {
            "headers": headers,
            "rows": {
                "Cash from Operations": ocf,
                "Cash from Investing":  cash_investing,  # signed from Screener
                "Cash from Financing":  fin_cf,
                "Net Cash Flow":        ncf_est,         # Screener's own or computed
                "Free Cash Flow":       fcf,             # Screener's own (scraped as-is)
                # Capital Expenditure = Screener "Fixed assets purchased" (gross PP&E,
                # == Yahoo CapEx) from the capital_expenditure column. Falls back to the
                # ΔFixedAssets+D&A reconstruction only for rows not yet backfilled.
                "Capital Expenditure":  [
                    (cx if cx is not None else ct)
                    for cx, ct in zip(capex, capex_true)
                ],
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

    def _dividends(self, con, sym: str) -> dict:
        """
        Return annual dividend-per-share history from actual exchange declarations.

        Source: corporate_actions table populated by `python3 india_market.py --dividends`
        (yfinance declared amounts, ₹/share).

        Returns dict keyed by fiscal year (int, Apr–Mar convention):
            { 2022: 15.5, 2023: 19.0, 2024: 19.5, 2025: 22.0 }

        Returns {} if no dividend records exist for this symbol.
        """
        rows = con.execute("""
            SELECT date, value
            FROM corporate_actions
            WHERE symbol = ? AND action_type = 'dividend' AND value > 0
            ORDER BY date ASC
        """, [sym]).fetchall()

        if not rows:
            return {}

        annual: dict = {}
        for date, amount in rows:
            # Fiscal year: Apr 1 YYYY → Mar 31 YYYY+1 is labelled YYYY+1
            if hasattr(date, 'month'):
                month, year = date.month, date.year
            else:
                parts = str(date).split("-")
                year, month = int(parts[0]), int(parts[1])
            fy = year + 1 if month >= 4 else year
            annual[fy] = round(annual.get(fy, 0.0) + float(amount), 4)

        return annual   # { fiscal_year: total_dps_that_year }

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
