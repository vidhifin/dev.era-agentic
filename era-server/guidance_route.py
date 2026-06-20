"""
guidance_route.py — Analyst consensus estimates for ERA India (FastAPI).

Reads from in_guidance.duckdb (one level up: era-agentic/in_guidance.duckdb).
Generates a live Claude Haiku narrative summary per request.

Routes:
  GET /api/in-guidance/{ticker}   — analyst EPS/revenue estimates + price target + AI narrative
"""

from __future__ import annotations

import math
import os
import traceback
from pathlib import Path
from typing import Optional

import duckdb
from fastapi import APIRouter
from fastapi.responses import JSONResponse

router = APIRouter()

# ── DB path (era-agentic/in_guidance.duckdb — one dir above era-server/) ──────
_GUIDANCE_DB = Path(__file__).parent.parent / "in_guidance.duckdb"
_gcon: "duckdb.DuckDBPyConnection | None" = None


def _get_gcon() -> "duckdb.DuckDBPyConnection | None":
    """
    Return a cached read-only connection to in_guidance.duckdb.
    Re-attempts connection on every call until it succeeds — handles the case
    where the DB didn't exist when the server first started.
    """
    global _gcon
    # Validate cached connection with a cheap ping
    if _gcon is not None:
        try:
            _gcon.execute("SELECT 1")
            return _gcon
        except Exception:
            _gcon = None  # stale — reconnect below

    if not _GUIDANCE_DB.exists():
        return None
    try:
        _gcon = duckdb.connect(str(_GUIDANCE_DB), read_only=True)
        print(f"[guidance] Connected to {_GUIDANCE_DB}", flush=True)
        return _gcon
    except Exception as e:
        print(f"[guidance] DB connect error: {e}", flush=True)
        return None


try:                                                          # shared corpus via the single resolver
    import sys as _sys
    _sys.path.insert(0, str(Path(__file__).parent.parent))
    import db_config as _dbc
    _DOCS_DB = Path(_dbc.resolve_docs_db())                    # read-only → shared era_docs.duckdb
except Exception:
    _DOCS_DB = Path(__file__).parent.parent / "era_docs.duckdb"   # fallback: checkout symlink


def _get_docs_con() -> "duckdb.DuckDBPyConnection | None":
    """Return a FRESH read-only connection to era_docs.duckdb — the caller MUST
    close it. Do NOT cache/hold this: other routes open the same file read-write,
    and DuckDB allows only one configuration (read-only vs read-write) per file
    per process, so a persistent read-only handle makes their writes fail."""
    if not _DOCS_DB.exists():
        return None
    try:
        return duckdb.connect(str(_DOCS_DB), read_only=True)
    except Exception as e:
        print(f"[guidance] era_docs connect error: {e}", flush=True)
        return None


def _safe_float(v) -> Optional[float]:
    """Convert DuckDB numeric to Python float, returns None if null/invalid/nan/inf."""
    if v is None:
        return None
    try:
        f = float(v)
        return None if (math.isnan(f) or math.isinf(f)) else f
    except (TypeError, ValueError):
        return None


def _safe_int(v) -> Optional[int]:
    """Convert DuckDB integer to Python int, returns None if null/invalid."""
    if v is None:
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


# ══════════════════════════════════════════════════════════════════════════════
#  ROUTE
# ══════════════════════════════════════════════════════════════════════════════
@router.get("/api/in-guidance/{ticker}")
def get_in_guidance(ticker: str):
    """
    Returns analyst consensus estimates + price targets + Claude AI narrative
    for an NSE-listed company.  Requires in_guidance.duckdb
    (run: python3 in_guidance.py --symbol TICKER).
    """
    sym = ticker.upper().strip()
    print(f"[guidance] Request for {sym}", flush=True)

    try:
        gcon = _get_gcon()

        result = {
            "symbol":            sym,
            "analyst_estimates": {},
            "price_targets":     None,
            "narrative":         None,
            "note":              None,
        }

        if gcon is None:
            result["note"] = "analyst_estimates_unavailable"
            return JSONResponse(result)

        # ── 1. Analyst consensus estimates (max 60 days old) ─────────────────
        est_rows = gcon.execute("""
            SELECT metric, period, period_label, avg_estimate,
                   low_estimate, high_estimate, num_analysts, growth_pct,
                   fetched_at
            FROM   analyst_estimates
            WHERE  symbol = ?
              AND  fetched_at >= NOW() - INTERVAL 60 DAY
            ORDER  BY metric, period
        """, [sym]).fetchall()

        print(f"[guidance] {sym}: {len(est_rows)} estimate rows found (≤60 days old)", flush=True)

        # If nothing recent → treat as unavailable (stale data is misleading)
        if not est_rows:
            result["note"] = "analyst_estimates_unavailable"
            return JSONResponse(result)

        estimates: dict = {}
        latest_fetch: str = ""
        for metric, period, label, avg, low, high, n, growth, fetched_at in est_rows:
            estimates.setdefault(str(metric), {})[str(period)] = {
                "period_label": str(label) if label is not None else "",
                "avg":          _safe_float(avg),
                "low":          _safe_float(low),
                "high":         _safe_float(high),
                "analysts":     _safe_int(n),
                "growth_pct":   _safe_float(growth),
                # quarterly flag so narrative knows not to annualise
                "is_quarterly": str(period) in ("0q", "+1q", "-1q"),
            }
            if fetched_at and str(fetched_at)[:10] > latest_fetch:
                latest_fetch = str(fetched_at)[:10]

        result["analyst_estimates"] = estimates
        result["data_as_of"] = latest_fetch

        if not estimates:
            result["note"] = "analyst_estimates_unavailable"
            return JSONResponse(result)

        # ── 2. Price targets ──────────────────────────────────────────────────
        pt = gcon.execute("""
            SELECT mean_target, median_target, high_target, low_target, num_analysts
            FROM   price_targets
            WHERE  symbol = ?
        """, [sym]).fetchone()
        if pt:
            result["price_targets"] = {
                "mean":     _safe_float(pt[0]),
                "median":   _safe_float(pt[1]),
                "high":     _safe_float(pt[2]),
                "low":      _safe_float(pt[3]),
                "analysts": _safe_int(pt[4]),
            }

        print(f"[guidance] {sym}: price_targets={'yes' if result['price_targets'] else 'no'}", flush=True)

        # ── 3. Trendlyne broker recommendations ───────────────────────────────
        result["broker_calls"]   = []
        result["broker_summary"] = None

        _BROKER_DB = Path(__file__).parent.parent / "in_guidance.duckdb"
        try:
            # Re-use same gcon (already connected to in_guidance.duckdb)
            # Check table exists before querying
            tables_exist = {
                r[0] for r in gcon.execute("SHOW TABLES").fetchall()
            }
            if "broker_recommendations" in tables_exist:
                import datetime as _dt
                _today = _dt.date.today()
                # Show from 1st of previous month to today
                # e.g. on 21 May → from 1 Apr; on 5 Jan → from 1 Dec prev year
                if _today.month == 1:
                    cutoff = _dt.date(_today.year - 1, 12, 1).isoformat()
                else:
                    cutoff = _dt.date(_today.year, _today.month - 1, 1).isoformat()

                broker_rows = gcon.execute("""
                    SELECT report_date, broker, recommendation,
                           target_price, ltp, upside_pct, pdf_url
                    FROM   broker_recommendations
                    WHERE  symbol = ?
                      AND  report_date >= ?
                    ORDER  BY report_date ASC
                    LIMIT  100
                """, [sym, cutoff]).fetchall()

                if broker_rows:
                    calls = []
                    buy_cnt = hold_cnt = sell_cnt = 0
                    targets = []
                    for rdate, broker, rec, tgt, ltp_v, upside, pdf in broker_rows:
                        calls.append({
                            "date":           str(rdate),
                            "broker":         str(broker),
                            "recommendation": str(rec) if rec else None,
                            "target_price":   _safe_float(tgt),
                            "ltp":            _safe_float(ltp_v),
                            "upside_pct":     _safe_float(upside),
                            "pdf_url":        str(pdf) if pdf else None,
                        })
                        r_upper = (rec or "").lower()
                        if "buy" in r_upper:
                            buy_cnt += 1
                        elif "hold" in r_upper or "neutral" in r_upper:
                            hold_cnt += 1
                        elif "sell" in r_upper or "reduce" in r_upper:
                            sell_cnt += 1
                        if tgt:
                            v = _safe_float(tgt)
                            if v:
                                targets.append(v)

                    result["broker_calls"] = calls
                    result["broker_summary"] = {
                        "buy":        buy_cnt,
                        "hold":       hold_cnt,
                        "sell":       sell_cnt,
                        "avg_target": round(sum(targets) / len(targets), 2) if targets else None,
                        "as_of":      str(broker_rows[0][0]) if broker_rows else None,
                    }
                    print(
                        f"[guidance] {sym}: {len(calls)} broker calls "
                        f"(buy={buy_cnt} hold={hold_cnt} sell={sell_cnt})",
                        flush=True
                    )
        except Exception as br_err:
            print(f"[guidance] broker_calls error for {sym}: {br_err}", flush=True)

        # ── 3.5 ERA forward layer: management guidance (concall) + order book ──
        result["management_guidance"] = None
        result["order_book"] = None
        dcon = None
        try:
            dcon = _get_docs_con()
            if dcon is not None:
                import json as _json
                from db_connection import qry as _qry

                def _jl(x):
                    try:
                        return _json.loads(x) if x else []
                    except Exception:
                        return []

                fo = dcon.execute(
                    "SELECT sector, outlook, guidance, highlights, transcript_date "
                    "FROM forward_outlook WHERE symbol = ?", [sym]).fetchone()
                if fo:
                    _src = None
                    try:
                        _sr = dcon.execute(
                            "SELECT url FROM doc_registry WHERE symbol=? "
                            "AND doc_type IN ('concall','General Updates') "
                            "AND CAST(doc_date AS VARCHAR)=? ORDER BY raw_tokens DESC LIMIT 1",
                            [sym, str(fo[4])]).fetchone()
                        if _sr and _sr[0] and str(_sr[0]).startswith("http"):
                            _src = str(_sr[0])
                    except Exception:
                        pass
                    result["management_guidance"] = {
                        "sector":          fo[0],
                        "outlook":         fo[1],
                        "guidance":        _jl(fo[2]),
                        "highlights":      _jl(fo[3]),
                        "transcript_date": str(fo[4]) if fo[4] else None,
                        "source_url":      _src,
                    }

                ob = dcon.execute(
                    "SELECT latest_order_book_cr, latest_book_date, inflow_2025_cr, "
                    "inflow_2026_cr, n_filings FROM order_company_summary WHERE symbol = ?",
                    [sym]).fetchone()
                if ob:
                    book = _safe_float(ob[0]); i25 = _safe_float(ob[2])
                    finr = _qry("SELECT revenue, net_profit, shares_outstanding FROM financials "
                                "WHERE symbol=? AND period='annual' ORDER BY year DESC LIMIT 1", [sym])
                    pxr  = _qry("SELECT close FROM prices WHERE symbol=? ORDER BY date DESC LIMIT 1", [sym])
                    secr = _qry("SELECT sector FROM companies WHERE symbol=?", [sym])
                    revenue = _safe_float(finr[0][0]) if finr else None
                    netp    = _safe_float(finr[0][1]) if finr else None
                    shares  = _safe_float(finr[0][2]) if finr else None
                    close   = _safe_float(pxr[0][0]) if pxr else None
                    sct     = secr[0][0] if secr else None
                    pem_r   = _qry("SELECT value FROM sector_benchmarks WHERE sector=? AND metric='pe_median'", [sct]) if sct else None
                    pe_med  = _safe_float(pem_r[0][0]) if pem_r else None
                    mcap = (close * shares / 1e7) if (close and shares) else None
                    pe   = (mcap / netp) if (mcap and netp and netp > 0) else None
                    def _pct(a, b): return round(a / b * 100, 1) if (a and b) else None
                    bm = _pct(book, mcap); im = _pct(i25, mcap)
                    quality = ("review_high_ratio" if ((bm and bm > 200) or (im and im > 200))
                               else ("review_microcap" if (mcap and mcap < 200) else "ok"))
                    _osrc = []
                    try:
                        for _dt, _u in dcon.execute(
                            "SELECT date, url FROM order_sources WHERE symbol=? "
                            "AND url IS NOT NULL AND url <> '' ORDER BY date DESC LIMIT 3",
                            [sym]).fetchall():
                            _osrc.append({"date": str(_dt), "url": str(_u)})
                    except Exception:
                        pass
                    result["order_book"] = {
                        "sources":           _osrc,
                        "order_book_cr":     book,
                        "book_date":         str(ob[1]) if ob[1] else None,
                        "inflow_2025_cr":    i25,
                        "n_filings":         _safe_int(ob[4]),
                        "mcap_cr":           round(mcap, 1) if mcap else None,
                        "revenue_cr":        revenue,
                        "pe":                round(pe, 1) if pe else None,
                        "sector_pe_median":  pe_med,
                        "book_pct_mcap":     bm,
                        "inflow25_pct_mcap": im,
                        "book_x_revenue":    round(book / revenue, 2) if (book and revenue and revenue > 0) else None,
                        "pe_vs_sector":      round(pe / pe_med, 2) if (pe and pe_med and pe_med > 0) else None,
                        "quality":           quality,
                    }
        except Exception as fl_err:
            print(f"[guidance] forward-layer error for {sym}: {fl_err}", flush=True)
        finally:
            if dcon is not None:
                try:
                    dcon.close()
                except Exception:
                    pass

        # ── 4. Claude Haiku narrative ─────────────────────────────────────────
        api_key = os.getenv("ANTHROPIC_API_KEY", "")
        if api_key:
            try:
                import anthropic as _ant
                from db_connection import qry

                est     = result["analyst_estimates"]
                pt_data = result["price_targets"]

                co_row  = qry("SELECT company_name, sector FROM companies WHERE symbol=?", [sym])
                co_name = co_row[0][0] if co_row else sym
                sector  = co_row[0][1] if co_row else "Unknown"
                px_row  = qry("SELECT close FROM prices WHERE symbol=? ORDER BY date DESC LIMIT 1", [sym])
                cmp     = float(px_row[0][0]) if px_row else None
                cmp_str = f"₹{cmp:,.2f}" if cmp else "N/A"

                # Use same fallback logic as frontend: annual → quarterly → first available
                def _pick(d: dict, *keys):
                    for k in keys:
                        v = d.get(k)
                        if v: return v
                    vals = list(d.values())
                    return vals[0] if vals else {}

                eps_d    = est.get("eps")     or {}
                rev_d    = est.get("revenue") or {}
                eps_now  = _pick(eps_d,  "0y", "0q")
                eps_next = _pick(eps_d,  "+1y", "+1q")
                rev_now  = _pick(rev_d,  "0y", "0q")
                rev_next = _pick(rev_d,  "+1y", "+1q")

                # Skip narrative if data is too sparse to be meaningful
                has_annual_eps = (eps_d.get("0y", {}).get("avg") or 0) != 0
                has_annual_rev = (rev_d.get("0y", {}).get("avg") or 0) != 0
                has_eps = (eps_now.get("avg") or 0) != 0 or (eps_next.get("avg") or 0) != 0
                has_rev = (rev_now.get("avg") or 0) != 0 or (rev_next.get("avg") or 0) != 0
                total_analysts = max(
                    eps_now.get("analysts") or 0,
                    rev_now.get("analysts") or 0,
                )

                if not has_eps and not has_rev:
                    result["note"] = "analyst_estimates_unavailable"
                    print(f"[guidance] {sym}: skipping narrative — no meaningful estimates", flush=True)
                    return JSONResponse(result)

                # Only quarterly data available — skip narrative (can't annualise)
                if not has_annual_eps and not has_annual_rev and eps_now.get("is_quarterly"):
                    print(f"[guidance] {sym}: skipping narrative — quarterly data only, no annual estimates", flush=True)
                    return JSONResponse(result)

                def _fmt_rev(v):
                    if not v: return "N/A"
                    if v >= 100_000: return f"₹{v/100_000:.2f}L Cr"
                    if v >= 1_000:   return f"₹{v/1_000:.1f}K Cr"
                    return f"₹{v:.0f} Cr"

                # Label periods correctly — quarterly estimates must not be described as annual
                now_label  = "current quarter" if eps_now.get("is_quarterly")  else "current FY"
                next_label = "next quarter"    if eps_next.get("is_quarterly") else "next FY"
                rnow_label  = "current quarter" if rev_now.get("is_quarterly")  else "current FY"
                rnext_label = "next quarter"    if rev_next.get("is_quarterly") else "next FY"

                facts = (
                    f"Company: {co_name} ({sym}), Sector: {sector}\n"
                    f"Current market price: {cmp_str}\n\n"
                    f"ANALYST CONSENSUS ({total_analysts} analysts):\n"
                    f"- EPS {now_label}:     ₹{eps_now.get('avg', 0) or 0:.2f}"
                    f"  ({eps_now.get('growth_pct', 0) or 0:+.1f}% YoY)\n"
                    f"- EPS {next_label}:        ₹{eps_next.get('avg', 0) or 0:.2f}"
                    f"  ({eps_next.get('growth_pct', 0) or 0:+.1f}% YoY)\n"
                    f"- Revenue {rnow_label}: {_fmt_rev(rev_now.get('avg'))}"
                    f"  ({rev_now.get('growth_pct', 0) or 0:+.1f}% YoY)\n"
                    f"- Revenue {rnext_label}:    {_fmt_rev(rev_next.get('avg'))}"
                    f"  ({rev_next.get('growth_pct', 0) or 0:+.1f}% YoY)\n"
                ) + (
                    f"- Analyst price target: ₹{pt_data['mean']:.0f} mean"
                    f"  (range ₹{pt_data['low']:.0f}–₹{pt_data['high']:.0f})"
                    if pt_data and pt_data.get("mean") else ""
                )

                client = _ant.Anthropic(api_key=api_key)
                resp   = client.messages.create(
                    model="claude-haiku-4-5-20251001",
                    max_tokens=300,
                    system=(
                        "You are a financial analyst assistant covering Indian equities. "
                        "Given structured data about a stock's forward estimates, write a "
                        "3–4 sentence plain-English summary a retail investor can understand. "
                        "Cover: (1) what analysts expect for earnings and revenue growth, "
                        "(2) what the consensus implies for the stock price vs. today, "
                        "(3) one key insight from the growth trajectory. "
                        "Be specific with numbers. Use ₹ and crores. "
                        "No bullet points. No jargon. No disclaimers."
                    ),
                    messages=[{"role": "user", "content": facts}],
                )
                result["narrative"] = resp.content[0].text.strip()
                print(f"[guidance] {sym}: narrative generated OK", flush=True)

            except Exception as narr_err:
                print(f"[guidance] narrative error for {sym}: {narr_err}", flush=True)
                traceback.print_exc()

        print(f"[guidance] {sym}: returning result OK", flush=True)
        return JSONResponse(result)

    except BaseException as e:
        tb = traceback.format_exc()
        print(f"[guidance] FATAL {type(e).__name__} for {sym}: {e}\n{tb}", flush=True)
        return JSONResponse({
            "symbol":            sym,
            "analyst_estimates": {},
            "price_targets":     None,
            "narrative":         None,
            "note":              f"Server error: {type(e).__name__}: {e}",
        })
