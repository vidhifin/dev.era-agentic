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


# Explicit slug → DB sector name overrides for known MotherDuck naming mismatches
_SLUG_OVERRIDES: dict[str, str] = {
    "cement":               "Construction Materials",
    "automobile":           "Automobile and Auto Components",
    "auto":                 "Automobile and Auto Components",
    "auto_components":      "Automobile and Auto Components",
    "banking":              "Banks",
    "bank":                 "Banks",
    "financial_services":   "Finance",
    "finance":              "Finance",
    "nbfc":                 "Finance",
    "insurance":            "Insurance",
    "energy":               "Power",
    "utilities":            "Utilities",
    "oil_gas":              "Oil, Gas & Consumable Fuels",
    "oil_and_gas":          "Oil, Gas & Consumable Fuels",
    "media":                "Media, Entertainment & Publication",
    "media_entertainment":  "Media, Entertainment & Publication",
    "metals":               "Metals & Mining",
    "metals_mining":        "Metals & Mining",
    "fmcg":                 "Fast Moving Consumer Goods",
    "consumer_staples":     "Fast Moving Consumer Goods",
    "pharma":               "Healthcare",
    "pharmaceuticals":      "Healthcare",
    "healthcare":           "Healthcare",
    "it":                   "Information Technology",
    "software":             "Information Technology",
    "telecom":              "Telecommunication",
    "realty":               "Realty",
    "real_estate":          "Realty",
    "infrastructure":       "Construction",
    "construction":         "Construction",
    "forest_materials":     "Forest Materials",
    "forest_material":      "Forest Materials",
    "chemicals":            "Chemicals",
    "textiles":             "Textiles",
    "textile":              "Textiles",
    "consumer_durables":    "Consumer Durables",
    "consumer_services":    "Consumer Services",
    "capital_goods":        "Capital Goods",
    "retailing":            "Services",
    "retail":               "Services",
}


def _slug_to_sector(slug: str, all_sectors: list[str]) -> Optional[str]:
    slug_l = slug.lower()
    # Explicit override first
    override = _SLUG_OVERRIDES.get(slug_l)
    if override:
        for s in all_sectors:
            if s.lower() == override.lower():
                return s
    # Exact slug match
    for s in all_sectors:
        if _sector_slug(s) == slug_l:
            return s
    # Exact name match after un-slugging
    unslugged = slug_l.replace("_and_", " & ").replace("_", " ")
    for s in all_sectors:
        if s.lower() == unslugged:
            return s
    # Partial: sector name starts with the slug word(s)
    for s in all_sectors:
        if s.lower().startswith(unslugged):
            return s
    # Partial: slug is contained in sector name
    for s in all_sectors:
        if unslugged in s.lower():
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
#  PEARSON CORRELATION HELPERS
# ─────────────────────────────────────────────────────────────────────────────

def _pearson_corr(xs: list, ys: list) -> Optional[float]:
    """Pure-Python Pearson r. Returns None if n < 30 or zero variance."""
    n = len(xs)
    if n < 30:
        return None
    mx = sum(xs) / n
    my = sum(ys) / n
    num = sum((xs[i] - mx) * (ys[i] - my) for i in range(n))
    den_x = sum((x - mx) ** 2 for x in xs)
    den_y = sum((y - my) ** 2 for y in ys)
    denom = (den_x * den_y) ** 0.5
    if denom == 0:
        return None
    return round(num / denom, 3)


def _corr_label(label: str, r: Optional[float]) -> str:
    """Human-readable interpretation of Pearson r for a given series."""
    if r is None:
        return "insufficient data"
    abs_r = abs(r)
    sign  = "positive" if r > 0 else "negative"
    if label == "India VIX":
        if r < -0.4:  return "strong inverse (VIX rises as sector falls — expected)"
        if r < -0.1:  return "mild inverse (partial fear gauge)"
        return "weak / uncorrelated"
    if abs_r > 0.70: return f"very high {sign}"
    if abs_r > 0.50: return f"high {sign}"
    if abs_r > 0.30: return f"moderate {sign}"
    if abs_r > 0.10: return f"low {sign}"
    return "near-zero / uncorrelated"


# ─────────────────────────────────────────────────────────────────────────────
#  SHARED BENCHMARK DAILY RETURNS  (NIFTY / VIX / Crude / USD-INR / Gold)
# ─────────────────────────────────────────────────────────────────────────────

# tickers fetched once per day and shared across all correlation functions
BENCHMARKS = {
    "NIFTY50":     "^NSEI",
    "India VIX":   "^INDIAVIX",
    "Brent Crude": "BZ=F",
    "USD/INR":     "USDINR=X",
    "Gold":        "GC=F",
}

# ── Official NSE sectoral indices (the right way to show "sector performance":
#    market-cap weighted, split/bonus-adjusted — not an average of constituents).
#    Keyed by NORMALISED sector name (see _norm_sector). Sectors with no
#    investable NIFTY index (Chemicals, Textiles, Telecom, Power, etc.) are
#    intentionally absent and fall back to the median-of-constituents proxy.
_SECTOR_INDEX_TICKERS = {
    "realty":                          "^CNXREALTY",
    "automobile and auto components":  "^CNXAUTO",
    "banks":                           "^NSEBANK",
    "financial services":             "^CNXFINANCE",
    "information technology":          "^CNXIT",
    "fast moving consumer goods":      "^CNXFMCG",
    "metals and mining":               "^CNXMETAL",
    "healthcare":                      "^CNXPHARMA",   # Pharma index as the proxy
    "media entertainment and publication": "^CNXMEDIA",
    "oil gas and consumable fuels":    "^CNXENERGY",
    "consumer durables":               "NIFTY_CONSR_DURBL.NS",
    # common aliases / short names in case the DB uses them
    "fmcg":                            "^CNXFMCG",
    "it":                              "^CNXIT",
    "auto":                            "^CNXAUTO",
    "pharma":                          "^CNXPHARMA",
    "energy":                          "^CNXENERGY",
    "oil & gas":                       "^CNXENERGY",
    "media & entertainment":           "^CNXMEDIA",
    "metals & mining":                 "^CNXMETAL",
}


def _norm_sector(s: str) -> str:
    """Normalise a sector label for matching: lowercase, & → and, alnum+space."""
    s = (s or "").lower().replace("&", "and")
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _get_sector_index_returns() -> dict:
    """
    1-year % return for each NSE sectoral index we can map, via yfinance.
    Returns {normalised_sector: {"ret": pct, "ticker": t}}. Cached 6h.

    Graceful by design: a ticker that returns no data is simply omitted, so the
    caller falls back to the median-of-constituents proxy for that sector. This
    is why partial/incorrect tickers degrade rather than break the heatmap.
    """
    cache_key = "sector_index_returns_1y"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    out: dict = {}
    try:
        import yfinance as yf
        import datetime

        end   = datetime.date.today()
        start = end - datetime.timedelta(days=420)

        # de-dup tickers (several aliases point at the same index)
        seen_keys: dict = {}
        for norm_sector, ticker in _SECTOR_INDEX_TICKERS.items():
            try:
                if ticker in seen_keys:
                    out[norm_sector] = dict(seen_keys[ticker])
                    continue
                df = yf.download(ticker, start=str(start), end=str(end),
                                 progress=False, auto_adjust=True)
                if df is None or df.empty:
                    continue
                if hasattr(df.columns, "nlevels") and df.columns.nlevels > 1:
                    df.columns = [c[0] if isinstance(c, tuple) else c for c in df.columns]
                closes = (df["Close"] if "Close" in df.columns else df.iloc[:, 0]).dropna()
                if len(closes) < 30:
                    continue
                last_dt = closes.index[-1]
                cutoff  = last_dt - datetime.timedelta(days=365)
                prior   = closes[closes.index <= cutoff]
                base    = float(prior.iloc[-1]) if len(prior) else float(closes.iloc[0])
                last    = float(closes.iloc[-1])
                if base > 0:
                    rec = {"ret": round((last / base - 1) * 100, 1), "ticker": ticker}
                    out[norm_sector] = rec
                    seen_keys[ticker] = rec
                    print(f"[sector-hub] sector-index {norm_sector} ({ticker}): {rec['ret']:+.1f}%", flush=True)
            except Exception as ex:
                print(f"[sector-hub] sector-index {ticker}: {ex}", flush=True)

        _cache_set(cache_key, out, ttl=21600)  # 6h
        return out
    except ImportError:
        _cache_set(cache_key, {}, ttl=600)
        return {}
    except Exception as e:
        print(f"[sector-hub] _get_sector_index_returns error: {e}", flush=True)
        _cache_set(cache_key, {}, ttl=300)
        return {}

def _get_benchmark_returns() -> dict:
    """
    Fetch and cache 1-yr daily returns for NIFTY50/VIX/Crude/USD-INR/Gold.
    Returns: {label: {date_str: daily_return_float}}
    Cached 24h — fetched once regardless of how many sectors request it.
    """
    cache_key = "bench_returns_global"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    try:
        import yfinance as yf
        import datetime

        end   = datetime.date.today()
        start = end - datetime.timedelta(days=420)

        result: dict = {}
        for label, ticker in BENCHMARKS.items():
            try:
                df = yf.download(ticker, start=str(start), end=str(end),
                                 progress=False, auto_adjust=True)
                if df.empty:
                    print(f"[sector-hub] bench {label}: empty dataframe", flush=True)
                    continue
                # yfinance >= 0.2.x returns MultiIndex columns: ("Close", ticker)
                # Flatten to single-level so "Close" key works
                if hasattr(df.columns, 'nlevels') and df.columns.nlevels > 1:
                    df.columns = [c[0] if isinstance(c, tuple) else c for c in df.columns]
                closes = df["Close"].dropna() if "Close" in df.columns else df.iloc[:, 0].dropna()
                dts    = list(closes.index)
                vals   = list(closes.values)
                ret: dict = {}
                for i in range(1, len(vals)):
                    d1 = str(dts[i].date())
                    v0, v1 = float(vals[i-1]), float(vals[i])
                    if v0 > 0:
                        ret[d1] = (v1 - v0) / v0
                result[label] = ret
                print(f"[sector-hub] bench {label}: {len(ret)} daily returns", flush=True)
            except Exception as ex:
                print(f"[sector-hub] yfinance {ticker}: {ex}", flush=True)

        _cache_set(cache_key, result, ttl=_TTL_HAIKU)
        return result
    except ImportError:
        _cache_set(cache_key, {}, ttl=600)
        return {}
    except Exception as e:
        print(f"[sector-hub] _get_benchmark_returns error: {e}", flush=True)
        _cache_set(cache_key, {}, ttl=300)
        return {}


def _sym_daily_returns(symbols: list[str]) -> dict:
    """
    Compute daily price returns for each symbol from the prices table.
    Returns: {symbol: {date_str: return_float}}
    """
    from collections import defaultdict
    if not symbols:
        return {}
    ph = ",".join(["?"] * len(symbols))
    price_rows = qry(f"""
        SELECT date, symbol, close FROM prices
        WHERE symbol IN ({ph})
          AND date >= CURRENT_DATE - INTERVAL '420 days'
        ORDER BY symbol, date
    """, symbols)

    raw: dict = defaultdict(list)
    for row in price_rows:
        raw[row[1]].append((str(row[0]), float(row[2]) if row[2] else None))

    ret_map: dict = {}
    for sym, pairs in raw.items():
        d_ret: dict = {}
        for i in range(1, len(pairs)):
            _, c0 = pairs[i-1]
            d1, c1 = pairs[i]
            if c0 and c0 > 0 and c1:
                d_ret[d1] = (c1 - c0) / c0
        ret_map[sym] = d_ret
    return ret_map


def _correlate_with_benchmarks(returns_series: dict,  # date_str → float
                               bench_ret: dict,
                               min_days: int = 30) -> dict:
    """
    Given one time series (sector median or individual stock) and benchmark returns,
    compute Pearson r vs each benchmark. Returns {label: {r, n_days, interpretation}}.
    """
    correlations: dict = {}
    dates_sorted = sorted(returns_series.keys())
    for label, bret in bench_ret.items():
        common = [d for d in dates_sorted if d in bret]
        if len(common) < min_days:
            continue
        xs = [returns_series[d] for d in common]
        ys = [bret[d] for d in common]
        r  = _pearson_corr(xs, ys)
        correlations[label] = {
            "r":              r,
            "n_days":         len(common),
            "label":          label,
            "interpretation": _corr_label(label, r),
        }
    return correlations


# ─────────────────────────────────────────────────────────────────────────────
#  SECTOR MACRO CORRELATIONS  (sector median daily return vs benchmarks)
# ─────────────────────────────────────────────────────────────────────────────

def _compute_macro_correlations(db_sector: str) -> dict:
    """
    Correlate a sector's median daily return (top-40 stocks by revenue) with
    NIFTY50, India VIX, Brent Crude, USD/INR, Gold. Cached 24h.
    """
    cache_key = f"macro_corr:{db_sector}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    empty = {"correlations": {}, "error": None}

    try:
        from collections import defaultdict

        # Top-40 sector stocks by revenue
        sym_rows = qry("""
            WITH latest_fin AS (
                SELECT f.symbol, f.revenue FROM financials f
                INNER JOIN (
                    SELECT symbol, MAX(year) AS my
                    FROM financials WHERE quarter=0 AND year>=2021 GROUP BY symbol
                ) lf ON f.symbol = lf.symbol AND f.year = lf.my
                WHERE f.quarter = 0
            )
            SELECT c.symbol FROM companies c
            JOIN latest_fin f ON f.symbol = c.symbol
            WHERE c.sector = ?
            ORDER BY f.revenue DESC LIMIT 40
        """, [db_sector])
        symbols = [r[0] for r in sym_rows]
        if not symbols:
            empty["error"] = "No sector symbols found"
            _cache_set(cache_key, empty, ttl=300)
            return empty

        # Per-symbol daily returns from DB
        sym_ret = _sym_daily_returns(symbols)

        # Sector median daily return
        all_dates: set = set()
        for dr in sym_ret.values():
            all_dates.update(dr.keys())

        sector_daily: dict = {}
        for dt in sorted(all_dates):
            day_vals = [sym_ret[s][dt] for s in sym_ret if dt in sym_ret[s]]
            if len(day_vals) >= 3:
                sv  = sorted(day_vals)
                n   = len(sv)
                mid = n // 2
                sector_daily[dt] = sv[mid] if n % 2 else (sv[mid-1] + sv[mid]) / 2

        if len(sector_daily) < 30:
            empty["error"] = "Insufficient price history for correlation"
            _cache_set(cache_key, empty, ttl=300)
            return empty

        # Benchmark returns (shared 24h cache)
        bench_ret = _get_benchmark_returns()

        correlations = _correlate_with_benchmarks(sector_daily, bench_ret)

        result = {"correlations": correlations, "error": None,
                  "symbols_used": len(symbols)}
        _cache_set(cache_key, result, ttl=_TTL_HAIKU)
        return result

    except Exception as e:
        print(f"[sector-hub] macro_corr error: {e}", flush=True)
        empty["error"] = str(e)
        _cache_set(cache_key, empty, ttl=300)
        return empty


# ─────────────────────────────────────────────────────────────────────────────
#  PER-COMPANY CORRELATIONS  (for compare endpoint)
# ─────────────────────────────────────────────────────────────────────────────

def _compute_company_correlations(sym_list: list[str]) -> dict:
    """
    Compute 1-yr Pearson r of each company vs each benchmark.
    Returns: {symbol: {label: {r, n_days, interpretation}}}
    Cached 10 min (compare results are somewhat dynamic).
    """
    if not sym_list:
        return {}
    cache_key = f"co_corr:{','.join(sorted(sym_list))}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    try:
        bench_ret = _get_benchmark_returns()
        if not bench_ret:
            return {}

        sym_ret = _sym_daily_returns(sym_list)
        result: dict = {}
        for sym, daily_ret in sym_ret.items():
            result[sym] = _correlate_with_benchmarks(daily_ret, bench_ret)

        _cache_set(cache_key, result, ttl=_TTL_FAST)
        return result
    except Exception as e:
        print(f"[sector-hub] co_corr error: {e}", flush=True)
        return {}


# ─────────────────────────────────────────────────────────────────────────────
#  CORRELATION / SENSITIVITY ANALYSIS  (pure DB, no web)
# ─────────────────────────────────────────────────────────────────────────────

def _compute_sector_correlation(db_sector: str) -> dict:
    """
    Compute 1-year sector stock performance from the prices table.

    NOTE: index_prices table is not in india_market.duckdb, so we compute
    stock-level 1yr returns for the top-20 sector stocks and report the
    median / best / worst performer. No external benchmark comparison.

    Returns dict with:
      - sector_median_return_1yr: median 1yr % return of top-20 sector stocks
      - sector_best_return_1yr:   best 1yr % return in the cohort
      - sector_worst_return_1yr:  worst 1yr % return in the cohort
      - stocks_analysed:          count of stocks in calculation
      - data_window:              "1 year"
      (legacy fields kept as None so callers don't break)
    """
    result = {
        "sector_index":             None,
        "sector_beta_vs_nifty":     None,
        "sector_corr_vs_nifty":     None,
        "index_return_1yr":         None,
        "nifty_return_1yr":         None,
        "relative_performance":     None,
        "index_available":          False,
        "sector_median_return_1yr": None,
        "sector_best_return_1yr":   None,
        "sector_worst_return_1yr":  None,
        "stocks_analysed":          0,
        "data_window":              "1 year",
    }

    try:
        # ── Top-20 sector stocks by market cap ───────────────────────────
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

        if not symbols:
            return result

        # ── 1yr return per stock from prices table ───────────────────────
        placeholders = ",".join(["?"] * len(symbols))
        perf_rows = qry(f"""
            WITH recent AS (
                SELECT p.symbol, p.close AS cur_close
                FROM prices p
                JOIN (
                    SELECT symbol, MAX(date) AS mdate
                    FROM prices WHERE symbol IN ({placeholders})
                    GROUP BY symbol
                ) m ON p.symbol = m.symbol AND p.date = m.mdate
            ),
            yr_ago AS (
                SELECT p.symbol, p.close AS ago_close
                FROM prices p
                JOIN (
                    SELECT symbol, MAX(date) AS mdate
                    FROM prices
                    WHERE symbol IN ({placeholders})
                      AND date <= CURRENT_DATE - INTERVAL '350 days'
                    GROUP BY symbol
                ) m ON p.symbol = m.symbol AND p.date = m.mdate
            )
            SELECT r.symbol,
                   (r.cur_close - y.ago_close) / y.ago_close * 100 AS return_1yr
            FROM recent r
            JOIN yr_ago y ON r.symbol = y.symbol
            WHERE y.ago_close > 0
        """, symbols + symbols)

        returns = [
            r[1] for r in perf_rows
            if r[1] is not None and abs(r[1]) < 500   # filter data errors
        ]

        if returns:
            sorted_r = sorted(returns)
            n   = len(sorted_r)
            mid = n // 2
            median_r = sorted_r[mid] if n % 2 else (sorted_r[mid-1] + sorted_r[mid]) / 2
            result["sector_median_return_1yr"] = sf(median_r, 2)
            result["sector_best_return_1yr"]   = sf(sorted_r[-1], 2)
            result["sector_worst_return_1yr"]  = sf(sorted_r[0], 2)
            result["stocks_analysed"]           = n

    except Exception as e:
        print(f"[sector-hub] performance error: {e}", flush=True)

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
            WITH latest_fin AS (
                SELECT f.symbol, f.eps
                FROM financials f
                INNER JOIN (
                    SELECT symbol, MAX(year) AS max_year
                    FROM financials WHERE quarter=0 AND year>=2021 GROUP BY symbol
                ) lf ON f.symbol = lf.symbol AND f.year = lf.max_year
                WHERE f.quarter = 0
            ),
            latest_price AS (
                SELECT p.symbol, p.close AS price
                FROM prices p
                INNER JOIN (SELECT symbol, MAX(date) AS max_date FROM prices GROUP BY symbol) lp
                ON p.symbol = lp.symbol AND p.date = lp.max_date
            ),
            yr_ago_price AS (
                SELECT p.symbol, p.close AS ago_close
                FROM prices p
                INNER JOIN (
                    SELECT symbol, MAX(date) AS mdate
                    FROM prices
                    WHERE date <= CURRENT_DATE - INTERVAL '365 days'
                    GROUP BY symbol
                ) y ON p.symbol = y.symbol AND p.date = y.mdate
            ),
            -- Per-stock 1-year return + P/E, so we can aggregate with a MEDIAN
            -- (robust) instead of a MEAN (which a single corrupted price series —
            -- e.g. an unadjusted split or a re-listed penny stock — can drag to
            -- absurd values like a +679% "sector" return). ago_close > 1 drops
            -- penny/relisting division artifacts before they reach the median.
            stock_perf AS (
                SELECT c.sector AS sector,
                       lp.price / NULLIF(lf.eps, 0)                          AS pe,
                       (lp.price - yp.ago_close) / NULLIF(yp.ago_close, 0) * 100 AS ret_1y
                FROM companies c
                LEFT JOIN latest_fin   lf ON lf.symbol = c.symbol
                INNER JOIN latest_price lp ON lp.symbol = c.symbol
                INNER JOIN yr_ago_price yp ON yp.symbol = c.symbol
                WHERE c.sector IS NOT NULL AND yp.ago_close > 1
            )
            SELECT sector,
                   COUNT(*) AS cnt,
                   -- MEDIAN ignores NULLs, so out-of-range per-stock values are
                   -- excluded from the aggregate (matches the sector-analysis panel).
                   MEDIAN(CASE WHEN pe > 0 AND pe < 500 THEN pe END)              AS med_pe,
                   MEDIAN(CASE WHEN ret_1y > -99 AND ret_1y < 500 THEN ret_1y END) AS med_return
            FROM stock_perf
            GROUP BY sector
            ORDER BY cnt DESC
        """)
        sectors = []
        for r in rows:
            if not r[0]: continue
            sector_name = r[0]
            company_count = r[1]
            avg_pe = sf(r[2], 1) if r[2] is not None else 0
            ytd_return = sf(r[3], 1) if r[3] is not None else 0
            
            # Filter outliers
            if avg_pe and (avg_pe < 0 or avg_pe > 500):
                avg_pe = 0
            if ytd_return and (ytd_return < -99 or ytd_return > 1000):
                ytd_return = 0

            sectors.append({
                "sector": sector_name,
                "slug": _sector_slug(sector_name),
                "company_count": company_count,
                "avgPE": avg_pe,
                "ytdReturn": ytd_return,
                "returnSource": "stocks",   # median-of-constituents (default)
            })

        # ── Overlay official NSE sectoral-index returns where one exists ─────────
        # The index return (market-cap weighted, split-adjusted) is the correct
        # "sector performance" figure; the median-of-constituents above is the
        # fallback for sectors with no investable NIFTY index.
        try:
            idx_returns = _get_sector_index_returns()
            for s in sectors:
                hit = idx_returns.get(_norm_sector(s["sector"]))
                if hit and hit.get("ret") is not None:
                    s["ytdReturn"]    = hit["ret"]
                    s["returnSource"] = "index"
                    s["indexTicker"]  = hit.get("ticker")
        except Exception as _ie:
            print(f"[sector-hub] sector-index overlay skipped: {_ie}", flush=True)

        # Rank best → worst on the figure we'll actually display.
        sectors.sort(key=lambda x: (x.get("ytdReturn") if x.get("ytdReturn") is not None else -999), reverse=True)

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
        # All companies in sector — lightweight list for autocomplete
        all_companies = [
            {"symbol": c["symbol"], "company_name": c["company_name"]}
            for c in companies_raw
        ]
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
            "sector":       db_sector,
            "slug":         sector,
            "is_bank":      is_bank,
            "companies":    top,
            "all_companies": all_companies,   # full list for autocomplete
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
                # Absolute values (for "more metrics" toggle in UI)
                "net_profit_cr": sf(np_,2),
                "ebitda_cr":     sf(ebitda,2),
                "equity_cr":     sf(eq,2),
                "debt_cr":       sf(debt,2),
                "ocf_cr":        sf(ocf,2),
                "capex_cr":      sf(capex,2),
                "eps":           sf(eps,2),
            })

        HIGHER_BETTER = {"ebitda_margin","pat_margin","roe","fcf_cr","rev_cagr_3yr","div_yield",
                         "promoter_pct","revenue_cr","net_profit_cr","ebitda_cr","ocf_cr","market_cap_cr"}
        LOWER_BETTER  = {"de_ratio","pe","pb","ev_ebitda","debt_cr","capex_cr"}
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

        # Per-company benchmark correlations (NIFTY/VIX/Crude/USDINR/Gold)
        co_corr = _compute_company_correlations(sym_list)
        for c in companies:
            c["correlations"] = co_corr.get(c["symbol"], {})

        result = {
            "sector": db_sector,
            "companies": companies,
            "benchmark_labels": list(BENCHMARKS.keys()),   # ordered label list for UI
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

    # ── (A) Stock performance from prices table ───────────────────────────
    corr = _compute_sector_correlation(db_sector)

    # ── (B) Macro correlations (yfinance NIFTY/VIX/Crude/USDINR) ─────────
    macro_corr = _compute_macro_correlations(db_sector)

    # ── (C) Scraped macro indicators — filtered to 4 key forward-looking ones ─
    # Keep: GDP Growth forecast, CPI forecast, Current Account/GDP forecast, Repo Rate
    # Remove: unemployment (US metric), CRR, SDF, MSF, SLR, historical 2024/25 data
    KEEP_METRICS   = {"repo_rate", "gdp_growth", "cpi_inflation", "current_account_gdp"}
    REMOVE_SOURCES = {"worldbank_api"}   # WB data is historical, not forecasts

    mws = _get_macro_scraper()
    scraped_indicators: list[dict] = []
    seen_metrics: set = set()   # deduplicate — keep first occurrence per metric
    if mws:
        try:
            raw_indicators = mws.get_macro_for_sector(db_sector)
            for m in raw_indicators:
                metric = m.get("metric")
                if metric not in KEEP_METRICS:
                    continue
                if m.get("source_key") in REMOVE_SOURCES:
                    continue
                if metric in seen_metrics:
                    continue   # already have one entry for this metric
                # Fix period label for IMF WEO data
                period = m.get("period", "")
                if "IMF" in period.upper() or "WEO" in period.upper() or "2031" in period:
                    m["period"] = "2026 (IMF WEO projection)"
                elif "2024" in period or "2025" in period:
                    # For repo_rate keep the date as-is (current rate); for forecasts relabel
                    if metric != "repo_rate":
                        m["period"] = "2026 (IMF WEO projection)"
                seen_metrics.add(metric)
                scraped_indicators.append(m)
        except Exception as ex:
            print(f"[sector-hub] macro_web_scraper error: {ex}", flush=True)

    # ── (D) Haiku narration from real numbers ──────────────────────────────
    corr_str = (
        f"- Sector median 1yr stock return (top-{corr.get('stocks_analysed',0)} stocks by mktcap): "
        f"{corr.get('sector_median_return_1yr','N/A')}%\n"
        f"- Best performer 1yr: {corr.get('sector_best_return_1yr','N/A')}%\n"
        f"- Worst performer 1yr: {corr.get('sector_worst_return_1yr','N/A')}%\n"
    ) if corr.get("sector_median_return_1yr") is not None else \
        "Sector stock performance data not yet computed."

    corr_details = macro_corr.get("correlations", {})
    corr_lines = []
    for lbl, cv in corr_details.items():
        r = cv.get("r")
        if r is not None:
            corr_lines.append(f"- {lbl}: r={r:.2f} ({cv.get('interpretation','')})")
    corr_market_str = "\n".join(corr_lines) if corr_lines else "Correlation data not yet available (yfinance fetch may be pending)."

    scraped_str = "\n".join(
        f"- {m['label']}: {m['value']} {m['unit']} ({m['period']}) [{m['source']}]"
        for m in scraped_indicators[:10]
    ) if scraped_indicators else "No scraped macro data available yet. Run macro_web_scraper.py."

    haiku_prompt = (
        f"You are a financial analyst. Here is REAL DATA about macro conditions for the '{db_sector}' sector.\n\n"
        f"SECTOR STOCK PERFORMANCE (from NSE price DB):\n{corr_str}\n\n"
        f"BENCHMARK CORRELATIONS (1-yr daily returns, from yfinance):\n{corr_market_str}\n\n"
        f"MACRO INDICATORS (scraped from RBI/IMF/World Bank/Budget):\n{scraped_str}\n\n"
        f"TASK: Write 4 plain-English bullet points for a retail investor.\n"
        f"- Bullet 1: What the stock performance + benchmark correlations say about this sector\n"
        f"- Bullet 2: Interest rate / monetary policy impact on this sector\n"
        f"- Bullet 3: Growth outlook (GDP/inflation) impact\n"
        f"- Bullet 4: Key risk or tailwind visible in the data\n\n"
        f"RULES: Use ONLY the numbers above. No external knowledge. No investment advice.\n"
        f"If a number is missing, say 'data not yet available'.\n"
        f"Format: **Bold label**: 1-2 sentence explanation."
    )

    narration = _haiku(haiku_prompt, max_tokens=500)

    result = {
        "sector":           db_sector,
        "stock_performance": corr,
        "macro_correlations": macro_corr,
        "macro_indicators": scraped_indicators,
        "narration":        narration or "Narration requires ANTHROPIC_API_KEY.",
        "data_sources": {
            "stock_perf":  "india_market.duckdb prices table (top stocks by market cap)",
            "correlations": "yfinance (^NSEI, ^INDIAVIX, BZ=F, USDINR=X) — cached 24h",
            "macro":       "macro_web_scraper.py (RBI / IMF / World Bank)",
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
                ) lf ON f.symbol = lf.symbol
                    AND f.year = lf.max_year - 1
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
                MAX(f.year)
            FROM latest_fin f
            JOIN companies c ON c.symbol = f.symbol AND c.sector = ?
            LEFT JOIN prev_fin p ON p.symbol = f.symbol
        """, [db_sector])

        # Total companies in sector (including those without complete financials)
        total_rows = qry("SELECT COUNT(*) FROM companies WHERE sector=?", [db_sector])
        total_companies = total_rows[0][0] if total_rows else None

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

        mkt_str = (
            f"- Sector median 1yr stock return: {corr.get('sector_median_return_1yr','N/A')}%\n"
            f"- Best stock 1yr: {corr.get('sector_best_return_1yr','N/A')}%   "
            f"Worst stock 1yr: {corr.get('sector_worst_return_1yr','N/A')}%\n"
            f"- Stocks analysed: top {corr.get('stocks_analysed',0)} by market cap"
        ) if corr.get("sector_median_return_1yr") is not None else \
            "Sector stock performance: not yet computed."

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
                "total_companies":   total_companies,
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
