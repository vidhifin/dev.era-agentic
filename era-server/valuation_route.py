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
import json
import tempfile
import traceback
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel
from auth import get_role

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
        VALUATION_METHODS, run_all_models, select_models_with_rationale,
        generate_explanation, generate_excel,
        METHOD_PLAIN,
        INDIA_RISK_FREE_RATE, INDIA_MARKET_PREMIUM, INDIA_TERMINAL_GROWTH,
        INDIA_CORPORATE_TAX, SECTOR_BETAS, SECTOR_BENCHMARKS,
        reverse_dcf_growth, generate_gap_analysis,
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

# ══════════════════════════════════════════════════════════════════════════════
#  Gap-analysis document enrichment (deterministic — no LLM, read-only era_docs)
# ══════════════════════════════════════════════════════════════════════════════
# generate_gap_analysis() only sees india_market financials. This layer adds the
# *qualitative* "why" from era_docs (annual reports / concalls / filings) — the
# semiconductor foray, order book, debt-free status — by quoting the actual
# source sentence. Nothing is paraphrased or generated; every quote is verbatim.
try:                                          # shared corpus via the single resolver
    import db_config as _dbc_docs             # _PROJECT_DIR already on sys.path (above)
    _DOCS_DB = Path(_dbc_docs.resolve_docs_db())   # read-only → shared era_docs.duckdb
except Exception:
    _DOCS_DB = _PROJECT_DIR / "era_docs.duckdb"    # fallback: checkout symlink

# theme_key, regex, qualitative-card title, severity
_GAP_DOC_THEMES = [
    ("semiconductor",
     r"semiconductor|OSAT|ATMP|compound semiconductor",
     "New growth optionality — semiconductor / OSAT foray", "medium"),
    ("order_book",
     r"unexecuted order book|order book|order intake|order inflow",
     "Order-book momentum", "medium"),
    ("capacity",
     r"capacity expansion|expansion of capacit|expanding (?:its )?(?:production )?capacit|"
     r"new (?:manufacturing )?(?:plant|facilit)|greenfield|brownfield",
     "Capacity expansion underway", "low"),
    ("debt_free",
     r"debt[- ]free|net cash position|deleverag",
     "Debt-free / strong balance sheet", "low"),
]

_SRC_LABEL = {"annual_report": "Annual Report", "concall": "Earnings Call",
              "corp_ann": "Exchange Filing"}


def _gap_snippet(text: str, pat: str, width: int = 320) -> str:
    """Extract a clean ±context window around the first regex match. Verbatim."""
    import re as _re
    rx = _re.compile(pat, _re.I)
    m = rx.search(text or "")
    if not m:
        return ""
    s = max(0, m.start() - 130)
    e = min(len(text), m.end() + width)
    return _re.sub(r"\s+", " ", text[s:e]).strip()


def _enrich_gap_with_docs(ticker: str, gap_reasons: list) -> list:
    """Attach verbatim document evidence to gap cards and append qualitative
    cards. Read-only on era_docs; no LLM; safe no-op on any error."""
    if not ticker:
        return gap_reasons
    try:
        import duckdb
    except Exception:
        return gap_reasons
    if not _DOCS_DB.exists():
        return gap_reasons
    con = None
    try:
        con = duckdb.connect(str(_DOCS_DB), read_only=True)
        sym = ticker.upper()

        # best (annual-report-preferred, earliest) chunk per theme
        theme_hit = {}
        for key, pat, _title, _sev in _GAP_DOC_THEMES:
            try:
                rows = con.execute(
                    "SELECT text, doc_type FROM doc_chunks "
                    "WHERE symbol = ? AND regexp_matches(text, ?, 'i') "
                    "ORDER BY (doc_type = 'annual_report') DESC, chunk_idx ASC LIMIT 1",
                    [sym, pat],
                ).fetchall()
            except Exception:
                rows = []
            if rows:
                quote = _gap_snippet(rows[0][0], pat)
                if quote:
                    theme_hit[key] = {"quote": quote,
                                      "source": _SRC_LABEL.get((rows[0][1] or "").lower(),
                                                               "Company Filing")}

        # structured capex/capacity promise (cleanest single source)
        cap_promise = None
        try:
            pr = con.execute(
                "SELECT promise_text, metric FROM promise_vs_delivery WHERE symbol = ?",
                [sym]).fetchall()
            cap_promise = next((r[0] for r in pr
                                if r[0] and (("capex" in (r[1] or "").lower())
                                             or ("capacity" in (r[1] or "").lower()))), None)
        except Exception:
            pass

        # latest management guidance highlights (forward_outlook)
        guidance = []
        try:
            fo = con.execute(
                "SELECT highlights FROM forward_outlook WHERE symbol = ? "
                "ORDER BY transcript_date DESC LIMIT 1", [sym]).fetchall()
            if fo and fo[0][0]:
                import json as _json
                guidance = _json.loads(fo[0][0]) if isinstance(fo[0][0], str) else (fo[0][0] or [])
        except Exception:
            guidance = []

        # 1) enrich existing cards by title
        for card in gap_reasons:
            t = (card.get("title") or "").lower()
            if "investment cycle" in t or "capex" in t:
                if cap_promise:
                    card["quote"]  = cap_promise
                    card["source"] = "Annual Report (management commentary)"
                else:
                    ev = theme_hit.get("semiconductor") or theme_hit.get("capacity")
                    if ev:
                        card["quote"], card["source"] = ev["quote"], ev["source"]
            elif "revenue growth" in t:
                ev = theme_hit.get("order_book")
                if ev:
                    card["quote"], card["source"] = ev["quote"], ev["source"]

        # 2) append qualitative cards not already covered
        existing = {(c.get("title") or "").lower() for c in gap_reasons}
        for key, pat, title, sev in _GAP_DOC_THEMES:
            if key == "capacity":          # folded into the capex card
                continue
            ev = theme_hit.get(key)
            if not ev or title.lower() in existing:
                continue
            gap_reasons.append({
                "title":     title,
                "detail":    "A qualitative driver the DCF cannot capture — quoted directly from the company's filings:",
                "data":      "",
                "quote":     ev["quote"],
                "source":    ev["source"],
                "direction": "premium",
                "severity":  sev,
            })

        # 3) management guidance card
        if guidance:
            bullets = "  •  ".join(str(h) for h in guidance[:4])
            gap_reasons.append({
                "title":     "Management's forward guidance",
                "detail":    "What management told investors to expect, from the latest earnings call:",
                "data":      "",
                "quote":     bullets,
                "source":    "Earnings Call",
                "direction": "premium",
                "severity":  "medium",
            })

        return gap_reasons
    except Exception as _e:
        print(f"[valuation] gap doc-enrich error: {_e}", flush=True)
        return gap_reasons
    finally:
        if con is not None:
            try:
                con.close()
            except Exception:
                pass

# ── SOTP helper import ────────────────────────────────────────────────────────
try:
    from scrape_promoter_stakes import get_listed_subsidiaries as _get_subs
    _SOTP_AVAILABLE = True
except ImportError:
    _SOTP_AVAILABLE = False

# ── Blended beta cache (from company_betas table) ─────────────────────────────
import time as _time
import db_config as _db_config

_beta_cache: dict  = {}
_beta_cache_ts: float = 0.0
_BETA_TTL: float   = 86400.0   # 24 hours

def _get_blended_beta(ticker: str, ctype: str = None) -> tuple:
    """
    Return (beta_value, beta_source) for a ticker.

    All company types — including banks, insurance, and asset managers — use the
    blended beta from company_betas (50% Blume OLS + 50% Damodaran levered).

    Rationale for removing the bank exception:
      - Damodaran sector betas are calibrated on US/mature markets (Bank Money Center = 0.586).
        Indian banks face higher NPA cycles, RBI rate sensitivity, and credit risk → higher β.
      - Blume-adjusted OLS regression is purely observational (price co-movement vs Nifty 50).
        It requires no Hamada relevering, so the deposit-as-leverage concern doesn't apply.
      - Damodaran levered bank beta is still used as the 50% fundamental anchor.

    Fallback → ext.infer_beta() if table missing or symbol not found.
    Cache refreshes every 24 hours.
    """
    global _beta_cache, _beta_cache_ts

    now = _time.time()
    if now - _beta_cache_ts > _BETA_TTL:
        try:
            con = _db_config.connect(read_only=True)
            rows = con.execute(
                "SELECT symbol, blended_beta FROM company_betas WHERE blended_beta IS NOT NULL"
            ).fetchall()
            con.close()
            _beta_cache    = {r[0]: float(r[1]) for r in rows} if rows else {}
            _beta_cache_ts = now
            if _beta_cache:
                print(f"[beta] Loaded {len(_beta_cache)} blended betas from company_betas", flush=True)
            else:
                # Table exists but is empty — retry in 5 min, not 24h
                _beta_cache_ts = now - _BETA_TTL + 300
                print(f"[beta] WARNING: company_betas is empty — will retry in 5 min", flush=True)
        except Exception as e:
            _beta_cache    = {}
            # On error, retry in 5 min rather than waiting 24h
            _beta_cache_ts = now - _BETA_TTL + 300
            print(f"[beta] ERROR loading company_betas: {e}", flush=True)

    blended = _beta_cache.get(ticker.upper())
    if blended is not None:
        return blended, "blended (regression + Damodaran)"
    return None, "damodaran_only"


# ── BSE-listing guard ─────────────────────────────────────────────────────────
# We currently only have the financial depth to value NSE-listed companies. BSE-only
# listings are blocked at every valuation entry point with a polite message until the
# data coverage lands. NSE names are never affected.
_BSE_BLOCK_MSG = (
    "We're not running valuations for BSE-listed companies just yet. These names need a "
    "level of financial depth we're still gathering, and we'd rather hold off than hand you "
    "a number we don't fully trust. It's actively in the works — do check back in a little "
    "while. (If this company is also listed on the NSE, try its NSE symbol instead.)"
)

def _is_bse_only(ticker: str) -> bool:
    """True ONLY when the ticker is positively identified as a BSE listing (exchange='BSE').
    Unknown or NSE tickers always return False, so NSE valuations are never blocked."""
    try:
        con = _db_config.connect(read_only=True)
        row = con.execute(
            "SELECT exchange FROM companies WHERE upper(symbol)=? LIMIT 1",
            [ticker.upper().strip()]
        ).fetchone()
        con.close()
        return bool(row) and str(row[0]).strip().upper() == "BSE"
    except Exception:
        # On any lookup error, do NOT block — fail open so NSE is never affected.
        return False


def _build_assumptions(ticker: str, ctype: str, ext, req) -> dict:
    """Build the assumptions dict using blended beta where available."""
    blended, source = _get_blended_beta(ticker, ctype) if _EA_AVAILABLE else (None, "unavailable")
    beta = blended if blended is not None else (ext.infer_beta(ctype) if _EA_AVAILABLE else 1.0)
    return {
        "risk_free_rate":    req.risk_free_rate,
        "equity_risk_prem":  req.equity_risk_prem,
        "terminal_growth":   req.terminal_growth,
        "corporate_tax":     INDIA_CORPORATE_TAX if _EA_AVAILABLE else 0.25,
        "beta":              round(beta, 3),
        "beta_source":       source,
        "ke":                round(req.risk_free_rate + beta * req.equity_risk_prem, 4),
        "sector_multiples":  SECTOR_BENCHMARKS.get(ctype, {}) if _EA_AVAILABLE else {},
        "valuation_methods": None,   # filled in by caller
    }


# ── Request / Response models ─────────────────────────────────────────────────
class ValuationRequest(BaseModel):
    ticker:           str
    use_local_db:     bool    = True   # prefer DuckDB; falls back to Screener.in
    consolidated:     bool    = True
    override_type:    Optional[str] = None
    risk_free_rate:   float   = INDIA_RISK_FREE_RATE   if _EA_AVAILABLE else 0.07
    equity_risk_prem: float   = INDIA_MARKET_PREMIUM   if _EA_AVAILABLE else 0.065
    terminal_growth:  float   = INDIA_TERMINAL_GROWTH  if _EA_AVAILABLE else 0.05
    include_story:    bool    = True            # generate the "Why the gap?" narrative
    story_model:      Optional[str] = None      # 'haiku' | 'sonnet' (default from env)
    story_force:      bool    = False           # bypass cache (for testing/regeneration)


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
        # New-business bridge: when a new business (e.g. semiconductor/OSAT) was
        # folded into the DCF IV upstream, expose it so the card flows
        # core (cash flows) → + new business → total intrinsic value.
        _nb = d.get("_new_business")
        if _nb and isinstance(_nb.get("value"), (int, float)):
            _core = d.get("_core_dcf_iv", iv_ps)
            _total = _core + _nb["value"]
            dcf_trace["new_business"] = {"label": _nb.get("label", "New business"),
                                         "value": round(_nb["value"], 0)}
            dcf_trace["core_iv"]      = round(_core, 0)
            dcf_trace["total_iv"]     = round(_total, 0)
            dcf_trace["total_upside"] = round((_total / px - 1) * 100, 1) if px else 0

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
            "other_inc":      round(_raw("_other_inc"), 0),
            "other_inc_pct":  round(_raw("_other_inc_pct"), 1),
            "other_inc_note": r.details.get("_other_inc_note", ""),
        }
    elif r.method == "EV/Revenue":
        model_trace = {
            "rev":            round(_raw("_rev"), 0),
            "ebitda":         round(_raw("_ebitda"), 0),
            "ebitda_margin":  round(_raw("_ebitda_margin") * 100, 1),  # as %
            "ev_ebitda_bmark":round(_raw("_ev_ebitda_bmark"), 1),
            "mult":           round(_raw("_mult"), 1),
            "cur_mult":       round(_raw("_cur_mult"), 1),
            "tgt_ev":         round(_raw("_tgt_ev"), 0),
            "cur_ev":         round(_raw("_cur_ev"), 0),
            "debt":           round(_raw("_debt"), 0),
            "cash":           round(_raw("_cash"), 0),
            "mkt":            round(_raw("_mkt"), 0),
            "sh":             round(_raw("_sh"), 2),
            "eq_cr":          round(_raw("_eq_cr"), 0),
            "iv":             round(_raw("_iv"), 0),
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
            "beta":     round(d.get("_beta", SECTOR_BETAS.get("Banks", 0.9)), 2),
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
# ── Shared valuation cache (company-level; same for all users) ────────────────
# Bump this whenever the valuation ENGINE changes (formulas, EBITDA basis, etc.)
# so every cached result is invalidated and recomputed on the next request.
_VAL_CACHE_VERSION = "v7-ddm-payout-eps-2026-06-22"


def _val_assumptions_key(req) -> str:
    return "|".join([
        _VAL_CACHE_VERSION,
        f"{round(req.risk_free_rate, 3)}",
        f"{round(req.equity_risk_prem, 3)}",
        f"{round(req.terminal_growth, 3)}",
        f"{1 if getattr(req, 'consolidated', True) else 0}",
        (getattr(req, "override_type", "") or "auto"),
    ])


def _val_fin_stamp(sym: str) -> str:
    """Latest year-quarter present in financials — changes when new results land,
    auto-invalidating the cached valuation."""
    try:
        from db_connection import qry
        rows = qry("SELECT year, quarter FROM financials WHERE symbol=? ORDER BY year DESC, quarter DESC LIMIT 1", [sym])
        if rows and rows[0][0] is not None:
            return f"{rows[0][0]}-{rows[0][1]}"
    except Exception:
        pass
    return ""


def _val_cache_read(sym: str, akey: str, stamp: str):
    try:
        from db.engine import CacheSessionLocal
        from db.models import ValuationCache
        from sqlalchemy import select
        with CacheSessionLocal() as s:
            row = s.execute(
                select(ValuationCache.result_json, ValuationCache.fin_stamp)
                .where(ValuationCache.symbol == sym, ValuationCache.assumptions_key == akey)
            ).first()
        if row and row[0] and (row[1] or "") == stamp:
            return json.loads(row[0])
    except Exception as e:
        print(f"[valuation] cache read error: {e}", flush=True)
    return None


def _val_cache_write(sym: str, akey: str, stamp: str, result: dict):
    try:
        from db.engine import CacheSessionLocal
        from db.models import ValuationCache
        from sqlalchemy.dialects.postgresql import insert as pg_insert
        from sqlalchemy import func as _func
        vals = dict(
            symbol=sym, assumptions_key=akey, result_json=json.dumps(result), fin_stamp=stamp,
            name=result.get("company_name"), verdict=result.get("overall_verdict"),
            iv=result.get("iv_avg"), upside=result.get("upside"),
        )
        with CacheSessionLocal() as s:
            stmt = pg_insert(ValuationCache).values(**vals)
            upd = {k: v for k, v in vals.items() if k not in ("symbol", "assumptions_key")}
            upd["computed_at"] = _func.now()
            stmt = stmt.on_conflict_do_update(index_elements=["symbol", "assumptions_key"], set_=upd)
            s.execute(stmt)
            s.commit()
    except Exception as e:
        print(f"[valuation] cache write error: {e}", flush=True)


@router.get("/api/valuations/recent")
def recent_valuations(limit: int = 12):
    """Recently-computed companies (shared cache) for the Valuation 'recents' list."""
    try:
        from db.engine import CacheSessionLocal
        from db.models import ValuationCache
        from sqlalchemy import select
        with CacheSessionLocal() as s:
            rows = s.execute(
                select(ValuationCache.symbol, ValuationCache.name, ValuationCache.verdict,
                       ValuationCache.iv, ValuationCache.upside, ValuationCache.computed_at)
                .order_by(ValuationCache.computed_at.desc()).limit(60)
            ).all()
        seen, out = set(), []
        for sym, name, verdict, iv, upside, ts in rows:
            if sym in seen:
                continue
            seen.add(sym)
            out.append({"symbol": sym, "name": name, "verdict": verdict, "iv": iv,
                        "upside": upside, "computed_at": ts.isoformat() if ts else None})
            if len(out) >= limit:
                break
        return out
    except Exception as e:
        print(f"[valuation] recent error: {e}", flush=True)
        return []


# ══════════════════════════════════════════════════════════════════════════════
#  Shared valuation compute  (used by POST /api/valuation's twin below AND by the
#  screener IV-enrichment step `_compute_iv_for_symbol`)
# ══════════════════════════════════════════════════════════════════════════════
# NOTE: this MIRRORS the inline compute in run_valuation() below. It is kept as a
# separate function (rather than refactoring the POST handler) so the critical
# POST endpoint stays byte-for-byte unchanged. If you edit the compute in one,
# keep the other in sync. It returns the SAME full result dict the POST handler
# builds (so a screener-populated cache entry renders correctly on the valuation
# page) — the only difference is req.include_story=False skips the LLM narrative.
class _ValuationError(Exception):
    """Signals a data/compute failure with the HTTP status + body the POST
    handler would otherwise have returned. Swallowed by _compute_iv_for_symbol."""
    def __init__(self, status_code: int, content: dict):
        super().__init__(content.get("error", "valuation error"))
        self.status_code = status_code
        self.content = content


def _run_full_valuation(ticker: str, req) -> dict:
    """Full valuation engine: fetch → classify → models → gap analysis →
    (optional) LLM story. Returns the full result dict; does NOT read/write the
    cache. Raises _ValuationError on the data/compute failure cases."""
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
            raise _ValuationError(502, {"error": f"Data fetch failed: {e}"})

    if raw is None:
        raise _ValuationError(404, {"error": f"No data found for {ticker}. "
                                             "Check the ticker symbol or ensure DuckDB is populated."})

    # ── Classify & run models ─────────────────────────────────────────────────
    try:
        raw["company_info"]["ticker"] = ticker   # needed for TICKER_TYPE_OVERRIDES lookup
        ctype = (req.override_type
                 if req.override_type and req.override_type != "Auto-Detect"
                 else classify_company(raw["company_info"]))

        ext       = FinancialDataExtractor(raw)

        # ── Blended beta override (regression + Damodaran) ────────────────────
        _blended, _bsource = _get_blended_beta(ticker, ctype)
        _beta_override = _blended if _blended is not None else ext.infer_beta(ctype)
        _model_overrides = {'beta': _beta_override}

        # ── Decision tree: select models with rationale ───────────────────────
        selection = select_models_with_rationale(ext, ctype, raw)
        methods   = (selection['selected']
                     if selection['selected']
                     else VALUATION_METHODS.get(ctype, ['DCF']))

        results   = run_all_models(ext, ctype, methods, overrides=_model_overrides)
        # Fold any new-business (e.g. semiconductor/OSAT) value into the DCF IV
        # BEFORE the blend, so the whole page reads core DCF + new business.
        _fvg = _apply_new_business_to_dcf(results, ticker)
        expl      = generate_explanation(
            raw["company_info"].get("name", ticker), ctype, results,
            raw.get("key_metrics", {}),
            nse_sector=raw["company_info"].get("sector"),
        )
    except Exception as e:
        traceback.print_exc()
        raise _ValuationError(500, {"error": f"Valuation failed: {e}"})

    # ── Reverse DCF + gap analysis ────────────────────────────────────────────
    rdcf = None
    gap_reasons = []
    try:
        rdcf = reverse_dcf_growth(ext, wacc=ext.wacc(), tg=req.terminal_growth)
    except Exception:
        pass
    try:
        # Anchor gap-analysis on the BLENDED / headline IV (iv_avg) so its narrative
        # matches what the user sees elsewhere in the response — NOT the pure-DCF IV,
        # which is often much lower and inflates the reported gap.
        iv_anchor = round(expl.get("iv_avg", 0), 2) or 0
        if not iv_anchor:
            dcf_r     = next((r for r in results if r.method == 'DCF'), None)
            iv_anchor = dcf_r.iv if dcf_r else (results[0].iv if results else 0)
        if iv_anchor:
            gap_reasons = generate_gap_analysis(ext, iv_anchor)
            gap_reasons = _enrich_gap_with_docs(ticker, gap_reasons)
    except Exception:
        pass

    # ── "Why the gap?" narrative (RAG, grounded, cached) ──────────────────────
    gap_story = None
    if getattr(req, "include_story", True):
        try:
            import statistics as _stats2
            km0   = raw.get("key_metrics", {})
            info0 = raw.get("company_info", {})
            price = km0.get("current_price")
            _ocf  = ext.get_series('cash_flow', 'Cash from Operations')
            _cx   = ext.get_series('cash_flow', 'Capital Expenditure')
            _pairs = [(c, o) for c, o in zip(_cx, _ocf) if c is not None and o and o > 0][-3:]
            _rat   = [c / o for c, o in _pairs] if _pairs else []
            _rev   = [v for v in ext.last_n('profit_loss', 'Sales', 6) if v and v > 0]
            _rc    = ext.cagr(_rev) if len(_rev) >= 4 else None
            _ig    = (rdcf or {}).get('implied_growth')
            try:    _fser = ext.fcf_series(5)
            except Exception: _fser = []
            try:    _debt = ext.debt()
            except Exception: _debt = None
            numbers = {
                "iv_avg":           iv_anchor or None,
                "current_price":    price,
                "gap_pct":          round((price - iv_anchor) / iv_anchor * 100) if (price and iv_anchor) else None,
                "capex_pct_latest": round(_rat[-1] * 100) if _rat else None,
                "capex_pct_avg":    round(sum(_rat) / len(_rat) * 100) if _rat else None,
                "rev_cagr":         round(_rc * 100, 1) if _rc else None,
                "implied_growth":   round(_ig * 100) if isinstance(_ig, (int, float)) else None,
                "roe":              km0.get("roe"),
                "fcf_median":       round(_stats2.median(_fser)) if _fser else None,
                "debt":             round(_debt) if isinstance(_debt, (int, float)) else None,
            }
            from gap_story import build_gap_story
            gap_story = build_gap_story(
                ticker, info0.get("name", ticker), info0.get("sector", ""),
                numbers, model=getattr(req, "story_model", None),
                force=getattr(req, "story_force", False),
            )
        except Exception as _se:
            print(f"[valuation] gap_story error: {_se}", flush=True)
            gap_story = None

    # ── Build response ────────────────────────────────────────────────────────
    km   = raw.get("key_metrics", {})
    info = raw.get("company_info", {})

    result = {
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
        "blend":    expl.get("blend", {}),
        "metrics_plain": expl.get("metrics_plain", []),
        "risks":         expl.get("risks", []),
        "shareholding":  raw.get("shareholding", {}),
        # ── Model selection decision tree output ─────────────────────────────
        "model_selection": {
            "selected":       selection.get("selected", []),
            "rationale":      selection.get("rationale", {}),
            "excluded":       selection.get("excluded", {}),
            "warnings":       selection.get("warnings", []),
            "decision_steps": selection.get("decision_steps", []),
        },
        "assumptions": {
            "risk_free_rate":    req.risk_free_rate,
            "equity_risk_prem":  req.equity_risk_prem,
            "terminal_growth":   req.terminal_growth,
            "corporate_tax":     INDIA_CORPORATE_TAX if _EA_AVAILABLE else 0.25,
            "beta":              round(_beta_override, 3),
            "beta_source":       _bsource,
            "ke":                round(req.risk_free_rate + _beta_override * req.equity_risk_prem, 4),
            "sector_multiples":  SECTOR_BENCHMARKS.get(ctype, {}) if _EA_AVAILABLE else {},
            "valuation_methods": methods,
        },
        "financials": {
            "profit_loss":   raw.get("profit_loss",   {"headers": [], "rows": {}}),
            "balance_sheet": raw.get("balance_sheet", {"headers": [], "rows": {}}),
            "cash_flow":     raw.get("cash_flow",     {"headers": [], "rows": {}}),
        },
        "reverse_dcf":  rdcf or {},
        "gap_analysis": gap_reasons,
        "gap_story":    gap_story or {},
        "fair_value_gap": _fvg or {},
    }
    return result


def _compute_iv_for_symbol(symbol: str):
    """Compute (or fetch from cache) the intrinsic value for ONE symbol — the
    screener's IV-enrichment unit of work. Uses fixed default assumptions, checks
    the shared valuation_cache first (returns immediately on a fin_stamp-matched
    hit), otherwise runs the full engine and writes through. Never raises — returns
    None on any error. No external HTTP calls (include_story=False). Returns the
    full valuation result dict (with `iv_avg` + `upside`) or None."""
    if not _EA_AVAILABLE:
        return None
    try:
        sym = (symbol or "").upper().strip().replace(".NS", "").replace(".BO", "")
        if not sym:
            return None
        # Default assumptions — match the POST /api/valuation defaults so the cache
        # key (and thus cache entries) are SHARED. override_type=None resolves to
        # "auto" in the key = auto-detect company type.
        req = ValuationRequest(
            ticker=sym,
            use_local_db=True,
            consolidated=True,
            override_type=None,
            risk_free_rate=0.07,
            equity_risk_prem=0.065,
            terminal_growth=0.05,
            include_story=False,   # no LLM / external HTTP in the parallel path
            story_force=False,
        )
        akey  = _val_assumptions_key(req)
        stamp = _val_fin_stamp(sym)
        cached = _val_cache_read(sym, akey, stamp)
        if cached is not None:
            return cached                       # fin_stamp matched → no recompute
        result = _run_full_valuation(sym, req)
        _val_cache_write(sym, akey, stamp, result)
        return result
    except Exception as e:
        print(f"[valuation] IV compute failed for {symbol}: {e}", flush=True)
        return None


@router.post("/api/valuation")
async def run_valuation(req: ValuationRequest, _role: str = Depends(get_role)):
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

    if _is_bse_only(ticker):
        return JSONResponse(status_code=403,
                            content={"error": _BSE_BLOCK_MSG, "exchange": "BSE", "blocked": True})

    # Shared cache: a company's valuation is identical for all users (only the AI
    # chat is per-user). Serve instantly unless inputs changed or force-refresh.
    _akey  = _val_assumptions_key(req)
    _stamp = _val_fin_stamp(ticker)
    if not getattr(req, "story_force", False):
        _cached = _val_cache_read(ticker, _akey, _stamp)
        if _cached is not None:
            _cached["cached"] = True
            return _cached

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
        raw["company_info"]["ticker"] = ticker   # needed for TICKER_TYPE_OVERRIDES lookup
        ctype = (req.override_type
                 if req.override_type and req.override_type != "Auto-Detect"
                 else classify_company(raw["company_info"]))

        ext       = FinancialDataExtractor(raw)

        # ── Blended beta override (regression + Damodaran) ────────────────────
        _blended, _bsource = _get_blended_beta(ticker, ctype)
        _beta_override = _blended if _blended is not None else ext.infer_beta(ctype)
        _model_overrides = {'beta': _beta_override}

        # ── Decision tree: select models with rationale ───────────────────────
        selection = select_models_with_rationale(ext, ctype, raw)
        methods   = (selection['selected']
                     if selection['selected']
                     else VALUATION_METHODS.get(ctype, ['DCF']))

        results   = run_all_models(ext, ctype, methods, overrides=_model_overrides)
        # Fold any new-business (e.g. semiconductor/OSAT) value into the DCF IV
        # BEFORE the blend, so the whole page reads core DCF + new business.
        _fvg = _apply_new_business_to_dcf(results, ticker)
        expl      = generate_explanation(
            raw["company_info"].get("name", ticker), ctype, results,
            raw.get("key_metrics", {}),
            nse_sector=raw["company_info"].get("sector"),
        )
    except Exception as e:
        traceback.print_exc()
        return JSONResponse(
            status_code=500,
            content={"error": f"Valuation failed: {e}"}
        )

    # ── Reverse DCF + gap analysis ────────────────────────────────────────────
    rdcf = None
    gap_reasons = []
    try:
        rdcf = reverse_dcf_growth(ext, wacc=ext.wacc(), tg=req.terminal_growth)
    except Exception:
        pass
    try:
        # Anchor gap-analysis on the BLENDED / headline IV (iv_avg) so its narrative
        # matches what the user sees elsewhere in the response — NOT the pure-DCF IV,
        # which is often much lower and inflates the reported gap.
        iv_anchor = round(expl.get("iv_avg", 0), 2) or 0
        if not iv_anchor:
            dcf_r     = next((r for r in results if r.method == 'DCF'), None)
            iv_anchor = dcf_r.iv if dcf_r else (results[0].iv if results else 0)
        if iv_anchor:
            gap_reasons = generate_gap_analysis(ext, iv_anchor)
            gap_reasons = _enrich_gap_with_docs(ticker, gap_reasons)
    except Exception:
        pass

    # ── "Why the gap?" narrative (RAG, grounded, cached) ──────────────────────
    gap_story = None
    if getattr(req, "include_story", True):
        try:
            import statistics as _stats2
            km0   = raw.get("key_metrics", {})
            info0 = raw.get("company_info", {})
            price = km0.get("current_price")
            _ocf  = ext.get_series('cash_flow', 'Cash from Operations')
            _cx   = ext.get_series('cash_flow', 'Capital Expenditure')
            _pairs = [(c, o) for c, o in zip(_cx, _ocf) if c is not None and o and o > 0][-3:]
            _rat   = [c / o for c, o in _pairs] if _pairs else []
            _rev   = [v for v in ext.last_n('profit_loss', 'Sales', 6) if v and v > 0]
            _rc    = ext.cagr(_rev) if len(_rev) >= 4 else None
            _ig    = (rdcf or {}).get('implied_growth')
            try:    _fser = ext.fcf_series(5)
            except Exception: _fser = []
            try:    _debt = ext.debt()
            except Exception: _debt = None
            numbers = {
                "iv_avg":           iv_anchor or None,
                "current_price":    price,
                "gap_pct":          round((price - iv_anchor) / iv_anchor * 100) if (price and iv_anchor) else None,
                "capex_pct_latest": round(_rat[-1] * 100) if _rat else None,
                "capex_pct_avg":    round(sum(_rat) / len(_rat) * 100) if _rat else None,
                "rev_cagr":         round(_rc * 100, 1) if _rc else None,
                "implied_growth":   round(_ig * 100) if isinstance(_ig, (int, float)) else None,
                "roe":              km0.get("roe"),
                "fcf_median":       round(_stats2.median(_fser)) if _fser else None,
                "debt":             round(_debt) if isinstance(_debt, (int, float)) else None,
            }
            from gap_story import build_gap_story
            gap_story = build_gap_story(
                ticker, info0.get("name", ticker), info0.get("sector", ""),
                numbers, model=getattr(req, "story_model", None),
                force=getattr(req, "story_force", False),
            )
        except Exception as _se:
            print(f"[valuation] gap_story error: {_se}", flush=True)
            gap_story = None

    # ── Build response ────────────────────────────────────────────────────────
    km   = raw.get("key_metrics", {})
    info = raw.get("company_info", {})

    result = {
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
        "blend":    expl.get("blend", {}),
        "metrics_plain": expl.get("metrics_plain", []),
        "risks":         expl.get("risks", []),
        "shareholding":  raw.get("shareholding", {}),
        # ── Model selection decision tree output ─────────────────────────────
        "model_selection": {
            "selected":       selection.get("selected", []),
            "rationale":      selection.get("rationale", {}),
            "excluded":       selection.get("excluded", {}),
            "warnings":       selection.get("warnings", []),
            "decision_steps": selection.get("decision_steps", []),
        },
        "assumptions": {
            "risk_free_rate":    req.risk_free_rate,
            "equity_risk_prem":  req.equity_risk_prem,
            "terminal_growth":   req.terminal_growth,
            "corporate_tax":     INDIA_CORPORATE_TAX if _EA_AVAILABLE else 0.25,
            "beta":              round(_beta_override, 3),
            "beta_source":       _bsource,
            "ke":                round(req.risk_free_rate + _beta_override * req.equity_risk_prem, 4),
            "sector_multiples":  SECTOR_BENCHMARKS.get(ctype, {}) if _EA_AVAILABLE else {},
            "valuation_methods": methods,
        },
        "financials": {
            "profit_loss":   raw.get("profit_loss",   {"headers": [], "rows": {}}),
            "balance_sheet": raw.get("balance_sheet", {"headers": [], "rows": {}}),
            "cash_flow":     raw.get("cash_flow",     {"headers": [], "rows": {}}),
        },
        "reverse_dcf":  rdcf or {},
        "gap_analysis": gap_reasons,
        "gap_story":    gap_story or {},
        "fair_value_gap": _fvg or {},
    }

    _val_cache_write(ticker, _akey, _stamp, result)
    return result


# ══════════════════════════════════════════════════════════════════════════════
#  GET /api/valuation/{ticker}/excel
# ══════════════════════════════════════════════════════════════════════════════
@router.get("/api/valuation/{ticker}/excel")
async def download_excel(
    ticker:         str,
    use_local_db:   bool  = True,
    consolidated:   bool  = True,
    override_type:  str   = None,
    _role:          str   = Depends(get_role),
):
    """Generate and stream the Excel valuation report."""
    if not _EA_AVAILABLE:
        return _not_available()

    ticker = ticker.upper().strip().replace(".NS", "").replace(".BO", "")

    if _is_bse_only(ticker):
        return JSONResponse(status_code=403,
                            content={"error": _BSE_BLOCK_MSG, "exchange": "BSE", "blocked": True})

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
        raw["company_info"]["ticker"] = ticker   # needed for TICKER_TYPE_OVERRIDES lookup
        ctype   = (override_type if override_type and override_type != "Auto-Detect"
                   else classify_company(raw["company_info"]))
        ext       = FinancialDataExtractor(raw)
        selection = select_models_with_rationale(ext, ctype, raw)
        methods   = (selection['selected']
                     if selection['selected']
                     else VALUATION_METHODS.get(ctype, ['DCF']))
        results   = run_all_models(ext, ctype, methods)
        expl      = generate_explanation(
            raw["company_info"].get("name", ticker), ctype, results,
            raw.get("key_metrics", {}),
            nse_sector=raw["company_info"].get("sector"),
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
#  FAIR-VALUE GAP — core DCF + new-business leg = fair value (single value)
# ══════════════════════════════════════════════════════════════════════════════

def _apply_new_business_to_dcf(results: list, ticker: str) -> dict:
    """Fold a company's NEW-business value into the DCF model's intrinsic value.

    Must run AFTER run_all_models but BEFORE generate_explanation, so the blended
    IV, verdict, hero range and Overview chart all reflect core DCF + new business
    (a single combined intrinsic value). Mutates the DCF result in place:
      iv → core + new-business; recomputes upside + verdict; stashes the core and
      the new-business leg in details so the DCF card can show the bridge.

    Returns the fair-value-gap decomposition dict (built from the ORIGINAL core),
    or {} when there is no new-business leg for the symbol.
    """
    try:
        dcf_r = next((r for r in (results or [])
                      if r.method in ("DCF", "Bank FCFE DCF")), None)
        if not dcf_r:
            return {}
        from fair_value_gap import build_fair_value_gap
        fvg = build_fair_value_gap(ticker, dcf_r.iv, dcf_r.px) or {}
        if not fvg.get("applies"):
            return {}
        import equity_analyst as _ea
        nb   = fvg["new_business"]
        core = float(dcf_r.iv)
        dcf_r.iv      = core + float(nb["value"])
        dcf_r.upside  = ((dcf_r.iv - dcf_r.px) / dcf_r.px * 100) if dcf_r.px else 0
        dcf_r.verdict = _ea.verdict(dcf_r.iv, dcf_r.px)
        dcf_r.details["_core_dcf_iv"] = round(core, 2)
        dcf_r.details["_new_business"] = {"label": nb["label"], "value": nb["value"]}
        return fvg
    except Exception as _e:
        print(f"[valuation] new-business augmentation error: {_e}", flush=True)
        return {}


# ══════════════════════════════════════════════════════════════════════════════
#  SANITY CHECK — rule-based post-valuation reasonableness test
# ══════════════════════════════════════════════════════════════════════════════

def _sanity_check(results: list, current_price: float) -> dict:
    """
    Rule-based sanity check: is the average IV reasonable vs the market price?

    Returns a dict with:
      verdict     : 'reasonable' | 'elevated_uncertainty' | 'high_deviation'
      avg_iv      : average IV across non-skipped models
      deviation   : % deviation of avg_iv from current_price
      msg         : human-readable summary
      reasons     : list of specific flags (empty if reasonable)
    """
    valid = [r for r in results
             if r.iv > 0 and not r.details.get('_skipped')]
    if not valid or not current_price:
        return {
            'verdict': 'insufficient_data',
            'avg_iv': 0, 'deviation_pct': 0,
            'msg': 'Insufficient data for sanity check (no valid model results).',
            'reasons': [],
        }

    ivs       = [r.iv for r in valid]
    avg_iv    = sum(ivs) / len(ivs)
    min_iv    = min(ivs)
    max_iv    = max(ivs)
    deviation = (avg_iv - current_price) / current_price * 100
    reasons   = []

    # Flag 1 — extreme absolute deviation
    if abs(deviation) > 100:
        reasons.append(
            f"Average model IV (₹{avg_iv:,.0f}) deviates {deviation:+.0f}% from market price "
            f"(₹{current_price:,.0f}). A >100% gap usually means growth expectations not "
            f"captured in historical financials, or a data quality issue in the inputs."
        )
    elif abs(deviation) > 50:
        reasons.append(
            f"Model IV deviates {deviation:+.0f}% from market price. The market may be "
            f"pricing in future growth, management quality, or optionality that is not "
            f"visible in trailing fundamentals."
        )

    # Flag 2 — wide spread between models (high model uncertainty)
    spread_pct = (max_iv - min_iv) / avg_iv * 100 if avg_iv else 0
    if spread_pct > 80 and len(ivs) > 1:
        reasons.append(
            f"Wide spread between models: ₹{min_iv:,.0f} – ₹{max_iv:,.0f} "
            f"({spread_pct:.0f}% range). Different models weight growth vs. assets differently. "
            f"Treat the IV as a range, not a point estimate."
        )

    # Flag 3 — large premium over IV (overvalued by fundamentals)
    if deviation < -60:
        reasons.append(
            "Market is pricing a significant quality / growth premium over our fundamental IV. "
            "This is common for high-quality compounders (e.g. high-ROE NBFCs, pharma leaders) "
            "where historical FCF understates future earning power."
        )

    # Flag 4 — large discount to IV (undervalued by fundamentals)
    if deviation > 60:
        reasons.append(
            "Model IV significantly above market price. Check whether: (a) growth assumptions "
            "are too optimistic, (b) the company faces structural headwinds, or (c) this is a "
            "genuinely under-valued opportunity with a catalyst gap."
        )

    # Overall verdict
    if abs(deviation) <= 30 and spread_pct <= 60:
        verdict = 'reasonable'
        msg = (f"Results look reasonable. Average model IV ₹{avg_iv:,.0f} vs market ₹{current_price:,.0f} "
               f"({deviation:+.1f}%). Model spread is within normal range.")
    elif abs(deviation) <= 60:
        verdict = 'elevated_uncertainty'
        msg = (f"Moderate deviation: model IV ₹{avg_iv:,.0f} vs market ₹{current_price:,.0f} "
               f"({deviation:+.1f}%). Results are directionally useful but treat with caution.")
    else:
        verdict = 'high_deviation'
        msg = (f"High deviation: model IV ₹{avg_iv:,.0f} vs market ₹{current_price:,.0f} "
               f"({deviation:+.1f}%). See reasons below for interpretation.")

    return {
        'verdict':       verdict,
        'avg_iv':        round(avg_iv, 0),
        'min_iv':        round(min_iv, 0),
        'max_iv':        round(max_iv, 0),
        'current_price': round(current_price, 0),
        'deviation_pct': round(deviation, 1),
        'spread_pct':    round(spread_pct, 1),
        'msg':           msg,
        'reasons':       reasons,
    }


# ══════════════════════════════════════════════════════════════════════════════
#  GET /api/valuation/stream — Server-Sent Events streaming valuation
# ══════════════════════════════════════════════════════════════════════════════

@router.get("/api/valuation/stream")
async def valuation_stream(
    ticker:          str,
    key:             str   = None,
    risk_free_rate:  float = None,
    equity_risk_prem:float = None,
    terminal_growth: float = None,
    _role:           str   = Depends(get_role),
):
    """
    Stream valuation progress via Server-Sent Events.
    Each event: data: <JSON>\\n\\n

    Event types:
      step          — generic progress message  {type, step, msg}
      classified    — company type determined   {type, ctype, name}
      selection     — model selection result    {type, selected, excluded, rationale, ...}
      model_start   — model is running          {type, model}
      model_done    — model completed           {type, model, status, iv?, upside?, verdict?}
      sanity        — post-valuation check      {type, verdict, msg, deviation_pct, ...}
      done          — stream complete           {type, elapsed, result}
      error         — fatal error               {type, msg}
    """
    if not _EA_AVAILABLE:
        async def _err():
            yield f"data: {__import__('json').dumps({'type':'error','msg':'equity_analyst not available'})}\n\n"
        return StreamingResponse(_err(), media_type="text/event-stream")

    import json as _json
    import time  as _time
    import equity_analyst as ea

    # Apply global rate overrides (safe — server handles one request at a time for valuations)
    if risk_free_rate  is not None: ea.INDIA_RISK_FREE_RATE  = risk_free_rate
    if equity_risk_prem is not None: ea.INDIA_MARKET_PREMIUM  = equity_risk_prem
    if terminal_growth  is not None: ea.INDIA_TERMINAL_GROWTH = terminal_growth

    ticker = ticker.upper().strip().replace(".NS", "").replace(".BO", "")

    if _is_bse_only(ticker):
        async def _blocked():
            yield f"data: {_json.dumps({'type':'error','msg':_BSE_BLOCK_MSG,'blocked':True})}\n\n"
        return StreamingResponse(_blocked(), media_type="text/event-stream")

    def _evt(data: dict) -> str:
        return f"data: {_json.dumps(data)}\n\n"

    # ── Async generator: each yield flushes to the browser immediately ────
    # Previously _generate() was a sync generator wrapped in iterate_in_threadpool.
    # While a blocking call (DuckDB fetch, model computation) held the thread,
    # uvicorn couldn't flush already-yielded events — EventSource saw silence
    # and fired onerror. Converting to async + run_in_executor fixes this:
    # the event loop sends each event the moment it's yielded, then hands
    # control back to run the next blocking call in the thread pool.
    import asyncio as _asyncio

    async def _generate():
        loop = _asyncio.get_event_loop()
        t0 = _time.time()
        try:
            # ── Step 1: Fetch data ────────────────────────────────────────
            yield _evt({'type': 'step', 'step': 1,
                        'msg': f'Fetching financial data for {ticker}…'})
            try:
                raw = await loop.run_in_executor(
                    None, lambda: LocalDBFetcher(ticker).fetch()
                )
            except Exception as fe:
                yield _evt({'type': 'error', 'msg': f'Data not found for {ticker}: {fe}'})
                return

            name = raw['company_info'].get('name', ticker)
            yield _evt({'type': 'step', 'step': 1,
                        'msg': f'Data loaded for {name}'})

            # ── Step 2: Classify company ──────────────────────────────────
            yield _evt({'type': 'step', 'step': 2,
                        'msg': 'Identifying company type…'})
            raw['company_info']['ticker'] = ticker
            ctype = await loop.run_in_executor(
                None, lambda: classify_company(raw['company_info'])
            )
            yield _evt({'type': 'classified', 'ctype': ctype, 'name': name,
                        'msg': f'Classified as: {ctype}'})

            # ── Step 3: Decision tree ─────────────────────────────────────
            yield _evt({'type': 'step', 'step': 3,
                        'msg': 'Running Damodaran model-selection decision tree…'})
            ext = FinancialDataExtractor(raw)

            # ── Blended beta override (same logic as POST /api/valuation) ─
            _blended_sse, _bsource_sse = _get_blended_beta(ticker, ctype)
            _beta_ov = _blended_sse if _blended_sse is not None else ext.infer_beta(ctype)
            _ov = {'beta': _beta_ov}
            print(f"[SSE beta] {ticker}: blended={_blended_sse} → override={_beta_ov:.4f} ({_bsource_sse})",
                  flush=True)

            selection = await loop.run_in_executor(
                None, lambda: select_models_with_rationale(ext, ctype, raw)
            )
            methods = (selection['selected']
                       if selection['selected']
                       else VALUATION_METHODS.get(ctype, ['DCF']))
            yield _evt({
                'type':           'selection',
                'selected':       selection['selected'],
                'rationale':      selection['rationale'],
                'excluded':       selection['excluded'],
                'warnings':       selection['warnings'],
                'decision_steps': selection['decision_steps'],
            })

            # ── Step 4: Run models one by one ─────────────────────────────
            results = []
            for method in methods:
                yield _evt({'type': 'model_start', 'model': method,
                            'msg': f'Running {method}…'})
                try:
                    # run_all_models is CPU-bound; run in executor so the event
                    # loop can flush model_start immediately before blocking
                    r_list = await loop.run_in_executor(
                        None, lambda m=method: run_all_models(ext, ctype, [m], overrides=_ov)
                    )
                    if r_list:
                        r = r_list[0]
                        results.append(r)
                        if r.details.get('_skipped'):
                            skip_reason = (r.details.get('_skip_reasons') or ['Model skipped'])[0]
                            yield _evt({'type': 'model_done', 'model': method,
                                        'status': 'skipped',
                                        'reason': skip_reason[:120]})
                        else:
                            plain = METHOD_PLAIN.get(method, ('', ''))
                            yield _evt({'type': 'model_done', 'model': method,
                                        'status': 'ok',
                                        'iv':      round(r.iv, 0),
                                        'upside':  round(r.upside, 1),
                                        'verdict': r.verdict,
                                        'approach': plain[0]})
                    else:
                        yield _evt({'type': 'model_done', 'model': method,
                                    'status': 'skipped', 'reason': 'No result returned'})
                except Exception as me:
                    yield _evt({'type': 'model_done', 'model': method,
                                'status': 'error', 'reason': str(me)[:120]})

            # Fold any new-business (e.g. semiconductor/OSAT) value into the DCF
            # IV before sanity + blend, so the whole stream reads core + new business.
            _fvg = _apply_new_business_to_dcf(results, ticker)

            # ── Step 5: Sanity check ──────────────────────────────────────
            yield _evt({'type': 'step', 'step': 5,
                        'msg': 'Running post-valuation sanity check…'})
            km     = raw.get('key_metrics', {})
            sanity = _sanity_check(results, km.get('current_price', 0))
            yield _evt({'type': 'sanity', **sanity})

            # ── Step 6: Reverse DCF ──────────────────────────────────────────
            yield _evt({'type': 'step', 'step': 6,
                        'msg': 'Computing reverse DCF and gap analysis…'})
            dcf_r   = next((r for r in results if r.method == 'DCF'), None)
            dcf_iv  = dcf_r.iv if dcf_r else (results[0].iv if results else 0)
            rdcf        = None
            gap_reasons = []
            try:
                rdcf = await loop.run_in_executor(
                    None, lambda: reverse_dcf_growth(ext, wacc=ext.wacc(beta=_beta_ov),
                                                     tg=ea.INDIA_TERMINAL_GROWTH)
                )
            except Exception:
                pass

            # ── Step 7: Explanation (needed for the blended IV anchor) ───────
            expl = await loop.run_in_executor(
                None, lambda: generate_explanation(
                    name, ctype, results, km,
                    nse_sector=raw['company_info'].get('sector'))
            )

            # Gap analysis anchored on the BLENDED IV (not the pure-DCF IV) and
            # enriched with verbatim document evidence — mirrors the POST endpoint.
            iv_anchor = round(expl.get('iv_avg', 0), 2) or dcf_iv
            try:
                if iv_anchor:
                    gap_reasons = await loop.run_in_executor(
                        None, lambda: generate_gap_analysis(ext, iv_anchor)
                    )
                    gap_reasons = _enrich_gap_with_docs(ticker, gap_reasons)
            except Exception:
                pass
            if rdcf:
                yield _evt({'type': 'reverse_dcf', **rdcf})
            if gap_reasons:
                yield _evt({'type': 'gap_analysis', 'reasons': gap_reasons})

            # ── "Why the gap?" numbers (cheap; story generated AFTER 'done') ──
            numbers = {}
            try:
                import statistics as _stats2
                price = km.get('current_price')
                _ocf  = ext.get_series('cash_flow', 'Cash from Operations')
                _cx   = ext.get_series('cash_flow', 'Capital Expenditure')
                _pairs = [(c, o) for c, o in zip(_cx, _ocf) if c is not None and o and o > 0][-3:]
                _rat   = [c / o for c, o in _pairs] if _pairs else []
                _rev   = [v for v in ext.last_n('profit_loss', 'Sales', 6) if v and v > 0]
                _rc    = ext.cagr(_rev) if len(_rev) >= 4 else None
                _ig    = (rdcf or {}).get('implied_growth')
                try:    _fser = ext.fcf_series(5)
                except Exception: _fser = []
                try:    _debt = ext.debt()
                except Exception: _debt = None
                numbers = {
                    "iv_avg":           iv_anchor or None,
                    "current_price":    price,
                    "gap_pct":          round((price - iv_anchor) / iv_anchor * 100) if (price and iv_anchor) else None,
                    "capex_pct_latest": round(_rat[-1] * 100) if _rat else None,
                    "capex_pct_avg":    round(sum(_rat) / len(_rat) * 100) if _rat else None,
                    "rev_cagr":         round(_rc * 100, 1) if _rc else None,
                    "implied_growth":   round(_ig * 100) if isinstance(_ig, (int, float)) else None,
                    "roe":              km.get("roe"),
                    "fcf_median":       round(_stats2.median(_fser)) if _fser else None,
                    "debt":             round(_debt) if isinstance(_debt, (int, float)) else None,
                }
            except Exception as _ne:
                print(f"[valuation_stream] story numbers error: {_ne}", flush=True)
                numbers = {}

            # ── Step 8: Build final result (story filled by trailing event) ──
            full_result = {
                'ticker':          ticker,
                'company_name':    name,
                'sector':          raw['company_info'].get('sector', ''),
                'company_type':    ctype,
                'source':          'local_db',
                'current_price':   km.get('current_price'),
                'market_cap_cr':   km.get('market_cap_cr'),
                'pe_ratio':        km.get('pe_ratio'),
                'eps':             km.get('eps'),
                'roe':             km.get('roe'),
                'book_value':      km.get('book_value'),
                'high_52w':        km.get('high_52w'),
                'low_52w':         km.get('low_52w'),
                'dividend_yield':  km.get('dividend_yield'),
                'overall_verdict': expl.get('overall', ''),
                'iv_avg':          round(expl.get('iv_avg', 0), 2),
                'iv_low':          round(expl.get('iv_low', 0), 2),
                'iv_high':         round(expl.get('iv_high', 0), 2),
                'upside':          round(expl.get('upside', 0), 2),
                'models':          [_result_to_dict(r) for r in results],
                'plain_results':   expl.get('plain_results', []),
                'blend':           expl.get('blend', {}),
                'metrics_plain':   expl.get('metrics_plain', []),
                'risks':           expl.get('risks', []),
                'model_selection': {
                    'selected':       selection.get('selected', []),
                    'rationale':      selection.get('rationale', {}),
                    'excluded':       selection.get('excluded', {}),
                    'warnings':       selection.get('warnings', []),
                    'decision_steps': selection.get('decision_steps', []),
                },
                'sanity':          sanity,
                'assumptions': {
                    **_build_assumptions(ticker, ctype, ext,
                                        type('R', (), {
                                            'risk_free_rate':   ea.INDIA_RISK_FREE_RATE,
                                            'equity_risk_prem': ea.INDIA_MARKET_PREMIUM,
                                            'terminal_growth':  ea.INDIA_TERMINAL_GROWTH,
                                        })()),
                    'valuation_methods': methods,
                },
                'shareholding': raw.get('shareholding', {}),
                'financials': {
                    'profit_loss':   raw.get('profit_loss',   {'headers': [], 'rows': {}}),
                    'balance_sheet': raw.get('balance_sheet', {'headers': [], 'rows': {}}),
                    'cash_flow':     raw.get('cash_flow',     {'headers': [], 'rows': {}}),
                },
                'reverse_dcf':  rdcf or {},
                'gap_analysis': gap_reasons,
                'gap_story':    {},          # fetched lazily by the frontend (below)
                'story_numbers': numbers,    # inputs for the lazy /gap-story call
                'fair_value_gap': _fvg or {},
            }

            elapsed = round(_time.time() - t0, 1)
            yield _evt({'type': 'done', 'elapsed': elapsed, 'result': full_result})
            # Stream ends here — the story is fetched separately so the page is
            # never blocked and no long-held SSE connection can be buffered.

        except Exception as e:
            traceback.print_exc()
            yield _evt({'type': 'error', 'msg': str(e)})

    return StreamingResponse(
        _generate(),
        media_type="text/event-stream",
        headers={
            'Cache-Control':    'no-cache',
            'X-Accel-Buffering': 'no',
            'Connection':       'keep-alive',
        },
    )


# ══════════════════════════════════════════════════════════════════════════════
#  POST /api/valuation/gap-story — lazy "Why the gap?" narrative (non-blocking)
# ══════════════════════════════════════════════════════════════════════════════
class GapStoryRequest(BaseModel):
    ticker:       str
    company_name: str  = ""
    sector:       str  = ""
    numbers:      dict = {}
    force:        bool = False


@router.post("/api/valuation/gap-story")
async def valuation_gap_story(req: GapStoryRequest, _role: str = Depends(get_role)):
    """Build the grounded 'Why the gap?' story on demand (cached). The frontend
    calls this AFTER the valuation has rendered, so the page is never blocked on
    it and no SSE connection is held open (which a proxy/CDN could buffer)."""
    import asyncio as _asyncio
    try:
        from gap_story import build_gap_story
        loop = _asyncio.get_event_loop()
        story = await loop.run_in_executor(
            None, lambda: build_gap_story(
                req.ticker, req.company_name or req.ticker, req.sector,
                req.numbers or {}, force=req.force)
        )
        return {"story": story or {}}
    except Exception as e:
        print(f"[gap-story endpoint] error: {e}", flush=True)
        return {"story": {}}


# ══════════════════════════════════════════════════════════════════════════════
#  GET /api/debug/beta/{ticker} — Beta diagnostic
# ══════════════════════════════════════════════════════════════════════════════
@router.get("/api/debug/beta/{ticker}")
async def debug_beta(ticker: str, _role: str = Depends(get_role)):
    """
    Diagnostic: shows what beta _get_blended_beta() would return for a ticker,
    the cache state, and a sample of rows from company_betas.
    Useful for verifying the blended beta pipeline on the server.
    """
    ticker = ticker.upper().strip().replace(".NS", "").replace(".BO", "")

    # Force cache reload for this call
    global _beta_cache, _beta_cache_ts
    old_ts   = _beta_cache_ts
    old_size = len(_beta_cache)

    # Temporarily expire cache to force a fresh load
    _beta_cache_ts = 0.0
    blended, source = _get_blended_beta(ticker)
    new_size = len(_beta_cache)

    # Sample rows from the table directly
    sample_rows = []
    table_exists = False
    try:
        con = _db_config.connect(read_only=True)
        # Check table exists
        tbl = con.execute(
            "SELECT count(*) FROM information_schema.tables "
            "WHERE table_name = 'company_betas'"
        ).fetchone()
        table_exists = bool(tbl and tbl[0] > 0)

        if table_exists:
            sample = con.execute(
                "SELECT symbol, blended_beta, regression_beta, damodaran_beta, r_squared, n_obs "
                "FROM company_betas WHERE symbol = ? LIMIT 1", [ticker]
            ).fetchall()
            sample_rows = [
                {"symbol": r[0], "blended_beta": r[1], "regression_beta": r[2],
                 "damodaran_beta": r[3], "r_squared": r[4], "n_obs": r[5]}
                for r in sample
            ]
        con.close()
    except Exception as e:
        pass

    return {
        "ticker":        ticker,
        "blended_beta":  blended,
        "beta_source":   source,
        "cache_was_size": old_size,
        "cache_now_size": new_size,
        "table_exists":  table_exists,
        "db_path":       _db_config.db_target(),
        "ticker_row":    sample_rows,
        "verdict": (
            "✅ Blended beta found in company_betas" if blended is not None
            else "⚠️  Ticker not in company_betas — Damodaran fallback will be used"
        ),
    }


# ══════════════════════════════════════════════════════════════════════════════
#  GET /api/sotp/{symbol} — Sum-of-the-Parts valuation
# ══════════════════════════════════════════════════════════════════════════════
@router.get("/api/sotp/{symbol}")
async def sotp_valuation(symbol: str, _role: str = Depends(get_role)):
    """
    Sum-of-the-Parts breakdown for a conglomerate / holding company.

    For each listed company where {symbol} appears as a promoter:
      - Fetches latest market cap from DuckDB prices + shares_outstanding
      - Calculates parent's stake value = market_cap × stake%
    Also returns implied core business value = parent market cap − total stake value.

    Returns 404 if no listed subsidiaries found.
    """
    import sys as _sys
    # Ensure scrape_promoter_stakes is importable from parent dir
    if str(_PROJECT_DIR) not in _sys.path:
        _sys.path.insert(0, str(_PROJECT_DIR))

    symbol = symbol.upper().strip()

    if _is_bse_only(symbol):
        return JSONResponse(status_code=403,
                            content={"error": _BSE_BLOCK_MSG, "exchange": "BSE", "blocked": True})

    try:
        from db_connection import get_db
        con = get_db()
    except Exception as e:
        return JSONResponse(status_code=503, content={"error": f"DB connection failed: {e}"})

    try:
        # ── 1. Get listed subsidiaries ────────────────────────────────────────
        if not _SOTP_AVAILABLE:
            return JSONResponse(status_code=503,
                content={"error": "scrape_promoter_stakes not available — ensure table is populated."})

        # promoter_stakes lives in local india_market.duckdb (not MotherDuck).
        # Call without con= so scrape_promoter_stakes uses its own local connection.
        subs = _get_subs(symbol)
        if not subs:
            return JSONResponse(status_code=404, content={
                "error": f"No listed subsidiaries found for {symbol}. "
                         "Either it's not a conglomerate or the promoter_stakes table "
                         "doesn't have data yet."
            })

        # Filter out self-referential entries (e.g. HDFCBANK holding HDFCBANK,
        # RELIANCE appearing as its own promoter — cross-holdings / treasury shares).
        subs = [s for s in subs if s["subsidiary_symbol"].upper() != symbol.upper()]
        if not subs:
            return JSONResponse(status_code=404, content={
                "error": f"No external listed subsidiaries found for {symbol} "
                         "(all entries were self-referential cross-holdings)."
            })

        # ── 2. For each subsidiary: market cap + stake value ──────────────────
        enriched = []
        for s in subs:
            sub_sym = s["subsidiary_symbol"]

            # Company name
            name_row = con.execute(
                "SELECT company_name FROM companies WHERE symbol = ?", [sub_sym]
            ).fetchone()
            sub_name = name_row[0] if name_row else sub_sym

            # Latest price
            px_row = con.execute(
                "SELECT close, date FROM prices WHERE symbol = ? ORDER BY date DESC LIMIT 1",
                [sub_sym]
            ).fetchone()
            latest_price = px_row[0] if px_row else None
            price_date   = str(px_row[1])[:10] if px_row else None

            # Shares outstanding (latest annual, non-null)
            sh_row = con.execute("""
                SELECT shares_outstanding FROM financials
                WHERE symbol = ? AND quarter = 0
                  AND shares_outstanding IS NOT NULL AND shares_outstanding > 0
                ORDER BY year DESC LIMIT 1
            """, [sub_sym]).fetchone()
            shares = sh_row[0] if sh_row else None

            # Market cap in crores  (price × shares / 1e7)
            mkt_cap_cr   = round(latest_price * shares / 1e7, 0) if (latest_price and shares) else None
            stake_val_cr = round(mkt_cap_cr * s["stake_pct"] / 100, 0) if mkt_cap_cr else None

            enriched.append({
                "subsidiary_symbol":    sub_sym,
                "subsidiary_name":      sub_name,
                "promoter_name":        s["promoter_name"],
                "stake_pct":            round(s["stake_pct"], 2),
                "quarter_end":          s["quarter_end"],
                "current_price":        round(latest_price, 2) if latest_price else None,
                "price_date":           price_date,
                "shares_outstanding":   round(shares / 1e7, 2) if shares else None,  # in Cr
                "subsidiary_mktcap_cr": mkt_cap_cr,
                "stake_value_cr":       stake_val_cr,
            })

        # Sort by stake value descending
        enriched.sort(key=lambda x: x["stake_value_cr"] or 0, reverse=True)

        total_stake_value = sum(
            x["stake_value_cr"] for x in enriched if x["stake_value_cr"]
        )

        # ── 3. Parent company data ────────────────────────────────────────────
        parent_name_row = con.execute(
            "SELECT company_name FROM companies WHERE symbol = ?", [symbol]
        ).fetchone()
        parent_name = parent_name_row[0] if parent_name_row else symbol

        parent_px_row = con.execute(
            "SELECT close FROM prices WHERE symbol = ? ORDER BY date DESC LIMIT 1", [symbol]
        ).fetchone()
        parent_price = parent_px_row[0] if parent_px_row else None

        parent_sh_row = con.execute("""
            SELECT shares_outstanding FROM financials
            WHERE symbol = ? AND quarter = 0
              AND shares_outstanding IS NOT NULL AND shares_outstanding > 0
            ORDER BY year DESC LIMIT 1
        """, [symbol]).fetchone()
        parent_shares = parent_sh_row[0] if parent_sh_row else None

        parent_mktcap_cr = (
            round(parent_price * parent_shares / 1e7, 0)
            if (parent_price and parent_shares) else None
        )

        # ── 4. SOTP summary ───────────────────────────────────────────────────
        implied_core_cr = (
            round(parent_mktcap_cr - total_stake_value, 0)
            if parent_mktcap_cr else None
        )
        implied_core_per_share = (
            round(implied_core_cr * 1e7 / parent_shares, 2)
            if (implied_core_cr and parent_shares) else None
        )
        sotp_per_share = (
            round(total_stake_value * 1e7 / parent_shares, 2)
            if (parent_shares and total_stake_value) else None
        )
        conglomerate_discount_pct = (
            round((1 - parent_mktcap_cr / (total_stake_value + max(implied_core_cr, 0))) * 100, 1)
            if (parent_mktcap_cr and implied_core_cr and implied_core_cr > 0) else None
        )

        # ── 5. Parent key metrics (for peer comparison) ───────────────────────
        def _get_key_metrics(sym: str):
            """Fetch latest price, book value/share, EPS, shares from DuckDB."""
            px_r = con.execute(
                "SELECT close FROM prices WHERE symbol = ? ORDER BY date DESC LIMIT 1", [sym]
            ).fetchone()
            fin_r = con.execute("""
                SELECT book_value_per_share, eps, shares_outstanding
                FROM   financials
                WHERE  symbol = ? AND quarter = 0
                  AND  (book_value_per_share IS NOT NULL OR eps IS NOT NULL)
                ORDER  BY year DESC LIMIT 1
            """, [sym]).fetchone()
            nm_r = con.execute(
                "SELECT company_name, sector FROM companies WHERE symbol = ?", [sym]
            ).fetchone()
            px   = float(px_r[0]) if px_r else None
            bvps = float(fin_r[0]) if fin_r and fin_r[0] else None
            eps  = float(fin_r[1]) if fin_r and fin_r[1] else None
            sh   = float(fin_r[2]) if fin_r and fin_r[2] else None
            name = nm_r[0] if nm_r else sym
            sect = nm_r[1] if nm_r else ""
            mktcap = round(px * sh / 1e7, 0) if (px and sh) else None
            return {
                "symbol":   sym,
                "name":     name,
                "sector":   sect,
                "price":    round(px, 2) if px else None,
                "bvps":     round(bvps, 2) if bvps else None,
                "eps":      round(eps, 2) if eps else None,
                "mktcap_cr": mktcap,
                "pb":       round(px / bvps, 2) if (px and bvps and bvps > 0) else None,
                "pe":       round(px / eps,  2) if (px and eps  and eps  > 0) else None,
            }

        parent_metrics = _get_key_metrics(symbol)

        # Implied-core multiples: denominator is parent's total bvps/eps.
        # Note: consolidated bvps includes subsidiary equity — this is an
        # approximation; a true standalone would require segmental data.
        parent_core_pb = (
            round(implied_core_per_share / parent_metrics["bvps"], 2)
            if (implied_core_per_share and parent_metrics.get("bvps")
                and parent_metrics["bvps"] > 0) else None
        )
        parent_core_pe = (
            round(implied_core_per_share / parent_metrics["eps"], 2)
            if (implied_core_per_share and parent_metrics.get("eps")
                and parent_metrics["eps"] > 0) else None
        )
        parent_metrics["core_pb"] = parent_core_pb
        parent_metrics["core_pe"] = parent_core_pe

        # ── 6. Sector benchmark multiples (median P/B and P/E across all sector peers) ──
        # No single-company peer picking — use the full sector distribution.
        # Median is robust to outliers; eps > 1 filter drops loss-making micro-caps.
        parent_sector = parent_metrics.get("sector", "")
        peer_metrics  = None   # renamed to benchmark in spirit, kept as peer_metrics for API compat

        if parent_sector:
            try:
                bmark = con.execute("""
                    WITH ranked_px AS (
                        SELECT symbol, close,
                               ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY date DESC) AS rn
                        FROM prices
                    ),
                    ranked_fin AS (
                        SELECT symbol, book_value_per_share, eps,
                               ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY year DESC) AS rn
                        FROM financials
                        WHERE quarter = 0
                          AND book_value_per_share IS NOT NULL AND book_value_per_share > 0
                          AND eps IS NOT NULL AND eps > 1
                    )
                    SELECT
                        MEDIAN(px.close / fin.book_value_per_share) AS median_pb,
                        MEDIAN(px.close / fin.eps)                   AS median_pe,
                        COUNT(*)                                      AS n_companies
                    FROM companies c
                    JOIN ranked_px  px  ON px.symbol  = c.symbol AND px.rn  = 1
                    JOIN ranked_fin fin ON fin.symbol = c.symbol AND fin.rn = 1
                    WHERE c.sector = ?
                      AND px.close > 0
                      AND c.symbol != ?
                """, [parent_sector, symbol]).fetchone()

                if bmark and bmark[2] and bmark[2] >= 3:   # need at least 3 companies
                    med_pb = float(bmark[0]) if bmark[0] else None
                    med_pe = float(bmark[1]) if bmark[1] else None
                    n_cos  = int(bmark[2])

                    peer_metrics = {
                        "symbol":      "SECTOR",
                        "name":        f"Sector Median ({parent_sector})",
                        "sector":      parent_sector,
                        "pb":          round(med_pb, 2) if med_pb else None,
                        "pe":          round(med_pe, 2) if med_pe else None,
                        "n_companies": n_cos,
                        "is_benchmark": True,
                    }

                    # Benchmark-based SOTP fair value
                    if (med_pb and parent_metrics.get("bvps")
                            and sotp_per_share is not None and parent_price):
                        core_fair_pb = round(med_pb * parent_metrics["bvps"], 2)
                        sotp_fair_pb = round(core_fair_pb + sotp_per_share, 2)
                        peer_metrics["core_fair_pb"] = core_fair_pb
                        peer_metrics["sotp_fair_pb"] = sotp_fair_pb
                        peer_metrics["upside_pb"]    = round(
                            (sotp_fair_pb - parent_price) / parent_price * 100, 1)

                    if (med_pe and parent_metrics.get("eps")
                            and sotp_per_share is not None and parent_price):
                        core_fair_pe = round(med_pe * parent_metrics["eps"], 2)
                        sotp_fair_pe = round(core_fair_pe + sotp_per_share, 2)
                        peer_metrics["core_fair_pe"] = core_fair_pe
                        peer_metrics["sotp_fair_pe"] = sotp_fair_pe
                        peer_metrics["upside_pe"]    = round(
                            (sotp_fair_pe - parent_price) / parent_price * 100, 1)

            except Exception as _be:
                print(f"[SOTP] Sector benchmark computation failed for {symbol}: {_be}", flush=True)
                peer_metrics = None

        return {
            "symbol":           symbol,
            "company_name":     parent_name,
            "current_price":    round(parent_price, 2) if parent_price else None,
            "shares_cr":        round(parent_shares / 1e7, 2) if parent_shares else None,
            "market_cap_cr":    parent_mktcap_cr,
            "listed_stakes":    enriched,
            "listed_stakes_count":       len(enriched),
            "total_stake_value_cr":      round(total_stake_value, 0),
            "implied_core_value_cr":     implied_core_cr,
            "implied_core_per_share":    implied_core_per_share,
            "sotp_listed_per_share":     sotp_per_share,
            "conglomerate_discount_pct": conglomerate_discount_pct,
            "parent_metrics":            parent_metrics,
            "peer_metrics":              peer_metrics,
        }

    except Exception as e:
        import traceback as _tb
        _tb.print_exc()
        return JSONResponse(status_code=500, content={"error": str(e)})
    # db_connection uses thread-local connections — do not close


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
