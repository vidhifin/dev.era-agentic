"""
sector_hub_route.py  —  ERA Sector Intelligence endpoints
=========================================================

All data sourced exclusively from india_market.duckdb + in-memory cache.
No web search. No hallucination. Haiku used only for plain-English narration
of DB numbers, cached 24h, model: claude-haiku-4-5-20251001.

Endpoints (all prefixed /api/sector-hub):
  GET  /sectors                      — list all sectors + company count
  GET  /{sector}/companies           — top 15 by composite score
  GET  /{sector}/compare?symbols=A,B — Amazon-style side-by-side
  GET  /{sector}/macro               — macro impact from DB + Haiku narration
  GET  /{sector}/calendar            — corporate actions / dividends from DB
  GET  /{sector}/outlook             — Haiku plain-English sector outlook
"""

import os
import math
import time
import json
import threading
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from db_connection import qry, sf, db_available

router = APIRouter(prefix="/api/sector-hub", tags=["sector-hub"])

# ─────────────────────────────────────────────────────────────────────────────
#  CACHE  (in-memory, thread-safe)
# ─────────────────────────────────────────────────────────────────────────────
_CACHE: dict = {}
_CACHE_LOCK  = threading.Lock()
_TTL_FAST    = 600          # 10 min  — company lists / compare (price-dependent)
_TTL_HAIKU   = 86400        # 24 h   — Haiku narrations (expensive + stable)


def _cache_get(key: str):
    with _CACHE_LOCK:
        e = _CACHE.get(key)
        if e and time.time() < e["exp"]:
            return e["val"]
        if e:
            del _CACHE[key]
    return None


def _cache_set(key: str, val, ttl: int = _TTL_FAST):
    with _CACHE_LOCK:
        _CACHE[key] = {"val": val, "exp": time.time() + ttl}


# ─────────────────────────────────────────────────────────────────────────────
#  SECTOR → RELEVANT MACRO METRICS MAP
# ─────────────────────────────────────────────────────────────────────────────
_SECTOR_MACRO_MAP: dict[str, list[str]] = {
    # Banks & NBFCs
    "Banking":            ["repo_rate", "cpi", "gdp_growth", "credit_growth", "usd_inr"],
    "Financial Services": ["repo_rate", "cpi", "gdp_growth", "credit_growth"],
    # Rate / capex sensitive
    "Capital Goods":      ["repo_rate", "gdp_growth", "infra_spend"],
    "Real Estate":        ["repo_rate", "cpi", "gdp_growth"],
    "Power":              ["coal_price", "gdp_growth", "infra_spend"],
    "Infrastructure":     ["repo_rate", "gdp_growth", "infra_spend"],
    # Commodity-linked
    "Metals":             ["china_pmi", "usd_inr", "gdp_growth"],
    "Oil & Gas":          ["crude_oil", "usd_inr", "gdp_growth"],
    "Chemicals":          ["crude_oil", "usd_inr", "cpi"],
    "Cement":             ["repo_rate", "gdp_growth", "infra_spend"],
    # Export-driven
    "IT":                 ["usd_inr", "us_gdp", "nasdaq"],
    "Pharmaceuticals":    ["usd_inr", "us_gdp", "cpi"],
    "Textiles":           ["usd_inr", "cpi", "gdp_growth"],
    # Consumption
    "FMCG":               ["cpi", "gdp_growth", "rural_demand"],
    "Automobiles":        ["repo_rate", "cpi", "gdp_growth", "crude_oil"],
    "Consumer Durables":  ["repo_rate", "cpi", "gdp_growth"],
    "Retail":             ["cpi", "gdp_growth"],
    # Default
    "_default":           ["repo_rate", "cpi", "gdp_growth", "usd_inr", "crude_oil"],
}

# Macro metric → DB query string (metric column in macro_data)
_MACRO_DB_KEYS: dict[str, str] = {
    "repo_rate":    "repo_rate",
    "cpi":          "cpi_yoy",
    "gdp_growth":   "gdp_growth_yoy",
    "usd_inr":      "usd_inr",
    "crude_oil":    "crude_oil_brent",
    "credit_growth":"credit_growth",
    "infra_spend":  "infra_spend_cr",
    "us_gdp":       "us_gdp_growth",
    "nasdaq":       "nasdaq_index",
    "coal_price":   "coal_price",
    "china_pmi":    "china_pmi",
    "rural_demand": "rural_wage_growth",
}

_MACRO_LABEL: dict[str, str] = {
    "repo_rate":    "RBI Repo Rate (%)",
    "cpi":          "CPI Inflation YoY (%)",
    "gdp_growth":   "India GDP Growth YoY (%)",
    "usd_inr":      "USD/INR",
    "crude_oil":    "Brent Crude ($/bbl)",
    "credit_growth":"Bank Credit Growth YoY (%)",
    "infra_spend":  "Govt Infra Spend (₹ Cr)",
    "us_gdp":       "US GDP Growth YoY (%)",
    "nasdaq":       "NASDAQ Index",
    "coal_price":   "Coal Price ($/tonne)",
    "china_pmi":    "China Manufacturing PMI",
    "rural_demand": "Rural Wage Growth YoY (%)",
}


# ─────────────────────────────────────────────────────────────────────────────
#  HELPER: Haiku client (lazy, singleton)
# ─────────────────────────────────────────────────────────────────────────────
_haiku_client = None
_haiku_lock   = threading.Lock()


def _get_haiku():
    global _haiku_client
    with _haiku_lock:
        if _haiku_client is None:
            api_key = os.getenv("ANTHROPIC_API_KEY")
            if not api_key:
                return None
            import anthropic
            _haiku_client = anthropic.Anthropic(api_key=api_key)
    return _haiku_client


def _haiku(prompt: str, max_tokens: int = 600) -> str:
    client = _get_haiku()
    if not client:
        return ""
    try:
        resp = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=max_tokens,
            messages=[{"role": "user", "content": prompt}],
        )
        return resp.content[0].text.strip()
    except Exception as e:
        print(f"[sector-hub] Haiku error: {e}", flush=True)
        return ""


# ─────────────────────────────────────────────────────────────────────────────
#  HELPER: composite score (non-banks)
# ─────────────────────────────────────────────────────────────────────────────

def _percentile_rank(values: list[float], v: float) -> float:
    """Return v's percentile rank among values (0–100, higher = better)."""
    if not values or v is None:
        return 50.0
    n     = len(values)
    below = sum(1 for x in values if x < v)
    return round(100.0 * below / n, 1)


def _composite_score(row: dict, roe_list, pat_list, fcf_list, cagr_list, de_list) -> float:
    """
    Weighted composite score (0–100) for non-banking companies.
    ROE×25 + PAT_margin×20 + FCF_yield×20 + Revenue_CAGR_3yr×20 + (1/D:E)×15
    Uses percentile rank within sector so units don't matter.
    """
    roe       = row.get("roe")
    pat       = row.get("pat_margin")
    fcf       = row.get("fcf_yield")
    cagr      = row.get("rev_cagr")
    de_inv    = row.get("de_inv")

    p_roe  = _percentile_rank(roe_list,  roe)   if roe  is not None else 40.0
    p_pat  = _percentile_rank(pat_list,  pat)   if pat  is not None else 40.0
    p_fcf  = _percentile_rank(fcf_list,  fcf)   if fcf  is not None else 40.0
    p_cagr = _percentile_rank(cagr_list, cagr)  if cagr is not None else 40.0
    p_de   = _percentile_rank(de_list,   de_inv) if de_inv is not None else 50.0

    return round(p_roe*0.25 + p_pat*0.20 + p_fcf*0.20 + p_cagr*0.20 + p_de*0.15, 1)


def _composite_score_bank(row: dict, roe_list, pat_list, cagr_list) -> float:
    """
    Weighted composite score for banking companies.
    ROE×30 + PAT_margin×30 + Revenue_growth×25 + low_npa_proxy×15
    (NPA proxy: higher equity/assets ratio → lower NPA risk → better score)
    """
    roe  = row.get("roe")
    pat  = row.get("pat_margin")
    cagr = row.get("rev_cagr")
    eq_ratio = row.get("eq_ratio")  # equity / assets  — higher is safer

    eq_list = [r.get("eq_ratio") for r in _bank_rows_cache if r.get("eq_ratio") is not None]

    p_roe  = _percentile_rank(roe_list,  roe)  if roe  is not None else 40.0
    p_pat  = _percentile_rank(pat_list,  pat)  if pat  is not None else 40.0
    p_cagr = _percentile_rank(cagr_list, cagr) if cagr is not None else 40.0
    p_eq   = _percentile_rank(eq_list,   eq_ratio) if eq_ratio is not None else 50.0

    return round(p_roe*0.30 + p_pat*0.30 + p_cagr*0.25 + p_eq*0.15, 1)


_bank_rows_cache: list = []   # set temporarily inside companies endpoint


# ─────────────────────────────────────────────────────────────────────────────
#  HELPER: sector slug ↔ display name normalisation
# ─────────────────────────────────────────────────────────────────────────────

def _sector_slug(s: str) -> str:
    """Convert DB sector string to URL-safe slug."""
    return s.strip().lower().replace(" & ", "_and_").replace(" ", "_").replace("/", "_")


def _slug_to_sector(slug: str, all_sectors: list[str]) -> Optional[str]:
    """Reverse-map URL slug → DB sector string."""
    for s in all_sectors:
        if _sector_slug(s) == slug.lower():
            return s
    # fallback: case-insensitive match on the raw string
    for s in all_sectors:
        if s.lower() == slug.lower().replace("_and_", " & ").replace("_", " "):
            return s
    return None


def _all_sectors() -> list[str]:
    """Fetch all distinct sector names from companies table."""
    rows = qry("SELECT DISTINCT sector FROM companies WHERE sector IS NOT NULL ORDER BY sector")
    return [r[0] for r in rows if r[0]]


# ─────────────────────────────────────────────────────────────────────────────
#  1. GET /api/sector-hub/sectors
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/sectors")
def list_sectors():
    """Return all sectors with company counts and slugs."""
    cached = _cache_get("sectors_list")
    if cached:
        return JSONResponse(cached)

    if not db_available():
        return JSONResponse({"error": "Database unavailable"}, status_code=503)

    try:
        rows = qry("""
            SELECT sector, COUNT(*) as cnt
            FROM companies
            WHERE sector IS NOT NULL
            GROUP BY sector
            ORDER BY cnt DESC
        """)
        sectors = [
            {"sector": r[0], "slug": _sector_slug(r[0]), "company_count": r[1]}
            for r in rows if r[0]
        ]
        result = {"sectors": sectors, "total": len(sectors)}
        _cache_set("sectors_list", result, ttl=_TTL_FAST)
        return JSONResponse(result)
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)


# ─────────────────────────────────────────────────────────────────────────────
#  2. GET /api/sector-hub/{sector}/companies
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/{sector}/companies")
def sector_companies(sector: str, limit: int = 15):
    """Top companies in sector ranked by composite score."""
    cache_key = f"companies:{sector}:{limit}"
    cached     = _cache_get(cache_key)
    if cached:
        return JSONResponse(cached)

    if not db_available():
        return JSONResponse({"error": "Database unavailable"}, status_code=503)

    all_sec = _all_sectors()
    db_sector = _slug_to_sector(sector, all_sec)
    if not db_sector:
        return JSONResponse({"error": f"Sector '{sector}' not found"}, status_code=404)

    is_bank = any(kw in db_sector.lower() for kw in ("bank", "financial services", "nbfc"))

    try:
        # ── Pull latest annual financials + latest price for sector companies ──
        rows = qry("""
            WITH sector_syms AS (
                SELECT symbol, company_name
                FROM companies
                WHERE sector = ?
            ),
            latest_fin AS (
                SELECT f.*
                FROM financials f
                INNER JOIN (
                    SELECT symbol, MAX(year) AS max_year
                    FROM financials
                    WHERE quarter = 0 AND year >= 2021
                    GROUP BY symbol
                ) lf ON f.symbol = lf.symbol AND f.year = lf.max_year
                WHERE f.quarter = 0
            ),
            prev3_fin AS (
                SELECT f.symbol, f.revenue AS rev_3y
                FROM financials f
                INNER JOIN (
                    SELECT symbol, MAX(year) AS max_year
                    FROM financials
                    WHERE quarter = 0 AND year >= 2018
                    GROUP BY symbol
                ) lf ON f.symbol = lf.symbol AND (f.year = lf.max_year - 3 OR f.year = lf.max_year - 2)
                WHERE f.quarter = 0
            ),
            latest_price AS (
                SELECT p.symbol, p.close AS price
                FROM prices p
                INNER JOIN (
                    SELECT symbol, MAX(date) AS max_date
                    FROM prices GROUP BY symbol
                ) lp ON p.symbol = lp.symbol AND p.date = lp.max_date
            )
            SELECT
                ss.symbol,
                ss.company_name,
                f.year,
                f.revenue,
                f.net_profit,
                f.ebitda,
                f.equity,
                f.debt,
                f.assets,
                f.shares_outstanding,
                f.operating_cash_flow,
                f.capital_expenditure,
                f.depreciation_amortisation,
                f.eps,
                f.book_value_per_share,
                p3.rev_3y,
                pr.price
            FROM sector_syms ss
            JOIN   latest_fin   f  ON f.symbol  = ss.symbol
            LEFT JOIN prev3_fin p3 ON p3.symbol = ss.symbol
            LEFT JOIN latest_price pr ON pr.symbol = ss.symbol
        """, [db_sector]).fetchall() if False else qry("""
            WITH sector_syms AS (
                SELECT symbol, company_name
                FROM companies
                WHERE sector = ?
            ),
            latest_fin AS (
                SELECT f.*
                FROM financials f
                INNER JOIN (
                    SELECT symbol, MAX(year) AS max_year
                    FROM financials
                    WHERE quarter = 0 AND year >= 2021
                    GROUP BY symbol
                ) lf ON f.symbol = lf.symbol AND f.year = lf.max_year
                WHERE f.quarter = 0
            ),
            prev3_fin AS (
                SELECT DISTINCT ON (f.symbol) f.symbol, f.revenue AS rev_3y
                FROM financials f
                INNER JOIN (
                    SELECT symbol, MAX(year) AS max_year
                    FROM financials
                    WHERE quarter = 0 AND year >= 2018
                    GROUP BY symbol
                ) lf ON f.symbol = lf.symbol AND f.year <= lf.max_year - 3
                WHERE f.quarter = 0
                ORDER BY f.symbol, f.year DESC
            ),
            latest_price AS (
                SELECT p.symbol, p.close AS price
                FROM prices p
                INNER JOIN (
                    SELECT symbol, MAX(date) AS max_date
                    FROM prices GROUP BY symbol
                ) lp ON p.symbol = lp.symbol AND p.date = lp.max_date
            )
            SELECT
                ss.symbol,
                ss.company_name,
                f.year,
                f.revenue,
                f.net_profit,
                f.ebitda,
                f.equity,
                f.debt,
                f.assets,
                f.shares_outstanding,
                f.operating_cash_flow,
                f.capital_expenditure,
                f.depreciation_amortisation,
                f.eps,
                f.book_value_per_share,
                p3.rev_3y,
                pr.price
            FROM sector_syms ss
            JOIN   latest_fin   f  ON f.symbol  = ss.symbol
            LEFT JOIN prev3_fin p3 ON p3.symbol = ss.symbol
            LEFT JOIN latest_price pr ON pr.symbol = ss.symbol
        """, [db_sector])

        # ── Compute metrics per company ──────────────────────────────────────
        companies_raw = []
        for r in rows:
            (sym, cname, yr, rev, np_, ebitda, eq, debt, assets,
             shr, ocf, capex, da, eps, bvps, rev3y, price) = r

            market_cap = sf((price * shr / 1e7), 2) if (price and shr and shr > 0) else None
            roe        = sf((np_ / eq * 100),  2)  if (np_ is not None and eq and eq > 0) else None
            pat_margin = sf((np_ / rev * 100), 2)  if (np_ is not None and rev and rev > 0) else None
            ebitda_mg  = sf((ebitda / rev * 100), 2) if (ebitda and rev and rev > 0) else None
            de_ratio   = sf(debt / eq, 2)             if (debt is not None and eq and eq > 0) else None
            de_inv     = sf(eq / (debt + 1), 3)       if (eq and eq > 0 and debt is not None) else None
            fcf        = sf((ocf - capex), 2)          if (ocf is not None and capex is not None) else None
            fcf_yield  = sf((fcf / market_cap * 100), 2) if (fcf and market_cap and market_cap > 0) else None
            pe         = sf(price / eps, 1)            if (price and eps and eps > 0) else None
            ev         = sf((market_cap + (debt or 0) - (0)), 2) if market_cap is not None else None
            ev_ebitda  = sf(ev / ebitda, 1)            if (ev and ebitda and ebitda > 0) else None
            pb         = sf(price / bvps, 2)           if (price and bvps and bvps > 0) else None
            # Revenue CAGR 3yr
            rev_cagr   = None
            if rev and rev3y and rev3y > 0 and rev > 0:
                rev_cagr = sf(((rev / rev3y) ** (1 / 3) - 1) * 100, 2)
            # Equity / assets (bank safety proxy)
            eq_ratio   = sf(eq / assets, 4) if (eq and assets and assets > 0) else None

            companies_raw.append({
                "symbol":      sym,
                "company_name": cname,
                "fin_year":    yr,
                "market_cap":  market_cap,
                "revenue":     sf(rev, 2),
                "ebitda_mg":   ebitda_mg,
                "pat_margin":  pat_margin,
                "roe":         roe,
                "de_ratio":    de_ratio,
                "de_inv":      de_inv,
                "pe":          pe,
                "pb":          pb,
                "ev_ebitda":   ev_ebitda,
                "fcf":         fcf,
                "fcf_yield":   fcf_yield,
                "rev_cagr":    rev_cagr,
                "eq_ratio":    eq_ratio,
                "price":       sf(price, 2),
                "eps":         sf(eps, 2),
            })

        # ── Percentile lists ─────────────────────────────────────────────────
        roe_list  = [c["roe"]       for c in companies_raw if c["roe"]       is not None]
        pat_list  = [c["pat_margin"] for c in companies_raw if c["pat_margin"] is not None]
        fcf_list  = [c["fcf_yield"] for c in companies_raw if c["fcf_yield"] is not None]
        cagr_list = [c["rev_cagr"]  for c in companies_raw if c["rev_cagr"]  is not None]
        de_list   = [c["de_inv"]    for c in companies_raw if c["de_inv"]    is not None]

        global _bank_rows_cache
        _bank_rows_cache = companies_raw

        # ── Score + sort ─────────────────────────────────────────────────────
        for c in companies_raw:
            if is_bank:
                c["score"] = _composite_score_bank(c, roe_list, pat_list, cagr_list)
            else:
                c["score"] = _composite_score(c, roe_list, pat_list, fcf_list, cagr_list, de_list)

        companies_raw.sort(key=lambda x: x["score"], reverse=True)
        top = companies_raw[:limit]

        # Clean up internal fields
        for c in top:
            c.pop("de_inv", None)
            c.pop("eq_ratio", None)

        result = {
            "sector":    db_sector,
            "slug":      sector,
            "is_bank":   is_bank,
            "companies": top,
            "total_in_sector": len(companies_raw),
            "score_note": (
                "Composite score (0–100): ROE×25 + PAT margin×20 + FCF yield×20 "
                "+ Revenue CAGR 3yr×20 + low-leverage×15 (all percentile-ranked within sector)"
                if not is_bank else
                "Composite score (0–100): ROE×30 + PAT margin×30 + Revenue CAGR×25 "
                "+ capital adequacy proxy×15"
            ),
        }
        _cache_set(cache_key, result, ttl=_TTL_FAST)
        return JSONResponse(result)

    except Exception as e:
        import traceback
        traceback.print_exc()
        return JSONResponse({"error": str(e)}, status_code=500)


# ─────────────────────────────────────────────────────────────────────────────
#  3. GET /api/sector-hub/{sector}/compare?symbols=A,B,C
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/{sector}/compare")
def sector_compare(sector: str, symbols: str = ""):
    """
    Amazon-style side-by-side comparison for up to 5 symbols in a sector.
    If no symbols provided, picks top 3 by score.
    """
    sym_list = [s.strip().upper() for s in symbols.split(",") if s.strip()][:5]

    all_sec   = _all_sectors()
    db_sector = _slug_to_sector(sector, all_sec)
    if not db_sector:
        return JSONResponse({"error": f"Sector '{sector}' not found"}, status_code=404)

    cache_key = f"compare:{sector}:{','.join(sorted(sym_list))}"
    cached    = _cache_get(cache_key)
    if cached:
        return JSONResponse(cached)

    # If no symbols specified, pull top 3 from companies endpoint
    if not sym_list:
        top_resp = sector_companies(sector, limit=3)
        try:
            body     = json.loads(top_resp.body)
            sym_list = [c["symbol"] for c in body.get("companies", [])]
        except Exception:
            return JSONResponse({"error": "No symbols provided and auto-fetch failed"}, status_code=400)

    if not sym_list:
        return JSONResponse({"error": "No symbols found for this sector"}, status_code=404)

    try:
        placeholders = ",".join(["?" for _ in sym_list])
        rows = qry(f"""
            WITH latest_fin AS (
                SELECT f.*
                FROM financials f
                INNER JOIN (
                    SELECT symbol, MAX(year) AS max_year
                    FROM financials
                    WHERE quarter = 0 AND year >= 2021
                    GROUP BY symbol
                ) lf ON f.symbol = lf.symbol AND f.year = lf.max_year
                WHERE f.quarter = 0
            ),
            prev3_fin AS (
                SELECT DISTINCT ON (f.symbol) f.symbol, f.revenue AS rev_3y
                FROM financials f
                INNER JOIN (
                    SELECT symbol, MAX(year) AS max_year
                    FROM financials
                    WHERE quarter = 0 AND year >= 2018
                    GROUP BY symbol
                ) lf ON f.symbol = lf.symbol AND f.year <= lf.max_year - 3
                WHERE f.quarter = 0
                ORDER BY f.symbol, f.year DESC
            ),
            latest_price AS (
                SELECT p.symbol, p.close AS price
                FROM prices p
                INNER JOIN (
                    SELECT symbol, MAX(date) AS max_date FROM prices GROUP BY symbol
                ) lp ON p.symbol = lp.symbol AND p.date = lp.max_date
            ),
            div_yield AS (
                SELECT ca.symbol,
                       SUM(ca.value) / NULLIF(pr2.price, 0) * 100 AS div_yield_pct
                FROM corporate_actions ca
                JOIN latest_price pr2 ON pr2.symbol = ca.symbol
                WHERE ca.action_type = 'dividend'
                  AND ca.date >= CURRENT_DATE - INTERVAL '12 months'
                GROUP BY ca.symbol, pr2.price
            ),
            sh AS (
                SELECT s.*
                FROM shareholding s
                INNER JOIN (
                    SELECT symbol, MAX(quarter_end) AS max_q
                    FROM shareholding GROUP BY symbol
                ) ls ON s.symbol = ls.symbol AND s.quarter_end = ls.max_q
            )
            SELECT
                c.symbol,
                c.company_name,
                f.year,
                f.revenue,
                f.net_profit,
                f.ebitda,
                f.equity,
                f.debt,
                f.shares_outstanding,
                f.operating_cash_flow,
                f.capital_expenditure,
                f.eps,
                f.book_value_per_share,
                p3.rev_3y,
                pr.price,
                dv.div_yield_pct,
                sh.promoter_pct,
                sh.fii_pct
            FROM companies c
            JOIN   latest_fin   f  ON f.symbol  = c.symbol
            LEFT JOIN prev3_fin p3 ON p3.symbol = c.symbol
            LEFT JOIN latest_price pr ON pr.symbol = c.symbol
            LEFT JOIN div_yield   dv ON dv.symbol = c.symbol
            LEFT JOIN sh          ON sh.symbol   = c.symbol
            WHERE c.symbol IN ({placeholders})
        """, sym_list)

        companies = []
        for r in rows:
            (sym, cname, yr, rev, np_, ebitda, eq, debt, shr,
             ocf, capex, eps, bvps, rev3y, price, div_y, promo, fii) = r

            mc       = sf((price * shr / 1e7), 2) if (price and shr and shr > 0) else None
            ebitda_mg = sf((ebitda / rev * 100), 2) if (ebitda and rev and rev > 0) else None
            pat_mg   = sf((np_ / rev * 100), 2)     if (np_ and rev and rev > 0) else None
            roe      = sf((np_ / eq * 100), 2)       if (np_ and eq and eq > 0) else None
            de       = sf(debt / eq, 2)              if (debt is not None and eq and eq > 0) else None
            pe       = sf(price / eps, 1)            if (price and eps and eps > 0) else None
            pb       = sf(price / bvps, 2)           if (price and bvps and bvps > 0) else None
            ev       = sf((mc + (debt or 0)), 2)     if mc is not None else None
            ev_ebt   = sf(ev / ebitda, 1)            if (ev and ebitda and ebitda > 0) else None
            fcf      = sf((ocf - capex), 2)          if (ocf is not None and capex is not None) else None
            cagr     = None
            if rev and rev3y and rev3y > 0 and rev > 0:
                cagr = sf(((rev / rev3y) ** (1/3) - 1) * 100, 2)

            companies.append({
                "symbol":         sym,
                "company_name":   cname,
                "fin_year":       yr,
                "price":          sf(price, 2),
                "market_cap_cr":  mc,
                "revenue_cr":     sf(rev, 2),
                "ebitda_margin":  ebitda_mg,
                "pat_margin":     pat_mg,
                "roe":            roe,
                "de_ratio":       de,
                "pe":             pe,
                "pb":             pb,
                "ev_ebitda":      ev_ebt,
                "fcf_cr":         fcf,
                "rev_cagr_3yr":   cagr,
                "div_yield":      sf(div_y, 2),
                "promoter_pct":   sf(promo, 1),
                "fii_pct":        sf(fii, 1),
            })

        # ── Tag best / worst per metric ──────────────────────────────────────
        # Higher is better for: ebitda_margin, pat_margin, roe, fcf_cr, rev_cagr_3yr, div_yield, promoter_pct
        # Lower is better for: de_ratio, pe, pb, ev_ebitda
        HIGHER_BETTER = {"ebitda_margin", "pat_margin", "roe", "fcf_cr", "rev_cagr_3yr", "div_yield", "promoter_pct"}
        LOWER_BETTER  = {"de_ratio", "pe", "pb", "ev_ebitda"}
        METRICS       = list(HIGHER_BETTER | LOWER_BETTER)

        tags: dict[str, dict[str, str]] = {c["symbol"]: {} for c in companies}

        for metric in METRICS:
            vals = [(c["symbol"], c.get(metric)) for c in companies if c.get(metric) is not None]
            if len(vals) < 2:
                continue
            vals_sorted_hi = sorted(vals, key=lambda x: x[1], reverse=True)
            vals_sorted_lo = sorted(vals, key=lambda x: x[1])
            if metric in HIGHER_BETTER:
                tags[vals_sorted_hi[0][0]][metric] = "best"
                tags[vals_sorted_lo[0][0]][metric] = "worst"
            else:
                tags[vals_sorted_lo[0][0]][metric] = "best"
                tags[vals_sorted_hi[0][0]][metric] = "worst"

        for c in companies:
            c["tags"] = tags.get(c["symbol"], {})

        result = {
            "sector":    db_sector,
            "companies": companies,
            "metrics_order": [
                "revenue_cr", "ebitda_margin", "pat_margin", "roe",
                "de_ratio", "pe", "pb", "ev_ebitda", "fcf_cr",
                "rev_cagr_3yr", "div_yield", "promoter_pct", "fii_pct",
            ],
            "best_color":  "#22c55e",
            "worst_color": "#f59e0b",
        }
        _cache_set(cache_key, result, ttl=_TTL_FAST)
        return JSONResponse(result)

    except Exception as e:
        import traceback
        traceback.print_exc()
        return JSONResponse({"error": str(e)}, status_code=500)


# ─────────────────────────────────────────────────────────────────────────────
#  4. GET /api/sector-hub/{sector}/macro
# ─────────────────────────────────────────────────────────────────────────────

def _fetch_macro_series(metric_keys: list[str]) -> list[dict]:
    """Pull latest 4 data points for each metric from macro_data table."""
    results = []
    for mk in metric_keys:
        db_key = _MACRO_DB_KEYS.get(mk)
        if not db_key:
            continue
        try:
            rows = qry("""
                SELECT date, value, unit FROM macro_data
                WHERE metric = ?
                ORDER BY date DESC LIMIT 6
            """, [db_key])
            if not rows:
                continue
            latest  = rows[0]
            prev    = rows[1] if len(rows) > 1 else None
            change  = None
            if prev and latest[1] is not None and prev[1] is not None and prev[1] != 0:
                change = sf((latest[1] - prev[1]) / abs(prev[1]) * 100, 2)
            results.append({
                "metric":   mk,
                "label":    _MACRO_LABEL.get(mk, mk),
                "value":    sf(latest[1], 3),
                "unit":     latest[2] or "",
                "date":     str(latest[0]),
                "change_pct": change,
                "history":  [
                    {"date": str(r[0]), "value": sf(r[1], 3)}
                    for r in reversed(rows[:6])
                ],
            })
        except Exception as e:
            print(f"[sector-hub/macro] error fetching {mk}: {e}", flush=True)
    return results


@router.get("/{sector}/macro")
def sector_macro(sector: str):
    """Macro indicators relevant to this sector + Haiku plain-English narration."""
    all_sec   = _all_sectors()
    db_sector = _slug_to_sector(sector, all_sec)
    if not db_sector:
        return JSONResponse({"error": f"Sector '{sector}' not found"}, status_code=404)

    cache_key = f"macro:{sector}"
    cached    = _cache_get(cache_key)
    if cached:
        return JSONResponse(cached)

    # Pick relevant macro keys for this sector
    metric_keys = _SECTOR_MACRO_MAP.get(db_sector, _SECTOR_MACRO_MAP["_default"])
    macro_data  = _fetch_macro_series(metric_keys)

    # Build Haiku prompt from DB numbers ONLY
    if macro_data:
        data_str = "\n".join(
            f"- {m['label']}: {m['value']} {m['unit']} "
            f"({'change: ' + str(m['change_pct']) + '%' if m['change_pct'] is not None else 'no change data'})"
            for m in macro_data
        )
        haiku_prompt = (
            f"You are a financial analyst. Below are the ONLY data points you have about "
            f"macro-economic conditions relevant to the '{db_sector}' sector in India.\n\n"
            f"DATA (from India's official databases, as of most recent available):\n{data_str}\n\n"
            f"TASK: Write exactly 4 plain-English bullet points for a retail investor explaining "
            f"what these numbers mean for '{db_sector}' companies.\n"
            f"RULES:\n"
            f"- Use ONLY the numbers provided above. Do NOT add any external data, guesses, or forecasts.\n"
            f"- Each bullet: 1-2 sentences max. Clear, jargon-free language.\n"
            f"- Start each bullet with the metric name in bold: **Metric**: explanation.\n"
            f"- If a metric has moved significantly (change > 1%), say whether that is a tailwind or headwind.\n"
            f"- Do NOT make investment recommendations.\n"
            f"Return just the 4 bullet points, no introduction, no conclusion."
        )
        narration = _haiku(haiku_prompt, max_tokens=400)
    else:
        narration = "Macro data not available in database for this sector."

    result = {
        "sector":     db_sector,
        "indicators": macro_data,
        "narration":  narration,
        "data_source": "india_market.duckdb macro_data table",
        "narration_model": "claude-haiku-4-5-20251001",
        "cached_until": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
    }
    _cache_set(cache_key, result, ttl=_TTL_HAIKU)
    return JSONResponse(result)


# ─────────────────────────────────────────────────────────────────────────────
#  5. GET /api/sector-hub/{sector}/calendar
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/{sector}/calendar")
def sector_calendar(sector: str, months: int = 6):
    """Corporate actions (dividends, splits, bonuses) from DB for sector companies."""
    all_sec   = _all_sectors()
    db_sector = _slug_to_sector(sector, all_sec)
    if not db_sector:
        return JSONResponse({"error": f"Sector '{sector}' not found"}, status_code=404)

    cache_key = f"calendar:{sector}:{months}"
    cached    = _cache_get(cache_key)
    if cached:
        return JSONResponse(cached)

    try:
        # Dividends and splits from corporate_actions
        rows = qry("""
            SELECT ca.symbol, c.company_name, ca.date, ca.action_type, ca.value, ca.remarks
            FROM corporate_actions ca
            JOIN companies c ON c.symbol = ca.symbol
            WHERE c.sector = ?
              AND ca.date >= CURRENT_DATE - INTERVAL '6 months'
            ORDER BY ca.date DESC
            LIMIT 200
        """, [db_sector])

        events = []
        for r in rows:
            sym, cname, dt, atype, val, remarks = r
            events.append({
                "symbol":       sym,
                "company_name": cname,
                "date":         str(dt),
                "action_type":  atype,
                "value":        sf(val, 2),
                "remarks":      remarks or "",
            })

        # Quarterly earnings cycle note
        # Indian FY: Q1 = Apr-Jun (results Jul-Aug), Q2 = Jul-Sep (results Oct-Nov)
        #            Q3 = Oct-Dec (results Jan-Feb),  Q4 = Jan-Mar (results Apr-May)
        today   = datetime.now()
        q_note  = _earnings_cycle_note(today.month)

        result = {
            "sector":         db_sector,
            "events":         events,
            "earnings_cycle": q_note,
            "data_source":    "india_market.duckdb corporate_actions table",
            "note":           (
                "Calendar shows historical dividends and corporate actions from our database. "
                "Future board meeting dates and NSE event calendar require live NSE data (Phase 2)."
            ),
        }
        _cache_set(cache_key, result, ttl=_TTL_FAST)
        return JSONResponse(result)

    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)


def _earnings_cycle_note(month: int) -> dict:
    """Return current Indian quarterly earnings window description."""
    if month in (7, 8):
        return {"quarter": "Q1 FY (Apr–Jun)", "results_window": "July–August",
                "status": "results_season", "message": "Q1 results season underway."}
    elif month in (10, 11):
        return {"quarter": "Q2 FY (Jul–Sep)", "results_window": "October–November",
                "status": "results_season", "message": "Q2 results season underway."}
    elif month in (1, 2):
        return {"quarter": "Q3 FY (Oct–Dec)", "results_window": "January–February",
                "status": "results_season", "message": "Q3 results season underway."}
    elif month in (4, 5):
        return {"quarter": "Q4 FY (Jan–Mar) + Full Year", "results_window": "April–May",
                "status": "results_season", "message": "Q4 and full-year results season underway."}
    else:
        return {"quarter": "Inter-quarter", "results_window": "—",
                "status": "quiet", "message": "Between earnings seasons."}


# ─────────────────────────────────────────────────────────────────────────────
#  6. GET /api/sector-hub/{sector}/outlook
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/{sector}/outlook")
def sector_outlook(sector: str):
    """Haiku plain-English sector outlook from DB numbers only. Cached 24h."""
    all_sec   = _all_sectors()
    db_sector = _slug_to_sector(sector, all_sec)
    if not db_sector:
        return JSONResponse({"error": f"Sector '{sector}' not found"}, status_code=404)

    cache_key = f"outlook:{sector}"
    cached    = _cache_get(cache_key)
    if cached:
        return JSONResponse(cached)

    try:
        # ── Pull sector aggregate stats from DB ──────────────────────────────
        agg = qry("""
            WITH sector_syms AS (
                SELECT symbol FROM companies WHERE sector = ?
            ),
            latest_fin AS (
                SELECT f.*
                FROM financials f
                INNER JOIN (
                    SELECT symbol, MAX(year) AS max_year
                    FROM financials WHERE quarter = 0 AND year >= 2021 GROUP BY symbol
                ) lf ON f.symbol = lf.symbol AND f.year = lf.max_year
                WHERE f.quarter = 0
            ),
            prev_fin AS (
                SELECT f.symbol, f.revenue AS prev_rev, f.net_profit AS prev_np
                FROM financials f
                INNER JOIN (
                    SELECT symbol, MAX(year) AS max_year
                    FROM financials WHERE quarter = 0 AND year >= 2020 GROUP BY symbol
                ) lf ON f.symbol = lf.symbol AND f.year = lf.max_year - 1
                WHERE f.quarter = 0
            )
            SELECT
                COUNT(DISTINCT f.symbol)                                       AS companies,
                ROUND(MEDIAN(f.revenue),    1)                                 AS median_rev,
                ROUND(MEDIAN(f.net_profit / NULLIF(f.revenue,0) * 100), 2)    AS median_pat_mg,
                ROUND(MEDIAN(f.net_profit / NULLIF(f.equity, 0) * 100), 2)    AS median_roe,
                ROUND(MEDIAN(f.debt       / NULLIF(f.equity, 0)), 2)           AS median_de,
                ROUND(MEDIAN((f.revenue - p.prev_rev) / NULLIF(p.prev_rev,0) * 100), 2) AS median_rev_growth,
                ROUND(MEDIAN((f.net_profit - p.prev_np) / NULLIF(ABS(p.prev_np),0) * 100), 2) AS median_np_growth,
                f.year
            FROM latest_fin f
            JOIN sector_syms ss ON ss.symbol = f.symbol
            LEFT JOIN prev_fin p ON p.symbol = f.symbol
            GROUP BY f.year
            ORDER BY f.year DESC LIMIT 1
        """, [db_sector])

        # Macro context
        macro_keys  = _SECTOR_MACRO_MAP.get(db_sector, _SECTOR_MACRO_MAP["_default"])[:3]
        macro_data  = _fetch_macro_series(macro_keys)

        # Sector index performance (if available)
        index_perf = _sector_index_perf(db_sector)

        # Build prompt
        if agg:
            a = agg[0]
            fin_str = (
                f"Sector: {db_sector} | FY: {a[7]}\n"
                f"Companies with data: {a[0]}\n"
                f"Median Revenue: ₹{a[1]} Cr\n"
                f"Median PAT Margin: {a[2]}%\n"
                f"Median ROE: {a[3]}%\n"
                f"Median D/E: {a[4]}x\n"
                f"Median Revenue Growth (YoY): {a[5]}%\n"
                f"Median Net Profit Growth (YoY): {a[6]}%\n"
            )
        else:
            fin_str = f"Sector: {db_sector} — detailed financials not available in DB."

        macro_str = "\n".join(
            f"- {m['label']}: {m['value']} {m['unit']}"
            for m in macro_data
        ) if macro_data else "Macro data not available."

        idx_str = (
            f"Sector index 1-year return: {index_perf['return_1yr']}%"
            if index_perf and index_perf.get("return_1yr") is not None
            else "Sector index data not available."
        )

        haiku_prompt = (
            f"You are a financial analyst. You have ONLY the following data from India's stock market database.\n\n"
            f"FINANCIALS (from india_market.duckdb, medians across {db_sector} sector):\n{fin_str}\n\n"
            f"RELEVANT MACRO (from macro_data table):\n{macro_str}\n\n"
            f"SECTOR INDEX: {idx_str}\n\n"
            f"TASK: Write a plain-English sector outlook in 5 short paragraphs for a retail investor.\n"
            f"Structure:\n"
            f"1. **Snapshot** — What the numbers show about the sector's current health\n"
            f"2. **Growth Trend** — Revenue and profit trajectory from the data\n"
            f"3. **Financial Health** — Balance sheet and leverage picture\n"
            f"4. **Macro Tailwinds/Headwinds** — Based ONLY on the macro numbers above\n"
            f"5. **Watch Out For** — Risks visible in the data (not opinions, just data-driven)\n\n"
            f"STRICT RULES:\n"
            f"- Use ONLY the numbers provided. No external knowledge, no guesses.\n"
            f"- If a number is missing, say 'data not available in our database'.\n"
            f"- No investment advice, no buy/sell/hold recommendations.\n"
            f"- Plain English — avoid jargon.\n"
            f"- Total length: 180–250 words."
        )

        narration = _haiku(haiku_prompt, max_tokens=500)
        if not narration:
            narration = "Outlook generation requires ANTHROPIC_API_KEY to be configured."

        result = {
            "sector":      db_sector,
            "aggregates":  {
                "companies":        agg[0][0] if agg else None,
                "median_pat_margin": agg[0][2] if agg else None,
                "median_roe":        agg[0][3] if agg else None,
                "median_de":         agg[0][4] if agg else None,
                "median_rev_growth": agg[0][5] if agg else None,
                "median_np_growth":  agg[0][6] if agg else None,
                "fin_year":          agg[0][7] if agg else None,
            },
            "macro_indicators": macro_data,
            "index_performance": index_perf,
            "outlook":     narration,
            "data_source": "india_market.duckdb (financials + macro_data)",
            "narration_model": "claude-haiku-4-5-20251001",
        }
        _cache_set(cache_key, result, ttl=_TTL_HAIKU)
        return JSONResponse(result)

    except Exception as e:
        import traceback
        traceback.print_exc()
        return JSONResponse({"error": str(e)}, status_code=500)


def _sector_index_perf(db_sector: str) -> Optional[dict]:
    """
    Attempt to get 1yr return for a sector index from index_prices table.
    Returns None if table doesn't exist or sector has no mapped index.
    """
    # Map sector names to NSE index symbols
    INDEX_MAP: dict[str, str] = {
        "IT":                  "NIFTYIT",
        "Banking":             "BANKNIFTY",
        "Financial Services":  "NIFTYFIN",
        "FMCG":                "NIFTYFMCG",
        "Pharmaceuticals":     "NIFTYPHARMA",
        "Automobiles":         "NIFTYAUTO",
        "Metals":              "NIFTYMETAL",
        "Realty":              "NIFTYREALTY",
        "Energy":              "NIFTYENERGY",
        "Infrastructure":      "NIFTYINFRA",
        "Media":               "NIFTYMEDIA",
        "Consumer Durables":   "NIFTYCONSUMER",
        "Oil & Gas":           "NIFTYOILGAS",
    }
    idx = INDEX_MAP.get(db_sector)
    if not idx:
        return None
    try:
        rows = qry("""
            SELECT close, date FROM index_prices
            WHERE symbol = ? ORDER BY date DESC LIMIT 1
        """, [idx])
        if not rows:
            return None
        close_now, date_now = rows[0]

        rows_yr = qry("""
            SELECT close FROM index_prices
            WHERE symbol = ? AND date <= CURRENT_DATE - INTERVAL '365 days'
            ORDER BY date DESC LIMIT 1
        """, [idx])
        if not rows_yr:
            return {"symbol": idx, "close": sf(close_now, 2), "date": str(date_now), "return_1yr": None}

        ret = sf((close_now - rows_yr[0][0]) / rows_yr[0][0] * 100, 2)
        return {"symbol": idx, "close": sf(close_now, 2), "date": str(date_now), "return_1yr": ret}
    except Exception:
        return None
