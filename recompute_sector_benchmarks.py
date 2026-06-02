#!/usr/bin/env python3
"""
recompute_sector_benchmarks.py — single source of truth for the sector_benchmarks
table. Computes ALL 7 metrics from the local DuckDB, grouped by the CURRENT
companies.sector mapping, so it self-corrects whenever the classification changes.

Importable:
    compute_rows(con) -> [(sector, metric, value), ...]   # no writes
    write_rows(con, rows)                                 # idempotent persist

Run standalone (compute + write):
    python3 recompute_sector_benchmarks.py /path/to/india_market.duckdb

Metrics (units kept identical to what the engine already consumes):
  Fundamentals (FRACTIONS, last 3 fiscal years):
    roe_median, pat_margin_median, fcf_to_pat_median, da_to_revenue_median, eff_tax_rate_median
  Valuation multiples (MULTIPLES, latest annual x latest close, winsorised):
    pe_median           (0 < pe < 200)        + a market-wide '_MARKET' sentinel
    ev_ebitda_median    (0 < x < 100)         SKIPPED for Banks/Finance/Insurance
"""
import sys, duckdb
from datetime import date

NO_EVEBITDA = ('Banks', 'Finance', 'Insurance')        # EV/EBITDA not meaningful here
MIN_N = 5                                               # need >=5 names for a stable median
METRICS = ['roe_median', 'pat_margin_median', 'fcf_to_pat_median', 'da_to_revenue_median',
           'eff_tax_rate_median', 'pe_median', 'ev_ebitda_median']
MULTIPLES = {'pe_median', 'ev_ebitda_median'}          # 2-dp; everything else is a fraction

_FUND = {
  "roe_median":           "f.net_profit / NULLIF(COALESCE(NULLIF(f.equity,0), NULLIF(f.assets-COALESCE(f.debt,0),0)),0)",
  "pat_margin_median":    "f.net_profit / NULLIF(f.revenue,0)",
  "fcf_to_pat_median":    "(f.operating_cash_flow - COALESCE(f.capital_expenditure,0)) / NULLIF(f.net_profit,0)",
  "da_to_revenue_median": "f.depreciation_amortisation / NULLIF(f.revenue,0)",
  "eff_tax_rate_median":  "f.tax_expense / NULLIF(f.profit_before_tax,0)",
}

_BASE_VAL = """
    WITH latest_px AS (
        SELECT symbol, close AS px FROM prices p
        WHERE date = (SELECT MAX(date) FROM prices p2 WHERE p2.symbol = p.symbol)
    ),
    latest_fin AS (
        SELECT f.* FROM financials f
        WHERE f.period='annual' AND f.quarter=0
          AND f.year = (SELECT MAX(year) FROM financials g
                        WHERE g.symbol=f.symbol AND g.period='annual' AND g.quarter=0)
    ),
    val AS (
        SELECT c.sector,
               lp.px / NULLIF(lf.eps,0) AS pe,
               -- mktcap (price x shares) is ABSOLUTE Rs; statement cols are Rs CRORE -> /1e7
               (lp.px * lf.shares_outstanding / 1e7 + COALESCE(lf.debt,0) - COALESCE(lf.cash_equivalents,0))
                   / NULLIF(lf.ebitda,0) AS ev_ebitda
        FROM latest_fin lf
        JOIN companies c  ON c.symbol = lf.symbol
        JOIN latest_px lp ON lp.symbol = lf.symbol
        WHERE c.sector IS NOT NULL
    )
"""

def compute_rows(con):
    """Compute all 7 metrics from the CURRENT companies.sector mapping. Returns rows, writes nothing."""
    rows = []
    # fundamentals (fractions, last 3 FY)
    for metric, expr in _FUND.items():
        sql = f"""
            SELECT c.sector, MEDIAN({expr}) AS v
            FROM financials f JOIN companies c ON c.symbol = f.symbol
            WHERE f.period='annual' AND f.quarter=0
              AND f.year >= (SELECT MAX(year)-2 FROM financials WHERE period='annual')
              AND c.sector IS NOT NULL AND {expr} IS NOT NULL
            GROUP BY c.sector HAVING COUNT(*) >= {MIN_N}
        """
        rows += [(s, metric, round(float(v), 4)) for s, v in con.execute(sql).fetchall() if v is not None]
    # pe_median (all sectors) + _MARKET sentinel
    rows += [(s, 'pe_median', round(float(v), 2)) for s, v in con.execute(
        _BASE_VAL + "SELECT sector, MEDIAN(pe) FROM val WHERE pe>0 AND pe<200 GROUP BY sector HAVING COUNT(*)>=?",
        [MIN_N]).fetchall() if v is not None]
    mkt = con.execute(_BASE_VAL + "SELECT MEDIAN(pe) FROM val WHERE pe>0 AND pe<200").fetchone()[0]
    if mkt is not None:
        rows.append(('_MARKET', 'pe_median', round(float(mkt), 2)))
    # ev_ebitda_median (skip Banks/Finance/Insurance)
    ph = ",".join("?" * len(NO_EVEBITDA))
    rows += [(s, 'ev_ebitda_median', round(float(v), 2)) for s, v in con.execute(
        _BASE_VAL + f"SELECT sector, MEDIAN(ev_ebitda) FROM val WHERE ev_ebitda>0 AND ev_ebitda<100 "
                    f"AND sector NOT IN ({ph}) GROUP BY sector HAVING COUNT(*)>=?",
        [*NO_EVEBITDA, MIN_N]).fetchall() if v is not None]
    return rows

def write_rows(con, rows):
    """Idempotent: delete the 7 metric families, re-insert with today's date."""
    today = date.today().isoformat()
    con.execute(f"DELETE FROM sector_benchmarks WHERE metric IN ({','.join('?'*len(METRICS))})", METRICS)
    con.executemany("INSERT INTO sector_benchmarks (sector, metric, value, updated_date) VALUES (?,?,?,?)",
                    [(s, m, v, today) for (s, m, v) in rows])
    con.commit()

def main(db_path):
    con = duckdb.connect(db_path)
    rows = compute_rows(con)
    write_rows(con, rows)
    print(f"sector_benchmarks recomputed: {len(rows)} rows written @ {date.today().isoformat()}")
    con.close()

if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("usage: python3 recompute_sector_benchmarks.py <db_path>")
    main(sys.argv[1])
