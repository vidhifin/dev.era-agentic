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

        # ── 1. Analyst consensus estimates (max 90 days old) ─────────────────
        est_rows = gcon.execute("""
            SELECT metric, period, period_label, avg_estimate,
                   low_estimate, high_estimate, num_analysts, growth_pct,
                   fetched_at
            FROM   analyst_estimates
            WHERE  symbol = ?
              AND  fetched_at >= NOW() - INTERVAL 90 DAY
            ORDER  BY metric, period
        """, [sym]).fetchall()

        print(f"[guidance] {sym}: {len(est_rows)} estimate rows found (≤90 days old)", flush=True)

        # If nothing recent, check if stale data exists
        if not est_rows:
            stale = gcon.execute("""
                SELECT MAX(fetched_at) FROM analyst_estimates WHERE symbol = ?
            """, [sym]).fetchone()
            stale_date = stale[0] if stale else None
            if stale_date:
                result["note"] = "analyst_estimates_stale"
                result["data_as_of"] = str(stale_date)[:10]
            else:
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

        # ── 3. Claude Haiku narrative ─────────────────────────────────────────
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
