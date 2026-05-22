#!/usr/bin/env python3
"""
in_guidance.py — Analyst consensus estimates ingestion for ERA India.

Source:
  • yfinance — analyst consensus EPS, revenue estimates, price targets
               (NSE stocks via {SYMBOL}.NS suffix)

Pipeline per company:
  1. Fetch yfinance estimates + price targets
  2. Normalise: revenue in ₹ Cr (÷1e7), EPS in ₹
  3. Store in in_guidance.duckdb (analyst_estimates + price_targets tables)

Usage:
  python3 in_guidance.py --build                 # all companies in india_market.duckdb
  python3 in_guidance.py --symbol HDFCBANK TCS   # specific companies
  python3 in_guidance.py --status                # show DB stats
  python3 in_guidance.py --refresh HDFCBANK TCS  # drop + re-fetch
  python3 in_guidance.py --estimates-only        # alias for --build (no EDGAR for India)
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import duckdb
import yfinance as yf
from dotenv import load_dotenv

load_dotenv()

log = logging.getLogger(__name__)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-7s  %(message)s",
    datefmt="%H:%M:%S",
)

# ── Config ─────────────────────────────────────────────────────────────────────
SCRIPT_DIR   = Path(__file__).parent
DB_PATH      = SCRIPT_DIR / "in_guidance.duckdb"

# Candidate paths for the main market DB (local fallbacks)
_LOCAL_DB_CANDIDATES = [
    SCRIPT_DIR / "india_market.duckdb",
    SCRIPT_DIR.parent / "india_market.duckdb",
]
MAIN_DB_PATH = next((p for p in _LOCAL_DB_CANDIDATES if p.exists()), _LOCAL_DB_CANDIDATES[0])

# yfinance rate limit — stay polite
YF_DELAY     = 0.5   # seconds between requests
YF_SUFFIX    = ".NS" # NSE tickers on yfinance

# Revenue conversion: yfinance returns INR in units; display in ₹ Cr
INR_TO_CR    = 1e7   # divide raw INR by 1e7 to get ₹ Cr


# ── DB ─────────────────────────────────────────────────────────────────────────
def get_db(read_only: bool = False) -> duckdb.DuckDBPyConnection:
    return duckdb.connect(str(DB_PATH), read_only=read_only)


def init_db() -> None:
    con = get_db()
    con.execute("""
        CREATE TABLE IF NOT EXISTS analyst_estimates (
            symbol        TEXT,
            metric        TEXT,
            period        TEXT,
            period_label  TEXT,
            avg_estimate  DOUBLE,
            low_estimate  DOUBLE,
            high_estimate DOUBLE,
            num_analysts  INTEGER,
            growth_pct    DOUBLE,
            fetched_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (symbol, metric, period)
        )
    """)
    con.execute("""
        CREATE TABLE IF NOT EXISTS price_targets (
            symbol        TEXT PRIMARY KEY,
            mean_target   DOUBLE,
            median_target DOUBLE,
            high_target   DOUBLE,
            low_target    DOUBLE,
            num_analysts  INTEGER,
            fetched_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    con.commit()
    con.close()
    log.info("DB ready → %s", DB_PATH)


# ── yfinance fetch ──────────────────────────────────────────────────────────────
def fetch_yfinance(symbol: str) -> dict:
    """
    Fetch analyst consensus EPS, revenue estimates and price targets via yfinance.
    Revenue normalised to ₹ Cr (÷1e7).
    """
    result: dict = {"eps": {}, "revenue": {}, "price_targets": None}
    yf_sym = symbol.upper() + YF_SUFFIX

    def _safe_float(v, default=0.0):
        """Convert to float, returning default for None/NaN/inf."""
        try:
            f = float(v) if v is not None else default
            return f if f == f and abs(f) != float('inf') else default
        except (TypeError, ValueError):
            return default

    def _safe_int(v, default=0):
        """Convert to int, returning default for None/NaN."""
        try:
            f = float(v) if v is not None else default
            return int(f) if f == f else default  # f != f → NaN
        except (TypeError, ValueError):
            return default

    try:
        tk = yf.Ticker(yf_sym)

        # ── EPS estimates ──────────────────────────────────────────────────────
        # yfinance ≥0.2.50 replaced the property with a method call.
        try:
            ee = tk.earnings_estimate
        except AttributeError:
            ee = tk.get_earnings_estimate()
        if ee is not None and not ee.empty:
            for period in ee.index:
                row = ee.loc[period]
                result["eps"][str(period)] = {
                    "period_label": str(period),
                    "avg":          _safe_float(row.get("avg")),
                    "low":          _safe_float(row.get("low")),
                    "high":         _safe_float(row.get("high")),
                    "analysts":     _safe_int(row.get("numberOfAnalysts")),
                    "growth_pct":   _safe_float(row.get("growth")) * 100,
                }

        # ── Revenue estimates (normalise to ₹ Cr) ─────────────────────────────
        # Same dual-API support for revenue_estimate / get_revenue_estimate()
        try:
            re_df = tk.revenue_estimate
        except AttributeError:
            re_df = tk.get_revenue_estimate()
        if re_df is not None and not re_df.empty:
            for period in re_df.index:
                row = re_df.loc[period]
                def _to_cr(v):
                    f = _safe_float(v)
                    return f / INR_TO_CR if f > 1e10 else f
                result["revenue"][str(period)] = {
                    "period_label": str(period),
                    "avg":          _to_cr(row.get("avg")),
                    "low":          _to_cr(row.get("low")),
                    "high":         _to_cr(row.get("high")),
                    "analysts":     _safe_int(row.get("numberOfAnalysts")),
                    "growth_pct":   _safe_float(row.get("growth")) * 100,
                }

        # ── Price targets ──────────────────────────────────────────────────────
        pt = tk.analyst_price_targets
        if pt and isinstance(pt, dict) and pt.get("mean"):
            result["price_targets"] = {
                "mean":    float(pt.get("mean",    0) or 0),
                "median":  float(pt.get("median",  0) or 0),
                "high":    float(pt.get("high",    0) or 0),
                "low":     float(pt.get("low",     0) or 0),
                "current": float(pt.get("current", 0) or 0),
            }

    except Exception as e:
        log.warning("[%s] yfinance error: %s", symbol, e)

    return result


# ── Financial Modeling Prep (FMP) fetch ────────────────────────────────────────
def fetch_fmp(symbol: str) -> dict:
    """
    Fetch analyst estimates from Financial Modeling Prep (FMP).
    Requires FMP_API_KEY env var (free tier: 250 calls/day at financialmodelingprep.com).

    FMP uses {SYMBOL}.NS for Indian NSE stocks.
    Revenue is in INR units — normalised to ₹ Cr (÷1e7).

    Returns same shape as fetch_yfinance().
    """
    import os, requests as _req

    api_key = os.getenv("FMP_API_KEY", "").strip()
    if not api_key:
        return {"eps": {}, "revenue": {}, "price_targets": None}

    result: dict = {"eps": {}, "revenue": {}, "price_targets": None}
    fmp_sym = symbol.upper() + ".NS"
    base    = "https://financialmodelingprep.com/api/v3"

    # ── Analyst estimates (annual) ─────────────────────────────────────────────
    try:
        resp = _req.get(
            f"{base}/analyst-estimates/{fmp_sym}",
            params={"apikey": api_key, "period": "annual", "limit": 4},
            timeout=10,
        )
        if resp.status_code == 200:
            rows = resp.json()
            # FMP returns newest-first; we want current FY (index 0) and next FY (index 1)
            # but only if the date is in the current or next calendar year
            from datetime import date
            cur_year = date.today().year
            for i, row in enumerate(rows[:4]):
                est_date = str(row.get("date", ""))
                est_year = int(est_date[:4]) if est_date else 0
                if est_year < cur_year:
                    continue  # skip past estimates
                period_key = "0y" if est_year == cur_year else "+1y"

                def _cr(v):
                    f = float(v or 0)
                    return f / INR_TO_CR if f > 1e10 else f

                # EPS
                avg_eps = float(row.get("estimatedEpsAvg") or 0)
                if avg_eps:
                    result["eps"][period_key] = {
                        "period_label": period_key,
                        "avg":   avg_eps,
                        "low":   float(row.get("estimatedEpsLow")  or 0),
                        "high":  float(row.get("estimatedEpsHigh") or 0),
                        "analysts":   int(row.get("numberAnalystEstimatedEps") or 0),
                        "growth_pct": float(row.get("estimatedEpsGrowth") or 0) * 100,
                    }

                # Revenue
                avg_rev = _cr(row.get("estimatedRevenueAvg"))
                if avg_rev:
                    result["revenue"][period_key] = {
                        "period_label": period_key,
                        "avg":   avg_rev,
                        "low":   _cr(row.get("estimatedRevenueLow")),
                        "high":  _cr(row.get("estimatedRevenueHigh")),
                        "analysts":   int(row.get("numberAnalystEstimatedRevenue") or 0),
                        "growth_pct": float(row.get("estimatedRevenueGrowth") or 0) * 100,
                    }

    except Exception as e:
        log.warning("[%s] FMP estimates error: %s", symbol, e)

    # ── Price targets ──────────────────────────────────────────────────────────
    try:
        resp = _req.get(
            f"{base}/price-target-consensus/{fmp_sym}",
            params={"apikey": api_key},
            timeout=10,
        )
        if resp.status_code == 200:
            data = resp.json()
            if isinstance(data, list) and data:
                data = data[0]
            if isinstance(data, dict) and data.get("targetConsensus"):
                result["price_targets"] = {
                    "mean":    float(data.get("targetConsensus") or 0),
                    "median":  float(data.get("targetMedian")    or 0),
                    "high":    float(data.get("targetHigh")      or 0),
                    "low":     float(data.get("targetLow")       or 0),
                    "current": 0.0,
                }
    except Exception as e:
        log.warning("[%s] FMP price-target error: %s", symbol, e)

    log.info("[%s] FMP: eps=%d periods, rev=%d periods, PT=%s",
             symbol, len(result["eps"]), len(result["revenue"]),
             "yes" if result["price_targets"] else "no")
    return result


# ── Combined fetch (yfinance + FMP fallback) ────────────────────────────────────
def fetch_analyst_estimates(symbol: str) -> dict:
    """
    Try yfinance first. If annual EPS/revenue estimates are missing,
    supplement with FMP data. FMP requires FMP_API_KEY env var.
    """
    yf  = fetch_yfinance(symbol)
    has_annual_eps = any(k in ("0y", "+1y") for k in yf["eps"])
    has_annual_rev = any(k in ("0y", "+1y") for k in yf["revenue"])

    if has_annual_eps and has_annual_rev:
        # yfinance has everything — use it as-is
        return yf

    log.info("[%s] yfinance missing annual estimates — trying FMP fallback", symbol)
    fmp = fetch_fmp(symbol)

    # Merge: prefer yfinance where it has data, fill gaps from FMP
    merged = {
        "eps":           {**fmp["eps"],     **yf["eps"]},
        "revenue":       {**fmp["revenue"], **yf["revenue"]},
        "price_targets": yf["price_targets"] or fmp["price_targets"],
    }
    return merged


def save_estimates(symbol: str, est: dict, con: duckdb.DuckDBPyConnection) -> None:
    now = datetime.now(timezone.utc)

    for metric, key_map in [("eps", "avg"), ("revenue", "avg")]:
        for period, d in est.get(metric, {}).items():
            # For revenue the dict key is "avg" (already in ₹ Cr)
            avg = d.get("avg", 0)
            low = d.get("low", 0)
            high = d.get("high", 0)
            con.execute("""
                INSERT OR REPLACE INTO analyst_estimates
                    (symbol, metric, period, period_label, avg_estimate,
                     low_estimate, high_estimate, num_analysts, growth_pct, fetched_at)
                VALUES (?,?,?,?,?,?,?,?,?,?)
            """, [
                symbol, metric, period, d["period_label"],
                avg, low, high, d["analysts"], d["growth_pct"], now,
            ])

    pt = est.get("price_targets")
    if pt and pt.get("mean"):
        con.execute("""
            INSERT OR REPLACE INTO price_targets
                (symbol, mean_target, median_target, high_target, low_target, fetched_at)
            VALUES (?,?,?,?,?,?)
        """, [symbol, pt["mean"], pt["median"], pt["high"], pt["low"], now])

    con.commit()


# ── Per-company ingestion ───────────────────────────────────────────────────────
def ingest_company(symbol: str) -> dict:
    symbol = symbol.upper()
    stats  = {"symbol": symbol, "estimates": False, "price_target": False, "error": None}
    con    = get_db()

    try:
        est = fetch_analyst_estimates(symbol)

        if est["eps"] or est["revenue"]:
            save_estimates(symbol, est, con)
            stats["estimates"] = True
            stats["price_target"] = bool(est.get("price_targets"))
            log.info("[%s] ✓ %d EPS periods, %d Rev periods, PT=%s",
                     symbol,
                     len(est["eps"]), len(est["revenue"]),
                     "yes" if est["price_targets"] else "no")
        else:
            log.warning("[%s] no analyst estimates from yfinance", symbol)

    except Exception as e:
        log.exception("[%s] ingestion error: %s", symbol, e)
        stats["error"] = str(e)
    finally:
        con.close()

    return stats


def refresh_company(symbol: str) -> None:
    con = get_db()
    con.execute("DELETE FROM analyst_estimates WHERE symbol = ?", [symbol.upper()])
    con.execute("DELETE FROM price_targets     WHERE symbol = ?", [symbol.upper()])
    con.commit()
    con.close()
    log.info("[%s] existing data cleared", symbol.upper())


# ── Company list ────────────────────────────────────────────────────────────────
def get_all_symbols() -> list[str]:
    """
    Load full company list from:
      1. Local india_market.duckdb (if found next to this script or one level up)
      2. MotherDuck (if MOTHERDUCK_TOKEN env var is set)
    """
    import os

    # ── Local file ─────────────────────────────────────────────────────────────
    if MAIN_DB_PATH.exists():
        con = duckdb.connect(str(MAIN_DB_PATH), read_only=True)
        try:
            return [r[0] for r in con.execute(
                "SELECT symbol FROM companies ORDER BY symbol"
            ).fetchall()]
        finally:
            con.close()

    # ── MotherDuck fallback ────────────────────────────────────────────────────
    md_token = os.getenv("MOTHERDUCK_TOKEN", "").strip()
    md_db    = os.getenv("MOTHERDUCK_DB", "india_market_updated_07052026").strip()
    if md_token:
        log.info("Local DB not found — connecting to MotherDuck (%s)", md_db)
        try:
            con = duckdb.connect(f"md:{md_db}")
            rows = [r[0] for r in con.execute(
                "SELECT symbol FROM companies ORDER BY symbol"
            ).fetchall()]
            con.close()
            return rows
        except Exception as e:
            log.error("MotherDuck connection failed: %s", e)
            return []

    log.error(
        "No company DB found. Tried: %s\n"
        "Set MOTHERDUCK_TOKEN env var or place india_market.duckdb next to this script.",
        MAIN_DB_PATH,
    )
    return []


# ── CLI helpers ─────────────────────────────────────────────────────────────────
def cmd_status() -> None:
    if not DB_PATH.exists():
        print("in_guidance.duckdb not found — run --build first.")
        return
    con = get_db(read_only=True)
    try:
        est_syms = con.execute(
            "SELECT COUNT(DISTINCT symbol) FROM analyst_estimates"
        ).fetchone()[0]
        est_rows = con.execute(
            "SELECT COUNT(*) FROM analyst_estimates"
        ).fetchone()[0]
        pt_count = con.execute(
            "SELECT COUNT(*) FROM price_targets"
        ).fetchone()[0]
        print(f"\n{'─'*44}")
        print(f"  ERA India Guidance DB — {DB_PATH.name}")
        print(f"{'─'*44}")
        print(f"  Analyst estimates   : {est_rows:,} rows  ({est_syms} companies)")
        print(f"  Price targets       : {pt_count} companies")
        print(f"{'─'*44}\n")
    finally:
        con.close()


def cmd_build(symbols: list[str], do_refresh: bool = False) -> None:
    total  = len(symbols)
    ok = failed = 0
    log.info("Starting ingestion for %d companies…", total)

    for i, sym in enumerate(symbols, 1):
        log.info("─── [%d/%d] %s ───", i, total, sym)
        if do_refresh:
            refresh_company(sym)
        stats = ingest_company(sym)
        if stats["error"] and not stats["estimates"]:
            failed += 1
        else:
            ok += 1
        time.sleep(YF_DELAY)

    log.info("Done. ✓ %d   ✗ %d", ok, failed)


def main() -> None:
    ap = argparse.ArgumentParser(description="ERA India Guidance Ingestion")
    ap.add_argument("--build",          action="store_true",
                    help="Ingest all companies from india_market.duckdb")
    ap.add_argument("--symbol", "-s",   nargs="+",
                    help="Ingest specific NSE symbols")
    ap.add_argument("--refresh",        nargs="+",
                    help="Drop + re-ingest specific symbols")
    ap.add_argument("--status",         action="store_true",
                    help="Print DB stats")
    ap.add_argument("--estimates-only", action="store_true",
                    help="Alias for --build (no EDGAR for India)")
    args = ap.parse_args()

    init_db()

    if args.status:
        cmd_status()
        return

    if args.refresh:
        cmd_build(args.refresh, do_refresh=True)
        return

    if args.symbol:
        cmd_build(args.symbol)
        return

    if args.build or args.estimates_only:
        syms = get_all_symbols()
        if not syms:
            log.error("No symbols found — check MAIN_DB_PATH: %s", MAIN_DB_PATH)
            sys.exit(1)
        cmd_build(syms)
        return

    ap.print_help()


if __name__ == "__main__":
    main()
