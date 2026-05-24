"""
sector_hub_route.py  —  ERA Sector Intelligence endpoints  (v2)
================================================================

Data sources:
  /{sector}/companies   → india_market.duckdb (financials + prices). FCF = OCF − Capex from DB.
  /{sector}/compare     → india_market.duckdb (financials + prices + shareholding + corporate_actions)
  /{sector}/macro       → (a) DB correlation/beta: prices vs index_prices
                          (b) macro_web_scraper.py: scraped RBI/IMF/WB/Budget data
                          Haiku narrates — cached 24h
  /{sector}/calendar    → nse_calendar_scraper.py: upcoming NSE events (board meetings,
                          results dates, dividends ex-dates, AGMs)
                          + historical corporate_actions from DuckDB
  /{sector}/outlook     → sector aggregate financials from DuckDB + macro_web_scraper
                          Haiku plain-English outlook — cached 24h

No hallucination. Haiku used only for narration of real numbers. All cached.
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
#  LAZY IMPORTS (scrapers — only loaded when needed)
# ─────────────────────────────────────────────────────────────────────────────
def _get_nse_cal():
    try:
        import nse_calendar_scraper as nsc
        return nsc
    except ImportError:
        return None


def _get_macro_scraper():
    try:
        import macro_web_scraper as mws
        return mws
    except ImportError:
        return None


# ─────────────────────────────────────────────────────────────────────────────
#  CACHE
# ─────────────────────────────────────────────────────────────────────────────
_CACHE      = {}
_CACHE_LOCK = threading.Lock()
_TTL_FAST   = 600       # 10 min — company lists (price-sensitive)
_TTL_HAIKU  = 86400     # 24 h   — Haiku narration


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
#  HAIKU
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
#  SECTOR / SLUG HELPERS
# ─────────────────────────────────────────────────────────────────────────────

def _sector_slug(s: str) -> str:
    return s.strip().lower().replace(" & ", "_and_").replace(" ", "_").replace("/", "_")


def _all_sectors() -> list[str]:
    rows = qry("SELECT DISTINCT sector FROM companies WHERE sector IS NOT NULL ORDER BY sector")
    return [r[0] for r in rows if r[0]]


def _slug_to_sector(slug: str, all_sectors: list[str]) -> Optional[str]:
    for s in all_sectors:
        if _sector_slug(s) == slug.lower():
            return s
    for s in all_sectors:
        if s.lower() == slug.lower().replace("_and_", " & ").replace("_", " "):
            return s
    return None


# ─────────────────────────────────────────────────────────────────────────────
#  SECTOR INDEX MAP  (for correlation analysis)
# ─────────────────────────────────────────────────────────────────────────────
SECTOR_INDEX_MAP = {
    "IT":                  ["NIFTYIT",    "NIFTY50"],
    "Banking":             ["BANKNIFTY",  "NIFTY50"],
    "Financial Services":  ["NIFTYFIN",   "NIFTY50"],
    "FMCG":                ["NIFTYFMCG",  "NIFTY50"],
    "Pharmaceuticals":     ["NIFTYPHARMA","NIFTY50"],
    "Automobiles":         ["NIFTYAUTO",  "NIFTY50"],
    "Metals":              ["NIFTYMETAL", "NIFTY50"],
    "Realty":              ["NIFTYREALTY","NIFTY50"],
    "Energy":              ["NIFTYENERGY","NIFTY50"],
    "Infrastructure":      ["NIFTYINFRA", "NIFTY50"],
    "Media":               ["NIFTYMEDIA", "NIFTY50"],
    "Oil & Gas":           ["NIFTYOILGAS","NIFTY50"],
    "_default":            ["NIFTY50"],
}


# ─────────────────────────────────────────────────────────────────────────────
#  CORRELATION / SENSITIVITY ANALYSIS  (pure DB, no web)
# ─────────────────────────────────────────────────────────────────────────────

def _compute_sector_correlation(db_sector: str) -> dict:
    """
    Compute 1-year rolling correlation and beta of sector companies vs Nifty50
    using prices and index_prices tables from india_market.duckdb.

    Returns dict with:
      - sector_index: symbol used as benchmark
      - sector_beta_vs_nifty: median beta of top-20 sector stocks vs Nifty50
      - sector_corr_vs_nifty: median correlation
      - index_return_1yr: sector index 1-year return %
      - nifty_return_1yr: Nifty50 1-year return %
      - relative_performance: sector index vs Nifty (alpha)
      - index_available: bool
    """
    indices = SECTOR_INDEX_MAP.get(db_sector, SECTOR_INDEX_MAP["_default"])
    sector_idx = indices[0] if len(indices) > 1 else None
    nifty_idx  = "NIFTY50"

    result = {
        "sector_index":          sector_idx,
        "sector_beta_vs_nifty":  None,
        "sector_corr_vs_nifty":  None,
        "index_return_1yr":      None,
        "nifty_return_1yr":      None,
        "relative_performance":  None,
        "index_available":       False,
        "data_window":           "1 year",
    }

    try:
        # ── Nifty 1yr return ──────────────────────────────────────────────
        nifty_rows = qry("""
            SELECT close FROM index_prices
            WHERE symbol = ? ORDER BY date DESC LIMIT 1
        """, [nifty_idx])
        nifty_rows_yr = qry("""
            SELECT close FROM index_prices
            WHERE symbol = ? AND date <= CURRENT_DATE - INTERVAL '365 days'
            ORDER BY date DESC LIMIT 1
        """, [nifty_idx])

        if nifty_rows and nifty_rows_yr:
            result["nifty_return_1yr"] = sf(
                (nifty_rows[0][0] - nifty_rows_yr[0][0]) / nifty_rows_yr[0][0] * 100, 2
            )

        # ── Sector index 1yr return ──────────────────────────────────────
        if sector_idx:
            si_rows    = qry("SELECT close FROM index_prices WHERE symbol=? ORDER BY date DESC LIMIT 1", [sector_idx])
            si_rows_yr = qry("""
                SELECT close FROM index_prices
                WHERE symbol=? AND date <= CURRENT_DATE - INTERVAL '365 days'
                ORDER BY date DESC LIMIT 1
            """, [sector_idx])
            if si_rows and si_rows_yr:
                result["index_return_1yr"] = sf(
                    (si_rows[0][0] - si_rows_yr[0][0]) / si_rows_yr[0][0] * 100, 2
                )
                result["index_available"] = True
                if result["nifty_return_1yr"] is not None:
                    result["relative_performance"] = sf(
                        result["index_return_1yr"] - result["nifty_return_1yr"], 2
                    )

        # ── Beta / correlation: top-20 stocks vs Nifty ──────────────────
        # Get top-20 symbols in sector by market cap
        sym_rows = qry("""
            WITH latest_fin AS (
                SELECT f.symbol, f.shares_outstanding
                FROM financials f
                INNER JOIN (
                    SELECT symbol, MAX(year) AS max_year
                    FROM financials WHERE quarter=0 AND year>=2021 GROUP BY symbol
                ) lf ON f.symbol = lf.symbol AND f.year = lf.max_year
                WHERE f.quarter = 0 AND f.shares_outstanding > 0
            ),
            latest_price AS (
                SELECT p.symbol, p.close FROM prices p
                INNER JOIN (SELECT symbol, MAX(date) AS max_date FROM prices GROUP BY symbol) lp
                ON p.symbol = lp.symbol AND p.date = lp.max_date
            )
            SELECT c.symbol
            FROM companies c
            JOIN latest_fin f ON f.symbol = c.symbol
            JOIN latest_price p ON p.symbol = c.symbol
            WHERE c.sector = ?
            ORDER BY (p.close * f.shares_outstanding) DESC
            LIMIT 20
        """, [db_sector])
        symbols = [r[0] for r in sym_rows]

        if not symbols or not nifty_rows:
            return result

        # Get 1-year daily returns for each symbol and Nifty
        # We compute beta = cov(stock_ret, nifty_ret) / var(nifty_ret)
        placeholders = ",".join(["?"] * len(symbols))
        price_rows = qry(f"""
            SELECT symbol, date, close
            FROM prices
            WHERE symbol IN ({placeholders})
              AND date >= CURRENT_DATE - INTERVAL '380 days'
            ORDER BY symbol, date
        """, symbols)

        nifty_price_rows = qry("""
            SELECT date, close FROM index_prices
            WHERE symbol = ?
              AND date >= CURRENT_DATE - INTERVAL '380 days'
            ORDER BY date
        """, [nifty_idx])

        if not nifty_price_rows or len(nifty_price_rows) < 50:
            return result

        # Build Nifty return series (daily)
        nifty_dict = {}
        for i in range(1, len(nifty_price_rows)):
            prev = nifty_price_rows[i-1][1]
            curr = nifty_price_rows[i][1]
            if prev and prev > 0:
                dt = str(nifty_price_rows[i][0])
                nifty_dict[dt] = (curr - prev) / prev

        # Build per-symbol prices
        sym_prices: dict[str, list] = {}
        for row in price_rows:
            sym, dt, cl = row
            if sym not in sym_prices:
                sym_prices[sym] = []
            sym_prices[sym].append((str(dt), cl))

        # Compute beta per symbol
        betas = []
        corrs = []
        for sym, price_list in sym_prices.items():
            if len(price_list) < 50:
                continue
            price_list.sort(key=lambda x: x[0])
            # Align with nifty dates
            pairs = []
            for i in range(1, len(price_list)):
                dt   = price_list[i][0]
                prev = price_list[i-1][1]
                curr = price_list[i][1]
                if prev and prev > 0 and dt in nifty_dict:
                    pairs.append((  (curr-prev)/prev, nifty_dict[dt]  ))

            if len(pairs) < 30:
                continue

            stock_rets  = [p[0] for p in pairs]
            nifty_rets  = [p[1] for p in pairs]
            n           = len(pairs)
            mean_s      = sum(stock_rets) / n
            mean_n      = sum(nifty_rets) / n
            cov         = sum((s-mean_s)*(ni-mean_n) for s,ni in zip(stock_rets,nifty_rets)) / (n-1)
            var_n       = sum((ni-mean_n)**2 for ni in nifty_rets) / (n-1)
            std_s       = math.sqrt(sum((s-mean_s)**2 for s in stock_rets) / (n-1))
            std_n       = math.sqrt(var_n)

            if var_n > 0:
                beta = cov / var_n
                if 0.0 <= beta <= 5.0:    # filter out extreme outliers
                    betas.append(beta)
            if std_s > 0 and std_n > 0:
                corr = cov / (std_s * std_n)
                if -1.0 <= corr <= 1.0:
                    corrs.append(corr)

        if betas:
            betas_sorted = sorted(betas)
            mid = len(betas_sorted) // 2
            result["sector_beta_vs_nifty"] = sf(
                betas_sorted[mid] if len(betas_sorted) % 2
                else (betas_sorted[mid-1]+betas_sorted[mid])/2, 2
            )
        if corrs:
            corrs_sorted = sorted(corrs)
            mid = len(corrs_sorted) // 2
            result["sector_corr_vs_nifty"] = sf(
                corrs_sorted[mid] if len(corrs_sorted) % 2
                else (corrs_sorted[mid-1]+corrs_sorted[mid])/2, 2
            )

    except Exception as e:
        print(f"[sector-hub] correlation error: {e}", flush=True)

    return result


# ─────────────────────────────────────────────────────────────────────────────
#  COMPOSITE SCORE
# ─────────────────────────────────────────────────────────────────────────────

def _percentile_rank(values: list[float], v: float) -> float:
    if not values or v is None:
        return 50.0
    below = sum(1 for x in values if x < v)
    return round(100.0 * below / len(values), 1)


def _composite_score(row: dict, peer_lists: dict) -> float:
    roe    = row.get("roe")
    pat    = row.get("pat_margin")
    fcf    = row.get("fcf_yield")
    cagr   = row.get("rev_cagr")
    de_inv = row.get("de_inv")

    p_roe  = _percentile_rank(peer_lists["roe"],    roe)    if roe    is not None else 40.0
    p_pat  = _percentile_rank(peer_lists["pat"],    pat)    if pat    is not None else 40.0
    p_fcf  = _percentile_rank(peer_lists["fcf"],    fcf)    if fcf    is not None else 40.0
    p_cagr = _percentile_rank(peer_lists["cagr"],   cagr)   if cagr   is not None else 40.0
    p_de   = _percentile_rank(peer_lists["de_inv"], de_inv) if de_inv is not None else 50.0

    return round(p_roe*0.25 + p_pat*0.20 + p_fcf*0.20 + p_cagr*0.20 + p_de*0.15, 1)


def _composite_score_bank(row: dict, peer_lists: dict) -> float:
    roe      = row.get("roe")
    pat      = row.get("pat_margin")
    cagr     = row.get("rev_cagr")
    eq_ratio = row.get("eq_ratio")

    p_roe  = _percentile_rank(peer_lists["roe"],      roe)      if roe      is not None else 40.0
    p_pat  = _percentile_rank(peer_lists["pat"],      pat)      if pat      is not None else 40.0
    p_cagr = _percentile_rank(peer_lists["cagr"],     cagr)     if cagr     is not None else 40.0
    p_eq   = _percentile_rank(peer_lists["eq_ratio"], eq_ratio) if eq_ratio is not None else 50.0

    return round(p_roe*0.30 + p_pat*0.30 + p_cagr*0.25 + p_eq*0.15, 1)


# ─────────────────────────────────────────────────────────────────────────────
#  1. GET /api/sector-hub/sectors
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/sectors")
def list_sectors():
    cached = _cache_get("sectors_list")
    if cached:
        return JSONResponse(cached)
    if not db_available():
        return JSONResponse({"error": "Database unavailable"}, status_code=503)
    try:
        rows = qry("""
            SELECT sector, COUNT(*) as cnt
            FROM companies WHERE sector IS NOT NULL
            GROUP BY sector ORDER BY cnt DESC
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
    cache_key = f"companies:{sector}:{limit}"
    cached    = _cache_get(cache_key)
    if cached:
        return JSONResponse(cached)
    if not db_available():
        return JSONResponse({"error": "Database unavailable"}, status_code=503)

    all_sec   = _all_sectors()
    db_sector = _slug_to_sector(sector, all_sec)
    if not db_sector:
        return JSONResponse({"error": f"Sector '{sector}' not found"}, status_code=404)

    is_bank = any(kw in db_sector.lower() for kw in ("bank", "financial services", "nbfc"))

    try:
        rows = qry("""
            WITH sector_syms AS (
                SELECT symbol, company_name FROM companies WHERE sector = ?
            ),
            latest_fin AS (
                SELECT f.*
                FROM financials f
                INNER JOIN (
                    SELECT symbol, MAX(year) AS max_year
                    FROM financials WHERE quarter=0 AND year>=2021 GROUP BY symbol
                ) lf ON f.symbol = lf.symbol AND f.year = lf.max_year
                WHERE f.quarter = 0
            ),
            prev3_fin AS (
                SELECT DISTINCT ON (f.symbol) f.symbol, f.revenue AS rev_3y
                FROM financials f
                INNER JOIN (
                    SELECT symbol, MAX(year) AS max_year
                    FROM financials WHERE quarter=0 AND year>=2018 GROUP BY symbol
                ) lf ON f.symbol = lf.symbol AND f.year <= lf.max_year - 3
                WHERE f.quarter = 0
                ORDER BY f.symbol, f.year DESC
            ),
            latest_price AS (
                SELECT p.symbol, p.close AS price
                FROM prices p
                INNER JOIN (SELECT symbol, MAX(date) AS max_date FROM prices GROUP BY symbol) lp
                ON p.symbol = lp.symbol AND p.date = lp.max_date
            )
            SELECT
                ss.symbol, ss.company_name, f.year,
                f.revenue, f.net_profit, f.ebitda,
                f.equity, f.debt, f.assets,
                f.shares_outstanding,
                f.operating_cash_flow, f.capital_expenditure,
                f.depreciation_amortisation, f.eps, f.book_value_per_share,
                p3.rev_3y, pr.price
            FROM sector_syms ss
            JOIN   latest_fin   f  ON f.symbol  = ss.symbol
            LEFT JOIN prev3_fin p3 ON p3.symbol = ss.symbol
            LEFT JOIN latest_price pr ON pr.symbol = ss.symbol
        """, [db_sector])

        companies_raw = []
        for r in rows:
            (sym, cname, yr, rev, np_, ebitda, eq, debt, assets,
             shr, ocf, capex, da, eps, bvps, rev3y, price) = r

            mc        = sf((price * shr / 1e7), 2) if (price and shr and shr > 0) else None
            roe       = sf((np_ / eq * 100), 2)    if (np_ is not None and eq and eq > 0) else None
            pat_mg    = sf((np_ / rev * 100), 2)   if (np_ and rev and rev > 0) else None
            ebitda_mg = sf((ebitda / rev * 100), 2) if (ebitda and rev and rev > 0) else None
            de_ratio  = sf(debt / eq, 2)            if (debt is not None and eq and eq > 0) else None
            de_inv    = sf(eq / (debt + 1), 3)      if (eq and eq > 0 and debt is not None) else None
            # FCF directly from DB: operating_cash_flow - capital_expenditure
            fcf       = sf((ocf - capex), 2)        if (ocf is not None and capex is not None) else None
            fcf_yield = sf((fcf / mc * 100), 2)     if (fcf is not None and mc and mc > 0) else None
            pe        = sf(price / eps, 1)           if (price and eps and eps > 0) else None
            ev        = sf((mc + (debt or 0) - 0), 2) if mc is not None else None
            ev_ebitda = sf(ev / ebitda, 1)           if (ev and ebitda and ebitda > 0) else None
            pb        = sf(price / bvps, 2)          if (price and bvps and bvps > 0) else None
            rev_cagr  = None
            if rev and rev3y and rev3y > 0 and rev > 0:
                rev_cagr = sf(((rev / rev3y) ** (1/3) - 1) * 100, 2)
            eq_ratio  = sf(eq / assets, 4) if (eq and assets and assets > 0) else None

            companies_raw.append({
                "symbol": sym, "company_name": cname, "fin_year": yr,
                "market_cap": mc, "revenue": sf(rev,2),
                "ebitda_mg": ebitda_mg, "pat_margin": pat_mg, "roe": roe,
                "de_ratio": de_ratio, "de_inv": de_inv,
                "pe": pe, "pb": pb, "ev_ebitda": ev_ebitda,
                "fcf": fcf, "fcf_yield": fcf_yield,
                "rev_cagr": rev_cagr, "eq_ratio": eq_ratio,
                "price": sf(price,2), "eps": sf(eps,2),
            })

        peer_lists = {
            "roe":      [c["roe"]       for c in companies_raw if c["roe"]       is not None],
            "pat":      [c["pat_margin"] for c in companies_raw if c["pat_margin"] is not None],
            "fcf":      [c["fcf_yield"] for c in companies_raw if c["fcf_yield"] is not None],
            "cagr":     [c["rev_cagr"]  for c in companies_raw if c["rev_cagr"]  is not None],
            "de_inv":   [c["de_inv"]    for c in companies_raw if c["de_inv"]    is not None],
            "eq_ratio": [c["eq_ratio"]  for c in companies_raw if c["eq_ratio"]  is not None],
        }

        for c in companies_raw:
            c["score"] = (
                _composite_score_bank(c, peer_lists) if is_bank
                else _composite_score(c, peer_lists)
            )

        companies_raw.sort(key=lambda x: x["score"], reverse=True)
        top = companies_raw[:limit]
        for c in top:
            c.pop("de_inv",   None)
            c.pop("eq_ratio", None)

        # Upcoming events from NSE calendar (best-effort)
        nsc = _get_nse_cal()
        upcoming_map: dict[str, list] = {}
        if nsc:
            try:
                syms = [c["symbol"] for c in top]
                evts = nsc.get_upcoming_events(symbols=syms, days_ahead=45)
                for e in evts:
                    s = e.get("symbol") or ""
                    if s not in upcoming_map:
                        upcoming_map[s] = []
                    upcoming_map[s].append({
                        "date":        e["event_date"],
                        "event_type":  e["event_type"],
                        "purpose":     e.get("purpose") or "",
                    })
            except Exception as ex:
                print(f"[sector-hub] NSE calendar fetch error: {ex}", flush=True)

        for c in top:
            c["upcoming"] = upcoming_map.get(c["symbol"], [])[:3]

        result = {
            "sector":    db_sector,
            "slug":      sector,
            "is_bank":   is_bank,
            "companies": top,
            "total_in_sector": len(companies_raw),
            "score_note": (
                "Score (0–100): ROE×25 + PAT margin×20 + FCF yield×20 + Rev CAGR 3yr×20 + low leverage×15"
                " — all percentile-ranked within sector. FCF = operating cash flow − capex (from DB)."
                if not is_bank else
                "Score (0–100): ROE×30 + PAT margin×30 + Rev CAGR×25 + capital adequacy proxy×15"
            ),
            "nse_calendar_fresh": (nsc.get_last_refresh() if nsc else None),
        }
        _cache_set(cache_key, result, ttl=_TTL_FAST)
        return JSONResponse(result)

    except Exception as e:
        import traceback; traceback.print_exc()
        return JSONResponse({"error": str(e)}, status_code=500)


# ─────────────────────────────────────────────────────────────────────────────
#  3. GET /api/sector-hub/{sector}/compare?symbols=A,B,C
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/{sector}/compare")
def sector_compare(sector: str, symbols: str = ""):
    sym_list  = [s.strip().upper() for s in symbols.split(",") if s.strip()][:5]
    all_sec   = _all_sectors()
    db_sector = _slug_to_sector(sector, all_sec)
    if not db_sector:
        return JSONResponse({"error": f"Sector '{sector}' not found"}, status_code=404)

    cache_key = f"compare:{sector}:{','.join(sorted(sym_list))}"
    cached    = _cache_get(cache_key)
    if cached:
        return JSONResponse(cached)

    if not sym_list:
        top_resp = sector_companies(sector, limit=3)
        try:
            body     = json.loads(top_resp.body)
            sym_list = [c["symbol"] for c in body.get("companies", [])]
        except Exception:
            return JSONResponse({"error": "No symbols provided"}, status_code=400)

    if not sym_list:
        return JSONResponse({"error": "No symbols found"}, status_code=404)

    try:
        placeholders = ",".join(["?" for _ in sym_list])
        rows = qry(f"""
            WITH latest_fin AS (
                SELECT f.*
                FROM financials f
                INNER JOIN (
                    SELECT symbol, MAX(year) AS max_year
                    FROM financials WHERE quarter=0 AND year>=2021 GROUP BY symbol
                ) lf ON f.symbol = lf.symbol AND f.year = lf.max_year
                WHERE f.quarter = 0
            ),
            prev3_fin AS (
                SELECT DISTINCT ON (f.symbol) f.symbol, f.revenue AS rev_3y
                FROM financials f
                INNER JOIN (
                    SELECT symbol, MAX(year) AS max_year
                    FROM financials WHERE quarter=0 AND year>=2018 GROUP BY symbol
                ) lf ON f.symbol = lf.symbol AND f.year <= lf.max_year - 3
                WHERE f.quarter = 0
                ORDER BY f.symbol, f.year DESC
            ),
            latest_price AS (
                SELECT p.symbol, p.close AS price
                FROM prices p
                INNER JOIN (SELECT symbol, MAX(date) AS max_date FROM prices GROUP BY symbol) lp
                ON p.symbol = lp.symbol AND p.date = lp.max_date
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
                SELECT s.* FROM shareholding s
                INNER JOIN (
                    SELECT symbol, MAX(quarter_end) AS max_q
                    FROM shareholding GROUP BY symbol
                ) ls ON s.symbol = ls.symbol AND s.quarter_end = ls.max_q
            )
            SELECT
                c.symbol, c.company_name, f.year,
                f.revenue, f.net_profit, f.ebitda,
                f.equity, f.debt, f.shares_outstanding,
                f.operating_cash_flow, f.capital_expenditure,
                f.eps, f.book_value_per_share,
                p3.rev_3y, pr.price,
                dv.div_yield_pct, sh.promoter_pct, sh.fii_pct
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

            mc        = sf((price * shr / 1e7), 2) if (price and shr and shr > 0) else None
            ebitda_mg = sf((ebitda / rev * 100), 2) if (ebitda and rev and rev > 0) else None
            pat_mg    = sf((np_ / rev * 100), 2)    if (np_ and rev and rev > 0) else None
            roe       = sf((np_ / eq * 100), 2)     if (np_ and eq and eq > 0) else None
            de        = sf(debt / eq, 2)             if (debt is not None and eq and eq > 0) else None
            pe        = sf(price / eps, 1)           if (price and eps and eps > 0) else None
            pb        = sf(price / bvps, 2)          if (price and bvps and bvps > 0) else None
            ev        = sf((mc + (debt or 0)), 2)    if mc is not None else None
            ev_ebt    = sf(ev / ebitda, 1)           if (ev and ebitda and ebitda > 0) else None
            # FCF from DB columns directly
            fcf       = sf((ocf - capex), 2)         if (ocf is not None and capex is not None) else None
            cagr      = None
            if rev and rev3y and rev3y > 0 and rev > 0:
                cagr  = sf(((rev / rev3y) ** (1/3) - 1) * 100, 2)

            companies.append({
                "symbol": sym, "company_name": cname, "fin_year": yr,
                "price": sf(price,2), "market_cap_cr": mc,
                "revenue_cr": sf(rev,2), "ebitda_margin": ebitda_mg,
                "pat_margin": pat_mg, "roe": roe, "de_ratio": de,
                "pe": pe, "pb": pb, "ev_ebitda": ev_ebt,
                "fcf_cr": fcf, "rev_cagr_3yr": cagr,
                "div_yield": sf(div_y,2),
                "promoter_pct": sf(promo,1), "fii_pct": sf(fii,1),
            })

        HIGHER_BETTER = {"ebitda_margin","pat_margin","roe","fcf_cr","rev_cagr_3yr","div_yield","promoter_pct"}
        LOWER_BETTER  = {"de_ratio","pe","pb","ev_ebitda"}
        METRICS       = list(HIGHER_BETTER | LOWER_BETTER)
        tags: dict    = {c["symbol"]: {} for c in companies}

        for metric in METRICS:
            vals = [(c["symbol"], c.get(metric)) for c in companies if c.get(metric) is not None]
            if len(vals) < 2:
                continue
            vals_hi = sorted(vals, key=lambda x: x[1], reverse=True)
            vals_lo = sorted(vals, key=lambda x: x[1])
            if metric in HIGHER_BETTER:
                tags[vals_hi[0][0]][metric] = "best"
                tags[vals_lo[0][0]][metric] = "worst"
            else:
                tags[vals_lo[0][0]][metric] = "best"
                tags[vals_hi[0][0]][metric] = "worst"

        for c in companies:
            c["tags"] = tags.get(c["symbol"], {})

        result = {
            "sector": db_sector,
            "companies": companies,
            "metrics_order": [
                "revenue_cr","ebitda_margin","pat_margin","roe",
                "de_ratio","pe","pb","ev_ebitda","fcf_cr",
                "rev_cagr_3yr","div_yield","promoter_pct","fii_pct",
            ],
        }
        _cache_set(cache_key, result, ttl=_TTL_FAST)
        return JSONResponse(result)

    except Exception as e:
        import traceback; traceback.print_exc()
        return JSONResponse({"error": str(e)}, status_code=500)


# ─────────────────────────────────────────────────────────────────────────────
#  4. GET /api/sector-hub/{sector}/macro
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/{sector}/macro")
def sector_macro(sector: str):
    all_sec   = _all_sectors()
    db_sector = _slug_to_sector(sector, all_sec)
    if not db_sector:
        return JSONResponse({"error": f"Sector '{sector}' not found"}, status_code=404)

    cache_key = f"macro:{sector}"
    cached    = _cache_get(cache_key)
    if cached:
        return JSONResponse(cached)

    # ── (A) Correlation / sensitivity analysis ────────────────────────────
    corr = _compute_sector_correlation(db_sector)

    # ── (B) Scraped macro indicators ──────────────────────────────────────
    mws = _get_macro_scraper()
    scraped_indicators: list[dict] = []
    if mws:
        try:
            scraped_indicators = mws.get_macro_for_sector(db_sector)
        except Exception as ex:
            print(f"[sector-hub] macro_web_scraper error: {ex}", flush=True)

    # ── (C) Haiku narration from real numbers ──────────────────────────────
    indices     = SECTOR_INDEX_MAP.get(db_sector, SECTOR_INDEX_MAP["_default"])
    sector_idx  = indices[0] if len(indices) > 1 else "Nifty50"

    corr_str = (
        f"- {sector_idx} 1-year return: {corr.get('index_return_1yr','N/A')}%\n"
        f"- Nifty50 1-year return: {corr.get('nifty_return_1yr','N/A')}%\n"
        f"- Relative performance (sector vs Nifty): {corr.get('relative_performance','N/A')}%\n"
        f"- Median stock beta vs Nifty50: {corr.get('sector_beta_vs_nifty','N/A')}\n"
        f"- Median stock correlation with Nifty50: {corr.get('sector_corr_vs_nifty','N/A')}\n"
    ) if any(v is not None for v in [corr.get("index_return_1yr"), corr.get("sector_beta_vs_nifty")]) else \
        "Index correlation data not available in database."

    scraped_str = "\n".join(
        f"- {m['label']}: {m['value']} {m['unit']} ({m['period']}) [{m['source']}]"
        for m in scraped_indicators[:10]
    ) if scraped_indicators else "No scraped macro data available yet. Run macro_web_scraper.py."

    haiku_prompt = (
        f"You are a financial analyst. Here is REAL DATA about macro conditions for the '{db_sector}' sector.\n\n"
        f"MARKET PERFORMANCE (computed from live NSE price database):\n{corr_str}\n\n"
        f"MACRO INDICATORS (scraped from RBI/IMF/World Bank/Budget):\n{scraped_str}\n\n"
        f"TASK: Write 4 plain-English bullet points for a retail investor.\n"
        f"- Bullet 1: What the market performance numbers say\n"
        f"- Bullet 2: Interest rate / monetary policy impact on this sector\n"
        f"- Bullet 3: Growth outlook (GDP/inflation) impact\n"
        f"- Bullet 4: Key risk or tailwind from government policy\n\n"
        f"RULES: Use ONLY the numbers above. No external knowledge. No investment advice.\n"
        f"If a number is missing, say 'data not yet available'.\n"
        f"Format: **Bold label**: 1-2 sentence explanation."
    )

    narration = _haiku(haiku_prompt, max_tokens=420)

    result = {
        "sector":      db_sector,
        "correlation": corr,
        "macro_indicators": scraped_indicators,
        "narration":   narration or "Narration requires ANTHROPIC_API_KEY.",
        "data_sources": {
            "correlation": "india_market.duckdb (prices + index_prices tables)",
            "macro":       "macro_web_scraper.py (RBI / IMF / World Bank / Budget)",
            "narration":   "claude-haiku-4-5-20251001 (cached 24h)",
        },
    }
    _cache_set(cache_key, result, ttl=_TTL_HAIKU)
    return JSONResponse(result)


# ─────────────────────────────────────────────────────────────────────────────
#  5. GET /api/sector-hub/{sector}/calendar
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/{sector}/calendar")
def sector_calendar(sector: str, days: int = 45):
    all_sec   = _all_sectors()
    db_sector = _slug_to_sector(sector, all_sec)
    if not db_sector:
        return JSONResponse({"error": f"Sector '{sector}' not found"}, status_code=404)

    cache_key = f"calendar:{sector}:{days}"
    cached    = _cache_get(cache_key)
    if cached:
        return JSONResponse(cached)

    try:
        # ── Get symbols for this sector ───────────────────────────────────
        sym_rows  = qry("SELECT symbol FROM companies WHERE sector=?", [db_sector])
        sym_set   = {r[0] for r in sym_rows}

        # ── Upcoming events from NSE calendar scraper ─────────────────────
        upcoming: list[dict] = []
        nsc = _get_nse_cal()
        nsc_last_refresh = None
        if nsc:
            try:
                raw = nsc.get_upcoming_events(
                    symbols=list(sym_set), days_ahead=days,
                )
                for e in raw:
                    upcoming.append({
                        "symbol":       e.get("symbol"),
                        "company_name": e.get("company_name"),
                        "date":         e.get("event_date"),
                        "event_type":   e.get("event_type"),
                        "purpose":      e.get("purpose"),
                        "value":        e.get("value"),
                        "remarks":      e.get("remarks"),
                        "source":       "NSE",
                    })
                nsc_last_refresh = nsc.get_last_refresh()
            except Exception as ex:
                print(f"[sector-hub] NSE calendar error: {ex}", flush=True)

        # ── Historical corporate actions from DuckDB ──────────────────────
        historical = []
        try:
            hist_rows = qry("""
                SELECT ca.symbol, c.company_name, ca.date, ca.action_type,
                       ca.value, ca.remarks
                FROM corporate_actions ca
                JOIN companies c ON c.symbol = ca.symbol
                WHERE c.sector = ?
                  AND ca.date >= CURRENT_DATE - INTERVAL '3 months'
                ORDER BY ca.date DESC
                LIMIT 150
            """, [db_sector])
            for r in hist_rows:
                historical.append({
                    "symbol":       r[0],
                    "company_name": r[1],
                    "date":         str(r[2]),
                    "event_type":   r[3],
                    "purpose":      r[3].title(),
                    "value":        sf(r[4], 2),
                    "remarks":      r[5] or "",
                    "source":       "DB",
                })
        except Exception as ex:
            print(f"[sector-hub] historical actions error: {ex}", flush=True)

        # Earnings cycle
        today = datetime.now()
        m     = today.month
        if m in (7, 8):
            cycle = {"quarter": "Q1 FY (Apr–Jun)", "status": "results_season", "message": "Q1 results season — watch for earnings surprises"}
        elif m in (10, 11):
            cycle = {"quarter": "Q2 FY (Jul–Sep)", "status": "results_season", "message": "Q2 results season underway"}
        elif m in (1, 2):
            cycle = {"quarter": "Q3 FY (Oct–Dec)", "status": "results_season", "message": "Q3 results season underway"}
        elif m in (4, 5):
            cycle = {"quarter": "Q4 FY + Full Year", "status": "results_season", "message": "Q4 and annual results season — peak earnings period"}
        else:
            cycle = {"quarter": "Inter-quarter", "status": "quiet", "message": "Between earnings seasons"}

        result = {
            "sector":            db_sector,
            "upcoming_events":   upcoming,
            "historical_events": historical,
            "earnings_cycle":    cycle,
            "nse_last_refresh":  nsc_last_refresh,
            "nse_stale":         nsc.is_stale() if nsc else True,
            "note": (
                "Upcoming events scraped from NSE (board meetings, results dates, ex-dividend dates). "
                "Historical: corporate_actions from india_market.duckdb. "
                "NSE calendar refreshes every 6h on weekdays via cron."
            ),
        }
        _cache_set(cache_key, result, ttl=300)  # 5 min — calendar is time-sensitive
        return JSONResponse(result)

    except Exception as e:
        import traceback; traceback.print_exc()
        return JSONResponse({"error": str(e)}, status_code=500)


# ─────────────────────────────────────────────────────────────────────────────
#  6. GET /api/sector-hub/{sector}/outlook
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/{sector}/outlook")
def sector_outlook(sector: str):
    all_sec   = _all_sectors()
    db_sector = _slug_to_sector(sector, all_sec)
    if not db_sector:
        return JSONResponse({"error": f"Sector '{sector}' not found"}, status_code=404)

    cache_key = f"outlook:{sector}"
    cached    = _cache_get(cache_key)
    if cached:
        return JSONResponse(cached)

    try:
        # Sector financial aggregates
        agg = qry("""
            WITH latest_fin AS (
                SELECT f.*
                FROM financials f
                INNER JOIN (
                    SELECT symbol, MAX(year) AS max_year
                    FROM financials WHERE quarter=0 AND year>=2021 GROUP BY symbol
                ) lf ON f.symbol = lf.symbol AND f.year = lf.max_year
                WHERE f.quarter = 0
            ),
            prev_fin AS (
                SELECT f.symbol, f.revenue AS prev_rev, f.net_profit AS prev_np
                FROM financials f
                INNER JOIN (
                    SELECT symbol, MAX(year) AS max_year
                    FROM financials WHERE quarter=0 AND year>=2020 GROUP BY symbol
                ) lf ON f.symbol = lf.symbol AND f.year = lf.max_year - 1
                WHERE f.quarter = 0
            )
            SELECT
                COUNT(DISTINCT f.symbol),
                ROUND(MEDIAN(f.net_profit / NULLIF(f.revenue,0) * 100), 2),
                ROUND(MEDIAN(f.net_profit / NULLIF(f.equity, 0) * 100), 2),
                ROUND(MEDIAN(f.debt       / NULLIF(f.equity, 0)), 2),
                ROUND(MEDIAN((f.revenue - p.prev_rev) / NULLIF(p.prev_rev,0) * 100), 2),
                ROUND(MEDIAN((f.net_profit - p.prev_np) / NULLIF(ABS(p.prev_np),0) * 100), 2),
                ROUND(MEDIAN((f.operating_cash_flow - f.capital_expenditure)
                             / NULLIF(f.revenue,0) * 100), 2),
                f.year
            FROM latest_fin f
            JOIN companies c ON c.symbol = f.symbol AND c.sector = ?
            LEFT JOIN prev_fin p ON p.symbol = f.symbol
            GROUP BY f.year ORDER BY f.year DESC LIMIT 1
        """, [db_sector])

        # Scraped macro
        mws = _get_macro_scraper()
        macro_indicators = []
        if mws:
            try:
                macro_indicators = mws.get_macro_for_sector(db_sector)[:8]
            except Exception:
                pass

        # Correlation
        corr = _compute_sector_correlation(db_sector)

        # Build prompt
        if agg:
            a = agg[0]
            fin_str = (
                f"Sector: {db_sector} | FY: {a[7]}\n"
                f"Companies: {a[0]}\n"
                f"Median PAT Margin: {a[1]}%\n"
                f"Median ROE: {a[2]}%\n"
                f"Median D/E: {a[3]}x\n"
                f"Median Revenue Growth YoY: {a[4]}%\n"
                f"Median PAT Growth YoY: {a[5]}%\n"
                f"Median FCF Margin (OCF-Capex)/Revenue: {a[6]}%\n"
            )
        else:
            fin_str = f"Sector {db_sector}: financials not available."

        macro_str = "\n".join(
            f"- {m['label']}: {m['value']} {m['unit']} ({m['period']}) [{m['source']}]"
            for m in macro_indicators
        ) if macro_indicators else "Run macro_web_scraper.py to populate macro data."

        idx_name = SECTOR_INDEX_MAP.get(db_sector, ["Nifty50"])[0]
        mkt_str  = (
            f"- {idx_name} 1yr return: {corr.get('index_return_1yr','N/A')}%"
            f" vs Nifty50: {corr.get('nifty_return_1yr','N/A')}%\n"
            f"- Relative performance: {corr.get('relative_performance','N/A')}%\n"
            f"- Median stock beta: {corr.get('sector_beta_vs_nifty','N/A')}"
        )

        prompt = (
            f"You are a financial analyst. You have ONLY these real numbers from India's stock market database.\n\n"
            f"FINANCIALS (medians across {db_sector}, from india_market.duckdb):\n{fin_str}\n\n"
            f"MARKET PERFORMANCE (computed from live NSE price data):\n{mkt_str}\n\n"
            f"MACRO INDICATORS (from RBI/IMF/World Bank/Budget):\n{macro_str}\n\n"
            f"TASK: Write a plain-English sector outlook in 5 short paragraphs.\n"
            f"1. **Snapshot** — Current financial health from the numbers\n"
            f"2. **Growth Trend** — Revenue and profit trajectory\n"
            f"3. **Market Performance** — How the sector has traded vs Nifty\n"
            f"4. **Macro Context** — Based ONLY on the macro numbers\n"
            f"5. **Watch Out For** — Risks visible in the data\n\n"
            f"RULES: Use ONLY these numbers. No external knowledge. No buy/sell advice.\n"
            f"Length: 180–250 words."
        )

        narration = _haiku(prompt, max_tokens=500)

        result = {
            "sector": db_sector,
            "aggregates": {
                "companies":         agg[0][0] if agg else None,
                "median_pat_margin": agg[0][1] if agg else None,
                "median_roe":        agg[0][2] if agg else None,
                "median_de":         agg[0][3] if agg else None,
                "median_rev_growth": agg[0][4] if agg else None,
                "median_np_growth":  agg[0][5] if agg else None,
                "median_fcf_margin": agg[0][6] if agg else None,
                "fin_year":          agg[0][7] if agg else None,
            },
            "market_performance": corr,
            "macro_indicators":   macro_indicators,
            "outlook":            narration or "Requires ANTHROPIC_API_KEY.",
            "data_sources": {
                "financials":  "india_market.duckdb",
                "performance": "india_market.duckdb (index_prices + prices)",
                "macro":       "macro_web_scraper.py",
                "narration":   "claude-haiku-4-5-20251001 (cached 24h)",
            },
        }
        _cache_set(cache_key, result, ttl=_TTL_HAIKU)
        return JSONResponse(result)

    except Exception as e:
        import traceback; traceback.print_exc()
        return JSONResponse({"error": str(e)}, status_code=500)
