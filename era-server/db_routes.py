"""
DuckDB API routes — ported from Desktop/ERA/stock_server.py.

Mounts onto FastAPI main app via:
    from db_routes import router as db_router
    app.include_router(db_router)

Routes:
  GET  /api/symbols                — all NSE symbols (company list)
  GET  /api/stock/{ticker}         — full OHLCV + financials
  GET  /api/portfolio/holdings     — Zerodha holdings enriched with DB sector/name
  GET  /api/portfolio/analysis     — deep portfolio analytics
  GET  /explore                    — read-only SQL explorer UI
  POST /api/explore/query          — execute a SELECT query
"""

import os
import math
import time
import datetime
from fractions import Fraction

try:
    import yfinance as _yf
    import pandas as _pd
    _YF_OK = True
except ImportError:
    _YF_OK = False

from fastapi import APIRouter
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel

from db_connection import qry, sf, cache_get, cache_set, db_available, get_sector
from data_sources.zerodha import get_holdings


class ExploreQuery(BaseModel):
    sql: str = ""

router = APIRouter()


# ── Guard — routes quietly 503 when DB not available ─────────────────────────
def _no_db():
    return JSONResponse(
        status_code=503,
        content={"error": "india_market.duckdb not found. "
                          "Set LOCAL_DB_PATH in era-server/.env"}
    )


# ══════════════════════════════════════════════════════════════════════════════
#  SYMBOLS
# ══════════════════════════════════════════════════════════════════════════════
_CC_SYMBOLS = {"Cache-Control": "public, max-age=86400"}   # 24h — symbol list rarely changes
_CC_STOCK   = {"Cache-Control": "public, max-age=3600"}    # 1h — matches server-side TTL


@router.get("/api/symbols")
def symbols():
    if not db_available():
        return _no_db()
    cached = cache_get("__symbols__")
    if cached:
        return JSONResponse(content=cached, headers=_CC_SYMBOLS)
    rows   = qry("SELECT symbol, company_name FROM companies ORDER BY symbol")
    result = [{"symbol": r[0], "name": r[1] or r[0]} for r in rows]
    cache_set("__symbols__", result, ttl=86400)
    return JSONResponse(content=result, headers=_CC_SYMBOLS)


# ══════════════════════════════════════════════════════════════════════════════
#  MACRO DATA
# ══════════════════════════════════════════════════════════════════════════════
@router.get("/api/macro")
def macro_data(metrics: str = "", from_date: str = "", to_date: str = ""):
    """
    Return macro_data time series for the Macro Explorer chart.
    ?metrics=nifty50,bse_sensex,india_repo_rate_pct (comma-separated, max 10)
    ?from_date=YYYY-MM-DD  (default: 5 years ago)
    ?to_date=YYYY-MM-DD    (default: today)
    """
    if not db_available():
        return _no_db()
    if not metrics.strip():
        return JSONResponse({"error": "metrics param required"}, status_code=400)

    requested = [m.strip() for m in metrics.split(",") if m.strip()]
    if len(requested) > 10:
        return JSONResponse({"error": "max 10 metrics at once"}, status_code=400)

    today    = datetime.date.today()
    fd = from_date or str(today - datetime.timedelta(days=5 * 365))
    td = to_date   or str(today)

    # Check table exists
    try:
        qry("SELECT 1 FROM macro_data LIMIT 1")
    except Exception:
        return JSONResponse(
            {"error": "macro_data table not found — run build_macro_data.py first"},
            status_code=404
        )

    result, units, missing = {}, {}, []
    for metric in requested:
        try:
            rows = qry(
                "SELECT date, value, unit FROM macro_data "
                "WHERE metric = ? AND date >= ? AND date <= ? ORDER BY date",
                [metric, fd, td]
            )
            if not rows:
                missing.append(metric)
                continue
            result[metric] = [{"date": str(r[0]), "value": float(r[1])} for r in rows]
            units[metric]  = rows[0][2]
        except Exception as e:
            missing.append(metric)

    return {"metrics": result, "units": units, "missing": missing}


@router.get("/api/macro/available")
def macro_available():
    """List all metrics in macro_data with row counts and date ranges."""
    if not db_available():
        return _no_db()
    try:
        rows = qry(
            "SELECT metric, unit, frequency, COUNT(*) as n, MIN(date), MAX(date) "
            "FROM macro_data GROUP BY metric, unit, frequency ORDER BY frequency, metric"
        )
        return [{"metric": r[0], "unit": r[1], "frequency": r[2],
                 "rows": r[3], "from": str(r[4]), "to": str(r[5])} for r in rows]
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=404)


@router.get("/api/indices/summary")
def indices_summary():
    """Latest value + day % change for the headline indices (sidebar strip).
    Nifty 50 / Sensex / India VIX from macro_data; Bank Nifty from index_prices."""
    if not db_available():
        return _no_db()

    def _last_two_macro(metric):
        try:
            rows = qry("SELECT value FROM macro_data WHERE metric=? ORDER BY date DESC LIMIT 2", [metric])
            return [float(r[0]) for r in rows if r[0] is not None]
        except Exception:
            return []

    def _last_two_index(sym):
        try:
            rows = qry("SELECT close FROM index_prices WHERE index_symbol=? ORDER BY date DESC LIMIT 2", [sym])
            return [float(r[0]) for r in rows if r[0] is not None]
        except Exception:
            return []

    specs = [
        ("NIFTY50",   "Nifty 50",   _last_two_macro, "nifty50"),
        ("SENSEX",    "Sensex",     _last_two_macro, "bse_sensex"),
        ("BANKNIFTY", "Bank Nifty", _last_two_index, "BANKNIFTY"),
        ("INDIAVIX",  "India VIX",  _last_two_macro, "india_vix"),
    ]
    out = []
    for code, name, fn, key in specs:
        vals = fn(key)
        if not vals:
            continue
        latest = vals[0]
        prev   = vals[1] if len(vals) > 1 else None
        change_pct = round((latest - prev) / prev * 100, 2) if (prev not in (None, 0)) else None
        out.append({"symbol": code, "name": name, "value": round(latest, 2), "change_pct": change_pct})
    return JSONResponse(out, headers={"Cache-Control": "public, max-age=300"})


@router.get("/api/macro/scenario")
def macro_scenario(target: str, conditions: str = "", from_date: str = "2007-01-01", to_date: str = ""):
    """
    Scenario analysis: classify months into High/Mid/Low terciles per metric,
    filter months where ALL conditions are met, compute target monthly returns.
    conditions = "metric:high,metric:low,metric:mid"  (up to 4)
    """
    if not _YF_OK:
        return JSONResponse({"error": "pandas not available"}, status_code=500)
    if not db_available():
        return _no_db()

    td = to_date or str(datetime.date.today())

    # Parse conditions
    cond_list = []
    for item in (conditions or "").split(","):
        item = item.strip()
        if ":" not in item:
            continue
        met, lvl = item.split(":", 1)
        met, lvl = met.strip(), lvl.strip().lower()
        if lvl in ("high", "low", "mid"):
            cond_list.append((met, lvl))

    if not target:
        return JSONResponse({"error": "target metric required"}, status_code=400)

    all_metrics = list(set([target] + [c[0] for c in cond_list]))
    placeholders = ",".join("?" * len(all_metrics))

    try:
        rows = qry(
            f"SELECT date, metric, value FROM macro_data "
            f"WHERE metric IN ({placeholders}) AND date >= ? AND date <= ? ORDER BY date",
            all_metrics + [from_date, td]
        )
        if not rows:
            return JSONResponse({"error": "no data found"}, status_code=404)

        df = _pd.DataFrame(rows, columns=["date", "metric", "value"])
        df["date"]  = _pd.to_datetime(df["date"])
        df["value"] = _pd.to_numeric(df["value"], errors="coerce")

        wide   = df.pivot_table(index="date", columns="metric", values="value", aggfunc="last")
        wide_m = wide.resample("ME").last().ffill(limit=12)

        if target not in wide_m.columns:
            return JSONResponse({"error": f"target '{target}' not in data"}, status_code=404)

        # Monthly % change in target
        target_vals    = wide_m[target]
        target_returns = target_vals.pct_change() * 100

        # Build condition mask — classify using full-period terciles
        mask       = _pd.Series(True, index=wide_m.index)
        cond_descs = []
        for met, lvl in cond_list:
            if met not in wide_m.columns:
                continue
            col  = wide_m[met].ffill()
            p33  = float(col.quantile(0.33))
            p67  = float(col.quantile(0.67))
            if lvl == "high":
                mask &= col > p67
            elif lvl == "low":
                mask &= col < p33
            else:  # mid
                mask &= (col >= p33) & (col <= p67)
            cond_descs.append({"metric": met, "level": lvl,
                               "p33": round(p33, 2), "p67": round(p67, 2)})

        valid     = target_returns.notna()
        match_all = mask & valid

        def _safe(series):
            return float(series.mean()) if len(series) and not series.empty else None
        def _pos(series):
            return float((series > 0).mean() * 100) if len(series) and not series.empty else None

        all_ret   = target_returns[valid]
        match_ret = target_returns[match_all]

        avg_all   = _safe(all_ret)
        avg_match = _safe(match_ret)

        timeline = []
        for dt in target_returns.index:
            r = target_returns.get(dt)
            if _pd.isna(r):
                continue
            timeline.append({
                "date":    dt.strftime("%Y-%m-%d"),
                "return":  round(float(r), 2),
                "matches": bool(mask.get(dt, False)),
            })

        return {
            "target":     target,
            "conditions": cond_descs,
            "stats": {
                "n_total":               int(valid.sum()),
                "n_matching":            int(match_all.sum()),
                "pct_matching":          round(float(match_all.sum() / valid.sum() * 100), 1) if valid.sum() else 0,
                "avg_return_all":        round(avg_all,   2) if avg_all   is not None else None,
                "avg_return_matching":   round(avg_match, 2) if avg_match is not None else None,
                "annualized_all":        round(avg_all   * 12, 1) if avg_all   is not None else None,
                "annualized_matching":   round(avg_match * 12, 1) if avg_match is not None else None,
                "pct_positive_all":      round(_pos(all_ret),   1) if _pos(all_ret)   is not None else None,
                "pct_positive_matching": round(_pos(match_ret), 1) if _pos(match_ret) is not None else None,
            },
            "timeline":  timeline,
            "from_date": from_date,
            "to_date":   td,
        }

    except Exception as e:
        import traceback; traceback.print_exc()
        return JSONResponse({"error": str(e)}, status_code=500)


@router.get("/api/macro/correlation")
def macro_correlation(from_date: str = "2007-01-01", to_date: str = ""):
    """
    Return pairwise Pearson correlation matrix for all macro metrics.
    Resamples everything to month-end, forward-fills gaps (max 12 months),
    then computes pairwise correlations requiring ≥24 overlapping observations.
    """
    if not db_available():
        return _no_db()
    if not _YF_OK:
        return JSONResponse({"error": "pandas not available"}, status_code=500)

    td = to_date or str(datetime.date.today())
    try:
        rows = qry(
            "SELECT date, metric, value FROM macro_data "
            "WHERE date >= ? AND date <= ? ORDER BY date",
            [from_date, td]
        )
        if not rows:
            return JSONResponse({"error": "no data in range"}, status_code=404)

        df = _pd.DataFrame(rows, columns=["date", "metric", "value"])
        df["date"]  = _pd.to_datetime(df["date"])
        df["value"] = _pd.to_numeric(df["value"], errors="coerce")

        wide = df.pivot_table(index="date", columns="metric",
                              values="value", aggfunc="last")

        # Resample to month-end; forward-fill daily/monthly gaps up to 12 months
        wide_m = wide.resample("ME").last().ffill(limit=12)

        # Drop columns with < 50 % coverage in the window
        thresh = int(len(wide_m) * 0.50)
        wide_m = wide_m.dropna(axis=1, thresh=thresh)

        corr = wide_m.corr(method="pearson", min_periods=24)

        labels  = list(corr.columns)
        matrix  = [[None if _pd.isna(v) else round(float(v), 3)
                     for v in row]
                    for row in corr.values]

        return {"labels": labels, "matrix": matrix,
                "from": from_date, "to": td,
                "n_months": len(wide_m)}

    except Exception as e:
        import traceback; traceback.print_exc()
        return JSONResponse({"error": str(e)}, status_code=500)


@router.get("/api/macro/surprise")
def macro_surprise(target: str, from_date: str = "2007-01-01", to_date: str = ""):
    """
    Auto-discover which metric×level combinations best predict target going up/down.
    For every metric × level (H/M/L), compute average monthly return of target
    during those months vs baseline. Rank by deviation and return top 3 bull
    and top 3 bear conditions.
    """
    if not _YF_OK:
        return JSONResponse({"error": "pandas not available"}, status_code=500)
    if not db_available():
        return _no_db()

    td = to_date or str(datetime.date.today())

    try:
        rows = qry(
            "SELECT date, metric, value FROM macro_data "
            "WHERE date >= ? AND date <= ? ORDER BY date",
            [from_date, td]
        )
        if not rows:
            return JSONResponse({"error": "no macro data found"}, status_code=404)

        df = _pd.DataFrame(rows, columns=["date", "metric", "value"])
        df["date"]  = _pd.to_datetime(df["date"])
        df["value"] = _pd.to_numeric(df["value"], errors="coerce")

        wide   = df.pivot_table(index="date", columns="metric", values="value", aggfunc="last")
        wide_m = wide.resample("ME").last().ffill(limit=12)

        if target not in wide_m.columns:
            return JSONResponse({"error": f"target '{target}' not in data"}, status_code=404)

        # Monthly % change in target
        target_returns = wide_m[target].pct_change() * 100
        valid          = target_returns.notna()
        baseline_avg   = float(target_returns[valid].mean())

        results = []
        other_metrics = [c for c in wide_m.columns if c != target]

        for met in other_metrics:
            col = wide_m[met].ffill()
            if col.notna().sum() < 24:
                continue
            p33 = float(col.quantile(0.33))
            p67 = float(col.quantile(0.67))
            thresholds = {"p33": round(p33, 3), "p67": round(p67, 3)}

            for lvl in ("high", "mid", "low"):
                if lvl == "high":
                    mask = col > p67
                elif lvl == "low":
                    mask = col < p33
                else:
                    mask = (col >= p33) & (col <= p67)

                match_idx = mask & valid
                n = int(match_idx.sum())
                if n < 6:   # need at least 6 months to be meaningful
                    continue

                avg_r = float(target_returns[match_idx].mean())
                delta = avg_r - baseline_avg
                pct_pos = float((target_returns[match_idx] > 0).mean() * 100)

                results.append({
                    "metric":        met,
                    "level":         lvl,
                    "n_months":      n,
                    "avg_return":    round(avg_r, 3),
                    "baseline_avg":  round(baseline_avg, 3),
                    "delta":         round(delta, 3),
                    "pct_positive":  round(pct_pos, 1),
                    "thresholds":    thresholds,
                })

        if not results:
            return JSONResponse({"error": "not enough data to compute surprise"}, status_code=404)

        results.sort(key=lambda x: x["delta"], reverse=True)
        bull_top = results[:3]
        bear_top = list(reversed(results))[:3]

        return {
            "target":       target,
            "baseline_avg": round(baseline_avg, 3),
            "n_months":     int(valid.sum()),
            "bull":         bull_top,
            "bear":         bear_top,
        }

    except Exception as e:
        import traceback; traceback.print_exc()
        return JSONResponse({"error": str(e)}, status_code=500)


# ══════════════════════════════════════════════════════════════════════════════
#  STOCK DATA
# ══════════════════════════════════════════════════════════════════════════════
@router.get("/api/stock/{ticker}")
def stock(ticker: str):
    if not db_available():
        return _no_db()

    sym    = ticker.upper().strip().replace(".NS", "").replace(".BO", "")
    cached = cache_get(sym)
    if cached:
        return JSONResponse(content=cached, headers=_CC_STOCK)

    try:
        try:
            co_rows = qry("SELECT company_name, sector, industry, cap_category, exchange FROM companies WHERE symbol=?", [sym])
            _has_extra = True
        except Exception:
            co_rows = qry("SELECT company_name, sector, industry FROM companies WHERE symbol=?", [sym])
            _has_extra = False
        if co_rows:
            company_name = co_rows[0][0] or sym
            sector       = co_rows[0][1]
            industry     = co_rows[0][2]
            cap_category = co_rows[0][3] if _has_extra else None
            exchange     = (co_rows[0][4] or "NSE") if _has_extra else "NSE"
        else:
            price_check = qry("SELECT COUNT(*) FROM prices WHERE symbol=?", [sym])
            if not price_check or price_check[0][0] == 0:
                return {"success": False,
                        "error": f"'{sym}' not found. Check the ticker symbol."}
            company_name = sym
            sector = industry = cap_category = None
            exchange = "NSE"

        price_rows = qry("""
            SELECT date, open, high, low, close, volume
            FROM   prices WHERE symbol = ?
            ORDER  BY date
        """, [sym])

        if not price_rows:
            return {"success": False, "error": f"No price data found for {sym}."}

        dates   = [str(r[0])  for r in price_rows]
        opens   = [sf(r[1])   for r in price_rows]
        highs   = [sf(r[2])   for r in price_rows]
        lows    = [sf(r[3])   for r in price_rows]
        closes  = [sf(r[4])   for r in price_rows]
        volumes = [int(r[5]) if r[5] else None for r in price_rows]

        fin_rows = qry("""
            SELECT year, eps, revenue, net_profit, ebitda,
                   equity, shares_outstanding, book_value_per_share,
                   debt, cash_equivalents
            FROM   financials
            WHERE  symbol  = ?
              AND  period  = 'annual'
              AND  quarter = 0
            ORDER  BY year
        """, [sym])

        annual_data = []
        for r in fin_rows:
            yr, eps, rev, pat, ebitda, equity, shares, bvps, debt, cash = r
            if yr is None:
                continue
            annual_data.append({
                "year":                int(yr),
                "eps":                 sf(eps),
                "revenue":             sf(rev),
                "net_profit":          sf(pat),
                "ebitda":              sf(ebitda),
                "equity":              sf(equity),
                "shares_outstanding":  sf(shares),
                "book_value_per_share": sf(bvps),
                "debt":                sf(debt),
                "cash_equivalents":    sf(cash),
                "fy_date":             f"{yr}-03-31",
            })

        earnings = [
            {"date": a["fy_date"], "eps": a["eps"]}
            for a in annual_data if a["eps"] is not None
        ]

        # ── Adjusted close prices from yfinance (for P/E computation) ──────────
        # Raw Bhavcopy prices are unadjusted: bonus/splits show as sudden drops.
        # Screener.in EPS is already on current-share-count basis (post-bonus).
        # Using auto_adjust=True gives prices consistent with reported EPS,
        # so historical P/E values are meaningful rather than inflated.
        adjclose = None
        if _YF_OK:
            import concurrent.futures as _cf

            def _fetch_adjclose():
                df = _yf.download(
                    f"{sym}.NS", period="max",
                    auto_adjust=True, progress=False, threads=False
                )
                return df

            try:
                with _cf.ThreadPoolExecutor(max_workers=1) as _ex:
                    _fut = _ex.submit(_fetch_adjclose)
                    try:
                        yf_df = _fut.result(timeout=20)   # hard 20 s cap
                    except _cf.TimeoutError:
                        print(f"[adjclose] yfinance timeout for {sym} — skipping")
                        yf_df = None

                if yf_df is not None and not yf_df.empty:
                    # Flatten MultiIndex columns if present
                    if isinstance(yf_df.columns, _pd.MultiIndex):
                        yf_df.columns = yf_df.columns.get_level_values(0)
                    close_col = "Close" if "Close" in yf_df.columns else yf_df.columns[3]
                    adj_map = {}
                    for dt, val in yf_df[close_col].items():
                        if not (_pd.isna(val) or val != val):
                            adj_map[dt.strftime("%Y-%m-%d")] = round(float(val), 2)
                    # Align with our DB dates; forward-fill gaps so every date
                    # has an adjusted price rather than falling back to raw close.
                    raw = [adj_map.get(d) for d in dates]
                    filled, last = [], None
                    for v in raw:
                        if v is not None:
                            last = v
                        filled.append(last)   # None only for leading dates before yfinance starts
                    adjclose = filled
            except Exception as _e:
                print(f"[adjclose] yfinance fetch failed for {sym}: {_e}")

        # ── Splits / bonus issues from DB (for chart markers) ─────────────────
        split_rows = qry("""
            SELECT CAST(date AS TEXT), value, remarks
            FROM   corporate_actions
            WHERE  symbol      = ?
              AND  action_type IN ('split', 'bonus')
              AND  value       > 0
            ORDER  BY date
        """, [sym])

        def _ca_meta(remarks, value):
            """Readable (type, label) for a corporate action, e.g. '1:1 bonus' / '5:1 split'.
            Prefer an explicit 'a:b bonus/split' in the remarks; otherwise derive a ratio
            from the numeric adjustment factor (value = new shares per old share). The
            feed records both bonuses and splits as a bare factor and can't always tell
            them apart, so we infer: factor of exactly 2 → 1:1 bonus (the common large-cap
            case), other integers → n:1 split, fractional → a:b split."""
            r = (remarks or "").strip()
            low = r.lower()
            token = ""
            for w in r.replace(",", " ").split():
                parts = w.split(":")
                if len(parts) == 2 and all(p.isdigit() for p in parts):
                    token = w; break
            is_bonus = "bonus" in low
            is_split = ("split" in low) and not is_bonus
            # 1) descriptive remark carrying an explicit ratio → trust it verbatim
            if token and (is_bonus or is_split):
                word = "bonus" if is_bonus else "split"
                return word, f"{token} {word}"
            # 2) derive a ratio from the numeric factor
            try:
                f = float(value)
            except (TypeError, ValueError):
                f = 0.0
            if f and f > 0 and abs(f - 1.0) > 1e-6:
                if abs(f - round(f)) < 1e-6:                       # whole-number factor
                    n = int(round(f))
                    return ("bonus", "1:1 bonus") if n == 2 else ("split", f"{n}:1 split")
                frac = Fraction(f).limit_denominator(20)
                return "split", f"{frac.numerator}:{frac.denominator} split"
            # 3) fall back to the remark's hint
            return ("bonus", "Bonus") if is_bonus else ("split", "Split")

        splits = []
        for r in split_rows:
            _t, _l = _ca_meta(r[2], r[1])
            splits.append({"date": r[0], "ratio": r[1], "remarks": r[2], "type": _t, "label": _l})

        # If yfinance adjclose failed, fall back to DB-split back-adjustment
        if adjclose is None and splits:
            adjclose = closes[:]
            factor = 1.0
            si = len(splits) - 1
            for i in range(len(dates) - 1, -1, -1):
                while si >= 0 and splits[si]["date"] > dates[i]:
                    factor *= splits[si]["ratio"]
                    si -= 1
                if factor != 1.0 and closes[i] is not None:
                    adjclose[i] = round(closes[i] / factor, 2)

        # ── Shareholding pattern (latest 8 quarters) ──────────────────────────
        sh_rows = qry("""
            SELECT CAST(quarter_end AS TEXT), promoter_pct, fii_pct, dii_pct, public_pct
            FROM   shareholding
            WHERE  symbol = ?
            ORDER  BY quarter_end DESC
            LIMIT  8
        """, [sym])
        shareholding = [
            {
                "quarter_end":  r[0],
                "promoter_pct": sf(r[1]),
                "fii_pct":      sf(r[2]),
                "dii_pct":      sf(r[3]),
                "public_pct":   sf(r[4]),
            }
            for r in sh_rows
        ]
        shareholding.reverse()   # oldest → newest for charting

        # ── Trailing-12-month dividend yield ──────────────────────────────────
        # corporate_actions stores per-share dividend amounts (₹) as action_type
        # 'dividend'. Sum the last 12 months and divide by the current price.
        dividend_yield = None
        ttm_dividend   = None
        if closes and closes[-1]:
            div_rows = qry("""
                SELECT COALESCE(SUM(value), 0)
                FROM   corporate_actions
                WHERE  symbol      = ?
                  AND  action_type = 'dividend'
                  AND  value       > 0
                  AND  date >= (CURRENT_DATE - INTERVAL 365 DAY)
            """, [sym])
            if div_rows and div_rows[0][0]:
                ttm_dividend = round(float(div_rows[0][0]), 2)
                cur = closes[-1]
                if cur and cur > 0:
                    dividend_yield = round((ttm_dividend / cur) * 100, 2)

        # ── Blended beta — reuse DCF's company_betas (50% Blume OLS + 50% Damodaran) ──
        beta_val = None
        try:
            _b = qry("SELECT blended_beta FROM company_betas WHERE symbol = ? AND blended_beta IS NOT NULL", [sym])
            if _b and _b[0][0] is not None:
                beta_val = round(float(_b[0][0]), 2)
        except Exception:
            beta_val = None

        result = {
            "success":      True,
            "symbol":       sym,
            "company_name": company_name,
            "sector":       sector,
            "industry":     industry,
            "cap_category": cap_category,   # Large / Mid / Small / Micro (AMFI); None if uncategorized
            "exchange":     exchange,
            "source":       "NSE Bhavcopy + Screener.in",
            "dates":        dates,
            "open":         opens,
            "high":         highs,
            "low":          lows,
            "close":        closes,
            "adjclose":     adjclose,   # split/bonus-adjusted; None if unavailable
            "splits":       splits,     # [{date, ratio, remarks, type, label}] for chart markers
            "volume":       volumes,
            "earnings":     earnings,
            "annual_data":  annual_data,
            "shareholding": shareholding,      # [{quarter_end, promoter/fii/dii/public_pct}]
            "dividend_yield":  dividend_yield, # trailing-12m %, None if non-paying
            "ttm_dividend":    ttm_dividend,   # ₹/share trailing 12m
            "beta":            beta_val,        # DCF blended beta (Blume OLS + Damodaran); None if absent
        }

        cache_set(sym, result)
        return JSONResponse(content=result, headers=_CC_STOCK)

    except Exception as e:
        import traceback; traceback.print_exc()
        return JSONResponse(status_code=500,
                            content={"success": False, "error": str(e)})


# ══════════════════════════════════════════════════════════════════════════════
#  SECTOR COMPARISON  — stock vs sector peers, annual time-series
# ══════════════════════════════════════════════════════════════════════════════
# ── Private sector bank peer group (user-defined, April 2026) ─────────────────
# These 9 banks are compared against each other using market-cap weighted
# aggregate metrics (not simple medians).
_PRIVATE_BANKS = frozenset([
    'HDFCBANK', 'ICICIBANK', 'AXISBANK', 'KOTAKBANK',
    'INDUSINDBK', 'YESBANK', 'IDFCFIRSTB', 'BANDHANBNK', 'RBLBANK',
])


@router.get("/api/sector-comparison/{ticker}")
def sector_comparison(ticker: str):
    """
    Returns annual time-series for a stock vs its peer group.
    Used by the 'vs Sector' tab in stock_analyzer.html.

    Year-end price = last trading day of March (Indian FY convention).

    Peer group logic:
      - Private sector banks (_PRIVATE_BANKS list): compare against the other
        8 banks in the list. Metrics use market-cap weighted aggregates:
          weighted_price = Σ(weight_i × price_i), weight_i = mktcap_i / Σmktcap
          agg_pe  = Σ(mktcap_i) / Σ(net_profit_i × 1e7)   [earnings-weighted P/E]
          agg_eps = Σ(net_profit_i) / Σ(net_profit_i / eps_i) [aggregate EPS, ₹/share]
      - Other stocks: MEDIAN across all companies in the same sector.

    Note: stock's own price/P/E uses adjclose (client-side) for split-
          adjustment consistency. Peer metrics use raw Bhavcopy prices.
    """
    if not db_available():
        return _no_db()

    sym = ticker.upper().strip().replace(".NS","").replace(".BO","")
    cache_key = f"sector_cmp2_{sym}"          # v2 cache key — different schema
    cached = cache_get(cache_key)
    if cached:
        return cached

    try:
        co = qry("SELECT sector, industry, company_name FROM companies WHERE symbol=?", [sym])
        if not co or not co[0][0]:
            return {"success": False, "error": f"Sector not available for {sym}"}

        sector       = co[0][0]
        industry     = co[0][1]
        company_name = co[0][2] or sym

        _MARCH_CTE = """
            WITH march_px AS (
                SELECT symbol, YEAR(date) AS fy, arg_max(close, date) AS px
                FROM   prices
                WHERE  MONTH(date) = 3
                GROUP  BY symbol, YEAR(date)
            )
        """

        # ── Stock's own annual rows (raw march_close; frontend overrides with adjclose) ──
        stock_rows = qry(_MARCH_CTE + """
            SELECT f.year,
                   f.eps,
                   f.revenue,
                   f.book_value_per_share,
                   mp.px                                   AS march_close,
                   CASE WHEN f.eps > 0
                        THEN ROUND(mp.px / f.eps, 2) END   AS pe_yearend
            FROM   financials f
            JOIN   march_px mp ON mp.symbol = f.symbol AND mp.fy = f.year
            WHERE  f.symbol  = ?
              AND  f.period  = 'annual'
              AND  f.quarter = 0
              AND  f.year    >= 2015
            ORDER  BY f.year
        """, [sym])

        # ── Peer group: private banks use aggregate weighted formulas ──────────
        if sym in _PRIVATE_BANKS:
            peers       = list(_PRIVATE_BANKS - {sym})   # exclude self
            peer_label  = "Private Banks"
            ph          = ",".join(["?"] * len(peers))

            sector_rows = qry(_MARCH_CTE + f"""
                SELECT f.year,
                       -- Market-cap weighted average price
                       -- weight_i = (price_i × mktcap_i) / Σ(price_j × mktcap_j)
                       -- where mktcap_i ≈ price_i × (net_profit_i × 1e7 / eps_i)
                       -- Simplifies to: Σ(price² × net_profit/eps) / Σ(price × net_profit/eps)
                       SUM(mp.px * mp.px * f.net_profit / f.eps)
                           / NULLIF(SUM(mp.px * f.net_profit / f.eps), 0)    AS wtd_price,

                       -- Aggregate EPS = Σ(net_profit) / Σ(net_profit/eps) [₹/share]
                       SUM(f.net_profit)
                           / NULLIF(SUM(f.net_profit / f.eps), 0)            AS agg_eps,

                       -- Aggregate P/E = Σ(mktcap) / Σ(net_profit)
                       --              = Σ(price/eps × net_profit) / Σ(net_profit)
                       SUM(mp.px / f.eps * f.net_profit)
                           / NULLIF(SUM(f.net_profit), 0)                    AS agg_pe,

                       COUNT(DISTINCT f.symbol)                               AS n_peers
                FROM   financials f
                JOIN   march_px mp ON mp.symbol = f.symbol AND mp.fy = f.year
                WHERE  f.symbol     IN ({ph})
                  AND  f.period     = 'annual'
                  AND  f.quarter    = 0
                  AND  f.year       >= 2015
                  AND  f.eps        IS NOT NULL AND f.eps        > 0
                  AND  f.net_profit IS NOT NULL AND f.net_profit > 0
                  AND  mp.px        > 0
                GROUP  BY f.year
                ORDER  BY f.year
            """, peers)

            peer_annual = [
                {"year": int(r[0]),
                 "wtd_price": sf(r[1]),
                 "agg_eps":   sf(r[2]),
                 "agg_pe":    sf(r[3]),
                 "n_peers":   int(r[4])}
                for r in sector_rows
            ]

        else:
            # ── Fallback: median across sector ────────────────────────────────
            is_bank = "bank" in company_name.lower()
            if is_bank:
                peer_filter = "c.sector = ? AND LOWER(c.company_name) LIKE '%bank%'"
                peer_params = [sector]
                peer_label  = "Banks"
            else:
                peer_filter = "c.sector = ?"
                peer_params = [sector]
                peer_label  = sector

            sector_rows = qry(_MARCH_CTE + f"""
                SELECT f.year,
                       MEDIAN(mp.px)                              AS wtd_price,
                       MEDIAN(f.eps)                              AS agg_eps,
                       MEDIAN(CASE WHEN f.eps > 0
                                   THEN mp.px / f.eps END)        AS agg_pe,
                       COUNT(DISTINCT f.symbol)                   AS n_peers
                FROM   financials f
                JOIN   companies  c  ON c.symbol  = f.symbol
                JOIN   march_px   mp ON mp.symbol = f.symbol AND mp.fy = f.year
                WHERE  {peer_filter}
                  AND  f.period  = 'annual' AND f.quarter = 0
                  AND  f.year    >= 2015
                  AND  f.eps     IS NOT NULL AND f.eps > 0
                  AND  mp.px     > 0
                GROUP  BY f.year
                ORDER  BY f.year
            """, peer_params)

            peer_annual = [
                {"year": int(r[0]),
                 "wtd_price": sf(r[1]),
                 "agg_eps":   sf(r[2]),
                 "agg_pe":    sf(r[3]),
                 "n_peers":   int(r[4])}
                for r in sector_rows
            ]

        result = {
            "success":      True,
            "symbol":       sym,
            "sector":       sector,
            "industry":     industry,
            "peer_label":   peer_label,
            "stock_annual": [
                {"year": int(r[0]), "eps": sf(r[1]), "revenue": sf(r[2]),
                 "bvps": sf(r[3]),  "march_close": sf(r[4]),
                 "pe_yearend": sf(r[5])}
                for r in stock_rows
            ],
            "sector_annual": peer_annual,
        }
        cache_set(cache_key, result, ttl=3600)
        return result

    except Exception as e:
        import traceback; traceback.print_exc()
        return JSONResponse(status_code=500,
                            content={"success": False, "error": str(e)})


# ══════════════════════════════════════════════════════════════════════════════
#  INDEX COMPARISON  — stock vs its benchmark index (from index_prices /
#                       index_constituents tables built by build_indices.py)
# ══════════════════════════════════════════════════════════════════════════════
@router.get("/api/index-cmp/{ticker}")
def index_comparison(ticker: str):
    """
    Returns daily price series + annual EPS series for a stock vs its
    benchmark sector index.

    Price series: stock daily close + index daily close (raw levels — frontend
    indexes both to 100 at a common start date to show growth rates).

    EPS series: stock annual EPS + aggregate EPS of all index constituents
    for each fiscal year.  Aggregate EPS = Σ(net_profit) / Σ(net_profit/eps).

    Requires index_prices and index_constituents tables (run build_indices.py).
    Falls back to sector-comparison if tables don't exist.
    """
    if not db_available():
        return _no_db()

    sym       = ticker.upper().strip().replace(".NS","").replace(".BO","")
    cache_key = f"idx_cmp_{sym}"
    cached    = cache_get(cache_key)
    if cached:
        return cached

    try:
        # ── Check tables exist ────────────────────────────────────────────────
        try:
            qry("SELECT 1 FROM index_constituents LIMIT 1")
            qry("SELECT 1 FROM index_prices LIMIT 1")
        except Exception:
            return JSONResponse(
                status_code=404,
                content={"success": False,
                         "error": "Index tables not found. Run build_indices.py first."}
            )

        # ── Find which index this stock belongs to (pick highest-weight index) ─
        idx_rows = qry("""
            SELECT ic.index_symbol, m.display_name, m.n_constituents,
                   ic.weight_pct
            FROM   index_constituents ic
            JOIN   index_metadata m ON m.index_symbol = ic.index_symbol
            WHERE  ic.symbol = ?
            ORDER  BY ic.weight_pct DESC NULLS LAST
            LIMIT  5
        """, [sym])

        if not idx_rows:
            return JSONResponse(
                status_code=404,
                content={"success": False,
                         "error": f"{sym} is not in any tracked index. "
                                  "Run build_indices.py to populate index_constituents."}
            )

        # Pick primary index (highest weight = most significant membership)
        idx_sym, idx_name, n_const, stock_wt = idx_rows[0]

        # All indices this stock belongs to (for reference)
        all_indices = [
            {"index_symbol": r[0], "index_name": r[1], "weight_pct": sf(r[3])}
            for r in idx_rows
        ]

        # ── Company info ──────────────────────────────────────────────────────
        co = qry("SELECT company_name, sector FROM companies WHERE symbol=?", [sym])
        company_name = co[0][0] if co else sym
        sector       = co[0][1] if co else None

        # ── Stock daily price (raw close — frontend can use adjclose for display) ─
        stock_px_rows = qry("""
            SELECT CAST(date AS TEXT), close
            FROM   prices
            WHERE  symbol = ?
            ORDER  BY date
        """, [sym])

        stock_dates = [r[0] for r in stock_px_rows]
        stock_close = [sf(r[1]) for r in stock_px_rows]

        # ── Index daily price ─────────────────────────────────────────────────
        idx_px_rows = qry("""
            SELECT CAST(date AS TEXT), close
            FROM   index_prices
            WHERE  index_symbol = ?
            ORDER  BY date
        """, [idx_sym])

        index_dates = [r[0] for r in idx_px_rows]
        index_close = [sf(r[1]) for r in idx_px_rows]

        # ── Constituent list for this index ───────────────────────────────────
        const_rows = qry("""
            SELECT symbol, company_name, weight_pct
            FROM   index_constituents
            WHERE  index_symbol = ?
            ORDER  BY weight_pct DESC NULLS LAST
        """, [idx_sym])

        constituents = [
            {"symbol": r[0], "company_name": r[1], "weight_pct": sf(r[2])}
            for r in const_rows
        ]
        const_syms = [r[0] for r in const_rows]

        # ── Stock annual EPS ──────────────────────────────────────────────────
        stock_eps_rows = qry("""
            SELECT year, eps, net_profit
            FROM   financials
            WHERE  symbol  = ?
              AND  period  = 'annual'
              AND  quarter = 0
              AND  year    >= 2005
            ORDER  BY year
        """, [sym])

        stock_eps = [
            {"year": int(r[0]), "eps": sf(r[1]), "net_profit": sf(r[2])}
            for r in stock_eps_rows
        ]

        # ── Index aggregate EPS (annual) ──────────────────────────────────────
        # agg_eps = Σ(net_profit) / Σ(net_profit / eps) = Σ profits / Σ shares
        # Excludes the stock itself so it's a true external benchmark
        # Also excludes years where a constituent had a loss (net_profit <= 0)
        # or missing EPS — so n_peers may vary by year (expected, shows when
        # banks like Yes Bank were in losses).
        if const_syms:
            ph = ",".join([f"'{s}'" for s in const_syms])
            idx_eps_rows = qry(f"""
                SELECT year,
                       SUM(net_profit) / NULLIF(SUM(net_profit / eps), 0) AS agg_eps,
                       SUM(net_profit)                                     AS total_profit,
                       COUNT(DISTINCT symbol)                              AS n_peers
                FROM   financials
                WHERE  symbol     IN ({ph})
                  AND  period     = 'annual'
                  AND  quarter    = 0
                  AND  year       >= 2005
                  AND  eps        IS NOT NULL AND eps        > 0
                  AND  net_profit IS NOT NULL AND net_profit > 0
                GROUP  BY year
                ORDER  BY year
            """)

            index_eps = [
                {"year":         int(r[0]),
                 "agg_eps":      sf(r[1]),
                 "total_profit": sf(r[2]),
                 "n_peers":      int(r[3])}
                for r in idx_eps_rows
            ]
        else:
            index_eps = []

        result = {
            "success":      True,
            "symbol":       sym,
            "company_name": company_name,
            "sector":       sector,
            "index_symbol": idx_sym,
            "index_name":   idx_name,
            "n_constituents": n_const,
            "stock_weight_pct": sf(stock_wt),
            "all_indices":  all_indices,
            # Price time series (daily)
            "stock_dates":  stock_dates,
            "stock_close":  stock_close,
            "index_dates":  index_dates,
            "index_close":  index_close,
            # EPS time series (annual)
            "stock_eps":    stock_eps,
            "index_eps":    index_eps,
            # Constituent detail
            "constituents": constituents,
        }
        cache_set(cache_key, result, ttl=3600)
        return result

    except Exception as e:
        import traceback; traceback.print_exc()
        return JSONResponse(status_code=500,
                            content={"success": False, "error": str(e)})


@router.get("/api/indices")
def list_indices():
    """List all available indices with metadata."""
    if not db_available():
        return _no_db()
    try:
        qry("SELECT 1 FROM index_metadata LIMIT 1")
    except Exception:
        return JSONResponse(status_code=404,
                            content={"error": "index_metadata table not found. "
                                              "Run build_indices.py first."})
    rows = qry("""
        SELECT m.index_symbol, m.display_name, m.n_constituents,
               m.price_from, m.price_to,
               (SELECT COUNT(*) FROM index_prices p
                WHERE p.index_symbol = m.index_symbol) AS price_rows
        FROM   index_metadata m
        ORDER  BY m.display_name
    """)
    return [
        {"index_symbol": r[0], "display_name": r[1],
         "n_constituents": r[2],
         "price_from": str(r[3]) if r[3] else None,
         "price_to":   str(r[4]) if r[4] else None,
         "price_rows": r[5]}
        for r in rows
    ]


# ══════════════════════════════════════════════════════════════════════════════
#  GUIDANCE  — structured forward guidance extracted from concalls / reports
# ══════════════════════════════════════════════════════════════════════════════
@router.get("/api/guidance/{ticker}")
def get_guidance(ticker: str):
    """
    Return all forward guidance rows for a symbol from the guidance table.

    Grouped by metric, newest fiscal year first.
    Each metric returns its most recent explicit entry (or implied if no
    explicit exists) plus all historical entries for sparkline/trend use.

    Response:
    {
      "success": true,
      "symbol": "HDFCBANK",
      "has_guidance": true,
      "latest_quarter": "Q4FY26",
      "guidance": {
        "revenue_growth": {
          "value": 0.15, "unit": "pct", "fiscal_year": 2027,
          "confidence": "explicit", "source_quarter": "Q4FY26",
          "verbatim_quote": "...", "extracted_at": "..."
        },
        ...
      },
      "all_rows": [...]   // full history for every metric
    }
    """
    if not db_available():
        return _no_db()

    sym = ticker.upper().strip().replace(".NS", "").replace(".BO", "")

    # Graceful fallback if guidance table doesn't exist yet
    try:
        qry("SELECT 1 FROM guidance LIMIT 1")
    except Exception:
        return {"success": True, "symbol": sym, "has_guidance": False,
                "reason": "Guidance table not found — run india_market.py to initialise DB schema",
                "guidance": {}, "all_rows": []}

    rows = qry("""
        SELECT metric, value, unit, fiscal_year, confidence,
               source_doc_type, source_quarter, verbatim_quote,
               CAST(extracted_at AS TEXT)
        FROM   guidance
        WHERE  symbol = ?
        ORDER  BY fiscal_year DESC,
                  CASE confidence WHEN 'explicit' THEN 0 ELSE 1 END,
                  extracted_at DESC
    """, [sym])

    if not rows:
        return {"success": True, "symbol": sym, "has_guidance": False,
                "guidance": {}, "all_rows": []}

    all_rows = [
        {
            "metric":         r[0], "value":          sf(r[1]),
            "unit":           r[2], "fiscal_year":    int(r[3]),
            "confidence":     r[4], "source_doc_type": r[5],
            "source_quarter": r[6], "verbatim_quote": r[7],
            "extracted_at":   r[8],
        }
        for r in rows
    ]

    # Best value per metric = most recent FY, explicit preferred
    guidance: dict = {}
    for row in all_rows:
        m = row["metric"]
        if m not in guidance:          # first row is already ranked best
            guidance[m] = row

    latest_quarter = all_rows[0]["source_quarter"] if all_rows else None

    return {
        "success":        True,
        "symbol":         sym,
        "has_guidance":   True,
        "latest_quarter": latest_quarter,
        "guidance":       guidance,
        "all_rows":       all_rows,
    }


# ══════════════════════════════════════════════════════════════════════════════
#  QUARTERLY DATA  — last 8–12 quarters for a ticker
# ══════════════════════════════════════════════════════════════════════════════
@router.get("/api/quarterly/{ticker}")
def quarterly(ticker: str):
    """Return last 12 quarterly records for a ticker (quarter 1–4, newest first)."""
    if not db_available():
        return _no_db()

    sym = ticker.upper().strip().replace(".NS", "").replace(".BO", "")
    try:
        rows = qry("""
            SELECT year, quarter, revenue, net_profit, eps, ebitda
            FROM   financials
            WHERE  symbol  = ?
              AND  quarter > 0
            ORDER  BY year DESC, quarter DESC
            LIMIT  12
        """, [sym])

        data = []
        for r in rows:
            year, qtr, rev, pat, eps_, ebitda = r
            if year is None or qtr is None:
                continue
            data.append({
                "year":       int(year),
                "quarter":    int(qtr),
                "label":      f"Q{int(qtr)} FY{int(year)}",
                "revenue":    sf(rev),
                "net_profit": sf(pat),
                "eps":        sf(eps_),
                "ebitda":     sf(ebitda),
            })

        return {"success": True, "symbol": sym, "quarterly": data}
    except Exception as e:
        import traceback; traceback.print_exc()
        return JSONResponse(status_code=500,
                            content={"success": False, "error": str(e)})


_FIN_COLS = [
    "year", "quarter", "revenue", "other_income", "operating_profit", "ebitda", "ebit",
    "depreciation_amortisation", "interest_expense", "profit_before_tax", "tax_expense",
    "net_profit", "eps",
    "equity", "equity_capital", "reserves", "debt", "assets", "liabilities",
    "fixed_assets", "cwip", "investments_bs", "cash_equivalents", "shares_outstanding",
    "book_value_per_share",
    "operating_cash_flow", "investing_cf", "cash_from_financing", "capital_expenditure",
    "free_cash_flow", "net_cash_flow", "dividend_payout_pct",
]


@router.get("/api/financials/{ticker}")
def financials_full(ticker: str):
    """Full annual + quarterly statements (every financials column) for the
    Screener-style P&L / Balance Sheet / Cash Flow / Ratios / Quarters tabs."""
    if not db_available():
        return _no_db()
    sym = ticker.upper().strip().replace(".NS", "").replace(".BO", "")
    sel = ", ".join(_FIN_COLS)

    def _fetch(where: str, order: str, limit: int = 0):
        q = f"SELECT {sel} FROM financials WHERE symbol = ? AND {where} ORDER BY {order}"
        if limit:
            q += f" LIMIT {limit}"
        rows = qry(q, [sym])
        out = []
        for r in rows:
            d = {c: sf(v) for c, v in zip(_FIN_COLS, r)}
            if d["year"] is None:
                continue
            d["year"] = int(d["year"])
            d["quarter"] = int(d["quarter"]) if d["quarter"] is not None else 0
            out.append(d)
        return out

    try:
        annual = _fetch("quarter = 0", "year")
        for d in annual:
            d["label"] = f"FY{d['year']}"
        quarterly = list(reversed(_fetch("quarter > 0", "year DESC, quarter DESC", 16)))
        for d in quarterly:
            d["label"] = f"Q{d['quarter']} FY{d['year']}"
        return {"success": True, "symbol": sym, "annual": annual, "quarterly": quarterly}
    except Exception as e:
        import traceback; traceback.print_exc()
        return JSONResponse(status_code=500, content={"success": False, "error": str(e)})


# ══════════════════════════════════════════════════════════════════════════════
#  PORTFOLIO HOLDINGS  (Zerodha + DuckDB enrichment)
# ══════════════════════════════════════════════════════════════════════════════
@router.get("/api/portfolio/holdings")
def portfolio_holdings():
    """Fetch live holdings from Zerodha and enrich with DuckDB sector/name."""
    import requests as _req
    from data_sources.zerodha import _kite_headers, KITE_BASE, _load_env

    _load_env()
    token = os.getenv("KITE_ACCESS_TOKEN", "").strip()
    if not token:
        return {"connected": False, "error": "Not connected — visit /zerodha/login"}

    r = _req.get(f"{KITE_BASE}/portfolio/holdings",
                 headers=_kite_headers(), timeout=8)

    if r.status_code == 403:
        return {"connected": False, "error": "Session expired — visit /zerodha/login"}
    if not r.ok:
        return {"connected": False, "error": r.text[:200]}

    raw_holdings = r.json().get("data", [])
    holdings = []

    for h in raw_holdings:
        sym = h.get("tradingsymbol", "")
        qty = h.get("quantity", 0)
        if qty <= 0:
            continue

        avg_px  = h.get("average_price", 0)
        last_px = h.get("last_price", 0) or avg_px
        pnl     = (last_px - avg_px) * qty
        pnl_pct = ((last_px - avg_px) / avg_px * 100) if avg_px > 0 else 0

        # Enrich from DuckDB
        name, sector = sym, None
        if db_available():
            co = qry("SELECT company_name, COALESCE(sector,industry) FROM companies WHERE symbol=?", [sym])
            if co:
                name   = co[0][0] or sym
                sector = get_sector(sym, co[0][1])
            else:
                sector = get_sector(sym, None)
        else:
            sector = get_sector(sym, None)

        holdings.append({
            "symbol":         sym,
            "name":           name,
            "sector":         sector,
            "quantity":       qty,
            "avg_price":      round(avg_px, 2),
            "current_price":  round(last_px, 2),
            "invested_value": round(avg_px * qty, 2),
            "current_value":  round(last_px * qty, 2),
            "pnl":            round(pnl, 2),
            "pnl_pct":        round(pnl_pct, 2),
            "day_change_pct": round(h.get("day_change_percentage", 0), 2),
        })

    holdings.sort(key=lambda x: x["current_value"], reverse=True)

    total_invested = sum(h["invested_value"] for h in holdings)
    total_current  = sum(h["current_value"]  for h in holdings)
    total_pnl      = total_current - total_invested
    total_pnl_pct  = (total_pnl / total_invested * 100) if total_invested > 0 else 0

    sector_alloc = {}
    for h in holdings:
        s = h["sector"] or "Unknown"
        sector_alloc[s] = sector_alloc.get(s, 0) + h["current_value"]

    return {
        "connected": True,
        "holdings":  holdings,
        "summary": {
            "total_invested": round(total_invested, 2),
            "total_current":  round(total_current, 2),
            "total_pnl":      round(total_pnl, 2),
            "total_pnl_pct":  round(total_pnl_pct, 2),
            "count":          len(holdings),
        },
        "sector_allocation": {
            k: round(v / total_current * 100, 1)
            for k, v in sorted(sector_alloc.items(), key=lambda x: -x[1])
        } if total_current > 0 else {},
    }


# ══════════════════════════════════════════════════════════════════════════════
#  PORTFOLIO ANALYSIS
# ══════════════════════════════════════════════════════════════════════════════
@router.get("/api/portfolio/analysis")
def portfolio_analysis():
    """Deep portfolio analytics from DuckDB + live Zerodha holdings."""
    if not db_available():
        return _no_db()

    holdings_resp = portfolio_holdings()
    if not isinstance(holdings_resp, dict) or not holdings_resp.get("connected"):
        return {"ok": False, "error": "No holdings loaded. Connect Zerodha first."}

    holdings    = holdings_resp.get("holdings", [])
    total_value = sum(h["current_value"] for h in holdings)
    total_inv   = sum(h["invested_value"] for h in holdings)

    if not holdings or total_value <= 0:
        return {"ok": False, "error": "Portfolio is empty or has zero value."}

    symbols = [h["symbol"] for h in holdings]
    sym_ph  = ",".join(["?" for _ in symbols])

    # ── Position weights ──────────────────────────────────────────────────────
    weighted = sorted(
        [(h["symbol"], h["current_value"] / total_value * 100,
          h["name"], h["pnl_pct"], h["day_change_pct"])
         for h in holdings],
        key=lambda x: -x[1]
    )
    weights_only = [w for _, w, *_ in weighted]
    hhi_stock    = round(sum((w / 100) ** 2 for w in weights_only) * 10000)
    top1_w  = round(weights_only[0], 1)           if weights_only else 0
    top3_w  = round(sum(weights_only[:3]), 1)     if len(weights_only) >= 3 else round(sum(weights_only), 1)
    top5_w  = round(sum(weights_only[:5]), 1)     if len(weights_only) >= 5 else round(sum(weights_only), 1)
    top1_sym= weighted[0][0] if weighted else ""

    # ── Today P&L ─────────────────────────────────────────────────────────────
    today_pnl_abs = prev_total = 0.0
    for h in holdings:
        dcp = h.get("day_change_pct") or 0
        denom = 1 + dcp / 100
        if denom:
            prev_v = h["current_value"] / denom
            today_pnl_abs += h["current_value"] - prev_v
            prev_total    += prev_v
    today_pnl_pct = round(today_pnl_abs / prev_total * 100, 2) if prev_total else 0

    # ── Sector weights ────────────────────────────────────────────────────────
    sec_val = {}
    for h in holdings:
        s = h["sector"] or "Uncategorised"
        sec_val[s] = sec_val.get(s, 0) + h["current_value"]
    sector_weights = {
        k: round(v / total_value * 100, 1)
        for k, v in sorted(sec_val.items(), key=lambda x: -x[1])
    }
    uncat_pct = sector_weights.get("Uncategorised", 0)
    hhi_sector = (
        round(sum((v / 100) ** 2 for v in sector_weights.values()) * 10000)
        if uncat_pct <= 40 else None
    )

    # ── 1Y volatility ─────────────────────────────────────────────────────────
    one_yr_ago = (datetime.date.today() - datetime.timedelta(days=366)).isoformat()
    try:
        px1y_rows = qry(
            f"SELECT symbol, close FROM prices WHERE symbol IN ({sym_ph}) "
            f"AND date >= ? ORDER BY symbol, date",
            symbols + [one_yr_ago]
        )
    except Exception:
        px1y_rows = []

    px1y_by_sym = {}
    for sym, close in (px1y_rows or []):
        if close and close > 0:
            px1y_by_sym.setdefault(sym, []).append(float(close))

    vol_by_sym = {}
    for sym, prices in px1y_by_sym.items():
        if len(prices) < 30:
            continue
        rets   = [(prices[i] - prices[i-1]) / prices[i-1]
                  for i in range(1, len(prices)) if prices[i-1] > 0]
        if len(rets) < 20:
            continue
        mean_r = sum(rets) / len(rets)
        var_   = sum((r - mean_r) ** 2 for r in rets) / (len(rets) - 1)
        vol_by_sym[sym] = round(math.sqrt(var_) * math.sqrt(252) * 100, 1)

    covered  = [h for h in holdings if h["symbol"] in vol_by_sym]
    port_vol = (
        round(sum((h["current_value"] / total_value) * vol_by_sym[h["symbol"]]
                  for h in covered), 1)
        if len(covered) / max(len(holdings), 1) >= 0.5 else None
    )

    # ── EPS / P-E valuation ───────────────────────────────────────────────────
    try:
        eps_rows = qry(
            f"SELECT symbol, year, eps FROM financials "
            f"WHERE symbol IN ({sym_ph}) AND period='annual' AND quarter=0 "
            f"  AND eps IS NOT NULL AND eps > 0 ORDER BY symbol, year",
            symbols
        )
    except Exception:
        eps_rows = []

    eps_by_sym = {}
    for sym, year, eps in (eps_rows or []):
        if year:
            eps_by_sym.setdefault(sym, []).append((f"{int(year)}-03-31", float(eps)))

    three_yr_ago = (datetime.date.today() - datetime.timedelta(days=3 * 366)).isoformat()
    try:
        px3y_rows = qry(
            f"SELECT symbol, date, close FROM prices "
            f"WHERE symbol IN ({sym_ph}) AND date >= ? ORDER BY symbol, date",
            symbols + [three_yr_ago]
        )
    except Exception:
        px3y_rows = []

    px3y_by_sym = {}
    for sym, dt, close in (px3y_rows or []):
        if close and close > 0:
            px3y_by_sym.setdefault(sym, []).append((str(dt), float(close)))

    PE_MAX   = 150
    cur_year = datetime.date.today().year

    def _hist_pe_median(sym):
        price_series = px3y_by_sym.get(sym, [])
        eps_series   = eps_by_sym.get(sym, [])
        if not price_series or not eps_series:
            return None
        pe_vals = []
        for date_str, price in price_series:
            prior = [e for fy_d, e in eps_series if fy_d <= date_str]
            if not prior:
                continue
            eps = prior[-1]
            if eps <= 0: continue
            pe = price / eps
            if 0 < pe <= PE_MAX:
                pe_vals.append(pe)
        if len(pe_vals) < 180:
            return None
        pe_vals.sort()
        return round(pe_vals[len(pe_vals) // 2], 1)

    valuation_rows = []
    for h in sorted(holdings, key=lambda x: -x["current_value"]):
        sym    = h["symbol"]
        weight = h["current_value"] / total_value * 100
        price  = h["current_price"]
        eps_series  = eps_by_sym.get(sym, [])
        latest_eps  = eps_series[-1][1] if eps_series else None
        latest_year = int(eps_series[-1][0][:4]) if eps_series else None
        eps_stale   = (cur_year - latest_year >= 2) if latest_year else False

        current_pe = hist_pe_med = None
        if latest_eps and latest_eps > 0 and price > 0:
            raw_pe = price / latest_eps
            if 0 < raw_pe <= PE_MAX:
                current_pe = round(raw_pe, 1)

        if current_pe is not None:
            hist_pe_med = _hist_pe_median(sym)

        if current_pe is None and not eps_series:
            signal, signal_class = "No EPS in DB", "na"
        elif current_pe is None:
            signal, signal_class = "P/E > 150x (check EPS)", "na"
        elif hist_pe_med is None:
            signal, signal_class = "New listing / limited history", "na"
        elif eps_stale:
            signal, signal_class = f"EPS from FY{latest_year} — may be stale", "na"
        else:
            ratio = current_pe / hist_pe_med
            if ratio > 1.35:   signal, signal_class = "Rich vs own 3Y avg", "warn"
            elif ratio < 0.70: signal, signal_class = "Cheap vs own 3Y avg", "good"
            elif ratio > 1.15: signal, signal_class = "Slightly above avg", "warn"
            elif ratio < 0.85: signal, signal_class = "Slightly below avg", "good"
            else:              signal, signal_class = "In line with history", "neutral"

        valuation_rows.append({
            "symbol":       sym,
            "name":         h["name"][:28],
            "weight":       round(weight, 1),
            "current_pe":   current_pe,
            "latest_eps":   round(latest_eps, 2) if latest_eps else None,
            "eps_year":     latest_year,
            "hist_pe_3y":   hist_pe_med,
            "signal":       signal,
            "signal_class": signal_class,
            "pnl_pct":      h["pnl_pct"],
            "vol_1y":       vol_by_sym.get(sym),
        })

    # ── HHI labels ────────────────────────────────────────────────────────────
    def _hhi_label(h):
        if h is None:  return (None, None)
        if h < 1000:   return ("Well Diversified", "good")
        if h < 1500:   return ("Moderately Diversified", "neutral")
        if h < 2500:   return ("Moderately Concentrated", "warn")
        return                ("Highly Concentrated", "danger")

    hhi_stock_label,  hhi_stock_cls  = _hhi_label(hhi_stock)
    hhi_sector_label, hhi_sector_cls = _hhi_label(hhi_sector)

    best_overall  = max(holdings, key=lambda x: x["pnl_pct"],      default=None)
    worst_overall = min(holdings, key=lambda x: x["pnl_pct"],      default=None)
    best_today    = max(holdings, key=lambda x: x["day_change_pct"],default=None)
    worst_today   = min(holdings, key=lambda x: x["day_change_pct"],default=None)

    def _perf(h, key):
        return {"symbol": h["symbol"], "name": h["name"][:24], "pct": round(h.get(key, 0), 2)}

    return {
        "ok": True,
        "concentration": {
            "hhi": hhi_stock, "hhi_label": hhi_stock_label, "hhi_cls": hhi_stock_cls,
            "top1_symbol": top1_sym, "top1_weight": top1_w,
            "top3_weight": top3_w, "top5_weight": top5_w,
            "num_positions": len(holdings),
        },
        "sector_weights":   sector_weights,
        "sector_hhi":       hhi_sector,
        "sector_hhi_label": hhi_sector_label,
        "sector_hhi_cls":   hhi_sector_cls,
        "today_pnl": {"abs": round(today_pnl_abs, 2), "pct": round(today_pnl_pct, 2)},
        "performance": {
            "best_overall":  _perf(best_overall,  "pnl_pct")      if best_overall  else None,
            "worst_overall": _perf(worst_overall, "pnl_pct")      if worst_overall else None,
            "best_today":    _perf(best_today,    "day_change_pct") if best_today   else None,
            "worst_today":   _perf(worst_today,   "day_change_pct") if worst_today  else None,
        },
        "position_weights": [
            {"symbol": sym, "weight": round(w, 1), "name": nm,
             "pnl_pct": round(pp, 2), "day_pct": round(dp, 2)}
            for sym, w, nm, pp, dp in weighted
        ],
        "portfolio_vol_weighted": port_vol,
        "valuation": valuation_rows,
    }


# ══════════════════════════════════════════════════════════════════════════════
#  MARKET SIGNALS  —  NSE Breadth Indicator + Earnings Yield Spread
# ══════════════════════════════════════════════════════════════════════════════

@router.get("/api/market/breadth")
def market_breadth():
    """
    NSE Breadth Indicator: % of all NSE stocks above their 200-day moving average.
    Returns current snapshot + monthly history from Jan 2015.
    Query is expensive (~3s); cached for 4 hours.
    """
    if not db_available():
        return _no_db()

    cached = cache_get("__market_breadth__")
    if cached:
        return cached

    try:
        # ── Current snapshot ─────────────────────────────────────────────────
        cur = qry("""
            WITH recent AS (
                SELECT symbol, date, close,
                       AVG(close) OVER (
                           PARTITION BY symbol
                           ORDER BY date
                           ROWS BETWEEN 199 PRECEDING AND CURRENT ROW
                       ) as dma200,
                       COUNT(close) OVER (
                           PARTITION BY symbol
                           ORDER BY date
                           ROWS BETWEEN 199 PRECEDING AND CURRENT ROW
                       ) as cnt
                FROM prices
                WHERE date >= (SELECT MAX(date) - INTERVAL 400 DAYS FROM prices)
            ),
            latest AS (
                SELECT symbol, date, close, dma200,
                       ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY date DESC) as rn
                FROM recent WHERE cnt >= 150
            )
            SELECT
                COUNT(*)  as total,
                SUM(CASE WHEN close > dma200 THEN 1 ELSE 0 END) as above,
                ROUND(100.0 * SUM(CASE WHEN close > dma200 THEN 1 ELSE 0 END) / COUNT(*), 1) as pct_above,
                MAX(date) as as_of
            FROM latest WHERE rn = 1
        """)

        total, above, pct_above, as_of = cur[0] if cur else (0, 0, 0, None)

        # ── Monthly history from Jan 2015 ─────────────────────────────────────
        hist = qry("""
            WITH monthly_last AS (
                SELECT DATE_TRUNC('month', date) as month, MAX(date) as last_day
                FROM prices
                WHERE date >= '2015-01-01'
                GROUP BY DATE_TRUNC('month', date)
            ),
            dma_calc AS (
                SELECT p.symbol, p.date, p.close,
                       AVG(p.close) OVER (
                           PARTITION BY p.symbol
                           ORDER BY p.date
                           ROWS BETWEEN 199 PRECEDING AND CURRENT ROW
                       ) as dma200,
                       COUNT(p.close) OVER (
                           PARTITION BY p.symbol
                           ORDER BY p.date
                           ROWS BETWEEN 199 PRECEDING AND CURRENT ROW
                       ) as cnt
                FROM prices p
                WHERE p.date >= '2014-01-01'
            ),
            monthly_snap AS (
                SELECT dc.symbol, dc.date, dc.close, dc.dma200
                FROM dma_calc dc
                INNER JOIN monthly_last ml ON dc.date = ml.last_day
                WHERE dc.cnt >= 150
            )
            SELECT date,
                   COUNT(*) as total,
                   SUM(CASE WHEN close > dma200 THEN 1 ELSE 0 END) as above,
                   ROUND(100.0 * SUM(CASE WHEN close > dma200 THEN 1 ELSE 0 END) / COUNT(*), 1) as pct
            FROM monthly_snap
            GROUP BY date
            ORDER BY date
        """)

        history = [
            {"date": str(r[0]), "total": int(r[1]), "above": int(r[2]), "pct": float(r[3])}
            for r in hist
        ]

        result = {
            "current": {
                "total":     int(total),
                "above":     int(above),
                "pct_above": float(pct_above),
                "as_of":     str(as_of) if as_of else None,
            },
            "history": history,
        }
        cache_set("__market_breadth__", result, ttl=14400)  # 4-hour cache
        return result

    except Exception as e:
        import traceback; traceback.print_exc()
        return JSONResponse(status_code=500, content={"error": str(e)})


@router.get("/api/market/ey-spread")
def earnings_yield_spread():
    """
    Nifty 50 Total Return vs FD Rate — per fiscal year (April–March).
    total_equity_return = Nifty price return + 1.2% dividend yield (Nifty 50 avg).
    fd_rate             = RBI repo rate for that FY (proxy for prevailing FD rates).
    spread              = total_equity_return − fd_rate.
    Green (positive)    → equities beat FDs that year.
    Red   (negative)    → FDs beat equities that year.
    Returns FY2015–present.
    """
    if not db_available():
        return _no_db()

    cached = cache_get("__ey_spread__")
    if cached:
        return cached

    try:
        NIFTY_DIV_YIELD = 1.2   # Nifty 50 average annual dividend yield %

        # ── Nifty 50 closing value on last trading day of each March ──────────
        nifty_rows = qry("""
            WITH fy_end AS (
                SELECT YEAR(date) as yr, MAX(date) as last_day
                FROM macro_data
                WHERE metric = 'nifty50' AND MONTH(date) = 3
                GROUP BY YEAR(date)
                HAVING YEAR(date) >= 2014
            )
            SELECT f.yr, f.last_day, m.value as close
            FROM fy_end f
            JOIN macro_data m ON m.date = f.last_day AND m.metric = 'nifty50'
            ORDER BY f.yr
        """)

        # ── Repo rate: latest reading per fiscal year ─────────────────────────
        repo_rows = qry("""
            SELECT YEAR(date) as yr, value
            FROM macro_data
            WHERE metric = 'india_repo_rate_pct'
              AND YEAR(date) >= 2014
            ORDER BY date DESC
        """)

        repo_by_year: dict = {}
        for r in repo_rows:
            yr = int(r[0])
            if yr not in repo_by_year:
                repo_by_year[yr] = float(r[1])

        # ── Compute year-on-year Nifty FY returns ────────────────────────────
        data = []
        for i in range(1, len(nifty_rows)):
            yr       = int(nifty_rows[i][0])
            start_px = float(nifty_rows[i - 1][2])
            end_px   = float(nifty_rows[i][2])
            fy_end_d = str(nifty_rows[i][1])

            price_return = round((end_px - start_px) / start_px * 100, 1)
            total_return = round(price_return + NIFTY_DIV_YIELD, 1)
            repo         = repo_by_year.get(yr)
            spread       = round(total_return - repo, 1) if repo is not None else None

            data.append({
                "year":         yr,
                "fy_end":       fy_end_d,
                "nifty_start":  round(start_px, 0),
                "nifty_end":    round(end_px, 0),
                "price_return": price_return,
                "div_yield":    NIFTY_DIV_YIELD,
                "total_return": total_return,
                "fd_rate":      repo,
                "spread":       spread,
            })

        result = {"data": data}
        cache_set("__ey_spread__", result, ttl=14400)
        return result

    except Exception as e:
        import traceback; traceback.print_exc()
        return JSONResponse(status_code=500, content={"error": str(e)})


# ══════════════════════════════════════════════════════════════════════════════
#  DATA EXPLORER
# ══════════════════════════════════════════════════════════════════════════════
@router.get("/explore", response_class=HTMLResponse)
def explore():
    return _EXPLORE_HTML


@router.post("/api/explore/query")
async def explore_query(body: ExploreQuery):
    if not db_available():
        return JSONResponse(status_code=503, content={"error": "DB not available"})

    sql = (body.sql or "").strip()
    if not sql:
        return JSONResponse(status_code=400, content={"error": "No SQL provided"})

    first_word = sql.lstrip().split()[0].upper() if sql.strip() else ""
    if first_word not in ("SELECT", "WITH", "SHOW", "DESCRIBE", "PRAGMA"):
        return JSONResponse(status_code=403,
                            content={"error": "Only SELECT queries are allowed."})
    try:
        import duckdb, time as _t
        from db_connection import DB_PATH
        t0  = _t.time()
        con = duckdb.connect(DB_PATH, read_only=True)
        cur = con.execute(sql)
        cols = [d[0] for d in cur.description] if cur.description else []
        rows = cur.fetchall()
        con.close()
        ms = int((_t.time() - t0) * 1000)
        return {
            "columns": cols,
            "rows":    [[str(v) if v is not None else "" for v in r] for r in rows[:2000]],
            "total":   len(rows),
            "ms":      ms,
        }
    except Exception as e:
        return JSONResponse(status_code=400, content={"error": str(e)})


# ── Explorer HTML (inline) ────────────────────────────────────────────────────
_EXPLORE_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>ERA — Data Explorer</title>
<style>
  :root{--bg:#0d1117;--card:#161b22;--border:#30363d;--t1:#e6edf3;--t2:#8b949e;
        --blue:#1f6feb;--blue-l:#58a6ff;--green-l:#3fb950;--red:#f85149;}
  *{box-sizing:border-box;margin:0;padding:0;}
  body{background:var(--bg);color:var(--t1);font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;min-height:100vh;padding:24px;}
  h1{font-size:1.2rem;color:var(--blue-l);margin-bottom:4px;}
  .sub{font-size:.8rem;color:var(--t2);margin-bottom:20px;}
  .layout{display:grid;grid-template-columns:240px 1fr;gap:16px;align-items:start;}
  .presets{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:14px;}
  .presets h3{font-size:.75rem;text-transform:uppercase;letter-spacing:.06em;color:var(--t2);margin-bottom:10px;}
  .preset-btn{display:block;width:100%;text-align:left;background:none;border:1px solid var(--border);border-radius:6px;color:var(--t1);padding:7px 10px;font-size:.78rem;cursor:pointer;margin-bottom:6px;transition:border-color .15s,background .15s;}
  .preset-btn:hover{border-color:var(--blue);background:rgba(31,111,235,.08);}
  .main{display:flex;flex-direction:column;gap:12px;}
  .query-box{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:14px;}
  .ticker-row{display:flex;gap:8px;margin-bottom:10px;}
  #ticker-input{background:#0d1117;border:1px solid var(--border);border-radius:6px;color:var(--t1);padding:6px 10px;font-size:.85rem;width:120px;outline:none;}
  #ticker-input:focus{border-color:var(--blue);}
  textarea#sql{width:100%;background:#0d1117;border:1px solid var(--border);border-radius:6px;color:var(--t1);font-family:"SF Mono",monospace;font-size:.82rem;padding:10px 12px;resize:vertical;height:110px;outline:none;}
  textarea#sql:focus{border-color:var(--blue);}
  .btn-row{display:flex;gap:8px;margin-top:10px;align-items:center;}
  #run-btn{background:var(--blue);border:none;border-radius:6px;color:#fff;padding:7px 20px;font-size:.85rem;cursor:pointer;font-weight:600;}
  #run-btn:hover{background:#388bfd;}
  #status{font-size:.78rem;color:var(--t2);}
  .results{background:var(--card);border:1px solid var(--border);border-radius:10px;overflow:hidden;display:none;}
  .results-head{padding:10px 14px;border-bottom:1px solid var(--border);font-size:.78rem;color:var(--t2);display:flex;justify-content:space-between;}
  .tbl-wrap{overflow-x:auto;max-height:420px;overflow-y:auto;}
  table{border-collapse:collapse;width:100%;font-size:.78rem;}
  thead th{background:#1c2128;position:sticky;top:0;padding:7px 12px;text-align:left;font-weight:600;color:var(--t2);border-bottom:1px solid var(--border);white-space:nowrap;}
  tbody td{padding:5px 12px;border-bottom:1px solid rgba(48,54,61,.6);white-space:nowrap;max-width:260px;overflow:hidden;text-overflow:ellipsis;}
  tbody tr:hover td{background:rgba(31,111,235,.06);}
  .err{color:var(--red);padding:12px 14px;font-size:.82rem;}
</style>
</head>
<body>
<h1>🔍  ERA Data Explorer</h1>
<p class="sub">Read-only SQL queries against india_market.duckdb</p>
<div class="layout">
  <div class="presets">
    <h3>Quick checks</h3>
    <button class="preset-btn" onclick="setQuery('SELECT year, revenue, net_profit, ebitda, eps, debt, cash_equivalents, operating_cash_flow, capital_expenditure FROM financials WHERE symbol=\\'{t}\\' AND period=\\'annual\\' ORDER BY year DESC LIMIT 10')">Annual financials</button>
    <button class="preset-btn" onclick="setQuery('SELECT date, open, high, low, close, volume FROM prices WHERE symbol=\\'{t}\\' ORDER BY date DESC LIMIT 20')">Recent prices</button>
    <button class="preset-btn" onclick="setQuery('SELECT quarter_end, promoter_pct, fii_pct, dii_pct, public_pct FROM shareholding WHERE symbol=\\'{t}\\' ORDER BY quarter_end DESC LIMIT 8')">Shareholding history</button>
    <button class="preset-btn" onclick="setQuery('SELECT c.symbol, c.company_name, f.year, f.revenue, f.net_profit, f.eps FROM financials f JOIN companies c ON c.symbol=f.symbol WHERE c.sector=(SELECT sector FROM companies WHERE symbol=\\'{t}\\') AND f.period=\\'annual\\' AND f.year=(SELECT MAX(year) FROM financials WHERE symbol=f.symbol AND period=\\'annual\\') ORDER BY f.revenue DESC LIMIT 10')">Sector peers</button>
    <button class="preset-btn" onclick="setQuery('SELECT * FROM companies WHERE symbol=\\'{t}\\'')">Company info</button>
    <button class="preset-btn" onclick="setQuery('SELECT MAX(high) as high_52w, MIN(low) as low_52w FROM prices WHERE symbol=\\'{t}\\' AND date >= CURRENT_DATE - INTERVAL 365 DAYS')">52-week range</button>
    <button class="preset-btn" onclick="setQuery('SELECT * FROM sector_benchmarks ORDER BY sector, metric')">Sector benchmarks</button>
  </div>
  <div class="main">
    <div class="query-box">
      <div class="ticker-row">
        <input id="ticker-input" placeholder="Ticker e.g. ICICIBANK" value="ICICIBANK">
      </div>
      <textarea id="sql">SELECT year, revenue, net_profit, eps FROM financials WHERE symbol='ICICIBANK' AND period='annual' ORDER BY year DESC LIMIT 5</textarea>
      <div class="btn-row">
        <button id="run-btn" onclick="runQuery()">▶ Run (Cmd+↵)</button>
        <span id="status"></span>
      </div>
    </div>
    <div class="results" id="results"></div>
  </div>
</div>
<script>
function setQuery(tpl) {
  const t = document.getElementById('ticker-input').value.trim().toUpperCase() || 'ICICIBANK';
  document.getElementById('sql').value = tpl.replaceAll('{t}', t);
  runQuery();
}
async function runQuery() {
  const sql = document.getElementById('sql').value
    .replaceAll('{t}', (document.getElementById('ticker-input').value.trim().toUpperCase() || 'ICICIBANK'));
  const status = document.getElementById('status');
  const results = document.getElementById('results');
  status.textContent = 'Running…';
  results.style.display = 'none';
  try {
    const r = await fetch('/api/explore/query', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({sql})});
    const d = await r.json();
    if (d.error) { results.innerHTML='<div class="err">❌ '+d.error+'</div>'; results.style.display='block'; status.textContent=''; return; }
    let html = '<div class="results-head"><span>'+d.total+' rows'+(d.total>2000?' (showing 2000)':'')+'</span><span>'+d.ms+' ms</span></div><div class="tbl-wrap"><table><thead><tr>';
    for (const c of d.columns) html += '<th>'+c+'</th>';
    html += '</tr></thead><tbody>';
    for (const row of d.rows) { html += '<tr>'; for (const v of row) html += '<td title="'+v+'">'+v+'</td>'; html += '</tr>'; }
    html += '</tbody></table></div>';
    results.innerHTML = html;
    results.style.display = 'block';
    status.textContent = '';
  } catch(e) { status.textContent = '⚠️ '+e.message; }
}
document.getElementById('sql').addEventListener('keydown', e => {
  if ((e.metaKey||e.ctrlKey) && e.key==='Enter') { e.preventDefault(); runQuery(); }
});
</script>
</body>
</html>"""
