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

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel
from auth import require_analyst

# ── Resolve equity_analyst package path ──────────────────────────────────────
_ERA_SERVER_DIR = Path(__file__).parent          # era-agentic/era-server/
_PROJECT_DIR    = _ERA_SERVER_DIR.parent         # era-agentic/
_EA_DIR         = _PROJECT_DIR / "equity_analyst"  # era-agentic/equity_analyst/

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
        INDIA_CORPORATE_TAX, SECTOR_BETAS, SECTOR_BENCHMARKS,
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

    # ── DCF: pass projection array + full-trace object ────────────────────
    projections = None
    dcf_trace   = None
    if r.method == "DCF" and "_proj_fcf" in r.details:
        d        = r.details
        gr       = d.get("_gr", [])
        proj_fcf = d.get("_proj_fcf", [])
        pv_f     = d.get("_pv_f", [])
        yrs      = d.get("_yrs", len(proj_fcf))
        wacc     = d.get("_wacc", 0)
        cum      = 0.0
        rows     = []
        for i in range(yrs):
            cum += pv_f[i] if i < len(pv_f) else 0
            rows.append({
                "year":       i + 1,
                "growth_pct": round(gr[i] * 100, 2) if i < len(gr) else 0,
                "fcf":        round(proj_fcf[i], 0) if i < len(proj_fcf) else 0,
                "discount":   round(1 / (1 + wacc) ** (i + 1), 4) if wacc else 0,
                "pv_fcf":     round(pv_f[i], 0) if i < len(pv_f) else 0,
                "cum_pv":     round(cum, 0),
            })
        projections = rows

        # Full-trace object with every intermediate scalar
        fcf_h = d.get("_fcf_h", [])
        rev_h = d.get("_rev_h", [])
        sh    = d.get("_sh", 0)
        eq_cr = d.get("_eq_cr", 0)
        px    = r.px or 0
        iv_ps = eq_cr / sh if sh else 0

        dcf_trace = {
            # Step 1 — WACC
            "rf":          round(d.get("_rf", 0), 4),
            "erp":         round(d.get("_erp", 0), 4),
            "beta":        round(d.get("_beta", 0), 2),
            "ke":          round(d.get("_ke", 0), 4),
            "interest":    round(d.get("_interest", 0), 0),
            "debt":        round(d.get("_d_cr", 0), 0),
            "kd_pre":      round(d.get("_kd_pre", 0), 4),
            "tax":         round(d.get("_tax", 0), 4),
            "kd_aft":      round(d.get("_kd_aft", 0), 4),
            "mkt_cap":     round(d.get("_mkt_cap", 0), 0),
            "ew":          round(d.get("_ew", 0), 4),
            "dw":          round(d.get("_dw", 0), 4),
            "wacc":        round(wacc, 4),
            # Step 2 — FCF history
            "fcf_history": [round(f, 0) for f in fcf_h],
            "rev_history": [round(v, 0) for v in rev_h],
            "rev_cagr":    round((d.get("_rev_cagr", 0)) * 100, 2),
            "base_fcf":    round(d.get("_base", 0), 0),
            "base_method": details.get("Base FCF Method", ""),
            "h_grow":      round(d.get("_h_grow", 0) * 100, 2),
            # Step 4 — Terminal value
            "tg":          round(d.get("_tg", 0), 4),
            "tv":          round(d.get("_tv", 0), 0),
            "pv_t":        round(d.get("_pv_t", 0), 0),
            # Steps 5-7 — EV bridge
            "pv_fcfs":     round(d.get("_pv_fcf_sum", 0), 0),
            "ev":          round(d.get("_ev", 0), 0),
            "cash":        round(d.get("_cash_cr", 0), 0),
            "equity_val":  round(eq_cr, 0),
            "shares":      round(sh, 2),
            "iv":          round(iv_ps, 0),
            "px":          round(px, 0),
            "upside":      round((iv_ps / px - 1) * 100, 1) if px else 0,
        }

    # ── Bank FCFE DCF: projection table (same pattern as standard DCF) ────────
    bank_fcfe_projections = None
    if r.method == "Bank FCFE DCF" and "_proj_fcfe" in r.details:
        d        = r.details
        gr       = d.get("_gr", [])
        proj_fcfe= d.get("_proj_fcfe", [])
        pv_f     = d.get("_pv_f", [])
        yrs      = d.get("_yrs", len(proj_fcfe))
        ke       = d.get("_ke", 0)
        cum      = 0.0
        bfrows   = []
        for i in range(yrs):
            cum += pv_f[i] if i < len(pv_f) else 0
            bfrows.append({
                "year":       i + 1,
                "growth_pct": round(gr[i] * 100, 2) if i < len(gr) else 0,
                "fcfe":       round(proj_fcfe[i], 0) if i < len(proj_fcfe) else 0,
                "discount":   round(1 / (1 + ke) ** (i + 1), 4) if ke else 0,
                "pv_fcfe":    round(pv_f[i], 0) if i < len(pv_f) else 0,
                "cum_pv":     round(cum, 0),
            })
        bank_fcfe_projections = bfrows

    # ── Per-model trace objects (raw scalars for step-by-step dashboard) ───────
    def _raw(key, default=0):
        return r.details.get(key, default)

    model_trace = None
    if r.method == "P/B + Excess Return":
        model_trace = {
            "rf": round(_raw("_rf"), 4), "erp": round(_raw("_erp"), 4),
            "beta": round(_raw("_beta"), 2), "ke": round(_raw("_ke"), 4),
            "roe": round(_raw("_roe"), 4), "g": round(_raw("_g"), 4),
            "jpb": round(_raw("_jpb"), 4), "bvps": round(_raw("_bvps"), 2),
            "cur_pb": round(_raw("_cur_pb"), 2), "iv": round(_raw("_iv"), 0),
        }
    elif r.method == "DDM":
        model_trace = {
            "rf": round(_raw("_rf"), 4), "erp": round(_raw("_erp"), 4),
            "ke": round(_raw("_ke"), 4), "dps": round(_raw("_dps"), 2),
            "d1": round(_raw("_d1"), 2), "g": round(_raw("_g"), 4),
            "iv": round(_raw("_iv"), 0),
        }
    elif r.method == "P/E Multiple":
        model_trace = {
            "eps": round(_raw("_eps"), 2), "target_pe": round(_raw("_target_pe"), 1),
            "cur_pe": round(_raw("_cur_pe"), 1), "sh": round(_raw("_sh"), 2),
            "iv": round(_raw("_iv"), 0),
        }
    elif r.method == "EV/EBITDA":
        model_trace = {
            "ebitda": round(_raw("_ebitda"), 0), "mult": round(_raw("_mult"), 1),
            "cur_mult": round(_raw("_cur_mult"), 1), "tgt_ev": round(_raw("_tgt_ev"), 0),
            "cur_ev": round(_raw("_cur_ev"), 0), "debt": round(_raw("_debt"), 0),
            "cash": round(_raw("_cash"), 0), "mkt": round(_raw("_mkt"), 0),
            "sh": round(_raw("_sh"), 2), "eq_cr": round(_raw("_eq_cr"), 0),
            "iv": round(_raw("_iv"), 0),
        }
    elif r.method == "EV/Revenue":
        model_trace = {
            "rev": round(_raw("_rev"), 0), "mult": round(_raw("_mult"), 1),
            "cur_mult": round(_raw("_cur_mult"), 1), "tgt_ev": round(_raw("_tgt_ev"), 0),
            "cur_ev": round(_raw("_cur_ev"), 0), "debt": round(_raw("_debt"), 0),
            "cash": round(_raw("_cash"), 0), "mkt": round(_raw("_mkt"), 0),
            "sh": round(_raw("_sh"), 2), "eq_cr": round(_raw("_eq_cr"), 0),
            "iv": round(_raw("_iv"), 0),
        }
    elif r.method == "Bank FCFE DCF" and bank_fcfe_projections is not None:
        d = r.details
        err      = d.get("_err", 0)
        ke_b     = d.get("_ke", 0)
        tg_b     = d.get("_tg", 0)
        base_ni  = d.get("_base_ni", 0)
        pv_fcfs  = sum(d.get("_pv_f", []))
        tv_b     = 0
        if bank_fcfe_projections:
            last_fcfe = bank_fcfe_projections[-1]["fcfe"]
            tv_b = last_fcfe * (1 + tg_b) / (ke_b - tg_b) if ke_b > tg_b else 0
        pv_t_b = tv_b / (1 + ke_b) ** 10 if ke_b else 0
        model_trace = {
            "rf":       round(INDIA_RISK_FREE_RATE, 4),
            "erp":      round(INDIA_MARKET_PREMIUM, 4),
            "beta":     round(SECTOR_BETAS.get("Banks", 0.9), 2),
            "ke":       round(ke_b, 4),
            "err":      round(err, 4),
            "roe":      round(d.get("_roe_used", 0), 4) if "_roe_used" in d else None,
            "g_explicit": round(d.get("_g_explicit", 0), 4) if "_g_explicit" in d else None,
            "tg":       round(tg_b, 4),
            "base_ni":  round(base_ni, 0),
            "base_fcfe":round(base_ni * (1 - err), 0),
            "pv_fcfs":  round(pv_fcfs, 0),
            "tv":       round(tv_b, 0),
            "pv_t":     round(pv_t_b, 0),
            "equity_val": round(pv_fcfs + pv_t_b, 0),
            "shares":   round(d.get("_sh_raw", 0), 2) if "_sh_raw" in d else None,
            "iv":       round(r.iv, 0),
        }

    return {
        "method":      r.method,
        "iv":          round(r.iv, 2),
        "px":          round(r.px, 2),
        "upside":      round(r.upside, 2),
        "verdict":     r.verdict,
        "approach":    plain[0],
        "description": plain[1],
        "details":     details,
        "projections": projections,
        "dcf_trace":   dcf_trace,
        "bank_fcfe_projections": bank_fcfe_projections,
        "model_trace": model_trace,
    }


# ══════════════════════════════════════════════════════════════════════════════
#  POST /api/valuation
# ══════════════════════════════════════════════════════════════════════════════
@router.post("/api/valuation")
async def run_valuation(req: ValuationRequest, _role: str = Depends(require_analyst)):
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
            "risk_free_rate":    req.risk_free_rate,
            "equity_risk_prem":  req.equity_risk_prem,
            "terminal_growth":   req.terminal_growth,
            "corporate_tax":     INDIA_CORPORATE_TAX if _EA_AVAILABLE else 0.25,
            "beta":              SECTOR_BETAS.get(ctype, 1.0) if _EA_AVAILABLE else 1.0,
            "ke":                round(req.risk_free_rate + SECTOR_BETAS.get(ctype, 1.0) * req.equity_risk_prem, 4) if _EA_AVAILABLE else None,
            "sector_multiples":  SECTOR_BENCHMARKS.get(ctype, {}) if _EA_AVAILABLE else {},
            "valuation_methods": VALUATION_METHODS.get(ctype, []) if _EA_AVAILABLE else [],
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
    _role:          str   = Depends(require_analyst),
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
