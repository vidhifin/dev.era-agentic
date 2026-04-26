"""
Valuation Route — FastAPI wrapper around equity_analyst.py
==========================================================

Routes:
  POST /api/valuation          — run full valuation (JSON response)
  GET  /api/valuation/{ticker}/excel  — download Excel report
  GET  /valuation              — serve the valuation dashboard HTML page

Data source priority:
  1. LocalDBFetcher  (india_market.duckdb — fast, offline)
  2. ScreenerFetcher (screener.in live scrape — slower, more complete)
"""

import os
import sys
import io
import tempfile
import traceback
from pathlib import Path
from typing import Optional

from fastapi import APIRouter
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel

# ── Resolve equity_analyst package path ──────────────────────────────────────
_ERA_SERVER_DIR = Path(__file__).parent          # era-agentic/era-server/
_PROJECT_DIR    = _ERA_SERVER_DIR.parent         # era-agentic/
_EA_DIR         = _PROJECT_DIR.parent / "equity_analyst"  # Desktop/ERA/equity_analyst/

for _p in [str(_EA_DIR), str(_PROJECT_DIR)]:
    if _p not in sys.path:
        sys.path.insert(0, _p)

# ── Import equity_analyst components ─────────────────────────────────────────
try:
    from equity_analyst import (
        FinancialDataExtractor, classify_company,
        VALUATION_METHODS, run_all_models,
        generate_explanation, generate_excel,
        METHOD_PLAIN,
        INDIA_RISK_FREE_RATE, INDIA_MARKET_PREMIUM, INDIA_TERMINAL_GROWTH,
    )
    from local_db_fetcher import LocalDBFetcher
    _EA_AVAILABLE = True
    print("[Valuation] equity_analyst loaded OK", flush=True)
except ImportError as _e:
    _EA_AVAILABLE = False
    print(f"[Valuation] WARNING: equity_analyst not importable: {_e}", flush=True)

try:
    from equity_analyst import ScreenerFetcher
    _SCREENER_AVAILABLE = True
except ImportError:
    _SCREENER_AVAILABLE = False


router = APIRouter()

_VALUATION_HTML = _PROJECT_DIR / "valuation.html"


# ── Request / Response models ─────────────────────────────────────────────────
class ValuationRequest(BaseModel):
    ticker:           str
    use_local_db:     bool    = True   # prefer DuckDB; falls back to Screener.in
    consolidated:     bool    = True
    override_type:    Optional[str] = None
    risk_free_rate:   float   = INDIA_RISK_FREE_RATE   if _EA_AVAILABLE else 0.07
    equity_risk_prem: float   = INDIA_MARKET_PREMIUM   if _EA_AVAILABLE else 0.065
    terminal_growth:  float   = INDIA_TERMINAL_GROWTH  if _EA_AVAILABLE else 0.05


# ── Helpers ───────────────────────────────────────────────────────────────────
def _not_available():
    return JSONResponse(
        status_code=503,
        content={"error": "equity_analyst module not found. "
                          "Ensure Desktop/ERA/equity_analyst/ exists."}
    )


def _result_to_dict(r) -> dict:
    """Convert a ValuationResult to a JSON-safe dict."""
    details = {k: v for k, v in r.details.items() if not k.startswith("_")}
    plain   = METHOD_PLAIN.get(r.method, ("", "")) if _EA_AVAILABLE else ("", "")
    return {
        "method":      r.method,
        "iv":          round(r.iv, 2),
        "px":          round(r.px, 2),
        "upside":      round(r.upside, 2),
        "verdict":     r.verdict,
        "approach":    plain[0],
        "description": plain[1],
        "details":     details,
    }


# ══════════════════════════════════════════════════════════════════════════════
#  POST /api/valuation
# ══════════════════════════════════════════════════════════════════════════════
@router.post("/api/valuation")
async def run_valuation(req: ValuationRequest):
    """
    Run full equity valuation for a ticker.
    Returns JSON with verdict, IV range, per-model results, and key metrics.
    Can take 5–60 seconds depending on data source (DuckDB vs Screener.in).
    """
    if not _EA_AVAILABLE:
        return _not_available()

    ticker = req.ticker.upper().strip().replace(".NS", "").replace(".BO", "")
    if not ticker:
        return JSONResponse(status_code=400, content={"error": "ticker is required"})

    import equity_analyst as ea
    ea.INDIA_RISK_FREE_RATE  = req.risk_free_rate
    ea.INDIA_MARKET_PREMIUM  = req.equity_risk_prem
    ea.INDIA_TERMINAL_GROWTH = req.terminal_growth

    # ── Fetch raw data ────────────────────────────────────────────────────────
    raw = None
    source_used = None

    if req.use_local_db:
        try:
            raw = LocalDBFetcher(ticker).fetch()
            source_used = "local_db"
        except Exception as e:
            print(f"[Valuation] LocalDBFetcher failed for {ticker}: {e}", flush=True)

    if raw is None and _SCREENER_AVAILABLE:
        try:
            raw = ScreenerFetcher(ticker, consolidated=req.consolidated).fetch()
            source_used = "screener"
        except Exception as e:
            return JSONResponse(
                status_code=502,
                content={"error": f"Data fetch failed: {e}"}
            )

    if raw is None:
        return JSONResponse(
            status_code=404,
            content={"error": f"No data found for {ticker}. "
                              "Check the ticker symbol or ensure DuckDB is populated."}
        )

    # ── Classify & run models ─────────────────────────────────────────────────
    try:
        ctype = (req.override_type
                 if req.override_type and req.override_type != "Auto-Detect"
                 else classify_company(raw["company_info"]))

        methods = VALUATION_METHODS[ctype]
        ext     = FinancialDataExtractor(raw)
        results = run_all_models(ext, ctype, methods)
        expl    = generate_explanation(
            raw["company_info"].get("name", ticker), ctype, results,
            raw.get("key_metrics", {})
        )
    except Exception as e:
        traceback.print_exc()
        return JSONResponse(
            status_code=500,
            content={"error": f"Valuation failed: {e}"}
        )

    # ── Build response ────────────────────────────────────────────────────────
    km   = raw.get("key_metrics", {})
    info = raw.get("company_info", {})

    return {
        "ticker":       ticker,
        "company_name": info.get("name", ticker),
        "sector":       info.get("sector", ""),
        "company_type": ctype,
        "source":       source_used,
        "fetch_date":   raw.get("fetch_date", ""),
        "current_price": km.get("current_price"),
        "market_cap_cr": km.get("market_cap_cr"),
        "pe_ratio":      km.get("pe_ratio"),
        "eps":           km.get("eps"),
        "roe":           km.get("roe"),
        "book_value":    km.get("book_value"),
        "high_52w":      km.get("high_52w"),
        "low_52w":       km.get("low_52w"),
        "dividend_yield":km.get("dividend_yield"),
        "overall_verdict": expl.get("overall", ""),
        "iv_avg":   round(expl.get("iv_avg", 0), 2),
        "iv_low":   round(expl.get("iv_low", 0), 2),
        "iv_high":  round(expl.get("iv_high", 0), 2),
        "upside":   round(expl.get("upside", 0), 2),
        "models":   [_result_to_dict(r) for r in results],
        "plain_results": expl.get("plain_results", []),
        "metrics_plain": expl.get("metrics_plain", []),
        "risks":         expl.get("risks", []),
        "shareholding":  raw.get("shareholding", {}),
        "assumptions": {
            "risk_free_rate":   req.risk_free_rate,
            "equity_risk_prem": req.equity_risk_prem,
            "terminal_growth":  req.terminal_growth,
        },
        "financials": {
            "profit_loss":   raw.get("profit_loss",   {"headers": [], "rows": {}}),
            "balance_sheet": raw.get("balance_sheet", {"headers": [], "rows": {}}),
            "cash_flow":     raw.get("cash_flow",     {"headers": [], "rows": {}}),
        },
    }


# ══════════════════════════════════════════════════════════════════════════════
#  GET /api/valuation/{ticker}/excel
# ══════════════════════════════════════════════════════════════════════════════
@router.get("/api/valuation/{ticker}/excel")
async def download_excel(
    ticker:         str,
    use_local_db:   bool  = True,
    consolidated:   bool  = True,
    override_type:  str   = None,
):
    """Generate and stream the Excel valuation report."""
    if not _EA_AVAILABLE:
        return _not_available()

    ticker = ticker.upper().strip().replace(".NS", "").replace(".BO", "")

    raw = None
    if use_local_db:
        try:
            raw = LocalDBFetcher(ticker).fetch()
        except Exception:
            pass

    if raw is None and _SCREENER_AVAILABLE:
        try:
            raw = ScreenerFetcher(ticker, consolidated=consolidated).fetch()
        except Exception as e:
            return JSONResponse(status_code=502, content={"error": str(e)})

    if raw is None:
        return JSONResponse(status_code=404, content={"error": f"No data for {ticker}"})

    try:
        ctype   = (override_type if override_type and override_type != "Auto-Detect"
                   else classify_company(raw["company_info"]))
        methods = VALUATION_METHODS[ctype]
        ext     = FinancialDataExtractor(raw)
        results = run_all_models(ext, ctype, methods)
        expl    = generate_explanation(
            raw["company_info"].get("name", ticker), ctype, results,
            raw.get("key_metrics", {})
        )

        # Write to a temp file then stream it
        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as tmp:
            tmp_path = tmp.name

        generate_excel(raw, ctype, results, expl, ext, methods, tmp_path)

        from datetime import datetime
        fname = f"{ticker}_equity_report_{datetime.now().strftime('%Y%m%d')}.xlsx"

        def _iter():
            with open(tmp_path, "rb") as f:
                yield from iter(lambda: f.read(65536), b"")
            os.unlink(tmp_path)

        return StreamingResponse(
            _iter(),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )

    except Exception as e:
        traceback.print_exc()
        return JSONResponse(status_code=500, content={"error": str(e)})


# ══════════════════════════════════════════════════════════════════════════════
#  GET /valuation  — serve the standalone valuation dashboard
# ══════════════════════════════════════════════════════════════════════════════
@router.get("/valuation")
def valuation_page():
    """Serve the valuation dashboard HTML page."""
    if _VALUATION_HTML.exists():
        return FileResponse(str(_VALUATION_HTML))
    return JSONResponse(
        {"error": "valuation.html not found in project root"},
        status_code=404
    )
