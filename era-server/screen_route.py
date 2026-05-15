"""
ERA Natural Language Screener  —  /api/screen
Translates a plain-English query into DuckDB SQL via Claude Haiku 4.5,
executes it against india_market.duckdb, and returns JSON results.

Token budget: system ~450 tok · user ~20 tok · output ≤300 tok.
"""

import json
import os
import time

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from db_connection import get_db

router = APIRouter()


# ── Screener CTE ──────────────────────────────────────────────────────────────
# Pre-joins all tables and pre-computes every ratio Haiku might filter on.
# Haiku only needs to emit a WHERE clause — no subqueries needed.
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
        AVG(eps)     FILTER (WHERE eps > 0 AND year >= 2022) AS eps_3yr_avg,
        AVG(eps)     FILTER (WHERE eps > 0 AND year >= 2020) AS eps_5yr_avg,
        AVG(eps)     FILTER (WHERE eps > 0 AND year >= 2018) AS eps_7yr_avg,
        AVG(revenue) FILTER (WHERE revenue > 0 AND year >= 2020) AS revenue_5yr_avg
    FROM financials WHERE quarter = 0 GROUP BY symbol
),
prices_52w AS (
    SELECT symbol, MAX(high) AS high_52w, MIN(low) AS low_52w
    FROM prices
    WHERE date >= CURRENT_DATE - INTERVAL '365' DAY
    GROUP BY symbol
),
screener AS (
    SELECT
        c.symbol,
        c.company_name,
        COALESCE(c.sector,   'N/A')   AS sector,
        COALESCE(c.industry, 'N/A')  AS industry,
        ROUND(pl.current_price, 2)  AS price,
        fl.eps,
        eh.eps_3yr_avg, eh.eps_5yr_avg, eh.eps_7yr_avg,
        eh.revenue_5yr_avg,
        ROUND(fl.revenue, 0)              AS revenue,
        ROUND(fl.net_profit, 0)           AS net_profit,
        ROUND(fl.ebitda, 0)               AS ebitda,
        ROUND(fl.debt, 0)                 AS debt,
        ROUND(fl.equity, 0)               AS equity,
        ROUND(fl.assets, 0)               AS assets,
        ROUND(fl.cash_equivalents, 0)     AS cash,
        ROUND(fl.operating_cash_flow, 0)  AS ocf,
        ROUND(fl.free_cash_flow, 0)       AS fcf,
        ROUND(fl.capital_expenditure, 0)  AS capex,
        ROUND(fl.book_value_per_share, 2) AS bvps,
        ROUND(fl.shares_outstanding / 1e7, 2)                      AS shares_cr,
        ROUND(pl.current_price * fl.shares_outstanding / 1e7, 0)   AS market_cap_cr,
        ROUND(pl.current_price / NULLIF(fl.eps, 0), 2)             AS pe,
        ROUND(fl.debt / NULLIF(fl.equity, 0), 2)                   AS de_ratio,
        ROUND(pl.current_price / NULLIF(fl.book_value_per_share, 0), 2) AS pb,
        ROUND(fl.net_profit  / NULLIF(fl.revenue, 0) * 100, 2)    AS pat_margin,
        ROUND(fl.ebitda      / NULLIF(fl.revenue, 0) * 100, 2)    AS ebitda_margin,
        ROUND(fl.net_profit  / NULLIF(fl.equity, 0)  * 100, 2)    AS roe,
        ROUND((fl.net_profit + COALESCE(fl.depreciation_amortisation, 0))
              / NULLIF(fl.equity + fl.debt, 0) * 100, 2)           AS roce,
        ROUND((fl.operating_cash_flow - COALESCE(fl.capital_expenditure, 0))
              / NULLIF(fl.net_profit, 0) * 100, 2)                 AS fcf_to_pat,
        ROUND((fl.eps        - fp.eps)        / NULLIF(ABS(fp.eps),        0.001) * 100, 1) AS eps_growth,
        ROUND((fl.revenue    - fp.revenue)    / NULLIF(fp.revenue,         0.001) * 100, 1) AS rev_growth,
        ROUND((fl.net_profit - fp.net_profit) / NULLIF(ABS(fp.net_profit), 0.001) * 100, 1) AS pat_growth,
        ROUND(p52.high_52w, 2) AS high_52w,
        ROUND(p52.low_52w,  2) AS low_52w,
        ROUND((pl.current_price - p52.high_52w) / NULLIF(p52.high_52w, 0) * 100, 1) AS pct_from_52w_high
    FROM companies c
    JOIN  fin_latest  fl  ON c.symbol = fl.symbol
    JOIN  prices_latest pl ON c.symbol = pl.symbol
    LEFT JOIN fin_prev   fp  ON c.symbol = fp.symbol
    LEFT JOIN eps_hist   eh  ON c.symbol = eh.symbol
    LEFT JOIN prices_52w p52 ON c.symbol = p52.symbol
    WHERE fl.eps > 0 AND pl.current_price > 0
)
"""

# ── Claude Haiku system prompt (compact for token efficiency) ─────────────────
_SYSTEM = """DuckDB SQL generator for an Indian stock screener. Given a NL query, return ONLY valid JSON:
{"where_clause":"...","order_by":"...","limit":50,"display_cols":["symbol","company_name","sector","price","pe","roe",...],"explanation":"1-2 sentences"}

Rules:
- where_clause: valid SQL referencing screener columns only. Empty string = no filter.
- order_by: e.g. "roe DESC NULLS LAST"
- limit: int 1-200, default 50
- display_cols: always include symbol,company_name,sector,price; add relevant metrics
- Never use subqueries. Use NULLS LAST for nullable ORDER BY.
- Nifty 50 benchmarks: pe≈22, roe≈14, eps_growth≈12, pat_margin≈15, de_ratio≈0.4
- CRITICAL — avoid negative-equity distortion: always add sanity guards on ratios:
  - "undervalued" / pb<X → add AND pb > 0 AND bvps > 0 (negative equity = distressed, not cheap)
  - "low PE" / pe<X → add AND pe > 0 (negative PE = loss-making)
  - "high ROE" / roe>X → add AND roe > 0 AND equity > 0
  - "low debt" → use de_ratio BETWEEN 0 AND X (negative de_ratio = negative equity)
  - "debt-free" → use de_ratio >= 0 AND de_ratio < 0.1 (not de_ratio = 0, avoids NULL/negative)
  - For any positive-metric filter (margins, growth), add AND <col> IS NOT NULL implicitly via the value comparison
- Return ONLY the JSON object.

EXACT sector values (use these literally in WHERE clauses — case-sensitive):
'Information Technology' | 'Financial Services' | 'Pharmaceuticals' | 'Healthcare Services' |
'Fast Moving Consumer Goods' | 'Automobile' | 'Auto Components' | 'Oil & Gas' | 'Power' |
'Capital Goods' | 'Metals & Mining' | 'Cement' | 'Chemicals' | 'Consumer Durables' |
'Telecommunication' | 'Realty' | 'Retailing' | 'Textiles' | 'Media & Entertainment' |
'Infrastructure' | 'Consumer Services' | 'Paints' | 'Forest Materials'
For banks specifically: sector='Financial Services' AND industry LIKE '%Bank%'
For IT: sector='Information Technology'
For pharma: sector='Pharmaceuticals'
For FMCG: sector='Fast Moving Consumer Goods'

Columns (₹ Crores unless noted): symbol,company_name,sector,industry | price,high_52w,low_52w,pct_from_52w_high | eps,eps_3yr_avg,eps_5yr_avg,eps_7yr_avg | revenue,net_profit,ebitda,debt,equity,assets,cash,ocf,fcf,capex,bvps,shares_cr,market_cap_cr | pe,de_ratio,pb,pat_margin(%),ebitda_margin(%),roe(%),roce(%),fcf_to_pat(%) | eps_growth(%),rev_growth(%),pat_growth(%)"""


class ScreenRequest(BaseModel):
    query: str


@router.post("/api/screen")
async def nl_screen(body: ScreenRequest):
    query = body.query.strip()
    if not query:
        return JSONResponse({"error": "No query provided"}, status_code=400)

    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not api_key:
        return JSONResponse({"error": "ANTHROPIC_API_KEY not set"}, status_code=500)

    # ── 1. Claude Haiku: NL → SQL plan ───────────────────────────────────────
    try:
        import anthropic
        client = anthropic.Anthropic(api_key=api_key)
        resp = client.messages.create(
            model      = "claude-haiku-4-5-20251001",
            max_tokens = 300,           # JSON output is ~100-150 tokens
            system     = _SYSTEM,
            messages   = [{"role": "user", "content": query}],
        )
        raw = resp.content[0].text.strip()
        # Strip accidental markdown fences
        if raw.startswith("```"):
            raw = raw.split("```")[1]
            if raw.startswith("json"):
                raw = raw[4:]
        plan = json.loads(raw.strip())
    except Exception as e:
        return JSONResponse({"error": f"Claude translation failed: {e}"}, status_code=500)

    where   = (plan.get("where_clause") or "").strip()
    orderby = (plan.get("order_by") or "market_cap_cr DESC NULLS LAST").strip()
    limit   = min(int(plan.get("limit") or 50), 200)
    cols    = plan.get("display_cols") or ["symbol", "company_name", "sector", "price", "pe", "roe", "de_ratio", "pat_margin", "market_cap_cr"]
    expl    = plan.get("explanation", "")

    # Always include identity columns
    for must in ("symbol", "company_name", "sector", "price"):
        if must not in cols:
            cols.insert(0, must)

    cols_sql = ", ".join(cols)
    sql  = f"{_CTE}\nSELECT {cols_sql}\nFROM screener"
    if where:
        sql += f"\nWHERE {where}"
    sql += f"\nORDER BY {orderby}"
    sql += f"\nLIMIT {limit}"

    # ── 2. Execute against DuckDB ─────────────────────────────────────────────
    try:
        t0   = time.time()
        conn = get_db()
        cur  = conn.execute(sql)
        result_cols = [d[0] for d in cur.description]
        rows = cur.fetchall()
        ms   = int((time.time() - t0) * 1000)
    except Exception as e:
        return JSONResponse({"error": f"SQL error: {e}", "generated_sql": sql}, status_code=400)

    return {
        "columns":       result_cols,
        "rows":          [[str(v) if v is not None else "" for v in r] for r in rows],
        "total":         len(rows),
        "ms":            ms,
        "explanation":   expl,
        "generated_sql": sql,
        "where_clause":  where,
    }
