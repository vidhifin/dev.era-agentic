"""
stock_picker.py — Queries the ERA DuckDB screener CTE to surface
quality stock ideas for the morning brief and dip monitor.
"""

import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from db_connection import get_db

# ── Full screener CTE (same as screen_route.py) ───────────────────────
_CTE = """
WITH prices_latest AS (
    SELECT p.symbol, p.close AS current_price
    FROM prices p
    INNER JOIN (
        SELECT symbol, MAX(date) AS max_date FROM prices GROUP BY symbol
    ) lp ON p.symbol = lp.symbol AND p.date = lp.max_date
),
fin_latest AS (
    SELECT f.*
    FROM financials f
    INNER JOIN (
        SELECT symbol, MAX(year) AS max_year
        FROM financials WHERE quarter = 0 GROUP BY symbol
    ) ly ON f.symbol = ly.symbol AND f.year = ly.max_year
    WHERE f.quarter = 0
),
fin_prev AS (
    SELECT f.*
    FROM financials f
    INNER JOIN (
        SELECT symbol, MAX(year) - 1 AS prev_year
        FROM financials WHERE quarter = 0 GROUP BY symbol
    ) py ON f.symbol = py.symbol AND f.year = py.prev_year
    WHERE f.quarter = 0
),
eps_hist AS (
    SELECT symbol,
        AVG(eps) FILTER (WHERE eps > 0 AND year >= 2022) AS eps_3yr_avg,
        AVG(eps) FILTER (WHERE eps > 0 AND year >= 2020) AS eps_5yr_avg,
        AVG(eps) FILTER (WHERE eps > 0 AND year >= 2019) AS eps_7yr_avg
    FROM financials WHERE quarter = 0 GROUP BY symbol
),
prices_52w AS (
    SELECT symbol, MAX(high) AS high_52w, MIN(low) AS low_52w
    FROM prices
    WHERE date >= CURRENT_DATE - INTERVAL '365' DAY
    GROUP BY symbol
),
-- Trailing-12m dividends per share (from yfinance-sourced corporate_actions)
div_annual AS (
    SELECT symbol, SUM(value) AS annual_dividend
    FROM corporate_actions
    WHERE action_type = 'dividend'
      AND date >= CURRENT_DATE - INTERVAL '365' DAY
    GROUP BY symbol
),
screener AS (
    SELECT
        c.symbol, c.company_name,
        COALESCE(c.sector,   'N/A') AS sector,
        COALESCE(c.industry, 'N/A') AS industry,
        ROUND(pl.current_price, 2)                                         AS price,
        fl.eps,
        eh.eps_3yr_avg,
        eh.eps_7yr_avg,
        ROUND(fl.revenue, 0)                                               AS revenue,
        ROUND(fl.net_profit, 0)                                            AS net_profit,
        ROUND(fl.debt, 0)                                                  AS debt,
        ROUND(fl.equity, 0)                                                AS equity,
        ROUND(fl.cash_equivalents, 0)                                      AS cash,
        ROUND(fl.operating_cash_flow, 0)                                   AS ocf,
        ROUND(fl.free_cash_flow, 0)                                        AS fcf,
        ROUND(fl.book_value_per_share, 2)                                  AS bvps,
        ROUND(fl.shares_outstanding / 1e7, 2)                              AS shares_cr,
        ROUND(pl.current_price * fl.shares_outstanding / 1e7, 0)          AS market_cap_cr,
        ROUND(pl.current_price / NULLIF(fl.eps, 0), 2)                    AS pe,
        ROUND(fl.debt / NULLIF(fl.equity, 0), 2)                          AS de_ratio,
        ROUND(pl.current_price / NULLIF(fl.book_value_per_share, 0), 2)   AS pb,
        ROUND(fl.net_profit  / NULLIF(fl.revenue,  0) * 100, 2)           AS pat_margin,
        ROUND(fl.ebitda      / NULLIF(fl.revenue,  0) * 100, 2)           AS ebitda_margin,
        ROUND(fl.net_profit  / NULLIF(fl.equity,   0) * 100, 2)           AS roe,
        ROUND((fl.net_profit + COALESCE(fl.depreciation_amortisation, 0))
              / NULLIF(fl.equity + fl.debt, 0) * 100, 2)                  AS roce,
        ROUND((fl.eps - fp.eps) / NULLIF(ABS(fp.eps), 0.001) * 100, 1)              AS eps_growth,
        ROUND((fl.revenue - fp.revenue) / NULLIF(fp.revenue, 0.001) * 100, 1)       AS rev_growth,
        ROUND((fl.net_profit - fp.net_profit) / NULLIF(ABS(fp.net_profit), 0.001) * 100, 1) AS pat_growth,
        ROUND(p52.high_52w, 2)                                             AS high_52w,
        ROUND(p52.low_52w, 2)                                              AS low_52w,
        ROUND((pl.current_price - p52.high_52w)
              / NULLIF(p52.high_52w, 0) * 100, 1)                         AS pct_from_52w_high,
        ROUND((pl.current_price - p52.low_52w)
              / NULLIF(p52.low_52w, 0) * 100, 1)                          AS pct_from_52w_low,
        -- Benjamin Graham growth-stock rule: CMP ≤ min(25×7yr_avg_EPS, 20×TTM_EPS)
        CASE
            WHEN fl.eps > 0 AND eh.eps_7yr_avg > 0
            THEN ROUND(LEAST(25.0 * eh.eps_7yr_avg, 20.0 * fl.eps), 2)
            ELSE NULL
        END                                                                AS graham_value,
        -- Trailing-12m dividend yield (%)
        ROUND(COALESCE(da.annual_dividend, 0)
              / NULLIF(pl.current_price, 0) * 100, 2)                     AS div_yield
    FROM companies c
    JOIN  fin_latest   fl  ON c.symbol = fl.symbol
    JOIN  prices_latest pl ON c.symbol = pl.symbol
    LEFT JOIN fin_prev   fp  ON c.symbol = fp.symbol
    LEFT JOIN eps_hist   eh  ON c.symbol = eh.symbol
    LEFT JOIN prices_52w p52 ON c.symbol = p52.symbol
    LEFT JOIN div_annual  da  ON c.symbol = da.symbol
    WHERE fl.eps > 0 AND pl.current_price > 0
      AND fl.equity > 0 AND fl.book_value_per_share > 0   -- exclude negative-equity
)
"""


def _rows_to_dicts(cur) -> list[dict]:
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, row)) for row in cur.fetchall()]


def quality_at_reasonable_price(cfg: dict) -> list[dict]:
    """QARP: fundamentally strong stocks sitting in value zone.

    Filters applied (on top of the base screener quality gates):
    • FCF > 0 in the latest year (no cash-burning businesses)
    • Benjamin Graham rule: CMP ≤ min(25 × 7yr-avg EPS, 20 × TTM EPS)
    """
    c = cfg
    sql = f"""{_CTE}
SELECT symbol, company_name, sector, price, pe, roe, de_ratio,
       pat_margin, market_cap_cr, pct_from_52w_high, pct_from_52w_low,
       eps_growth, rev_growth, eps_3yr_avg, eps_7yr_avg, fcf, ocf,
       graham_value, div_yield
FROM screener
WHERE roe          >= {c['min_roe']}
  AND pe           BETWEEN {c['min_pe']} AND {c['max_pe']}
  AND de_ratio     BETWEEN 0 AND {c['max_de_ratio']}
  AND pat_margin   >= {c['min_pat_margin']}
  AND market_cap_cr >= {c['min_market_cap_cr']}
  AND pct_from_52w_high <= {c['max_pct_from_52w_high']}
  AND eps_growth   > 0
  AND fcf          > 0                    -- positive free cash flow required
  AND graham_value IS NOT NULL
  AND price        <= graham_value        -- Benjamin Graham undervaluation rule
ORDER BY
    -- score = ROE quality + value discount + margin strength
    (roe * 0.4 + ABS(pct_from_52w_high) * 0.4 + pat_margin * 0.2) DESC NULLS LAST
LIMIT 20
"""
    conn = get_db()
    return _rows_to_dicts(conn.execute(sql))


def momentum_compounders(cfg: dict) -> list[dict]:
    """Consistent earnings + revenue growth compounders with positive FCF."""
    c = cfg
    sql = f"""{_CTE}
SELECT symbol, company_name, sector, price, pe, roe, de_ratio,
       eps_growth, rev_growth, pat_growth, market_cap_cr,
       pat_margin, ebitda_margin, pct_from_52w_high, fcf, div_yield
FROM screener
WHERE eps_growth   >= {c['min_eps_growth']}
  AND eps_growth   <= {c.get('max_eps_growth', 300)}
  AND rev_growth   >= {c['min_rev_growth']}
  AND roe          >= {c['min_roe']}
  AND de_ratio     BETWEEN 0 AND {c['max_de_ratio']}
  AND market_cap_cr >= {c['min_market_cap_cr']}
  AND pe           > 0
  AND fcf          > 0                    -- positive free cash flow required
ORDER BY (eps_growth * 0.4 + rev_growth * 0.3 + roe * 0.3) DESC NULLS LAST
LIMIT 10
"""
    conn = get_db()
    return _rows_to_dicts(conn.execute(sql))


def yesterday_dip_candidates(cfg: dict) -> list[dict]:
    """Quality stocks that fell yesterday — potential snap-back plays."""
    c = cfg
    sql = f"""{_CTE}
SELECT s.symbol, s.company_name, s.sector, s.price,
       s.pe, s.roe, s.de_ratio, s.pat_margin, s.market_cap_cr,
       s.pct_from_52w_high, s.eps_growth,
       ROUND((s.price - prev_close.prev_close) / NULLIF(prev_close.prev_close, 0) * 100, 2) AS day_change_pct
FROM screener s
JOIN (
    -- Most recent close is s.price; we need the PREVIOUS trading day's close.
    -- Use ROW_NUMBER to pick the 2nd most recent date per symbol.
    SELECT symbol, close AS prev_close
    FROM (
        SELECT symbol, close,
               ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY date DESC) AS rn
        FROM prices
    ) ranked
    WHERE rn = 2
) prev_close ON s.symbol = prev_close.symbol
WHERE roe          >= {c['min_roe']}
  AND pe           BETWEEN 4 AND {c['max_pe']}
  AND de_ratio     BETWEEN 0 AND {c['max_de_ratio']}
  AND market_cap_cr >= 200
  AND ROUND((s.price - prev_close.prev_close) / NULLIF(prev_close.prev_close, 0) * 100, 2)
      <= -{c['min_drop_pct']}
ORDER BY day_change_pct ASC
LIMIT {c['count']}
"""
    conn = get_db()
    return _rows_to_dicts(conn.execute(sql))


def quality_universe(cfg: dict) -> list[dict]:
    """Full universe of quality stocks for intraday dip monitoring."""
    c = cfg
    sql = f"""{_CTE}
SELECT symbol, company_name, sector, price, pe, roe,
       de_ratio, pat_margin, market_cap_cr, pct_from_52w_high
FROM screener
WHERE roe          >= {c['min_roe']}
  AND pe           BETWEEN {c['min_pe']} AND {c['max_pe']}
  AND de_ratio     BETWEEN 0 AND {c['max_de_ratio']}
  AND pat_margin   >= {c['min_pat_margin']}
  AND market_cap_cr >= {c['min_market_cap_cr']}
ORDER BY market_cap_cr DESC NULLS LAST
"""
    conn = get_db()
    return _rows_to_dicts(conn.execute(sql))
