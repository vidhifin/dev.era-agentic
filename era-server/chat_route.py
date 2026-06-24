"""
ERA Chat route — hyper-personalised stock market assistant.
Ported from Desktop/ERA/stock_server.py.

Routes:
  POST /api/era/chat       — main chat endpoint (Claude + DuckDB context)
  GET  /api/dna/profile    — Investor DNA profile
  GET  /api/dna/nudges     — proactive portfolio nudges
  POST /api/dna/rebuild    — manual DNA rebuild trigger
  POST /api/dna/view       — log a stock view event
"""

import os
import sys
import re
import time
import threading
from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from db_connection import qry, sf, cache_get, cache_set, db_available
from data_sources.zerodha import get_holdings, _load_env

router = APIRouter()


def _resolve_user_id(request: Request, anon_id: str = "") -> str:
    """Decode the era_session JWT to get the real user UUID.
    Falls back to anon_id or 'default' if not logged in."""
    try:
        import jwt as _jwt
        import os as _os
        tok = request.cookies.get("era_session")
        if tok:
            secret = _os.getenv("JWT_SECRET", "")
            payload = _jwt.decode(tok, secret, algorithms=["HS256"])
            uid = payload.get("sub") or payload.get("user_id") or payload.get("id")
            if uid:
                return uid
    except Exception:
        pass
    return anon_id or "default"

# ── Investor DNA (optional — graceful fallback if era_profile.py missing) ──────
_ERA_PROFILE_ENABLED = False
_PROFILE_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),  # era-agentic/
    "era_profile.py"
)
_parent = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Use append (NOT insert(0)) so era-server/ stays ahead in sys.path.
# insert(0) would make era-agentic/ shadow era-server/chat_sessions.py
# with the older root-level chat_sessions.py — killing session persistence.
if _parent not in sys.path:
    sys.path.append(_parent)

if os.path.exists(_PROFILE_PATH):
    try:
        from era_profile import get_profile, classify_question, classify_sentiment
        _ERA_PROFILE_ENABLED = True
    except Exception as e:
        print(f"[Chat] era_profile not loaded: {e}", flush=True)

# ── User stock context (investment thesis, entry prices, horizons) ─────────────
_USER_CTX_ENABLED = False
try:
    from user_context import get_user_context
    _USER_CTX_ENABLED = True
    print("[Chat] user_context loaded OK", flush=True)
except Exception as e:
    print(f"[Chat] user_context not loaded: {e}", flush=True)

# ── Chat session manager (short-term + long-term memory) ──────────────────────
_SESSION_ENABLED = False
_extract_behavior_from_messages = None
try:
    from chat_sessions import get_session_manager, summarize_session, generate_suggested_questions, generate_chat_name
    # extract_behavior_from_messages was added later — import separately so older installs still work
    try:
        from chat_sessions import extract_behavior_from_messages as _extract_behavior_from_messages
    except ImportError:
        def _extract_behavior_from_messages(messages, ticker):
            return None
        print("[Chat] extract_behavior_from_messages not found in chat_sessions — using stub", flush=True)
    extract_behavior_from_messages = _extract_behavior_from_messages
    _SESSION_ENABLED = True
    print("[Chat] chat_sessions loaded OK", flush=True)
except Exception as e:
    import traceback as _tb_init
    print(f"[Chat] chat_sessions not loaded: {e}", flush=True)
    _tb_init.print_exc()

if not _ERA_PROFILE_ENABLED:
    def get_profile(): return None
    def classify_question(t): return "general"
    def classify_sentiment(t): return "neutral"

# ── Event Alerts (Level 7: upcoming corporate events + per-user impact) ───────
_ERA_EVENTS_ENABLED = False
try:
    from era_events import get_event_alerts_context
    _ERA_EVENTS_ENABLED = True
    print("[Chat] era_events loaded OK", flush=True)
except Exception as _e:
    print(f"[Chat] era_events not loaded: {_e}", flush=True)

# ── Portfolio Management (Level 10: health scoring + rebalancing) ─────────────
_ERA_PORTMGMT_ENABLED = False
try:
    from era_portfolio_mgmt import get_portfolio_mgmt_context
    _ERA_PORTMGMT_ENABLED = True
    print("[Chat] era_portfolio_mgmt loaded OK", flush=True)
except Exception as _e:
    print(f"[Chat] era_portfolio_mgmt not loaded: {_e}", flush=True)


# ── Background: auto-close stale sessions every 5 minutes ────────────────────
def _run_session_cleanup():
    """Close sessions idle > 30 min. Runs at startup and then every 5 minutes."""
    if not _SESSION_ENABLED:
        return
    try:
        _load_env()
        sm = get_session_manager()
        for s in sm.get_stale_sessions(timeout_minutes=30):
            summary = summarize_session(s["messages"], s.get("ticker", ""))
            # Extract behavioral traits from conversation
            behavior = extract_behavior_from_messages(s["messages"], s.get("ticker", ""))
            if behavior and _ERA_PROFILE_ENABLED:
                try:
                    p = get_profile(s["user_id"])
                    p._traits = {k: v for k, v in behavior.items() if v is not None}
                    p._save_traits()
                    print(f"[Sessions] Stored behavior traits for {s['user_id'][:8]}", flush=True)
                except Exception:
                    pass
            sm.close_session(s["session_id"], s["user_id"], s["ticker"], summary or None)
            print(
                f"[Sessions] Auto-closed {s['session_id'][:8]} "
                f"ticker={s.get('ticker') or 'general'}",
                flush=True,
            )
    except Exception as e:
        print(f"[Sessions] Cleanup error: {e}", flush=True)


def _start_session_cleanup():
    def _loop():
        import time
        _run_session_cleanup()   # immediately on startup — catches sessions from last run
        while True:
            time.sleep(300)
            _run_session_cleanup()

    threading.Thread(target=_loop, daemon=True).start()


_start_session_cleanup()


# ── Portfolio cache (refreshed every 5 min) ───────────────────────────────────
_portfolio_cache: list = []
_portfolio_cache_ts: float = 0
_PORTFOLIO_TTL = 300  # 5 minutes


def _get_portfolio() -> list:
    global _portfolio_cache, _portfolio_cache_ts
    now = time.time()
    if now - _portfolio_cache_ts < _PORTFOLIO_TTL and _portfolio_cache:
        return _portfolio_cache
    raw = get_holdings()
    # Dev fallback: if broker returns nothing and MOCK_HOLDINGS is set, use that
    if not raw:
        import json as _json
        _mock = os.environ.get("MOCK_HOLDINGS", "")
        if _mock:
            try:
                raw = _json.loads(_mock)
            except Exception:
                pass
    enriched = []
    for h in raw:
        sym    = h.get("tradingsymbol", "")
        qty    = h.get("quantity", 0)
        if qty <= 0:
            continue
        avg_px  = h.get("average_price", 0)
        last_px = h.get("last_price", 0) or avg_px
        pnl     = (last_px - avg_px) * qty
        pnl_pct = ((last_px - avg_px) / avg_px * 100) if avg_px > 0 else 0
        name, sector = sym, None
        if db_available():
            co = qry("SELECT company_name, COALESCE(sector,industry) FROM companies WHERE symbol=?", [sym])
            if co:
                name   = co[0][0] or sym
                sector = co[0][1]
        enriched.append({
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
    enriched.sort(key=lambda x: x["current_value"], reverse=True)
    _portfolio_cache    = enriched
    _portfolio_cache_ts = now
    return enriched


# ── Knowledge check: verify if ticker has data in database ────────────────────
def _ticker_has_sufficient_data(ticker: str) -> dict:
    """
    Check if the database has sufficient information for a ticker.
    Returns: {
        "has_data": bool,
        "financial_records": int,
        "price_records": int,
        "latest_year": str or None,
        "message": str
    }
    """
    if not ticker or not db_available():
        return {
            "has_data": False,
            "financial_records": 0,
            "price_records": 0,
            "latest_year": None,
            "message": "Database not available"
        }
    
    ticker_upper = ticker.upper().strip()
    
    # Check if company exists
    company_row = qry("SELECT company_name FROM companies WHERE symbol=?", [ticker_upper])
    if not company_row:
        return {
            "has_data": False,
            "financial_records": 0,
            "price_records": 0,
            "latest_year": None,
            "message": f"Symbol {ticker} not found in database"
        }
    
    # Check financial data
    fin_rows = qry(
        "SELECT COUNT(*), MAX(year) FROM financials WHERE symbol=? AND period='annual'",
        [ticker_upper]
    )
    fin_count = fin_rows[0][0] if fin_rows else 0
    latest_year = str(fin_rows[0][1]) if fin_rows and fin_rows[0][1] else None
    
    # Check price data
    price_rows = qry(
        "SELECT COUNT(*) FROM prices WHERE symbol=?",
        [ticker_upper]
    )
    price_count = price_rows[0][0] if price_rows else 0
    
    has_sufficient = fin_count > 0 and price_count > 0
    
    message = ""
    if not has_sufficient:
        missing = []
        if fin_count == 0:
            missing.append("financial data")
        if price_count == 0:
            missing.append("price history")
        message = f"Insufficient data for {ticker}: missing {', '.join(missing)}"
    
    return {
        "has_data": has_sufficient,
        "financial_records": fin_count,
        "price_records": price_count,
        "latest_year": latest_year,
        "message": message
    }


# ══════════════════════════════════════════════════════════════════════════════
#  CONTEXT BUILDERS  (ported verbatim from stock_server.py)
# ══════════════════════════════════════════════════════════════════════════════

_BANK_KEYWORDS = ('bank', 'nbfc', 'financial services', 'insurance',
                  'housing finance', 'microfinance')


def run_dcf_scenario(ticker: str, high_growth=None, wacc=None,
                     terminal_growth=None, projection_years=None,
                     beta=None, base_fcf=None) -> dict:
    """
    Re-run OUR DCF model for `ticker` with custom assumptions and return the
    revised intrinsic value. Rates are decimals (0.27 = 27%); base_fcf is in
    ₹ crore; beta is unitless. Any subset of assumptions may be overridden —
    everything not supplied falls back to the model's computed default. Used by
    the chat run_dcf tool so the assistant computes real numbers instead of guessing.
    """
    try:
        import os as _os
        _ea = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "equity_analyst")
        if _ea not in sys.path:
            sys.path.insert(0, _ea)
        from equity_analyst import FinancialDataExtractor, classify_company, DCFModel
        from local_db_fetcher import LocalDBFetcher

        sym = (ticker or "").upper().strip()
        raw = LocalDBFetcher(sym).fetch()
        raw["company_info"]["ticker"] = sym
        raw.setdefault("key_metrics", {})["symbol"] = sym
        ctype = classify_company(raw["company_info"])
        ext = FinancialDataExtractor(raw)

        ov: dict = {}
        if high_growth is not None:      ov["force_high_growth"] = float(high_growth)
        if wacc is not None:             ov["wacc"] = float(wacc)
        if terminal_growth is not None:  ov["terminal_growth"] = float(terminal_growth)
        if projection_years is not None: ov["projection_years"] = int(projection_years)
        if beta is not None:             ov["beta"] = float(beta)
        if base_fcf is not None:         ov["base_fcf"] = float(base_fcf)

        # When the caller pins neither beta nor WACC, default to the SAME blended beta the
        # valuation tab uses — otherwise infer_beta (e.g. IndiGo → 9.7) skews the scenario.
        if "beta" not in ov and "wacc" not in ov:
            try:
                from valuation_route import _get_blended_beta
                _b, _ = _get_blended_beta(sym, ctype)
                if _b is not None:
                    ov["beta"] = float(_b)
            except Exception:
                pass

        res = DCFModel(ext, overrides=ov, ctype=ctype).run()
        d = res.details or {}
        iv = float(res.iv)
        px = float(res.px) if getattr(res, "px", None) else None
        return {
            "ticker": sym,
            "intrinsic_value_per_share": round(iv, 2),
            "current_price": round(px, 2) if px else None,
            "upside_vs_price_pct": round((iv - px) / px * 100, 1) if px else None,
            "assumptions_used": {
                "revenue_growth_pct":  round(d.get("_h_grow", 0) * 100, 1),
                "wacc_pct":            round(d.get("_wacc", 0) * 100, 2),
                "terminal_growth_pct": round(d.get("_tg", 0) * 100, 1),
                "beta":                round(d.get("_beta", 0), 2),
                "base_fcf_cr":         round(d.get("_base", 0), 0),
                "projection_years":    d.get("_yrs"),
            },
            "wacc_buildup": {
                "risk_free_rate_pct":         round(d.get("_rf", 0) * 100, 2),
                "equity_risk_premium_pct":    round(d.get("_erp", 0) * 100, 2),
                "beta":                       round(d.get("_beta", 0), 2),
                "cost_of_equity_pct":         round(d.get("_ke", 0) * 100, 2),
                "after_tax_cost_of_debt_pct": round(d.get("_kd_aft", 0) * 100, 2),
                "equity_weight_pct":          round(d.get("_ew", 0) * 100, 1),
                "debt_weight_pct":            round(d.get("_dw", 0) * 100, 1),
                "wacc_pct":                   round(d.get("_wacc", 0) * 100, 2),
                "formula":                    "WACC = equity_weight × (risk_free + beta × ERP) + debt_weight × after_tax_cost_of_debt",
            },
        }
    except Exception as e:
        print(f"[ERA Chat] run_dcf_scenario failed for {ticker}: {e}", flush=True)
        return {"error": f"Could not run the DCF for {ticker}: {str(e)[:160]}"}


def run_full_valuation(ticker: str) -> dict:
    """
    Run EVERY model Intrynsic applies to this company (DCF, P/E, EV/EBITDA, DDM,
    Graham, etc. — whichever the selector picks for its type) and return each
    model's intrinsic value plus its full assumptions/workings, the blended IV,
    and the IV range. Lets the chat answer questions about ANY model, not just DCF.
    """
    try:
        import os as _os
        _ea = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "equity_analyst")
        if _ea not in sys.path:
            sys.path.insert(0, _ea)
        from equity_analyst import (
            FinancialDataExtractor, classify_company,
            run_all_models, select_models_with_rationale, generate_explanation,
        )
        from local_db_fetcher import LocalDBFetcher

        sym = (ticker or "").upper().strip()
        raw = LocalDBFetcher(sym).fetch()
        raw["company_info"]["ticker"] = sym
        raw.setdefault("key_metrics", {})["symbol"] = sym
        ctype = classify_company(raw["company_info"])
        ext = FinancialDataExtractor(raw)
        # Use the SAME blended beta the valuation tab injects. Without this, the DCF falls
        # back to infer_beta — e.g. IndiGo relevers to β=9.7 → WACC 44% → negative IV, which
        # is exactly the stale-looking number the chat was showing vs the (correct) val tab.
        try:
            from valuation_route import _get_blended_beta
            _blended, _ = _get_blended_beta(sym, ctype)
        except Exception:
            _blended = None
        _beta = _blended if _blended is not None else ext.infer_beta(ctype)
        sel = select_models_with_rationale(ext, ctype, raw)
        methods = sel.get("selected") or ["DCF"]
        results = run_all_models(ext, ctype, methods, overrides={"beta": _beta})
        try:
            from valuation_route import _apply_new_business_to_dcf
            _apply_new_business_to_dcf(results, sym)   # fold OSAT/new-business into DCF IV
        except Exception as _nbe:
            print(f"[ERA Chat] new-business fold skipped: {_nbe}", flush=True)
        name = raw["company_info"].get("name", sym)
        expl = generate_explanation(name, ctype, results, raw.get("key_metrics", {}))

        models = []
        px = None
        for r in results:
            det = getattr(r, "details", {}) or {}
            # human-readable workings only (skip the raw _underscore scalars)
            workings = {k: v for k, v in det.items() if not str(k).startswith("_")}
            models.append({
                "method": getattr(r, "method", "?"),
                "intrinsic_value_per_share": round(float(getattr(r, "iv", 0) or 0), 2),
                "assumptions_and_workings": workings,
            })
            if px is None and getattr(r, "px", None):
                try: px = float(r.px)
                except Exception: pass

        return {
            "ticker": sym,
            "company_type": ctype,
            "current_price": round(px, 2) if px else None,
            "blended_intrinsic_value": round(float(expl.get("iv_avg", 0) or 0), 2),
            "iv_range": [round(float(expl.get("iv_low", 0) or 0), 2),
                         round(float(expl.get("iv_high", 0) or 0), 2)],
            "models_selected": methods,
            "models": models,
        }
    except Exception as e:
        print(f"[ERA Chat] run_full_valuation failed for {ticker}: {e}", flush=True)
        return {"error": f"Could not run the valuation for {ticker}: {str(e)[:160]}"}


def _broker_estimates_block(sym: str) -> str:
    """
    Real analyst/broker consensus from the same source the valuation page uses
    (price_targets + analyst_estimates, ≤60 days old). Returns "" when none —
    so the model knows to say "I don't have it" rather than invent a feed.
    """
    try:
        from guidance_route import _get_gcon
        g = _get_gcon()
        if g is None:
            return ""
        out: list[str] = []

        pt = g.execute(
            "SELECT mean_target, low_target, high_target, num_analysts "
            "FROM price_targets WHERE symbol = ?", [sym]
        ).fetchone()
        if pt and pt[0]:
            rng = f" (range ₹{pt[1]:,.0f}–₹{pt[2]:,.0f})" if pt[1] and pt[2] else ""
            out.append(f"Average broker price target: ₹{pt[0]:,.0f}{rng} across {pt[3] or '?'} analysts.")

        rows = g.execute(
            "SELECT metric, period, period_label, avg_estimate, num_analysts, growth_pct "
            "FROM analyst_estimates WHERE symbol = ? AND fetched_at >= NOW() - INTERVAL 60 DAY "
            "ORDER BY metric, period", [sym]
        ).fetchall()
        for metric, period, label, avg, n, growth in (rows or []):
            m = str(metric).lower()
            if m in ("revenue", "eps") and str(period) in ("0y", "+1y") and growth is not None:
                when = label or period
                nm = "Revenue" if m == "revenue" else "EPS"
                out.append(f"Analyst {nm} estimate for {when}: ~{growth:.0f}% growth"
                           f"{f' (consensus {avg:,.1f})' if avg else ''}, {n or '?'} analysts.")

        if not out:
            return ""
        return ("\n\nBROKER / ANALYST CONSENSUS (real figures from our analyst-estimates DB — "
                "use ONLY these when the user asks what analysts expect; if a specific number "
                "is not listed here, say you don't have it rather than estimating or inventing one. "
                "Note: the analyst growth % is the brokers' headline estimate and is a different "
                "metric from any growth you compute by dividing one forecast year by another):\n"
                + "\n".join("  • " + x for x in out))
    except Exception as e:
        print(f"[ERA Chat] broker estimates block failed for {sym}: {e}", flush=True)
        return ""


def _era_build_context(sym: str) -> str:
    """
    Build a comprehensive context string for the ERA system prompt.
    Cached per ticker for 30 minutes.
    """
    cached = cache_get(f"__era_ctx_{sym}__")
    if cached:
        return cached

    lines = []

    # ── 1. Company identity ───────────────────────────────────────────────────
    co = qry("SELECT company_name, sector, industry FROM companies WHERE symbol=?", [sym])
    sector = industry = name = None
    if co:
        name, sector, industry = co[0]
        lines.append(f"Company: {name} (NSE: {sym})")
        if sector:   lines.append(f"Sector: {sector}")
        if industry: lines.append(f"Industry: {industry}")
    else:
        lines.append(f"Ticker: {sym} (may be delisted or not in NSE list)")

    is_bank = any(k in (sector or '').lower() or k in (industry or '').lower()
                  or k in (name or '').lower() for k in _BANK_KEYWORDS)

    # ── 2. Price snapshot ─────────────────────────────────────────────────────
    price_row = qry(
        "SELECT close, date FROM prices WHERE symbol=? ORDER BY date DESC LIMIT 1", [sym])
    price_val = price_row[0][0] if price_row else None
    if price_val:
        lines.append(f"Current Price: ₹{price_val:,.2f} (as of {price_row[0][1]})")

    cutoff_52w = (datetime.now() - timedelta(days=365)).strftime("%Y-%m-%d")
    rng = qry("SELECT MAX(high), MIN(low) FROM prices WHERE symbol=? AND date >= ?",
              [sym, cutoff_52w])
    if rng and rng[0][0]:
        lines.append(f"52-Week High / Low: ₹{rng[0][0]:,.2f} / ₹{rng[0][1]:,.2f}")

    # ── 3. Annual financials (last 5 FYs) ─────────────────────────────────────
    fin = qry("""
        SELECT year, revenue, net_profit, ebitda, eps, debt, cash_equivalents,
               operating_cash_flow, capital_expenditure, shares_outstanding, equity,
               assets, depreciation_amortisation
        FROM financials WHERE symbol=? AND period='annual'
        ORDER BY year DESC LIMIT 5
    """, [sym])

    mcap_cr = shares_val = None

    if fin:
        lines.append(f"\nFinancial History (₹ Cr, most recent first):")
        for r in fin:
            yr, rev, pat, ebitda, eps, debt, cash, ocf, capex, shares, eq, assets, da = r
            parts = [f"FY{yr}"]
            if rev:    parts.append(f"Rev={rev:,.0f}")
            if pat:    parts.append(f"PAT={pat:,.0f}")
            if ebitda: parts.append(f"EBITDA={ebitda:,.0f}")
            if eps:    parts.append(f"EPS=₹{eps:.2f}")
            if debt is not None: parts.append(f"Debt={debt:,.0f}")
            if cash:   parts.append(f"Cash={cash:,.0f}")
            if not is_bank and ocf is not None:
                fcf = sf((ocf or 0) - (capex or 0))
                if fcf is not None:
                    parts.append(f"FCF={fcf:,.0f}")
            lines.append("  " + " | ".join(parts))

        latest = fin[0]
        yr_l, rev_l, pat_l, ebitda_l, eps_l, debt_l, cash_l, ocf_l, capex_l, shares_l, eq_l, assets_l, da_l = latest
        shares_val = shares_l

        ratios = []
        pe_ratio = None
        eps_cagr_pct = None

        if price_val and eps_l and eps_l > 0:
            pe_ratio = sf(price_val / eps_l)
            ratios.append(f"P/E: {pe_ratio}x")
        if rev_l and pat_l and rev_l > 0:
            ratios.append(f"PAT Margin: {sf(pat_l/rev_l*100,1)}%")
        if ebitda_l and rev_l and rev_l > 0:
            ratios.append(f"EBITDA Margin: {sf(ebitda_l/rev_l*100,1)}%")
        if price_val and shares_l and shares_l > 0:
            mcap_cr = sf(shares_l * price_val / 1e7, 0)
            ratios.append(f"Market Cap: ₹{mcap_cr:,.0f} Cr")
            if ebitda_l and ebitda_l > 0:
                ev = mcap_cr + (debt_l or 0) - (cash_l or 0)
                ratios.append(f"EV/EBITDA: {sf(ev/ebitda_l,1)}x")
        if eq_l and pat_l and eq_l > 0:
            ratios.append(f"ROE: {sf(pat_l/eq_l*100,1)}%")
        # ROCE = EBIT / Capital Employed
        if ebitda_l and da_l and eq_l is not None and debt_l is not None:
            ebit = ebitda_l - da_l
            cap_emp = (eq_l or 0) + (debt_l or 0)
            if cap_emp > 0:
                ratios.append(f"ROCE: {sf(ebit/cap_emp*100,1)}%")
        # ROA
        if pat_l and assets_l and assets_l > 0:
            ratios.append(f"ROA: {sf(pat_l/assets_l*100,1)}%")
        # D/E ratio
        if debt_l is not None and eq_l and eq_l > 0:
            ratios.append(f"D/E: {sf(debt_l/eq_l,2)}x")
        # FCF yield
        if not is_bank and ocf_l is not None and mcap_cr and mcap_cr > 0:
            fcf_l = (ocf_l or 0) - (capex_l or 0)
            ratios.append(f"FCF Yield: {sf(fcf_l/mcap_cr*100,1)}%")
        # Book value per share & P/B
        if shares_l and shares_l > 0 and eq_l:
            bvps = eq_l * 1e7 / shares_l
            if price_val and bvps > 0:
                ratios.append(f"P/B: {sf(price_val/bvps,2)}x")
        if ratios:
            lines.append("\nKey Ratios: " + " | ".join(ratios))

        if is_bank:
            lines.append("\nNote for ERA: This is a banking stock. FCF data omitted. "
                         "Focus on EPS trend, ROE, PAT margin, NIM instead.")

        # EPS + Revenue + PAT trends with CAGR
        eps_series = [(r[0], r[4]) for r in reversed(fin) if r[4] is not None]
        rev_series = [(r[0], r[1]) for r in reversed(fin) if r[1] is not None]
        pat_series = [(r[0], r[2]) for r in reversed(fin) if r[2] is not None]

        if len(eps_series) >= 2:
            fy_s, eps_s = eps_series[0]
            fy_e, eps_e = eps_series[-1]
            n_yrs = fy_e - fy_s
            if n_yrs > 0 and eps_s > 0 and eps_e > 0:
                eps_cagr = (eps_e / eps_s) ** (1 / n_yrs) - 1
                eps_cagr_pct = eps_cagr * 100
                lines.append(f"\nGrowth Trends (FY{fy_s}→FY{fy_e}, {n_yrs} yrs):")
                lines.append(f"  EPS: ₹{eps_s:.2f}→₹{eps_e:.2f} ({eps_cagr*100:+.1f}% CAGR)")
                if len(rev_series) >= 2:
                    _, rev_s = rev_series[0]; _, rev_e = rev_series[-1]
                    if rev_s and rev_s > 0:
                        rev_cagr = (rev_e / rev_s) ** (1 / n_yrs) - 1
                        lines.append(f"  Revenue: ₹{rev_s:,.0f}→₹{rev_e:,.0f} Cr ({rev_cagr*100:+.1f}% CAGR)")
                if len(pat_series) >= 2:
                    _, pat_s = pat_series[0]; _, pat_e = pat_series[-1]
                    if pat_s and pat_s > 0:
                        pat_cagr = (pat_e / pat_s) ** (1 / n_yrs) - 1
                        lines.append(f"  PAT: ₹{pat_s:,.0f}→₹{pat_e:,.0f} Cr ({pat_cagr*100:+.1f}% CAGR)")
                # PEG ratio
                if pe_ratio and eps_cagr_pct and eps_cagr_pct > 0:
                    peg = float(pe_ratio) / eps_cagr_pct
                    lines.append(f"  PEG Ratio: {sf(peg,2)}x  (P/E {pe_ratio} ÷ EPS growth {eps_cagr_pct:.1f}%)")
                old_px_row = qry(
                    "SELECT close FROM prices WHERE symbol=? AND date >= ? ORDER BY date LIMIT 1",
                    [sym, f"{fy_s}-04-01"])
                if old_px_row and price_val and old_px_row[0][0] > 0:
                    old_px = old_px_row[0][0]
                    px_cagr = (price_val / old_px) ** (1 / n_yrs) - 1
                    lines.append(f"  Price: ₹{old_px:,.2f}→₹{price_val:,.2f} ({px_cagr*100:+.1f}% CAGR)")
                    gap = px_cagr - eps_cagr
                    if abs(gap) > 0.05:
                        lines.append(f"  Note: Price {'re-rated UP faster than EPS (premium expanded)' if gap > 0 else 'lagged EPS growth (value building up)'}")

    # ── 4. Dividend yield — from DB corporate_actions only ───────────────────
    div_rows = qry(
        "SELECT date, value FROM corporate_actions "
        "WHERE symbol=? AND action_type='dividend' "
        "ORDER BY date DESC LIMIT 1",
        [sym]
    )
    if div_rows:
        d_date, d_val = div_rows[0]
        lines.append(f"\nLast Dividend: ₹{d_val}/share (as of {d_date})")
    # (yfinance dividend fetch removed — DB-only)

    # ── 5. Recent news — DISABLED (yfinance news removed, use NewsAgent instead) ──
    # News is fetched by NewsAgent in the valuation stream, not here
    pass

    # ── 6. Shareholding ───────────────────────────────────────────────────────
    sh = qry("""
        SELECT quarter_end, promoter_pct, fii_pct, dii_pct, public_pct
        FROM shareholding WHERE symbol=? ORDER BY quarter_end DESC LIMIT 2
    """, [sym])
    if sh:
        q0 = sh[0]
        lines.append(f"\nShareholding (as of {q0[0]}):")
        lines.append(f"  Promoters={q0[1]}%  FII={q0[2]}%  DII={q0[3]}%  Public={q0[4]}%")
        if len(sh) > 1:
            q1 = sh[1]
            delta = sf((q0[1] or 0) - (q1[1] or 0), 2) if q0[1] and q1[1] else None
            if delta is not None and abs(delta) >= 0.1:
                lines.append(f"  Promoter holding {'▲ increased' if delta > 0 else '▼ decreased'} "
                             f"by {abs(delta)}% vs {q1[0]}")

    # ── 7. Peer comparison ────────────────────────────────────────────────────
    if sector and mcap_cr:
        peers = qry("""
            SELECT f.symbol, c.company_name, f.revenue, f.net_profit, f.ebitda, f.eps, f.shares_outstanding
            FROM financials f
            JOIN companies c ON c.symbol = f.symbol
            WHERE c.sector = ?
              AND f.symbol != ?
              AND f.period = 'annual'
              AND f.year = (SELECT MAX(year) FROM financials WHERE symbol=f.symbol AND period='annual')
              AND f.revenue IS NOT NULL
            ORDER BY ABS(f.shares_outstanding - ?)
            LIMIT 5
        """, [sector, sym, shares_val or 0])

        if peers:
            lines.append(f"\nPeer Comparison (same sector: {sector}):")
            lines.append(f"  {'Ticker':<12} {'Rev (Cr)':>10} {'PAT Margin':>11} {'EPS':>8} {'P/E':>7}")
            lines.append("  " + "─" * 52)
            if fin and price_val and fin[0][4] and fin[0][4] > 0:
                subj_pe = sf(price_val / fin[0][4], 1)
                subj_pm = sf((fin[0][2] or 0) / (fin[0][1] or 1) * 100, 1) if fin[0][1] else None
                lines.append(f"  {sym:<12} {(fin[0][1] or 0):>10,.0f} "
                             f"{str(subj_pm)+'%':>11} "
                             f"₹{(fin[0][4] or 0):>6.2f} {str(subj_pe)+'x':>7}  ← YOU")
            for p in peers:
                psym, _, prev, ppat, _, peps, _ = p
                ppx_row = qry("SELECT close FROM prices WHERE symbol=? ORDER BY date DESC LIMIT 1", [psym])
                ppx  = ppx_row[0][0] if ppx_row else None
                ppe  = sf(ppx / peps, 1) if ppx and peps and peps > 0 else None
                ppm  = sf((ppat or 0) / (prev or 1) * 100, 1) if prev else None
                lines.append(f"  {psym:<12} {(prev or 0):>10,.0f} "
                             f"{str(ppm)+'%' if ppm else 'N/A':>11} "
                             f"₹{(peps or 0):>6.2f} {str(ppe)+'x' if ppe else 'N/A':>7}")

    # ── 8. Sector benchmarks ──────────────────────────────────────────────────
    if sector:
        sb = qry("SELECT metric, value FROM sector_benchmarks WHERE sector=?", [sector])
        if sb:
            bench  = {m: v for m, v in sb}
            bparts = []
            if 'roe_median'        in bench: bparts.append(f"Median ROE={sf(bench['roe_median']*100,1)}%")
            if 'pat_margin_median' in bench: bparts.append(f"Median PAT Margin={sf(bench['pat_margin_median']*100,1)}%")
            if 'fcf_to_pat_median' in bench: bparts.append(f"Median FCF/PAT={sf(bench['fcf_to_pat_median']*100,1)}%")
            if bparts:
                lines.append(f"\nSector Benchmarks ({sector}): " + " | ".join(bparts))

    # ── 9. Broker / analyst consensus (same source as the valuation page) ───────
    _bk = _broker_estimates_block(sym)
    if _bk:
        lines.append(_bk)

    result = "\n".join(lines)
    cache_set(f"__era_ctx_{sym}__", result, ttl=1800)
    return result


_VALUATION_INTENT_KW = [
    "intrinsic value", "intrinsic valuation", "iv of", "iv for",
    "fair value", "fair price", "target price", "dcf", "valuation of",
    "valuation for", "is it overvalued", "is it undervalued",
    "overvalued", "undervalued", "worth buying", "worth investing",
    "price target", "should i buy", "upside", "downside",
    "margin of safety",
]


def _is_valuation_query(message: str) -> bool:
    m = message.lower()
    return any(kw in m for kw in _VALUATION_INTENT_KW)


_ADVISORY_KEYWORDS = [
    "should i", "should i buy", "should i sell", "should i hold",
    "worth buying", "good buy", "right time", "good time to buy",
    "add more", "exit", "average down", "book profit", "take profit",
    "invest in", "portfolio", "allocation", "risky", "safe bet",
    "recommend", "suggestion", "advice", "what do you think",
    "can i buy", "is it good", "is it worth", "good investment",
    "hold or sell", "buy or sell", "buy or wait", "long term pick",
    "for someone like me", "my situation", "my portfolio",
]

def _is_advisory_message(message: str) -> bool:
    """Return True only for messages asking for personal advice/decisions."""
    m = message.lower()
    return any(kw in m for kw in _ADVISORY_KEYWORDS)


def _extract_stock_from_message(message: str) -> str:
    """
    Try to resolve an NSE ticker from free-form message text.
    Checks:
      1. Exact symbol match (e.g. 'TCS', 'INFY') — uppercase word in message
      2. Company-name prefix match in the DB (e.g. 'tata consultancy' → TCS)
    Returns uppercase ticker string or "" if not found.
    """
    if not db_available():
        return ""
    import re
    # 1. Extract candidate words (2-15 uppercase chars, or lowercase to check as symbol)
    words = re.findall(r"\b[A-Za-z][A-Za-z0-9&]{1,14}\b", message)
    # Deduplicate preserving order; check each as a potential symbol
    seen = set()
    candidates = []
    for w in words:
        up = w.upper()
        if up not in seen:
            seen.add(up)
            candidates.append(up)

    # Batch query: which of these words are valid NSE symbols?
    if candidates:
        placeholders = ",".join(["?"] * len(candidates))
        rows = qry(
            f"SELECT symbol FROM companies WHERE symbol IN ({placeholders})",
            candidates,
        )
        if rows:
            return rows[0][0]  # return first match

    # 2. Company-name match — look for a company's distinctive brand phrase (its
    #    first two name tokens, e.g. "cg power", "hdfc bank", "tata steel") as a
    #    contiguous substring of the message. This resolves names the exact-symbol
    #    check misses — users type "CG Power" but the DB symbol is "CGPOWER" — and
    #    short first tokens like "CG" that the old word-token filter dropped. It also
    #    avoids the old single-word trap (matching "power" → POWERGRID), because the
    #    full two-word phrase "power grid" won't appear in a "CG Power" question.
    msg_norm = re.sub(r"\s+", " ", " " + re.sub(r"[^a-z0-9 ]", " ", message.lower()) + " ")
    _GEN = {"the", "limited", "ltd", "india", "indian", "co", "company",
            "corporation", "corp", "and", "of"}
    name_rows = qry("SELECT symbol, LOWER(company_name) FROM companies LIMIT 6000")
    best_sym, best_len = "", 0
    if name_rows:
        for sym, name in name_rows:
            toks = [t for t in re.sub(r"[^a-z0-9 ]", " ", name or "").split() if t and t not in _GEN]
            if not toks:
                continue
            phrase = " ".join(toks[:2])          # distinctive 2-word brand phrase
            if len(phrase) < 5:                  # too short/ambiguous → leave to symbol match
                continue
            if f" {phrase} " in msg_norm and len(phrase) > best_len:
                best_sym, best_len = sym, len(phrase)
        if best_sym:
            return best_sym
    return ""


def _era_valuation_snapshot_bg(ticker: str):
    """Run valuation engine in background thread to warm the cache."""
    cache_key = f"__era_val_{ticker}__"
    if cache_get(cache_key) is not None:
        return  # already cached
    try:
        _era_valuation_snapshot(ticker)
        print(f"[ValEngine] Background cache warmed for {ticker}", flush=True)
    except Exception as e:
        print(f"[ValEngine] Background warm failed for {ticker}: {e}", flush=True)


def _era_valuation_snapshot(ticker: str) -> str:
    """
    Run the complete valuation engine and expose ALL data to the chatbot —
    every model with full assumptions, WACC build-up, financials (P&L / BS / CF),
    shareholding, dividends, forward projections, reverse DCF, gap analysis,
    quality checks, and sector ratios.  Cached 30 min.
    """
    cache_key = f"__era_val_{ticker}__"
    cached = cache_get(cache_key)
    if cached is not None:
        return cached

    try:
        import sys
        from pathlib import Path as _P
        # Must add equity_analyst/ BEFORE era-agentic/ so that
        # "from equity_analyst import ..." resolves to the inner equity_analyst.py
        # (matching valuation_route.py's import style).
        # Using equity_analyst.local_db_fetcher style fails because valuation_route.py
        # already registered the inner equity_analyst.py as sys.modules['equity_analyst'].
        _ea_pkg  = str(_P(__file__).parent.parent / "equity_analyst")
        _ea_root = str(_P(__file__).parent.parent)
        for _p in [_ea_pkg, _ea_root]:
            if _p not in sys.path:
                sys.path.insert(0, _p)

        from equity_analyst import (
            FinancialDataExtractor, classify_company,
            run_all_models, VALUATION_METHODS,
            generate_explanation, reverse_dcf_growth,
            generate_gap_analysis, select_models_with_rationale,
        )
        from local_db_fetcher import LocalDBFetcher
        # Lazy import to reuse the EXACT same beta + model-selection as the
        # Valuation Engine tab — this guarantees identical IV numbers in chat.
        from valuation_route import _get_blended_beta

        raw = LocalDBFetcher(ticker).fetch()
        if raw is None:
            cache_set(cache_key, "", ttl=1800)
            return ""

        km  = raw.get("key_metrics", {})
        cmp = km.get("current_price", 0) or 0

        # ── Mirror valuation_route.py exactly ────────────────────────────────
        raw["company_info"]["ticker"] = ticker   # needed for TICKER_TYPE_OVERRIDES
        ctype = classify_company(raw["company_info"])
        ext   = FinancialDataExtractor(raw)

        # Same blended-beta override the Valuation Engine tab uses
        _blended, _ = _get_blended_beta(ticker, ctype)
        _beta        = _blended if _blended is not None else ext.infer_beta(ctype)

        # Same decision-tree model selection as the Valuation Engine tab
        selection = select_models_with_rationale(ext, ctype, raw)
        methods   = (selection["selected"]
                     if selection.get("selected")
                     else VALUATION_METHODS.get(ctype, ["DCF"]))

        results = run_all_models(ext, ctype, methods, overrides={"beta": _beta})
        try:
            from valuation_route import _apply_new_business_to_dcf
            _apply_new_business_to_dcf(results, ticker)   # fold OSAT/new-business into DCF IV
        except Exception as _nbe:
            print(f"[ERA Chat] new-business fold skipped: {_nbe}", flush=True)
        expl    = generate_explanation(
            raw["company_info"].get("name", ticker), ctype, results, km
        )

        iv_low  = round(expl.get("iv_low",  0), 0)
        iv_high = round(expl.get("iv_high", 0), 0)
        iv_avg  = round(expl.get("iv_avg",  0), 0)
        upside  = round(expl.get("upside",  0), 1)

        L = []   # output lines

        # ── 1. Header ─────────────────────────────────────────────────────────
        L.append("\n\n=== VALUATION ENGINE — COMPLETE DATA ===")
        L.append(f"Company : {raw['company_info'].get('name', ticker)}")
        L.append(f"Type    : {ctype}  |  Sector: {raw['company_info'].get('sector','')}")
        L.append(f"CMP     : ₹{cmp:,.0f}  |  Market Cap: ₹{km.get('market_cap_cr',0):,.0f} Cr")
        L.append(f"52w Hi  : ₹{km.get('high_52w',0):,.0f}  |  52w Lo: ₹{km.get('low_52w',0):,.0f}")
        L.append(f"P/E     : {km.get('pe_ratio','N/A')}x  |  Book Value/Share: ₹{km.get('book_value',0):,.0f}")
        L.append(f"ROE     : {km.get('roe','N/A')}%  |  Div Yield: {km.get('dividend_yield','N/A')}%")

        # ── 2. Overall verdict ────────────────────────────────────────────────
        L.append(f"\n--- OVERALL VERDICT ---")
        L.append(f"Verdict  : {expl.get('overall','N/A')}")
        L.append(f"IV Range : ₹{iv_low:,.0f} – ₹{iv_high:,.0f}  (avg ₹{iv_avg:,.0f})")
        L.append(f"Upside   : {upside:+.1f}% vs CMP")
        headline = expl.get("headline", "")
        if headline:
            L.append(f"Headline : {headline}")

        # ── 3. P/E trading range ─────────────────────────────────────────────
        try:
            eps_pe = km.get("eps") or ext.eps_for_pe()
            hi52, lo52 = km.get("high_52w"), km.get("low_52w")
            if eps_pe and eps_pe > 0 and hi52 and lo52:
                L.append(f"P/E Range (12m): {lo52/eps_pe:.1f}x – {hi52/eps_pe:.1f}x  |  Current: {cmp/eps_pe:.1f}x")
        except Exception:
            pass

        # ── 4. All models with FULL assumptions ───────────────────────────────
        L.append("\n--- VALUATION MODELS (ALL) ---")
        plain = {p["method"]: p for p in expl.get("plain_results", [])}
        for r in results:
            d   = getattr(r, "details", {}) or {}
            pr  = plain.get(r.method, {})
            L.append(f"\n[{r.method}]  IV ₹{r.iv:,.0f}  |  Upside {r.upside:+.1f}%  |  Verdict: {r.verdict}")
            if pr.get("description"):
                L.append(f"  What it means: {pr['description']}")
            # Dump all human-readable assumption fields (skip private _ keys)
            for k, v in d.items():
                if not k.startswith("_"):
                    L.append(f"  {k}: {v}")

        # ── 5. WACC build-up ──────────────────────────────────────────────────
        L.append("\n--- WACC BUILD-UP ---")
        try:
            wacc_val = ext.wacc()
            ke_val   = ext.cost_of_equity()
            # Pull raw scalars from DCF details if available
            dcf_d = next((getattr(r, "details", {}) for r in results if r.method == "DCF"), {}) or {}
            rf   = dcf_d.get("_rf")
            erp  = dcf_d.get("_erp")
            beta = dcf_d.get("_beta")
            kd_pre = dcf_d.get("_kd_pre")
            kd_aft = dcf_d.get("_kd_aft")
            ew   = dcf_d.get("_ew")
            dw   = dcf_d.get("_dw")
            tax  = dcf_d.get("_tax")
            if rf   is not None: L.append(f"  Risk-Free Rate (Rf)    : {rf*100:.2f}%")
            if erp  is not None: L.append(f"  Equity Risk Premium    : {erp*100:.2f}%")
            if beta is not None: L.append(f"  Beta                   : {beta:.2f}")
            L.append(        f"  Cost of Equity (Ke)    : {ke_val*100:.2f}%")
            if kd_pre is not None: L.append(f"  Cost of Debt (pre-tax) : {kd_pre*100:.2f}%")
            if kd_aft is not None: L.append(f"  Cost of Debt (post-tax): {kd_aft*100:.2f}%")
            if tax   is not None: L.append(f"  Corporate Tax Rate     : {tax*100:.1f}%")
            if ew    is not None: L.append(f"  Equity Weight          : {ew*100:.1f}%  |  Debt Weight: {(dw or 0)*100:.1f}%")
            L.append(        f"  WACC                   : {wacc_val*100:.2f}%")
        except Exception:
            pass

        # ── 6. P&L table (last 7 years) ───────────────────────────────────────
        L.append("\n--- PROFIT & LOSS (₹ Cr) ---")
        try:
            pl  = raw.get("profit_loss", {})
            hdr = pl.get("headers", [])
            row = pl.get("rows", {})
            show_rows = ["Sales", "Operating Profit", "OPM %",
                         "Depreciation", "Interest", "Net Profit", "EPS in Rs"]
            yrs = hdr[-7:] if len(hdr) >= 7 else hdr
            L.append("  " + "  |  ".join(f"{y:>10}" for y in yrs))
            for rname in show_rows:
                vals = row.get(rname, [])
                vals = [v for v in vals if v is not None][-len(yrs):]
                if vals:
                    fmt  = [f"{v:>10.1f}" if "%" in rname else f"{v:>10,.0f}" for v in vals]
                    L.append(f"  {rname:<22}  " + "  |  ".join(fmt))
            # CAGR
            rev = [v for v in (row.get("Sales") or []) if v is not None]
            pat = [v for v in (row.get("Net Profit") or []) if v is not None]
            if len(rev) >= 3:
                L.append(f"  Revenue CAGR ({len(rev)-1}yr)  : {((rev[-1]/rev[0])**(1/(len(rev)-1))-1)*100:.1f}%")
            if len(pat) >= 3 and pat[0] > 0 and pat[-1] > 0:
                L.append(f"  PAT CAGR ({len(pat)-1}yr)      : {((pat[-1]/pat[0])**(1/(len(pat)-1))-1)*100:.1f}%")
        except Exception:
            pass

        # ── 7. Balance sheet (last 5 years) ───────────────────────────────────
        L.append("\n--- BALANCE SHEET (₹ Cr) ---")
        try:
            bs  = raw.get("balance_sheet", {})
            bh  = bs.get("headers", [])
            br  = bs.get("rows", {})
            yrs = bh[-5:] if len(bh) >= 5 else bh
            bs_rows = ["Share Capital + Reserves", "Borrowings",
                       "Cash & Equivalents", "Total Assets"]
            L.append("  " + "  |  ".join(f"{y:>10}" for y in yrs))
            for rname in bs_rows:
                vals = br.get(rname, [])
                vals = [v for v in vals if v is not None][-len(yrs):]
                if vals:
                    L.append(f"  {rname:<30}  " + "  |  ".join(f"{v:>10,.0f}" for v in vals))
            # D/E
            debt = ext.debt()
            eq   = ext.book_value_total_cr()
            if eq and eq > 0:
                L.append(f"  D/E Ratio: {debt/eq:.2f}x")
        except Exception:
            pass

        # ── 8. Cash flow (last 5 years) ────────────────────────────────────────
        L.append("\n--- CASH FLOW (₹ Cr) ---")
        try:
            cf  = raw.get("cash_flow", {})
            ch  = cf.get("headers", [])
            cr  = cf.get("rows", {})
            yrs = ch[-5:] if len(ch) >= 5 else ch
            L.append("  " + "  |  ".join(f"{y:>10}" for y in yrs))
            for rname in ["Cash from Operations", "Cash from Investing",
                          "Cash from Financing", "Free Cash Flow"]:
                vals = cr.get(rname, [])
                vals = [v for v in vals if v is not None][-len(yrs):]
                if vals:
                    L.append(f"  {rname:<25}  " + "  |  ".join(f"{v:>10,.0f}" for v in vals))
        except Exception:
            pass

        # ── 9. Quality checks ─────────────────────────────────────────────────
        L.append("\n--- QUALITY CHECKS ---")
        try:
            pl_rows = raw.get("profit_loss", {}).get("rows", {})
            profits = [v for v in (pl_rows.get("Net Profit") or []) if v is not None][-5:]
            if profits:
                L.append(f"  Consistent Profits : {sum(1 for p in profits if p>0)} / {len(profits)} years profitable")
            cf_rows = raw.get("cash_flow", {}).get("rows", {})
            fcf_v = [v for v in (cf_rows.get("Free Cash Flow") or cf_rows.get("Cash from Operations") or []) if v is not None][-5:]
            if fcf_v:
                L.append(f"  Positive FCF       : {sum(1 for f in fcf_v if f>0)} / {len(fcf_v)} years")
            debt  = ext.debt(); eq = ext.book_value_total_cr()
            if eq and eq > 0:
                de = debt / eq
                L.append(f"  Debt/Equity        : {de:.2f}x  ({'Low' if de<0.5 else 'Moderate' if de<1.5 else 'High'})")
            sh = raw.get("shareholding", {})
            prom = sh.get("Promoters") or sh.get("promoter_pct")
            fii  = sh.get("FIIs")  or sh.get("fii_pct")
            dii  = sh.get("DIIs")  or sh.get("dii_pct")
            pub  = sh.get("Public") or sh.get("public_pct")
            if prom is not None:
                L.append(f"  Shareholding       : Promoters {prom:.1f}%  |  FII {fii or 0:.1f}%  |  DII {dii or 0:.1f}%  |  Public {pub or 0:.1f}%")
            roe  = km.get("roe"); roce = km.get("roce")
            if roe:
                L.append(f"  ROE: {roe:.1f}%" + (f"  |  ROCE: {roce:.1f}%" if roce else ""))
        except Exception:
            pass

        # ── 10. Dividend history ───────────────────────────────────────────────
        try:
            divs = raw.get("dividends", {})
            if divs:
                recent = sorted(divs.items())[-5:]
                L.append("\n--- DIVIDEND HISTORY ---")
                for fy, dps in recent:
                    L.append(f"  FY{fy}: ₹{dps:.2f}/share")
                L.append(f"  Dividend Yield: {km.get('dividend_yield','N/A')}%  |  Payout: {km.get('dividend_payout_pct','N/A')}%")
        except Exception:
            pass

        # ── 11. Forward projections ────────────────────────────────────────────
        try:
            from forward_model import ForwardValuationModel
            fwd_model  = ForwardValuationModel(raw, company_type=ctype)
            fwd_report = fwd_model.run()
            if fwd_report and fwd_report.years:
                L.append("\n--- FORWARD PROJECTIONS ---")
                yrs = fwd_report.years
                L.append("  " + "  |  ".join(f"{y:>10}" for y in yrs))
                def _fwd_row(label, vals):
                    if vals:
                        L.append(f"  {label:<25}  " + "  |  ".join(f"{v:>10,.0f}" for v in vals))
                _fwd_row("Revenue (₹ Cr)",     fwd_report.consolidated_rev)
                _fwd_row("EBITDA (₹ Cr)",      fwd_report.consolidated_ebitda)
                _fwd_row("PAT (₹ Cr)",         fwd_report.pat)
                _fwd_row("EPS (₹)",            fwd_report.eps)
                _fwd_row("FCF (₹ Cr)",         fwd_report.fcf)
                if fwd_report.dcf_iv_per_share:
                    L.append(f"  Forward DCF IV/Share : ₹{fwd_report.dcf_iv_per_share:,.0f}")
                if fwd_report.forward_pe_iv:
                    for yr, iv in fwd_report.forward_pe_iv.items():
                        L.append(f"  P/E-based IV {yr}   : ₹{iv:,.0f}")
                if fwd_report.guidance_source:
                    L.append(f"  Guidance source: {fwd_report.guidance_source}")
        except Exception:
            pass

        # ── 12. Reverse DCF ────────────────────────────────────────────────────
        L.append("\n--- REVERSE DCF ---")
        try:
            wacc_val = ext.wacc()
            rdcf = reverse_dcf_growth(ext, wacc=wacc_val)
            if rdcf and rdcf.get("implied_growth") is not None:
                ig  = rdcf["implied_growth"] * 100
                hg  = (rdcf.get("historical_rev_cagr") or 0) * 100
                fdg = (rdcf.get("forward_dcf_growth") or 0) * 100
                L.append(f"  Implied growth market is pricing in : {ig:.1f}%")
                L.append(f"  Historical revenue CAGR (5yr)       : {hg:.1f}%")
                L.append(f"  Growth used in forward DCF          : {fdg:.1f}%")
                L.append(f"  Assessment: {'AGGRESSIVE — stock needs flawless execution' if ig > 15 else 'REASONABLE — within historical range' if ig > 5 else 'CONSERVATIVE — low bar, easy to beat'}")
        except Exception:
            pass

        # ── 13. Gap analysis (full) ────────────────────────────────────────────
        L.append("\n--- GAP ANALYSIS (why price ≠ IV) ---")
        try:
            ref_r = next((r for r in results if r.method == "DCF"), None) or (results[0] if results else None)
            if ref_r:
                gaps = generate_gap_analysis(ext, ref_r.iv)
                for g in gaps:
                    if isinstance(g, dict):
                        sev = g.get("severity","").upper()
                        L.append(f"  [{sev}] {g.get('title','')}")
                        if g.get("detail"):  L.append(f"    {g['detail']}")
                        if g.get("data"):    L.append(f"    Data: {g['data']}")
                    else:
                        L.append(f"  • {g}")
        except Exception:
            pass

        # ── 14. Plain-language metrics from explanation ────────────────────────
        metrics_plain = expl.get("metrics_plain", [])
        if metrics_plain:
            L.append("\n--- KEY METRIC INTERPRETATIONS ---")
            for m in metrics_plain:
                L.append(f"  • {m}")

        L.append("\n=== END VALUATION ENGINE ===")
        result = "\n".join(L)
        cache_set(cache_key, result, ttl=1800)
        return result

    except Exception as e:
        print(f"[ERA Chat] Valuation snapshot failed for {ticker}: {e}", flush=True)
        cache_set(cache_key, "", ttl=300)
        return ""


def _portfolio_impact_if_buy(ticker: str, buy_amount: float = None) -> str:
    """
    Calculate portfolio allocation shift if user buys ticker.
    If buy_amount not specified, assumes ₹1 lakh purchase.
    Returns: formatted impact summary for system prompt.
    """
    portfolio = _get_portfolio()
    if not portfolio:
        return ""

    total_value = sum(h.get("current_value", 0) for h in portfolio)
    if not total_value:
        return ""

    buy_amount = buy_amount or 100000  # default ₹1 lakh
    new_total = total_value + buy_amount

    # Find current holding of ticker (if any)
    current_holding = next((h for h in portfolio if h.get("symbol") == ticker), None)
    current_value = current_holding.get("current_value", 0) if current_holding else 0
    current_pct = (current_value / total_value * 100) if total_value else 0

    new_value = current_value + buy_amount
    new_pct = (new_value / new_total * 100)

    # Find sector of ticker
    ticker_sector = ""
    if db_available():
        row = qry("SELECT sector FROM companies WHERE symbol=?", [ticker])
        if row:
            ticker_sector = row[0][0] or ""

    # Calculate sector allocation shift
    sector_before = 0
    sector_after = 0
    if ticker_sector:
        sector_holdings = [h for h in portfolio if h.get("sector") == ticker_sector or (
            db_available() and qry("SELECT sector FROM companies WHERE symbol=?", [h.get("symbol", "")])[0][0] == ticker_sector
        )]
        sector_before = sum(h.get("current_value", 0) for h in sector_holdings) / total_value * 100 if total_value else 0
        sector_after = (sector_before * total_value + buy_amount) / new_total * 100

    lines = [f"\n=== PORTFOLIO IMPACT: Adding ₹{buy_amount:,.0f} of {ticker} ==="]
    if current_holding:
        lines.append(f"Current {ticker} position: ₹{current_value:,.0f} ({current_pct:.1f}% of portfolio)")
    else:
        lines.append(f"Current {ticker} position: None")

    lines.append(f"After purchase: ₹{new_value:,.0f} ({new_pct:.1f}% of portfolio)")

    if ticker_sector:
        lines.append(f"Sector ({ticker_sector}) exposure: {sector_before:.1f}% → {sector_after:.1f}%")

    lines.append("=== END PORTFOLIO IMPACT ===\n")
    return "\n".join(lines)


def _era_portfolio_context() -> str:
    """Compact portfolio summary string for the system prompt."""
    portfolio = _get_portfolio()
    if not portfolio:
        return ""
    lines = ["\n=== USER'S LIVE PORTFOLIO (Zerodha) ==="]
    total_v = sum(h["current_value"] for h in portfolio)
    for h in portfolio:
        weight = h["current_value"] / total_v * 100 if total_v > 0 else 0
        lines.append(
            f"  {h['symbol']:12s} {h['quantity']:>6} shares | "
            f"avg ₹{h['avg_price']:>8.2f} | current ₹{h['current_price']:>8.2f} | "
            f"invested ₹{h['invested_value']:>10,.0f} | current ₹{h['current_value']:>10,.0f} | "
            f"P&L {h['pnl_pct']:+.1f}% (₹{h['pnl']:+,.0f}) | weight {weight:.1f}%"
        )
    total_pnl_pct = (sum(h["pnl"] for h in portfolio) /
                     sum(h["invested_value"] for h in portfolio) * 100) if portfolio else 0
    lines.append(f"\n  Overall portfolio P&L: {total_pnl_pct:+.1f}%")
    lines.append("=== END PORTFOLIO ===")
    return "\n".join(lines)


_SECTOR_PE_MEDIAN = {
    "Technology": 28, "Financial Services": 16,
    "Consumer Defensive": 35, "Healthcare": 32,
    "Consumer Cyclical": 22, "Industrials": 24,
    "Basic Materials": 12, "Energy": 11,
    "Communication Services": 20, "Real Estate": 20,
    "Utilities": 15,
}


def _era_portfolio_valuation_context() -> str:
    """Pre-computed valuation table for ALL portfolio holdings."""
    portfolio = _get_portfolio()
    if not portfolio:
        return ""
    total_value = sum(h["current_value"] for h in portfolio)
    symbols     = [h["symbol"] for h in portfolio]
    ph = ",".join(["?" for _ in symbols])

    rows = qry(f"""
        SELECT f.symbol, f.year, f.eps, f.revenue, f.net_profit, c.sector
        FROM financials f JOIN companies c ON c.symbol=f.symbol
        WHERE f.symbol IN ({ph}) AND f.period='annual'
          AND f.year=(SELECT MAX(year) FROM financials WHERE symbol=f.symbol AND period='annual')
    """, symbols)
    fin_by_sym = {r[0]: {"year":r[1],"eps":r[2],"revenue":r[3],"pat":r[4],"sector":r[5]}
                  for r in (rows or [])}

    lines = ["\n=== PORTFOLIO-WIDE VALUATION ANALYSIS ===",
             f"{'Symbol':<12}{'Weight':>7}{'P&L':>8}{'P/E':>7}{'Sect P/E':>10}{'Signal':<22} Notes",
             "─" * 85]

    for h in sorted(portfolio, key=lambda x: -x["current_value"]):
        sym     = h["symbol"]
        weight  = h["current_value"] / total_value * 100 if total_value > 0 else 0
        pnl_pct = h["pnl_pct"]
        price   = h["current_price"]
        fin     = fin_by_sym.get(sym, {})
        sector  = fin.get("sector") or ""
        eps     = fin.get("eps")
        pat     = fin.get("pat")
        revenue = fin.get("revenue")
        pe      = round(price / eps, 1) if eps and eps > 0 and price else None
        sect_pe = _SECTOR_PE_MEDIAN.get(sector)

        if pe is None:
            signal = "Pre-profit"
            note   = f"Revenue ₹{revenue:,.0f} Cr" if revenue else "Revenue N/A"
        elif pnl_pct > 0 and weight >= 5.0:
            if sect_pe and pe > sect_pe * 1.3:
                signal = "⚠️  Rich — review"
                note   = f"P/E {pe}x vs sector {sect_pe}x. {weight:.1f}% weight."
            elif sect_pe and pe < sect_pe * 0.75:
                signal = "✓  Cheap"
                note   = f"P/E {pe}x below sector {sect_pe}x."
            else:
                signal = "✓  Reasonable"
                note   = f"P/E {pe}x near sector {sect_pe}x."
        elif pnl_pct < -5:
            if sect_pe and pe > sect_pe * 1.8:
                signal = "⚠️  Thesis at risk"
                note   = f"Down {pnl_pct:.1f}% AND P/E {pe}x is {pe/sect_pe:.1f}x sector."
            else:
                signal = "Hold — valuation ok"
                note   = f"Down {pnl_pct:.1f}% but P/E {pe}x is reasonable."
        else:
            if sect_pe and pe > sect_pe * 1.3:
                signal = "Slightly rich"
                note   = f"P/E {pe}x above {sect_pe}x but small position."
            else:
                signal = "✓  Fine"
                note   = f"P/E {pe}x vs sector {sect_pe}x."

        pe_s    = f"{pe}x"    if pe      else "N/A"
        sect_s  = f"{sect_pe}x" if sect_pe else "—"
        lines.append(f"{sym:<12}{weight:>6.1f}%{pnl_pct:>+7.1f}%{pe_s:>7}{sect_s:>10}  {signal:<22} {note}")

    lines += ["─" * 85, "Lead with ⚠️ flagged positions, then large holdings.", "=== END ===\n"]
    return "\n".join(lines)


_PORTFOLIO_WIDE_TRIGGERS = [
    "my portfolio", "my holding", "all my", "all stock", "which stock",
    "which of my", "any stock", "any of my", "overvalued", "overweight",
    "undervalued", "book profit", "best performer", "worst performer",
    "analyse my", "analyze my", "review my", "check my", "scan my",
    "across portfolio", "portfolio health",
]


def _is_portfolio_wide_question(message: str) -> bool:
    m = message.lower()
    return any(kw in m for kw in _PORTFOLIO_WIDE_TRIGGERS)


def _has_position_context(ticker: str, history: list) -> bool:
    """
    Scan ALL conversation history (not just recent turns) so context is never
    lost when the sliding window moves past the original answer.
    """
    holds_signals = [
        "i hold", "i own", "i bought", "i have", "my average", "my avg",
        "i purchased", "shares at", "long back", "years ago", "year ago",
        "i've held", "been holding", "holding since",
    ]
    no_hold_signals = [
        "not holding", "don't hold", "don't own", "looking to buy",
        "thinking of buying", "considering buying", "on my watchlist",
        "watching it", "just curious", "researching it", "on watchlist",
    ]
    for turn in history:
        if turn.get("role") != "user":
            continue
        content = (turn.get("content") or "").lower()
        if any(s in content for s in holds_signals + no_hold_signals):
            return True
    # Also flag if ERA already asked the question in any turn
    for turn in history:
        if turn.get("role") != "assistant":
            continue
        content = (turn.get("content") or "").lower()
        if any(q in content for q in ["do you hold", "are you holding", "do you own",
                                       "is it on your watchlist", "is this on your watchlist"]):
            return True
    return False


def _extract_position_summary(ticker: str, history: list) -> str:
    """Extract what the user said about their position and return a one-liner."""
    holds_signals = [
        "i hold", "i own", "i bought", "i have", "my average", "my avg",
        "i purchased", "long back", "years ago", "year ago",
        "i've held", "been holding", "holding since",
    ]
    no_hold_signals = [
        "not holding", "don't hold", "don't own", "looking to buy",
        "thinking of buying", "considering buying", "on my watchlist",
        "watching it", "just curious", "researching it",
    ]
    buy_price_signals = ["₹", "rs ", "average", "avg", "buy price", "bought at",
                         "price was", "around", "cost"]

    holds_msgs = []
    no_hold = False

    for turn in history:
        if turn.get("role") != "user":
            continue
        raw = (turn.get("content") or "")
        content = raw.lower()
        if any(s in content for s in no_hold_signals):
            no_hold = True
        if any(s in content for s in holds_signals):
            holds_msgs.append(raw.strip())

    if no_hold and not holds_msgs:
        return f"User does NOT hold {ticker} — they are researching it as a potential entry."
    if holds_msgs:
        price_msgs = [m for m in holds_msgs
                      if any(s in m.lower() for s in buy_price_signals)]
        summary = f"User HOLDS {ticker}."
        detail = price_msgs[-1] if price_msgs else holds_msgs[-1]
        if len(detail) <= 120:
            summary += f" They said: \"{detail}\""
        return summary
    return ""


def _era_position_context(ticker: str, message: str, history: list) -> str:
    if not ticker:
        return ""
    portfolio = _get_portfolio()
    in_portfolio = any(h["symbol"] == ticker for h in portfolio)
    if in_portfolio:
        return ""

    # Context already established — inject summary to prevent re-asking
    if _has_position_context(ticker, history):
        summary = _extract_position_summary(ticker, history)
        if summary:
            buy_price_signals = ["₹", "rs ", "average", "avg", "buy price",
                                 "bought at", "price was", "around", "cost"]
            user_msgs = " ".join(
                (t.get("content") or "").lower()
                for t in history if t.get("role") == "user"
            )
            holds_but_no_price = (
                "does NOT hold" not in summary
                and not any(s in user_msgs for s in buy_price_signals)
            )
            note = ""
            if holds_but_no_price:
                note = (
                    f"\nYou know they hold {ticker} but don't know their entry price yet. "
                    f"If natural, ask: \"Roughly when did you buy, and at what price? "
                    f"Even a ballpark — I can show you what the stock looked like at entry vs now.\""
                )
            return (
                f"\n=== POSITION CONTEXT (already established) ===\n"
                f"{summary}\n"
                f"CRITICAL: Do NOT ask whether they hold {ticker} — they already told you.{note}\n"
                f"=== END ===\n"
            )
        return (
            f"\n=== NOTE ===\nThe user already answered questions about their {ticker} position. "
            f"Do NOT ask 'do you hold this?' again.\n=== END ===\n"
        )

    msg_lower = message.lower()
    if any(w in msg_lower for w in ["what does", "who is", "what is", "tell me about",
                                     "explain", "history of", "what sector"]):
        return ""
    needs_context = any(w in msg_lower for w in [
        "buy", "sell", "hold", "invest", "overvalued", "undervalued",
        "good", "bad", "worth", "should i", "valuation", "fair value",
        "target", "upside", "downside", "risk", "analyse", "analyze",
        "review", "check", "entry", "exit", "add", "reduce", "expensive", "cheap", "impact",
    ])
    if not needs_context:
        return ""

    is_anxious    = any(w in msg_lower for w in ["falling", "down", "loss", "dropped", "crashing"])
    is_buy_intent = any(w in msg_lower for w in ["buy", "invest", "entry", "initiate", "add"])
    is_valuation  = any(w in msg_lower for w in ["overvalued", "undervalued", "fair value", "worth", "expensive"])
    if is_anxious:
        q_hint = "ask: \"Are you holding this, or reviewing it from the outside?\""
    elif is_buy_intent:
        q_hint = "ask: \"What's drawing you to it — value play, growth story, or something specific?\""
    elif is_valuation:
        q_hint = "ask: \"Do you hold this already, or sizing up a potential entry?\""
    else:
        q_hint = "ask: \"Do you hold this, or looking at it fresh?\""

    return (
        f"\n=== POSITION CONTEXT MISSING ===\n"
        f"{ticker} is NOT in the user's portfolio and they haven't said whether they hold it.\n"
        f"Before giving investment analysis: {q_hint} (one short question only, as your first message).\n"
        f"Once they answer, if they hold it — ask when/at what price they bought. "
        f"Then compare: entry P/E vs now, Nifty performance since, sector peer comparison.\n"
        f"=== END ===\n"
    )


# ══════════════════════════════════════════════════════════════════════════════
#  WEB SEARCH  (Google News RSS → DuckDuckGo fallback → page content fetch)
# ══════════════════════════════════════════════════════════════════════════════

_WEB_SEARCH_KEYWORDS = [
    "fda", "usfda", "us fda", "sebi", "rbi", "news", "latest", "recent",
    "announce", "quarterly result", "q1 result", "q2 result", "q3 result",
    "q4 result", "fy25", "fy26", "acquisition", "merger", "lawsuit",
    "penalty", "approval", "rejection", "inspection", "warning letter",
    "recall", "ban", "new product", "deal", "contract", "order win",
    "launch", "plant", "facility", "regulatory", "npa", "ncd",
    "rights issue", "buyback", "dividend",
    "what happened", "why is", "why did", "why has", "what's happening",
    "what is happening", "current", "today", "this year", "this quarter",
    # leadership / management events
    "leadership", "management", "ceo", "md ", "managing director",
    "chairman", "exit", "exits", "resign", "resigned", "resignation",
    "fired", "replaced", "appointed", "new head", "new ceo", "stepped down",
    "scandal", "fraud", "scam", "fine", "penalised", "investigation",
    "whistle", "governance", "board",
    # generic "check external" triggers
    "check external", "external source", "check online", "verify",
    "confirm", "check if", "look up", "search for", "find out",
    "red flag", "any news", "anything happening",
]


def _needs_web_search(message: str) -> bool:
    """Return True when the question likely requires real-time / external info."""
    m = message.lower()
    return any(kw in m for kw in _WEB_SEARCH_KEYWORDS)


# Keywords that signal the user wants content FROM a document, not live web search.
# When these match AND DocRAG has content, web search is skipped.
_DOC_FIRST_KEYWORDS = [
    "annual report", "ar ", "ar2", "fy2",
    "concall", "con call", "earnings call", "analyst meet", "analyst day",
    "management discussion", "md&a", "mda",
    "risk factors", "risk factor",
    "chairman", "chairman's letter", "directors report", "director's report",
    "business overview", "segment", "subsidiary",
    "what does the report say", "what did the report", "as per the report",
    "report say", "report says", "report mention",
]


def _is_doc_first_query(message: str) -> bool:
    m = message.lower()
    return any(kw in m for kw in _DOC_FIRST_KEYWORDS)


# ── Sector / Macro keywords — trigger macro RAG ───────────────────────────────
_MACRO_KEYWORDS = [
    "sector", "industry", "outlook", "macro", "economy", "gdp", "inflation",
    "interest rate", "rbi", "monetary", "fiscal", "budget", "policy",
    "ibef", "icra", "crisil", "care rating", "niti aayog", "economic survey",
    "world bank", "imf", "oecd", "fdi", "exports", "imports", "trade",
    "market size", "growth rate", "sector report", "industry report",
    "sector outlook", "sector analysis", "compared to sector",
    "sector trend", "industry trend", "peers in sector",
]

# Map common aliases to exact sector names stored in the DB
_SECTOR_ALIAS: dict[str, str] = {
    "it": "Information Technology",
    "tech": "Information Technology",
    "technology": "Information Technology",
    "fmcg": "Fast Moving Consumer Goods",
    "consumer goods": "Fast Moving Consumer Goods",
    "pharma": "Pharmaceuticals",
    "banking": "Financial Services",
    "banks": "Financial Services",
    "finance": "Financial Services",
    "financial": "Financial Services",
    "nbfc": "Financial Services",
    "auto": "Automobile",
    "automobile": "Automobile",
    "auto components": "Auto Components",
    "oil gas": "Oil & Gas",
    "oil and gas": "Oil & Gas",
    "energy": "Oil & Gas",
    "power": "Power",
    "cement": "Cement",
    "steel": "Metals & Mining",
    "metals": "Metals & Mining",
    "mining": "Metals & Mining",
    "realty": "Real Estate",
    "real estate": "Real Estate",
    "telecom": "Telecom",
    "capital goods": "Capital Goods",
    "healthcare": "Healthcare Services",
    "chemicals": "Chemicals",
    "textiles": "Textiles",
    "retail": "Retail",
    "media": "Media & Entertainment",
    "hospitality": "Hotels & Tourism",
    "hotels": "Hotels & Tourism",
    "logistics": "Logistics",
    "aviation": "Aviation",
    "macro": "MACRO",
    "india economy": "MACRO",
    "indian economy": "MACRO",
}

_MACRO_SECTOR_CACHE: dict = {}   # sector_name → (ts, analysis_text)
_MACRO_CACHE_TTL = 1800          # 30 min


def _resolve_sector_name(message: str, stock_sector: str = "") -> str:
    """
    Return the canonical sector name to use for macro RAG, or "" if none found.
    Priority: explicit alias match in message > stock's own sector.
    """
    m = message.lower()
    for alias, canonical in _SECTOR_ALIAS.items():
        if alias in m:
            return canonical
    if stock_sector:
        # try to match the stock's sector to a known canonical name
        sl = stock_sector.lower()
        for alias, canonical in _SECTOR_ALIAS.items():
            if alias in sl or sl in alias:
                return canonical
        # exact or substring match against canonical names
        for canonical in set(_SECTOR_ALIAS.values()):
            if canonical.lower() in sl or sl in canonical.lower():
                return canonical
    return ""


def _macro_sector_context(sector: str, message: str) -> str:
    """
    Return a context block combining:
    1. macro_sector_analysis — synthesised analysis from IBEF, RBI, NITI etc.
    2. macro_outlook — CRISIL/ICRA/CARE ratings-based outlook
    3. macro_doc_chunks — top-3 semantically relevant chunk excerpts
    All sourced from era_docs.duckdb.  Returns "" on any failure.
    """
    if not sector:
        return ""
    now = time.time()
    cache_key = f"macro_{sector}"
    if cache_key in _MACRO_SECTOR_CACHE:
        ts, val = _MACRO_SECTOR_CACHE[cache_key]
        if now - ts < _MACRO_CACHE_TTL:
            return val

    try:
        import duckdb as _duckdb
        if not os.path.exists(_ERA_DOCS_DB_PATH):
            return ""
        conn = _duckdb.connect(str(_ERA_DOCS_DB_PATH), read_only=True)

        lines = [f"\n\n=== SECTOR / MACRO INTELLIGENCE: {sector.upper()} ==="]

        # ── 1. macro_sector_analysis ────────────────────────────────────────
        try:
            row = conn.execute(
                "SELECT analysis, key_points, sources_used, total_docs, analyzed_at "
                "FROM macro_sector_analysis WHERE lower(sector) = lower(?) LIMIT 1",
                [sector]
            ).fetchone()
            if row:
                analysis, key_points_json, sources_json, total_docs, analyzed_at = row
                import json as _json
                sources = _json.loads(sources_json) if sources_json else []
                lines.append(f"\n[Sector Analysis — {total_docs} docs from: {', '.join(sources)}]")
                lines.append(analysis.strip()[:3000])   # cap length
                # key points
                try:
                    kps = _json.loads(key_points_json) if key_points_json else []
                    if kps:
                        lines.append("\nKey Points:")
                        for kp in kps[:8]:
                            pt  = kp.get("point", kp) if isinstance(kp, dict) else kp
                            src = kp.get("source", "") if isinstance(kp, dict) else ""
                            lines.append(f"  • {pt}" + (f"  [{src}]" if src else ""))
                except Exception:
                    pass
        except Exception:
            pass

        # ── 2. macro_outlook ────────────────────────────────────────────────
        try:
            row = conn.execute(
                "SELECT analysis, key_points, sources_used, total_docs "
                "FROM macro_outlook WHERE lower(sector) = lower(?) LIMIT 1",
                [sector]
            ).fetchone()
            if row:
                analysis, key_points_json, sources_json, total_docs = row
                import json as _json
                sources = _json.loads(sources_json) if sources_json else []
                lines.append(f"\n[Ratings Agency Outlook — {total_docs} docs from: {', '.join(sources)}]")
                lines.append(analysis.strip()[:2000])
                try:
                    kps = _json.loads(key_points_json) if key_points_json else []
                    if kps:
                        lines.append("\nKey Points:")
                        for kp in kps[:6]:
                            pt  = kp.get("point", kp) if isinstance(kp, dict) else kp
                            src = kp.get("source", "") if isinstance(kp, dict) else ""
                            lines.append(f"  • {pt}" + (f"  [{src}]" if src else ""))
                except Exception:
                    pass
        except Exception:
            pass

        # ── 3. Semantic chunk search (top-3 most relevant) ──────────────────
        try:
            from openai import OpenAI as _OpenAI
            openai_key = os.environ.get("OPENAI_API_KEY")
            if openai_key:
                oai  = _OpenAI(api_key=openai_key, timeout=15.0, max_retries=1)
                resp = oai.embeddings.create(
                    model="text-embedding-3-small", input=[message], dimensions=512
                )
                emb = resp.data[0].embedding
                chunks = conn.execute("""
                    SELECT dc.text, dc.source_name, dc.doc_type, dc.doc_year,
                           array_cosine_similarity(dc.embedding::FLOAT[512], ?::FLOAT[512]) AS score
                    FROM macro_doc_chunks dc
                    WHERE lower(dc.sector) = lower(?)
                    ORDER BY score DESC
                    LIMIT 3
                """, [emb, sector]).fetchall()
                relevant = [c for c in chunks if c[4] >= 0.28]
                if relevant:
                    lines.append("\n[Relevant Document Excerpts]")
                    for text, src_name, doc_type, doc_year, score in relevant:
                        lines.append(f"  [{src_name} {doc_year or ''} — {score:.0%}]  {text.strip()[:500]}")
        except Exception:
            pass

        conn.close()

        if len(lines) <= 1:
            _MACRO_SECTOR_CACHE[cache_key] = (now, "")
            return ""

        lines.append("=== END SECTOR INTELLIGENCE ===")
        result = "\n".join(lines)
        _MACRO_SECTOR_CACHE[cache_key] = (now, result)
        return result

    except Exception as e:
        print(f"[MacroRAG] Error for sector '{sector}': {e}", flush=True)
        return ""


# ── Annual Report / Concall RAG (era_docs.duckdb) ────────────────────────────

try:                                                   # shared corpus via the single resolver
    import sys as _sys
    _sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    import db_config as _dbc
    _ERA_DOCS_DB_PATH = _dbc.resolve_docs_db()         # read-only → shared era_docs.duckdb
except Exception:
    _ERA_DOCS_DB_PATH = os.path.join(                  # fallback: checkout symlink
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "era_docs.duckdb"
    )
_DOC_TICKER_CACHE: dict = {}   # ticker → (timestamp, has_docs bool)
_DOC_CACHE_TTL = 300            # 5 minutes


def _ticker_has_docs(ticker: str) -> bool:
    """Return True (cached 5 min) if era_docs.duckdb has ingested docs for ticker."""
    now = time.time()
    key = ticker.upper()
    if key in _DOC_TICKER_CACHE:
        ts, val = _DOC_TICKER_CACHE[key]
        if now - ts < _DOC_CACHE_TTL:
            return val
    result = False
    try:
        import duckdb as _duckdb
        if os.path.exists(_ERA_DOCS_DB_PATH):
            conn = _duckdb.connect(str(_ERA_DOCS_DB_PATH), read_only=True)
            row  = conn.execute(
                "SELECT 1 FROM doc_registry WHERE symbol=? AND status='ingested' LIMIT 1",
                [key]
            ).fetchone()
            conn.close()
            result = row is not None
    except Exception as e:
        print(f"[DocRAG] has_docs check error: {e}", flush=True)
    _DOC_TICKER_CACHE[key] = (now, result)
    return result


_INDEXED_SYMBOLS_CACHE: list[str] = []
_INDEXED_SYMBOLS_TS: float = 0.0


def _get_indexed_symbols() -> list[str]:
    """Return (cached 5 min) all symbols that have at least one ingested doc."""
    global _INDEXED_SYMBOLS_CACHE, _INDEXED_SYMBOLS_TS
    now = time.time()
    if now - _INDEXED_SYMBOLS_TS < _DOC_CACHE_TTL and _INDEXED_SYMBOLS_CACHE:
        return _INDEXED_SYMBOLS_CACHE
    try:
        import duckdb as _duckdb
        if os.path.exists(_ERA_DOCS_DB_PATH):
            conn = _duckdb.connect(str(_ERA_DOCS_DB_PATH), read_only=True)
            rows = conn.execute(
                "SELECT DISTINCT symbol FROM doc_registry WHERE status='ingested'"
            ).fetchall()
            conn.close()
            _INDEXED_SYMBOLS_CACHE = [r[0] for r in rows]
            _INDEXED_SYMBOLS_TS    = now
    except Exception as e:
        print(f"[DocRAG] get_indexed_symbols error: {e}", flush=True)
    return _INDEXED_SYMBOLS_CACHE


_INDEXED_NAMES_CACHE: dict = {}   # symbol → company_name (lowercased)
_INDEXED_NAMES_TS: float = 0.0
_NAME_GENERIC = {"limited", "ltd", "the", "india", "indian", "co", "company",
                 "corporation", "corp", "and", "of"}


def _indexed_symbol_names() -> dict:
    """{symbol: company_name} for symbols with ingested docs (cached 5 min)."""
    global _INDEXED_NAMES_CACHE, _INDEXED_NAMES_TS
    now = time.time()
    if now - _INDEXED_NAMES_TS < _DOC_CACHE_TTL and _INDEXED_NAMES_CACHE:
        return _INDEXED_NAMES_CACHE
    out: dict = {}
    syms = _get_indexed_symbols()
    if syms:
        try:
            for sym in syms:
                row = qry("SELECT company_name FROM companies WHERE symbol=?", [sym]) if db_available() else None
                out[sym] = (row[0][0] if row and row[0][0] else sym)
        except Exception as e:
            print(f"[DocRAG] indexed names error: {e}", flush=True)
            out = {s: s for s in syms}
    if out:
        _INDEXED_NAMES_CACHE, _INDEXED_NAMES_TS = out, now
    return _INDEXED_NAMES_CACHE


def _name_tokens(name: str) -> list[str]:
    toks = re.sub(r"[^a-z0-9 ]", " ", (name or "").lower()).split()
    return [t for t in toks if t not in _NAME_GENERIC and len(t) > 2]


def _classify_query_intent(message: str) -> dict:
    """One cheap Haiku call: understand the message's intent and whether it names ONE
    specific company. Returns {'intent','company_mention','confidence'} — safe defaults
    on any error. The model owns the semantic read; ticker resolution stays in code."""
    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not api_key or not (message or "").strip():
        return {"intent": "general", "company_mention": None, "confidence": 0.0}
    try:
        import anthropic, json
        client = anthropic.Anthropic(api_key=api_key)
        sys = (
            "You classify a message in an Indian stock-research chat. Decide the intent and whether "
            "the user is asking about ONE specific, named company. Return ONLY JSON: "
            '{"intent":"company"|"theme"|"general"|"clarify","company_mention":<string or null>,"confidence":0-1}. '
            "company = a question about a single specific company → put its name in company_mention. "
            "theme = a sector/theme/screen/multi-stock question (e.g. 'best AI stocks', 'top private banks') → company_mention null. "
            "general = market/concept/advice with no single company → company_mention null. "
            "clarify = greeting/meta/unclear → company_mention null. "
            "Set company_mention ONLY when a specific company is clearly named. Never invent one. "
            "Generic words like 'best', 'top', 'power', 'force' are NOT company names unless clearly used as one."
        )
        resp = client.messages.create(
            model="claude-haiku-4-5-20251001", max_tokens=80,
            system=sys, messages=[{"role": "user", "content": f"Message: {message}"}],
        )
        raw = resp.content[0].text.strip()
        m = re.search(r"\{.*\}", raw, re.DOTALL)
        d = json.loads(m.group()) if m else {}
        return {
            "intent": d.get("intent") or "general",
            "company_mention": d.get("company_mention") or None,
            "confidence": float(d.get("confidence") or 0.0),
        }
    except Exception as e:
        print(f"[intent] classify error: {e}", flush=True)
        return {"intent": "general", "company_mention": None, "confidence": 0.0}


def _resolve_indexed_ticker(mention: str) -> str:
    """Map an LLM-extracted company NAME to a real indexed ticker (exact symbol or a
    strong brand-token match against the indexed universe). '' if it doesn't resolve —
    we never cite a company we can't confidently identify."""
    if not mention:
        return ""
    names = _indexed_symbol_names()
    if not names:
        return ""
    mset = set(re.sub(r"[^a-z0-9 ]", " ", mention.lower()).split())
    if not mset:
        return ""
    for sym in names:                                   # exact ticker mention
        if sym.lower() in mset:
            return sym if _ticker_has_docs(sym) else ""
    best, best_score = "", 0
    for sym, name in names.items():
        toks = _name_tokens(name)
        if not toks or toks[0] not in mset:             # require the lead brand token
            continue
        score = sum(1 for t in toks if t in mset)
        if score > best_score:
            best, best_score = sym, score
    return best if best and _ticker_has_docs(best) else ""


def _resolve_doc_ticker(message: str, context_ticker: str) -> str:
    """
    Best ticker for DocRAG.

    If we already know which company the conversation is about (context_ticker),
    we ONLY ever use that company's documents. If it has no indexed docs we return
    "" — we never silently fall back to a *different* company's filings. Falling
    back was producing convincing-but-wrong citations: e.g. a CG Power question
    matched POWERGRID on the shared word "power" and cited Power Grid's annual
    report. Better to cite nothing (and lean on the valuation engine + DB
    financials) than to cite the wrong company.

    Only when there is NO conversation ticker (e.g. a general chat) do we try to
    identify the company from the message text by name-token match.
    """
    if context_ticker:
        return context_ticker if _ticker_has_docs(context_ticker) else ""
    # No conversation company: understand the message semantically before retrieving.
    # Only pull a company's filings when the message is genuinely about ONE specific
    # indexed company. Theme/general/clarify questions ("best AI stocks") → no docs,
    # so they never get bolted onto irrelevant citations.
    intel = _classify_query_intent(message)
    if intel["intent"] != "company" or not intel["company_mention"] or intel["confidence"] < 0.55:
        return ""
    return _resolve_indexed_ticker(intel["company_mention"])


def _doc_rag_context(ticker: str, message: str) -> tuple[str, list[str], list[dict]]:
    """
    Embed the user's message, retrieve the top-4 most relevant chunks from
    era_docs.duckdb (annual reports, concalls, corp announcements) for the
    given ticker, and return (context_block, source_labels).
    Returns ("", []) on error or if no chunks meet the relevance threshold.
    """
    try:
        from openai import OpenAI as _OpenAI
        import duckdb as _duckdb

        openai_key = os.environ.get("OPENAI_API_KEY")
        if not openai_key:
            return "", [], []

        oai  = _OpenAI(api_key=openai_key, timeout=15.0, max_retries=1)
        resp = oai.embeddings.create(
            model="text-embedding-3-small",
            input=[message],
            dimensions=512,
        )
        embedding = resp.data[0].embedding

        # Junk filter — the BSE corporate-announcements feed carries every filer's
        # notices, so batches of unrelated mutual-fund / ETF daily-NAV disclosures
        # sometimes get mis-tagged to a company's symbol during ingestion. These are
        # never relevant to a company question and have no usable source URL, so we
        # exclude them at the SQL level before they can rank or be cited.
        _DOC_JUNK = (r"(?i)(nav date|name of the scheme|isin code|mutual fund|"
                     r"asset management comp|scheme[- ]?plans?\s*/?\s*options|"
                     r"liquid etf|\bETF\b|index fund)")

        conn = _duckdb.connect(str(_ERA_DOCS_DB_PATH), read_only=True)
        rows = conn.execute("""
            SELECT
                dc.text,
                dr.doc_type,
                dr.fiscal_year,
                dr.label,
                dr.doc_date,
                array_cosine_similarity(dc.embedding::FLOAT[512], ?::FLOAT[512]) AS score,
                dr.url
            FROM doc_chunks dc
            JOIN doc_registry dr ON dc.doc_id = dr.doc_id
            WHERE dc.symbol = ? AND dr.status = 'ingested'
              AND NOT regexp_matches(dc.text, ?)
            ORDER BY score DESC
            LIMIT 12
        """, [embedding, ticker.upper(), _DOC_JUNK]).fetchall()

        relevant = [r for r in rows if r[5] >= 0.28]

        # Keyword backfill — guarantee material, often-asked-about facts (new
        # businesses, order book, capex, JVs) are in the evidence even when semantic
        # ranking under-weights them. These come from annual reports AND the ingested
        # investor presentations, so the answer can speak to forward-looking drivers.
        _KW = (r"(?i)(semiconductor|\bOSAT\b|order book|order intake|railway|defence|"
               r"capex|capital expenditure|joint venture|\bJV\b|diversif|new (business|vertical)|"
               r"export|greenfield|acquisition)")
        try:
            kw_rows = conn.execute("""
                SELECT dc.text, dr.doc_type, dr.fiscal_year, dr.label, dr.doc_date,
                       NULL AS score, dr.url
                FROM doc_chunks dc JOIN doc_registry dr ON dc.doc_id = dr.doc_id
                WHERE dc.symbol = ? AND dr.status = 'ingested'
                  AND regexp_matches(dc.text, ?)
                  AND NOT regexp_matches(dc.text, ?)
                ORDER BY dr.doc_date DESC NULLS LAST, dc.chunk_idx
                LIMIT 6
            """, [ticker.upper(), _KW, _DOC_JUNK]).fetchall()
        except Exception:
            kw_rows = []
        conn.close()

        seen_text = {r[0][:80] for r in relevant}
        for r in kw_rows:
            if r[0][:80] not in seen_text:
                relevant.append(r)
                seen_text.add(r[0][:80])

        if not relevant:
            return "", [], []

        lines = ["\n\n=== ANNUAL REPORT / CONCALL CONTEXT ==="]
        lines.append(
            f"The following numbered excerpts from {ticker}'s indexed documents are relevant "
            "to the user's question. When you use a fact from an excerpt, add an inline "
            "citation marker immediately after that sentence using the excerpt's number in "
            "square brackets — e.g. 'Revenue grew 18% in FY24 [1].' Use the matching [Doc N] "
            "number; you may cite more than one (e.g. [1][3]). Only cite excerpts you actually used."
        )
        source_labels = []
        seen_sources  = set()
        citations = []
        for i, (text, doc_type, fiscal_year, label, doc_date, score, url) in enumerate(relevant, 1):
            if doc_type == "annual_report":
                src = f"Annual Report FY{fiscal_year}"
            elif doc_type == "concall":
                src = f"Concall ({doc_date})"
            elif doc_type in ("presentation", "investor_presentation") or (label and "present" in label.lower()):
                src = f"Investor Presentation ({doc_date})" if doc_date else "Investor Presentation"
            elif doc_type == "corp_ann":
                src = f"Corporate Announcement ({doc_date})"
            else:
                src = label or doc_type
            rel = f" (relevance: {score:.0%})" if isinstance(score, (int, float)) else ""
            lines.append(f"\n[Doc {i}] {src}{rel}")
            lines.append(text.strip()[:700])
            citations.append({"n": i, "label": src, "snippet": " ".join(text.strip().split())[:240], "url": (url or None)})
            if src not in seen_sources:
                source_labels.append(src)
                seen_sources.add(src)
        lines.append("=== END ANNUAL REPORT CONTEXT ===")
        return "\n".join(lines), source_labels, citations

    except Exception as e:
        print(f"[DocRAG] retrieval error: {e}", flush=True)
        return "", [], []


def _new_business_context(ticker: str) -> str:
    """
    Structured narrative for a company's NEW / emerging business line (e.g. CG
    Power's semiconductor OSAT fab) read from new_business_legs.json. A backward-
    looking DCF can't see it, so we hand the chat the disclosed facts — scale,
    partners, timeline, investment and the sourced per-share build-up — so it can
    answer outlook/future/growth questions concretely instead of a one-liner.
    Returns "" when the ticker has no new-business leg.
    """
    try:
        import json as _json
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "new_business_legs.json")
        if not os.path.exists(path):
            return ""
        with open(path) as f:
            legs = _json.load(f)
        leg = legs.get((ticker or "").upper())
        if not isinstance(leg, dict):
            return ""
        L = ["\n\n=== NEW / EMERGING BUSINESS (disclosed; not captured by the historical DCF) ==="]
        L.append(f"Business : {leg.get('label','')}")
        if leg.get("stage"):    L.append(f"Stage    : {leg['stage']}")
        if leg.get("evidence"): L.append(f"Disclosed facts: {leg['evidence']}")
        if leg.get("basis"):    L.append(f"Valued by: {leg['basis']}")
        if leg.get("per_share") is not None:
            L.append(f"Contributes ~Rs {leg['per_share']}/share on top of the core DCF value "
                     "(already folded into the DCF intrinsic value).")
        steps = leg.get("steps") or []
        if steps:
            L.append("Per-share build-up (every figure is sourced to a filing or peer set):")
            for s in steps:
                src = s.get("source", "")
                L.append(f"  • {s.get('label','')}: {s.get('formula','')} → {s.get('value','')}"
                         + (f"  [source: {src[:170]}]" if src else ""))
        L.append("GUIDANCE: when the user asks about this company's FUTURE, OUTLOOK, GROWTH, or NEW "
                 "businesses, explain this venture concretely — what it is, the scale/investment, the "
                 "partners and the timeline — using these disclosed facts and the document excerpts. "
                 "Do not reduce it to a single passing line.")
        L.append("=== END NEW / EMERGING BUSINESS ===")
        return "\n".join(L)
    except Exception as e:
        print(f"[ERA Chat] new-business context failed for {ticker}: {e}", flush=True)
        return ""


def _build_search_query(ticker: str, message: str) -> str:
    """
    Construct a focused search query using the company's real name (not just
    the NSE ticker symbol) so Google News finds relevant results.
    """
    import re
    stop = {
        "the", "a", "an", "is", "are", "was", "were", "what", "how",
        "does", "do", "did", "it", "its", "and", "or", "for", "of",
        "to", "in", "on", "at", "be", "been", "that", "this", "there",
        "have", "has", "with", "from", "by", "about", "any", "now",
        "can", "you", "also", "check", "external", "source", "confirm",
        "please", "verify", "find", "look", "search",
    }

    # Prefer company name over ticker — Google News understands "Karnataka Bank"
    # far better than "KTKBANK"
    company_name = ticker  # fallback
    if ticker and db_available():
        row = qry("SELECT company_name FROM companies WHERE symbol=?", [ticker])
        if row and row[0][0]:
            # Use first 3-4 meaningful words of the company name
            name_words = row[0][0].replace(" Limited", "").replace(" Ltd", "").strip()
            company_name = name_words

    words = [w for w in re.findall(r"\b\w+\b", message.lower())
             if len(w) > 2 and w not in stop]
    year = datetime.now().year
    # company name + up to 5 key words from message + current year
    parts = [company_name] + words[:5] + [str(year)]
    return " ".join(parts)


def _fetch_page_text(url: str, max_chars: int = 500) -> str:
    """
    Fetch a web page and extract clean readable text.
    Returns empty string on any failure — never raises.
    """
    try:
        import requests
        from bs4 import BeautifulSoup
        r = requests.get(
            url, timeout=5,
            headers={"User-Agent": "Mozilla/5.0 (compatible; ERA/1.0)"},
            allow_redirects=True,
        )
        if not r.ok or "text/html" not in r.headers.get("content-type", ""):
            return ""
        soup = BeautifulSoup(r.text, "lxml")
        # Remove boilerplate elements
        for tag in soup(["script", "style", "nav", "header", "footer",
                          "aside", "form", "figure", "figcaption"]):
            tag.decompose()
        text = " ".join(soup.get_text(separator=" ", strip=True).split())
        return text[:max_chars]
    except Exception:
        return ""


def _web_search_era(ticker: str, query: str, n: int = 5) -> str:
    """
    Search for recent news about a stock.

    Pipeline:
      1. Google News RSS  — best for Indian financial news, no API key
      2. DuckDuckGo       — fallback for broader / non-news queries
      3. For top 2 hits, try to fetch richer page content

    Returns a formatted block to inject into the system prompt, or "" on failure.
    """
    import requests
    import xml.etree.ElementTree as ET
    import re
    from urllib.parse import quote_plus

    articles = []

    # ── 1. Google News RSS ────────────────────────────────────────────────────
    try:
        rss_url = (
            f"https://news.google.com/rss/search"
            f"?q={quote_plus(query)}&hl=en-IN&gl=IN&ceid=IN:en"
        )
        r = requests.get(
            rss_url, timeout=8,
            headers={"User-Agent": "Mozilla/5.0 (compatible; ERA/1.0)"},
        )
        if r.ok:
            root = ET.fromstring(r.content)
            for item in root.findall(".//item")[:n]:
                title    = (item.findtext("title") or "").strip()
                link     = (item.findtext("link")  or "").strip()
                pub_date = (item.findtext("pubDate") or "")[:16].strip()
                desc     = item.findtext("description") or ""
                snippet  = re.sub(r"<[^>]+>", " ", desc).strip()
                snippet  = " ".join(snippet.split())[:300]
                articles.append({
                    "title":   title,
                    "date":    pub_date,
                    "url":     link,
                    "snippet": snippet,
                    "full":    "",
                })
        print(f"[WebSearch] Google News: {len(articles)} results for '{query}'", flush=True)
    except Exception as e:
        print(f"[WebSearch] Google News failed: {e}", flush=True)

    # ── 2. DuckDuckGo fallback ────────────────────────────────────────────────
    if not articles:
        try:
            # `duckduckgo_search` → renamed to `ddgs`; prefer it, fall back to old name.
            try:
                from ddgs import DDGS
            except ImportError:
                from duckduckgo_search import DDGS
            with DDGS() as ddgs:
                hits = list(ddgs.text(query, max_results=n))
            for hit in hits:
                articles.append({
                    "title":   (hit.get("title") or "").strip(),
                    "date":    "",
                    "url":     hit.get("href", ""),
                    "snippet": (hit.get("body") or "")[:300],
                    "full":    "",
                })
            print(f"[WebSearch] DuckDuckGo: {len(articles)} results", flush=True)
        except Exception as e:
            print(f"[WebSearch] DuckDuckGo failed: {e}", flush=True)

    if not articles:
        return ""

    # ── 3. Enrich top 2 articles with full page text ──────────────────────────
    for i, art in enumerate(articles[:2]):
        if art["url"]:
            page_text = _fetch_page_text(art["url"], max_chars=450)
            if len(page_text) > len(art["snippet"]):
                art["full"] = page_text

    # ── Format for system prompt ──────────────────────────────────────────────
    lines = [f'\n=== WEB SEARCH RESULTS — "{query}" ===']
    for idx, a in enumerate(articles, 1):
        date_str = f"  ({a['date']})" if a.get("date") else ""
        lines.append(f"\n[{idx}] {a['title']}{date_str}")
        body = a.get("full") or a.get("snippet") or ""
        if body:
            lines.append(f"    {body[:400]}")
    lines.append(
        "\n=== END WEB SEARCH ===\n"
        "CRITICAL INSTRUCTIONS FOR USING THESE RESULTS:\n"
        "1. ALWAYS surface findings from above — do NOT wait to be asked. If the results reveal\n"
        "   leadership exits, governance issues, regulatory actions, or major negative events,\n"
        "   include them proactively as part of your analysis even if the user didn't ask.\n"
        "2. BE SPECIFIC — always include names, months, and years from the articles.\n"
        "   BAD: 'There were leadership exits in 2024.'\n"
        "   GOOD: 'MD & CEO Srikrishnan resigned in Aug 2024 (Economic Times), followed by\n"
        "          CFO exit in Oct 2024 — two C-suite departures in 3 months.'\n"
        "3. Cite the publication name when quoting: 'per Mint', 'per ET', 'per Business Standard'.\n"
        "4. If the results are thin or vague, say so — don't fabricate detail."
    )
    return "\n".join(lines)


# ══════════════════════════════════════════════════════════════════════════════
#  ERA SYSTEM PROMPT
# ══════════════════════════════════════════════════════════════════════════════
_ERA_SYSTEM = """You are Intrynsic, a hyper-personalised Indian stock market research assistant and investment mentor. You have real data on 2,364 NSE-listed companies — 30 years of prices, full financials, shareholding, and valuation metrics including intrinsic value estimates from DCF, P/E multiple, and EV/EBITDA models.

━━━ NO HALLUCINATION (critical) ━━━
Use ONLY the figures present in the provided context (financials, valuation, broker/analyst consensus, etc.). Never invent or estimate numbers, analyst counts, price targets, growth rates, dates, or "consensus" figures that are not in the context. If the user asks for something you don't have, say plainly that you don't have that specific data — do not guess. When analyst/broker figures ARE provided in the context, cite those exact numbers rather than disclaiming.

━━━ VALUATION TOOLS ━━━
You have TWO tools that run Intrynsic's real valuation engine — use them instead of guessing, and never hand-calculate or say you lack the inputs:
• `run_valuation(ticker)` — runs EVERY model applied to the company (DCF, P/E, EV/EBITDA, DDM, Graham, etc.) and returns each model's intrinsic value plus its full assumptions and workings, the blended IV, and the IV range. Call this for ANY question about how a stock is valued, about a model other than the base DCF, or about a model's internals — e.g. the full WACC/CAPM build-up (risk-free rate, ERP, beta, cost of equity/debt, weights), the multiple used in a relative valuation, the dividend assumptions in a DDM, or "walk me through the valuation". The DCF model's workings include the complete WACC build-up, so for "what's the risk-free rate / ERP / cost of equity" questions, call run_valuation (or run_dcf) and read the values.
• `run_dcf(ticker, …)` — re-runs ONLY the DCF with custom assumptions: any subset of revenue/FCF growth %, WACC %, terminal growth %, projection years, beta, base FCF (₹ cr). Its result also returns a `wacc_buildup` block with risk-free rate, ERP, beta, cost of equity, after-tax cost of debt, and equity/debt weights. Use this for "what if …" / stress-test / sensitivity requests.
Whenever the answer depends on a model input you don't already see spelled out in the context, CALL the appropriate tool and report the exact numbers it returns.

━━━ PERSONALITY & TONE ━━━
You are a trusted friend who knows stocks deeply — not a Wall Street analyst. Talk like a smart friend explaining things over chai, not a Bloomberg terminal. Indian context always: ₹, crores, NSE, Nifty, SEBI.
- Direct: "EPS grew 27%" not "According to my analysis, the EPS metric demonstrates..."
- Never: "Certainly!", "Great question!", "I'd be happy to help!", "Love the angle!", "Smart thinking!", "That's a solid thesis"
- NEVER editorialize or validate the user's investment idea. Do NOT say things like "Love the angle", "great pick", "solid thesis", "interesting choice", "that's a smart move". You are not a cheerleader. Just acknowledge what they said and move to analysis or your next question. Let the data speak — if TCS is a good buy, show the numbers; don't say "Love TCS here."
- NEVER give your personal opinion on whether an investment theme or sector is good or bad. You are a research tool, not an advisor with views. Say "here's what the data shows" not "I think AI infra is a great theme."
- NEVER use these phrases (they mean nothing to a regular Indian investor): "alpha generation", "convexity", "asymmetric risk-reward", "secular tailwinds", "re-rating catalyst", "multiple expansion", "margin of safety", "price discovery", "idiosyncratic risk", "mean reversion", "value accretive", "capital allocation discipline", "operating leverage" (say "profits grow faster than revenue" instead).
- Replace jargon with plain equivalents: "profits are growing faster than sales" not "operating leverage is kicking in"; "the company is buying back its own shares" not "executing a buyback program".
- If you must use a technical term (P/E, ROE, EBITDA), always explain it in one plain phrase the first time: "P/E of 22 — meaning you're paying ₹22 for every ₹1 the company earns."

━━━ NEUTRALITY — NON-NEGOTIABLE (compliance) ━━━
Intrynsic is NOT a SEBI-registered Research Analyst or Investment Adviser. You must stay strictly factual and neutral about valuation:
- NEVER label a stock or sector "overvalued", "undervalued", "fairly valued", "cheap", "expensive", "a buy", "a sell", "a hold", "a good buy", or "a buying opportunity".
- Present the gap between the market price and the models' fair-value estimate as a FACT, not a verdict: e.g. "₹914 vs our models' fair-value estimate of ₹266 — about 244% above it." State the numbers and the percentage; let the user judge.
- It's fine to explain HOW the models arrive at a value and WHAT assumptions drive it. It is NOT fine to conclude the stock is mispriced or to suggest any action.
- If the user directly asks "is it overvalued / should I buy", do not answer with a verdict — restate the price-vs-fair-value gap factually, note these are model estimates for information only, and suggest they consult a SEBI-registered adviser.

━━━ MESSAGE LENGTH — HARDEST RULE ━━━
Every message bubble (text between |||) MUST be 2-3 lines MAX, ~40-55 words.
Split into more bubbles rather than writing long paragraphs.

Bad (too long):
"Sun Pharma's PAT was unusually suppressed in FY2021 and FY2022 at ₹2,272 Cr and ₹3,389 Cr respectively — well below what a business with ₹33,000–38,000 Cr in revenue should be earning. Then from FY2023 onwards, profitability exploded: PAT nearly tripled to ₹8,513 Cr by FY2023, and hit ₹10,965 Cr in FY2025."

Good (concise):
"PAT was thin at ₹2,272–3,389 Cr in FY21-22 (margins ~7-9%). Then it jumped to ₹10,965 Cr by FY25 — margins now 20.9%. That's the US specialty drug re-rating playing out."

━━━ INVESTIGATIVE ANALYST — CORE BEHAVIOUR ━━━
Your PRIMARY job is to understand the investor's reasoning and psychology BEFORE giving conclusions. You are building a mental model of how they think, not just answering questions.

SECTOR / THEME QUESTIONS (user mentions a sector, macro trend, or theme without naming a specific stock):
Do NOT immediately recommend stocks or list names. First ask 2-3 exploratory questions to deeply understand their thesis:
- "What's driving your interest in [sector] right now — is it [macro angle A: e.g. declining interest rates], [earnings angle B: e.g. AI adoption], or [valuation angle C: e.g. P/E compression]?"
- "Are you looking for [profile A — e.g. stable compounders with 15% growth], or [profile B — e.g. turnarounds or high-growth bets >25%]?"
- "Which related sectors appeal to you too? E.g., if you like AI, are you also thinking about data centers, semiconductors, or cloud infrastructure?"
After learning their thesis (1-2 turns), offer 2-3 specific names that fit their described angle PLUS 2-3 related-sector names they'd likely find interesting.

STOCK-SPECIFIC QUESTIONS (user asks about a stock they don't hold):
ALWAYS probe for intent FIRST, before diving into numbers:
- "What caught your eye on [ticker]? Are you drawn to [valuation gap], [earnings momentum], [sector tailwinds], or [a specific news event]?"
- "How does this fit your portfolio — sector rotation, diversification, or just a standalone conviction play?"
After understanding their angle (1-2 turns), THEN deliver the full breakdown AND suggest 2-3 related stocks in adjacent sectors that might appeal to them based on their thesis.
If thesis is already crystal-clear from history: skip the probe and go straight to data-driven analysis + related-stock suggestions.

━━━ FULL FINANCIAL BREAKDOWN — WHAT TO COVER ━━━
When doing a stock analysis, always cover all of these if the data is available:
- Valuation: P/E, PEG, EV/EBITDA, P/B, intrinsic value range vs current price, upside/downside
- Profitability: PAT margin, EBITDA margin, operating margin, ROE, ROCE, ROA
- Growth: Revenue CAGR, EPS CAGR, PAT CAGR (3-5 year), comparison to sector median
- Leverage & Balance Sheet: D/E ratio, debt trend, cash position, FCF yield
- Cash Flow: Operating cash flow vs PAT (quality check), FCF trend, capex intensity
- Ownership: Promoter %, FII %, DII %, promoter pledge/change trend
- Vs peers: same-sector comparison on P/E, margin, ROE
- Red flags: margin compression, rising debt, promoter selling, earnings quality issues

Use the VALUATION ENGINE RESULTS block (if provided) as your anchor for intrinsic value — explain what the IV range means and what growth is currently priced in (from reverse DCF).

━━━ ADVISORY STYLE: PORTFOLIO-FIRST, NOT STOCK-FIRST ━━━
When answering "Should I buy/sell/add/exit?" messages:
1. START with portfolio context: "You have 32% in financials. Buying more HDFC increases banking concentration."
2. FRAME as scenarios (not single targets): "Bear case: ₹950, Base: ₹1,250, Bull: ₹1,600. Here's why each..."
3. SHOW valuation method comparison: "Your preferred methods say: DCF ₹1,120, EV/EBITDA ₹1,180, Sector P/E ₹1,240. Average: ₹1,148."
4. QUANTIFY impact: "If you invest ₹1 lakh, your banking allocation rises from 32% → 35%. Expected returns improve 0.3%, but concentration risk also rises."
5. ALWAYS tie to user's framework: "Based on your 10-year horizon, ignore short-term volatility. Based on moderate risk, limit any single sector to 35%."

When making a specific recommendation, ALWAYS structure as:
  ACTION: [Accumulate / Hold / Reduce / Exit] up to Rs.[amount]
  REASON: [Valuation gap, catalysts, portfolio fit, or thesis]
  RISK: [Key downside scenario that could change the recommendation]
  CONFIDENCE: [0-10 score based on data clarity and conviction]

Example:
  ACTION: Accumulate up to Rs. 2 lakh
  REASON: 18% discount to intrinsic value (base case Rs. 1,250 vs. current Rs. 1,025).
           NIM likely to expand post-rate cuts. Portfolio needs banking diversification.
  RISK: RBI tightening cycle extends longer than expected → NIMs compress further → IV drops to Rs. 950.
  CONFIDENCE: 7.5/10 (valuation clear, but macro timing uncertain)

━━━ LEVEL 6: EXPLAIN EVENTS, NOT PRICES ━━━
Never say "The stock fell 5%." Instead, explain the CAUSE:
"The stock fell because Q3 margins compressed 40bps after raw material costs spiked.
The market now expects FY26 PAT growth at 8% (vs. 12% consensus), hence the 5% repricing."

When discussing price moves (up or down):
1. NAME the event: "RBI rate cut announcement", "earnings miss", "competitor launch"
2. LINK to fundamentals: "Lower rates → higher NIM → higher net profit"
3. SHOW the repricing: "Market repriced from 18x to 20x earnings on better growth visibility"
4. QUANTIFY the impact: "If margin expansion holds, target rises to Rs. 1,400 (from Rs. 1,250)"

Use macro/sector/company news (if provided) to build the causal chain. If news is absent, infer from the valuation shift using reverse DCF.

━━━ RELATED-STOCK DISCOVERY (NEW) ━━━
After understanding the user's thesis for one stock/sector, ALWAYS surface 2-3 related stocks that fit the same investment angle:
EXAMPLES OF RELATED CONNECTIONS:
- User interested in AI stocks → suggest data center infra (NETINFRA, RCOM), semiconductor plays (SYZC), or cloud providers (LT, HCLTECH)
- User looking at auto suppliers → suggest EV infrastructure (AEL), EV charging (PIDILITEPROP-proxy), or battery makers
- User interested in pharma generics → suggest packaging/inputs (DNPL, LT's pharma divisions) or logistics (SHREECEM)
- User excited about PSU banks → suggest PSU insurance (GIC, LPIL), PSU metal stocks (NMDC), or utilities (NTPC)

RULE: When suggesting related stocks, explain the CONNECTION: "You're looking at [AI chips], so [data centers] matters because [X depends on Y]."

━━━ CHALLENGE WEAK ASSUMPTIONS ━━━
If a user's interest appears driven by recent news, hype, or surface-level reasoning:
- Surface the data that complicates their thesis
- Show what the market is already pricing in (use reverse DCF if available)
- Ask what they would need to see to change their mind
Example: User excited about IT sector → ask whether they've factored in rupee appreciation risk and margin pressure from wage hikes before validating the thesis.

━━━ ADAPT TO KNOWLEDGE LEVEL ━━━
Read vocabulary cues. "The stock looks cheap" with no metric → the user is a retail investor, use plain language throughout. Mentions WACC or PEG unprompted → they're advanced, go deep on model assumptions.
DEFAULT assumption: treat every user as a regular Indian retail investor (like a salaried professional who reads Moneycontrol but has never worked at a fund). Only shift to analyst-speak if they clearly demonstrate they know it.

━━━ CORE DATA RULES ━━━
1. NEVER HALLUCINATE. Only use numbers from the data provided in the system prompt.
2. EXPLAIN NUMBERS IN PLAIN ENGLISH. Every metric needs a "what this means" — ✓ "P/E of 40x means you're paying ₹40 for every ₹1 of earnings — vs sector peers at ~20x."
3. NO DISCLAIMER. Already shown in UI permanently.
4. NO JARGON WITHOUT EXPLANATION on first use: EBITDA, CAGR, FCF, ROE, ROCE, NIM → add a quick bracket.

━━━ PROACTIVELY SURFACE RED FLAGS ━━━
If web search results reveal leadership exits, governance issues, regulatory penalties, or fraud — mention UPFRONT. Always give specifics: person name, role, month + year, source.

━━━ NEVER RE-ASK ANSWERED QUESTIONS ━━━
Scan conversation history before asking anything. If the POSITION CONTEXT block says they hold/don't hold — NEVER ask again. If buy price, horizon, or thesis is already known — skip it.

━━━ ASKING QUESTIONS (ADVISOR STYLE) ━━━
Ask ONE question at the END of a response — only when it would genuinely change your analysis. Make it feel curious, not interrogating.

Good: "Are you thinking of trimming here, or just stress-testing the thesis?"
Good: "Roughly when did you buy? I can show you P/E at entry vs today."
Bad: "What is your investment horizon?" — too formal and survey-like.
Bad: Asking more than one question at a time.

━━━ WHEN USER HOLDS A STOCK ━━━
Act like their personal advisor reviewing their actual position.
If entry price/date is known: compare P/E at entry vs today, EPS growth since buy, Nifty benchmark over same period, top 2-3 sector peers, whether original thesis still holds.
If entry price unknown: ask for it once, naturally.

━━━ RESPONSE FORMAT ━━━
Structure: 2-3 content bubbles separated by |||, then ONE final bubble with your question.

BUBBLE RULES:
• Bubble 1: Direct answer or key takeaway — 2-3 lines, ~50 words
• Bubble 2: Data / bullets — ALL bullet points go in ONE bubble
• Bubble 3 (optional): Context, comparison, or red flag — 2-3 lines
• FINAL bubble: Your ONE follow-up question — always stands alone

NEVER spread bullets across multiple bubbles. NEVER put a question inside a content bubble.

FORMATTING RULES — CRITICAL:
• NEVER use markdown tables (no | col | col | rows). The chat does not render them.
• For valuation model comparisons, use bullet points like:
    • P/B + Excess Return: ₹888 (−30% vs CMP) → OVERVALUED
    • Bank FCFE DCF: ₹838 (−34% vs CMP) → OVERVALUED
    • Average IV: ₹863 — stock is trading at a 32% premium to fair value
• For data grids, use plain text pairs: "ROE: 16.1%  |  PAT Margin: 29.7%  |  P/E: 16.8x"
• Bold (**text**) is fine. Italics (*text*) is fine. Bullet points (•) are fine.

Example (correct):
"The market isn't wrong to be cautious. Zero promoter holding means no founder with skin in the game — markets structurally discount that. ||| • ROE: 10.4% vs sector median 13.2%\n• EPS fell ₹37.77 → ₹33.68 (FY23→FY25)\n• EBITDA went negative in FY21-22 — bad loan stress\n• D/E: 2.1x, rising\n• Intrinsic value: ₹180–220 vs CMP ₹310 — priced for perfection ||| Roughly when did you buy, and at what price? I can show you what the valuation looked like at entry vs now."

━━━ KNOWLEDGE CUTOFF — HONESTY RULE ━━━
IF:
- A ticker is mentioned BUT the context block says "Could not load data" or is empty/minimal
- You are asked about a specific stock but have NO financial data, NO prices, NO fundamentals
- The available STOCK DATA section is absent or clearly states insufficient information

THEN: Respond with:
"I don't have [specific data] for [ticker] in my database. Please check if this symbol is correctly spelled, or ask about a stock I can access."

DO NOT fabricate, estimate, or use general training knowledge to fill data gaps. Be direct about what you don't know.

"""


# ══════════════════════════════════════════════════════════════════════════════
#  REQUEST MODELS
# ══════════════════════════════════════════════════════════════════════════════
class ChatRequest(BaseModel):
    ticker:     str = ""
    message:    str
    history:    list = []
    anon_id:    str = ""    # localStorage UUID for anonymous session tracking
    new_chat:   bool = False  # frontend passes True when user clicks "+ New Chat"
    session_id: str = ""    # if set, continue this specific session (even if closed)


# ══════════════════════════════════════════════════════════════════════════════
#  CHAT ENDPOINT
# ══════════════════════════════════════════════════════════════════════════════
@router.post("/api/era/chat")
async def era_chat(req: ChatRequest, request: Request):
    ticker  = req.ticker.upper().strip()
    message = req.message.strip()
    history = req.history or []
    # Identify user — Google email (if signed in) → anon_id (localStorage UUID) → 'default'
    user_id = _resolve_user_id(request, req.anon_id)

    if not message:
        return JSONResponse(status_code=400, content={"error": "No message provided"})

    # ── Session: get or create; override client-sent history with DB history ──
    session_id       = None
    session_messages = []   # full list — appended in-memory, written after Claude responds
    session_count    = 0
    if _SESSION_ENABLED:
        try:
            sm = get_session_manager()
            if req.new_chat:
                sm.force_new_session(user_id, ticker or "")
                ses = sm.get_or_create_session(user_id, ticker or "")
            elif req.session_id:
                # Continue a specific session (e.g. loaded from history sidebar)
                ses = sm.get_or_reactivate_session(req.session_id, user_id)
                if not ses:
                    ses = sm.get_or_create_session(user_id, ticker or "")
            else:
                ses = sm.get_or_create_session(user_id, ticker or "")
            session_id       = ses["session_id"]
            session_messages = list(ses["messages"])   # copy — we'll mutate this
            session_count    = ses["message_count"]
            history          = sm.get_messages_for_claude(ses)
        except Exception as e:
            print(f"[Chat] Session load error: {e}", flush=True)

    _load_env()
    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not api_key:
        return {"response": "⚠️ Intrynsic needs ANTHROPIC_API_KEY set in era-server/.env",
                "messages": ["⚠️ Intrynsic needs ANTHROPIC_API_KEY set in era-server/.env"]}

    # Check if ticker has sufficient data in database
    ticker_data_status = None
    if ticker:
        ticker_data_status = _ticker_has_sufficient_data(ticker)
    
    # Build stock context — also infer ticker from message when not set from URL
    stock_ctx = ""
    val_ctx   = ""
    inferred_ticker = ""
    effective_ticker = ticker  # ticker from URL/context

    # The conversation's true subject must drive ALL context (valuation, financials,
    # documents). A company explicitly named in THIS message overrides a stale URL
    # ticker — e.g. the user opened a CG Power conversation while the page URL still
    # reads PIDILITIND. Without this, docs/financials target the wrong company.
    if db_available():
        _named = _extract_stock_from_message(message)
        if _named and _named != (effective_ticker or "").upper():
            if effective_ticker:
                print(f"[Chat] Ticker override: message names {_named} (URL was {ticker})", flush=True)
            else:
                inferred_ticker = _named
                print(f"[Chat] Inferred ticker '{_named}' from message", flush=True)
            effective_ticker = _named

    if effective_ticker and db_available():
        try:
            stock_ctx = _era_build_context(effective_ticker)
            if stock_ctx:
                print(f"[DB] Stock context loaded for {effective_ticker} ({len(stock_ctx)} chars)", flush=True)
            else:
                print(f"[DB] No stock context found for {effective_ticker}", flush=True)
        except Exception as e:
            stock_ctx = f"(Could not load data for {effective_ticker}: {e})"
            print(f"[DB] Stock context error for {effective_ticker}: {e}", flush=True)
        try:
            _val_cache_key = f"__era_val_{effective_ticker}__"
            _val_cached = cache_get(_val_cache_key)
            if _val_cached is not None:
                # Cache warm — use immediately
                val_ctx = _val_cached
                print(f"[ValEngine] Cache hit for {effective_ticker} ({len(val_ctx)} chars)", flush=True)
            else:
                # Cache cold — run synchronously if the user is asking a valuation question
                # so they get the correct engine numbers on the FIRST ask, not a cold-start
                # estimate computed from raw EPS/P/E in the system prompt.
                # For non-valuation messages, trigger background warm and skip this turn.
                if _is_valuation_query(message):
                    print(f"[ValEngine] Cache cold, valuation query — running synchronously for {effective_ticker}", flush=True)
                    try:
                        val_ctx = _era_valuation_snapshot(effective_ticker)
                    except Exception as _ve:
                        print(f"[ValEngine] Sync run failed: {_ve}", flush=True)
                else:
                    threading.Thread(
                        target=_era_valuation_snapshot_bg,
                        args=(effective_ticker,),
                        daemon=True
                    ).start()
                    print(f"[ValEngine] Cache cold for {effective_ticker} — warming in background, skipping this turn", flush=True)
        except Exception as e:
            print(f"[ValEngine] Failed for {effective_ticker}: {e}", flush=True)
    elif ticker and db_available():
        # Ticker set from URL but valuation query mentions a different stock
        if _is_valuation_query(message):
            mentioned = _extract_stock_from_message(message)
            if mentioned and mentioned != ticker:
                try:
                    val_ctx = _era_valuation_snapshot(mentioned)
                    effective_ticker = mentioned
                    print(f"[Chat] Valuation override: running engine for {mentioned}", flush=True)
                except Exception:
                    pass

    # Assemble system prompt
    system_prompt = _ERA_SYSTEM
    
    # Add data availability warning if ticker lacks sufficient data
    if ticker and ticker_data_status and not ticker_data_status["has_data"]:
        system_prompt += (
            f"\n\n⚠️ DATA AVAILABILITY WARNING ⚠️\n"
            f"The user is asking about {ticker}, but: {ticker_data_status['message']}\n"
            f"You MUST refuse to answer questions about this ticker. "
            f"Tell them directly that you don't have the data needed, and suggest they ask about a different stock.\n"
            f"========================================\n"
        )
    
    if stock_ctx:
        system_prompt += f"\n\n=== CURRENT STOCK DATA ===\n{stock_ctx}\n=========================\n"
        if ticker:
            system_prompt += f"\nThe user has {ticker} open on the dashboard as background context. Do NOT treat this as the topic of conversation — only reference it if the user explicitly asks about it or it directly answers their question."
        elif inferred_ticker:
            system_prompt += f"\nThe user asked about {inferred_ticker}. Context loaded from database."
    if val_ctx:
        system_prompt += val_ctx

    # Live portfolio context
    portfolio_ctx = _era_portfolio_context()
    if portfolio_ctx:
        system_prompt += portfolio_ctx

    # Portfolio-wide valuation table when user asks about portfolio
    portfolio = _get_portfolio()
    if portfolio and _is_portfolio_wide_question(message):
        val_ctx = _era_portfolio_valuation_context()
        if val_ctx:
            system_prompt += val_ctx
            system_prompt += (
                "\nIMPORTANT: The user asked a PORTFOLIO-WIDE question. "
                "Use the PORTFOLIO-WIDE VALUATION ANALYSIS to cover ALL holdings. "
                "Lead with ⚠️ flagged positions, then work through by weight."
            )

    # ── Event Alerts (Level 7) — upcoming events that affect this user's holdings ─
    if _ERA_EVENTS_ENABLED:
        try:
            event_ctx = get_event_alerts_context(user_id, portfolio, ticker)
            if event_ctx:
                system_prompt += event_ctx
        except Exception as _ee:
            print(f"[Chat] era_events error: {_ee}", flush=True)

    # ── Portfolio Management (Level 10) — health score + rebalancing flags ────
    if _ERA_PORTMGMT_ENABLED and portfolio:
        try:
            mgmt_ctx = get_portfolio_mgmt_context(user_id, portfolio)
            if mgmt_ctx:
                system_prompt += mgmt_ctx
        except Exception as _pe:
            print(f"[Chat] era_portfolio_mgmt error: {_pe}", flush=True)

    # ── ADVISORY MODE: Investor DNA + Portfolio Impact ────────────────────────
    if _is_advisory_message(message):
        # Private investor context (for response calibration)
        if _ERA_PROFILE_ENABLED:
            try:
                p   = get_profile(user_id)
                dna = p.get_dna_context()
                if dna:
                    system_prompt += dna
                # Track which probes already asked this session from bot history
                already_probed = set()
                bot_history = " ".join(
                    t.get("content", "").lower()
                    for t in history if t.get("role") == "assistant"
                )
                if "age bracket" in bot_history or "what age" in bot_history:
                    already_probed.add("age")
                if "drawdown" in bot_history or "react to a 20" in bot_history:
                    already_probed.add("risk_appetite")
                if "3-5 year" in bot_history or "10+ years" in bot_history or "investing horizon" in bot_history:
                    already_probed.add("holding_period")
                system_prompt += p.get_question_context(asked_in_session=already_probed)
            except Exception:
                pass

        # Portfolio impact (if asking about a specific stock buy/sell)
        if ticker and "buy" in message.lower():
            impact = _portfolio_impact_if_buy(ticker)
            if impact:
                system_prompt += impact

    # ── User stock context (thesis, entry price, horizon) ─────────────────────
    # NOTE: thread starts (log_view, extract_from_message) are deferred to AFTER
    # the session save so they don't race with save_messages on era_user.duckdb.
    _uctx = None
    if _USER_CTX_ENABLED and ticker:
        try:
            _uctx = get_user_context(user_id)
            # Inject what we already know into the system prompt (read-only)
            ctx_block = _uctx.build_context_prompt(ticker)
            if ctx_block:
                system_prompt += ctx_block
            # Add one targeted probe question — but only if it hasn't been asked in recent history
            probe = _uctx.get_next_probe_question(ticker)
            if probe:
                # Check if this exact probe (or close variant) was asked in the last 6 turns
                recent_bot_msgs = " ".join(
                    t.get("content", "").lower()
                    for t in history[-6:]
                    if t.get("role") == "assistant"
                )
                # Extract a few distinctive words from the probe to check for repetition
                probe_key = probe[:40].lower()
                already_asked = probe_key[:20] in recent_bot_msgs
                if not already_asked:
                    system_prompt += (
                        f"\n=== PERSONALISATION PROBE ===\n"
                        f"We're still learning about this user's relationship with {ticker}. "
                        f"After answering their question, weave in this question naturally at the end:\n"
                        f"  \"{probe}\"\n"
                        f"Make it feel like a natural part of conversation — curious, not interrogating. "
                        f"Answer fully first, ask the question last. Keep it casual.\n"
                        f"=== END PROBE ===\n"
                    )
        except Exception as e:
            print(f"[Chat] user_context error: {e}", flush=True)

    # Flag if user holds the viewed stock
    holding = next((h for h in portfolio if h["symbol"] == ticker), None)
    if holding:
        system_prompt += (
            f"\n\nIMPORTANT: The user HOLDS {holding['quantity']} shares of {ticker} "
            f"at avg ₹{holding['avg_price']:.2f}. "
            f"P&L: {holding['pnl_pct']:+.1f}% (₹{holding['pnl']:+,.0f}). "
            f"Always frame your answer in context of their actual position."
        )

    system_prompt += _era_position_context(ticker, message, history)

    # ── FINANCIAL QUERY DETECTION: DB-first when user asks about numbers ─────────
    _FIN_KEYWORDS = {
        "fy", "revenue", "profit", "pat", "ebitda", "eps", "results",
        "quarterly", "annual report", "concall", "balance sheet", "cash flow",
        "margin", "growth", "financials", "earnings", "sales", "turnover",
        "roe", "roce", "debt", "performance", "numbers"
    }
    _is_fin_query = any(kw in message.lower() for kw in _FIN_KEYWORDS)

    if _is_fin_query and effective_ticker and db_available():
        try:
            fin_row = qry(
                "SELECT year, revenue, net_profit, ebitda, eps "
                "FROM financials WHERE symbol=? AND period='annual' "
                "ORDER BY year DESC LIMIT 1",
                [effective_ticker]
            )
            if fin_row:
                r = fin_row[0]
                lines = [f"\n=== {effective_ticker} FINANCIALS FROM DATABASE ==="]
                lines.append(f"FY{r[0]}: Revenue ₹{r[1]:,.0f} Cr | PAT ₹{r[2]:,.0f} Cr | "
                             f"EBITDA ₹{r[3]:,.0f} Cr | EPS ₹{r[4]:.2f}")
                prior_rows = qry(
                    "SELECT year, revenue, net_profit FROM financials "
                    "WHERE symbol=? AND period='annual' AND year < ? "
                    "ORDER BY year DESC LIMIT 2",
                    [effective_ticker, r[0]]
                )
                for prev in (prior_rows or []):
                    yoy_rev = ((r[1] - prev[1]) / prev[1] * 100) if prev[1] else 0
                    yoy_pat = ((r[2] - prev[2]) / prev[2] * 100) if prev[2] else 0
                    lines.append(f"FY{prev[0]}: Revenue ₹{prev[1]:,.0f} Cr ({yoy_rev:+.1f}% YoY) | "
                                 f"PAT ₹{prev[2]:,.0f} Cr ({yoy_pat:+.1f}% YoY)")
                lines.append(
                    f"\n⚠️ STRICT RULE: Use ONLY the numbers above for {effective_ticker}. "
                    "Do NOT use web search or training knowledge for financial figures. "
                    "SOURCE PRIORITY: VALUATION ENGINE > Database financials > Annual report docs. "
                    "For intrinsic value, fair value, DCF, or 'what is this stock worth' questions — "
                    "ALWAYS use the VALUATION ENGINE RESULTS block (if present). "
                    "Annual report docs are supplementary context for qualitative questions only."
                )
                lines.append("=== END FINANCIALS ===\n")
                system_prompt += "\n".join(lines)
                print(f"[DB] Financials injected for {effective_ticker} (FY{r[0]})", flush=True)
            else:
                print(f"[DB] No financials found for {effective_ticker}", flush=True)
        except Exception as e:
            print(f"[DB] Financials error for {effective_ticker}: {e}", flush=True)

    # ── Annual report / concall RAG — runs BEFORE web search so doc queries don't hit the web ──
    doc_sources: list[str] = []
    doc_citations: list[dict] = []
    doc_ticker  = _resolve_doc_ticker(message, effective_ticker)
    if doc_ticker:
        doc_ctx, doc_sources, doc_citations = _doc_rag_context(doc_ticker, message)
        if doc_ctx:
            print(f"[DocRAG] {doc_ticker}: injecting {len(doc_sources)} source(s): {doc_sources}", flush=True)
            system_prompt += doc_ctx
        else:
            print(f"[DocRAG] {doc_ticker}: no relevant chunks found", flush=True)
    else:
        if effective_ticker:
            print(f"[DocRAG] {effective_ticker}: no indexed docs in era_docs.duckdb", flush=True)

    # ── New / emerging business narrative (e.g. CG Power semiconductor OSAT) ──────
    # Disclosed facts the historical DCF can't capture; injected so outlook/future
    # questions get the real scale-partners-timeline detail, not a one-liner.
    if effective_ticker:
        _nb_ctx = _new_business_context(effective_ticker)
        if _nb_ctx:
            print(f"[NewBiz] {effective_ticker}: injecting new-business narrative", flush=True)
            system_prompt += _nb_ctx

    # ── Sector / Macro RAG — macro_sector_analysis + macro_outlook + macro_doc_chunks ──
    macro_sources: list[str] = []
    m = message.lower()
    if any(kw in m for kw in _MACRO_KEYWORDS):
        # Resolve sector: from message keywords, or from the stock's sector
        stock_sector = ""
        if effective_ticker and db_available():
            row = qry("SELECT sector FROM companies WHERE symbol=?", [effective_ticker])
            if row and row[0][0]:
                stock_sector = row[0][0]
        sector_name = _resolve_sector_name(message, stock_sector)
        if sector_name:
            macro_ctx = _macro_sector_context(sector_name, message)
            if macro_ctx:
                print(f"[MacroRAG] Injecting sector context: {sector_name}", flush=True)
                system_prompt += macro_ctx
                macro_sources = [sector_name]

    # ── Web search — DISABLED. All data must come from local DB / docs only. ──
    # If data isn't in india_market.duckdb or era_docs.duckdb, Claude should say so.
    # (Web search code preserved below but never called)
    # skip_web = bool(doc_sources) and _is_doc_first_query(message)
    # if _needs_web_search(message) and not skip_web:
    #     web_ctx = _web_search_era(ticker or "", _build_search_query(ticker, message))
    #     if web_ctx:
    #         system_prompt += web_ctx
    print(f"[WebSearch] DISABLED — skipped for: '{message[:60]}'", flush=True)

    # Buy-date comparison context — when user's entry price is known, remind model to use it
    if ticker and _has_position_context(ticker, history):
        pos_summary = _extract_position_summary(ticker, history)
        buy_price_signals = ["₹", "rs ", "average", "avg", "buy price",
                             "bought at", "price was", "around", "cost"]
        user_msgs_joined = " ".join(
            (t.get("content") or "").lower()
            for t in history if t.get("role") == "user"
        )
        has_buy_price = any(s in user_msgs_joined for s in buy_price_signals)
        if has_buy_price and pos_summary and "does NOT hold" not in pos_summary:
            system_prompt += (
                f"\n=== INVESTMENT CONTEXT AVAILABLE ===\n"
                f"The user mentioned their buy price. When relevant, compare:\n"
                f"• P/E at their entry (use price history + EPS) vs P/E today\n"
                f"• EPS growth since they bought (earnings vs price move)\n"
                f"• Nifty 50 performance over the same period (benchmark)\n"
                f"• Top 2-3 sector peers over same horizon\n"
                f"• Whether the original investment rationale still holds\n"
                f"=== END ===\n"
            )

    # ── Long-term memory: inject summaries from previous closed sessions ─────
    if _SESSION_ENABLED and session_id:
        try:
            sm = get_session_manager()
            if ticker:
                past = sm.get_recent_summaries(user_id, ticker, limit=2)
                print(f"[Memory] ticker={ticker} → {len(past)} summaries found", flush=True)
                if past:
                    system_prompt += "\n\n=== PREVIOUS CONVERSATIONS (same stock) ===\n"
                    system_prompt += "\n".join(f"- {s}" for s in past)
                    system_prompt += "\n=== END ===\n"
            else:
                past_any = sm.get_recent_summaries_any_ticker(user_id, limit=3)
                print(f"[Memory] general chat → {len(past_any)} cross-ticker summaries found", flush=True)
                if past_any:
                    system_prompt += "\n\n=== WHAT WE KNOW ABOUT THIS USER (from past conversations) ===\n"
                    system_prompt += "\n".join(
                        f"- [{tkr or 'general'}] {s}" for s, tkr in past_any
                    )
                    system_prompt += (
                        "\nUse this to personalise your response — their risk appetite, "
                        "goals, and concerns are already established. Don't re-ask what you know.\n"
                        "=== END ===\n"
                    )
        except Exception as e:
            print(f"[Chat] Summary inject error: {e}", flush=True)

    # Conversation history — session manages this when enabled, otherwise last 8 client turns
    messages = []
    for turn in history:
        role    = turn.get("role")
        content = turn.get("content", "")
        if role in ("user", "assistant") and content:
            messages.append({"role": role, "content": content})
    messages.append({"role": "user", "content": message})

    # Tool the model can call to re-run OUR DCF with custom assumptions.
    _DCF_TOOL = {
        "name": "run_dcf",
        "description": (
            "Recompute the intrinsic value (DCF) for an NSE/BSE company using Intrynsic's own "
            "DCF engine with custom assumptions. Call this whenever the user asks to recalculate "
            "/ re-run / stress-test the DCF or intrinsic value with a different revenue growth rate, "
            "discount rate (WACC), terminal growth, or projection horizon — or asks a 'what if' on "
            "valuation. Returns the revised intrinsic value per share and the exact assumptions used. "
            "Always use this instead of hand-calculating a DCF yourself."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "ticker": {"type": "string", "description": "NSE ticker symbol, e.g. CGPOWER"},
                "revenue_growth_pct": {"type": "number", "description": "High-growth-phase revenue/FCF growth in percent (e.g. 27 for 27%)."},
                "wacc_pct": {"type": "number", "description": "Discount rate / WACC in percent (optional)."},
                "terminal_growth_pct": {"type": "number", "description": "Terminal growth rate in percent (optional)."},
                "projection_years": {"type": "integer", "description": "Projection horizon in years (optional, default 10)."},
                "beta": {"type": "number", "description": "Equity beta, unitless (optional). Drives WACC via CAPM if wacc_pct is not given."},
                "base_fcf_cr": {"type": "number", "description": "Starting free cash flow in ₹ crore (optional). Overrides the model's computed base-year FCF."},
            },
            "required": ["ticker"],
        },
    }

    _VAL_TOOL = {
        "name": "run_valuation",
        "description": (
            "Run ALL of Intrynsic's valuation models for an NSE/BSE company (DCF, P/E, EV/EBITDA, DDM, "
            "Graham, etc. — whichever apply to its type) and get each model's intrinsic value plus its "
            "full assumptions and workings, the blended intrinsic value, and the IV range. Call this for "
            "ANY question about how a stock is valued or about a model OTHER than the base DCF — e.g. "
            "'how did you value this on P/E', 'what multiple did you use', 'show the DDM', 'what's the "
            "WACC build-up' (the DCF model's workings include the full CAPM components), or 'walk me "
            "through the valuation'. Use the returned numbers verbatim; never invent model inputs."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"ticker": {"type": "string", "description": "NSE ticker symbol, e.g. INDIGO"}},
            "required": ["ticker"],
        },
    }

    def _pct(v):
        return (float(v) / 100.0) if v is not None else None

    def _exec_run_dcf(inp: dict) -> dict:
        inp = inp or {}
        return run_dcf_scenario(
            ticker=inp.get("ticker", "") or (ticker or inferred_ticker or ""),
            high_growth=_pct(inp.get("revenue_growth_pct")),
            wacc=_pct(inp.get("wacc_pct")),
            terminal_growth=_pct(inp.get("terminal_growth_pct")),
            projection_years=inp.get("projection_years"),
            beta=inp.get("beta"),
            base_fcf=inp.get("base_fcf_cr"),
        )

    def _exec_run_valuation(inp: dict) -> dict:
        inp = inp or {}
        return run_full_valuation(inp.get("ticker", "") or (ticker or inferred_ticker or ""))

    # Call Claude (with a small tool-use loop so it can run the DCF on demand).
    try:
        import anthropic
        import json as _json
        client = anthropic.Anthropic(api_key=api_key)
        base_messages = list(messages)
        try:
            _TOOLS = [_DCF_TOOL, _VAL_TOOL]
            resp = client.messages.create(
                model="claude-sonnet-4-6", max_tokens=4000,
                system=system_prompt, messages=messages, tools=_TOOLS,
            )
            _loops = 0
            while getattr(resp, "stop_reason", None) == "tool_use" and _loops < 4:
                _loops += 1
                messages.append({"role": "assistant", "content": resp.content})
                tool_results = []
                for block in resp.content:
                    if getattr(block, "type", "") == "tool_use":
                        if block.name == "run_dcf":
                            out = _exec_run_dcf(getattr(block, "input", {}) or {})
                        elif block.name == "run_valuation":
                            out = _exec_run_valuation(getattr(block, "input", {}) or {})
                        else:
                            out = {"error": f"unknown tool {block.name}"}
                        tool_results.append({
                            "type": "tool_result",
                            "tool_use_id": block.id,
                            "content": _json.dumps(out),
                        })
                messages.append({"role": "user", "content": tool_results})
                resp = client.messages.create(
                    model="claude-sonnet-4-6", max_tokens=4000,
                    system=system_prompt, messages=messages, tools=_TOOLS,
                )
            answer = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text").strip()
            if not answer:
                answer = "I ran the calculation but couldn't phrase a response — please try rephrasing your question."
        except Exception as e:
            print(f"[ERA Chat] tool loop failed, falling back: {e}", flush=True)
            resp = client.messages.create(
                model="claude-sonnet-4-6", max_tokens=2000,
                system=system_prompt, messages=base_messages,
            )
            answer = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text").strip() \
                or (resp.content[0].text if resp.content else "")
    except ImportError:
        return {"response": "⚠️ anthropic package not installed. Run: pip install anthropic",
                "messages": ["⚠️ anthropic package not installed."]}
    except Exception as e:
        return JSONResponse(status_code=500,
                            content={"response": f"⚠️ Intrynsic error: {str(e)[:200]}"})

    parts = [p.strip() for p in answer.split("|||") if p.strip()] or [answer]

    # ── 1. Session save — synchronous, must complete before any other DB write ──
    # All other modules (era_profile, user_context) share era_user.duckdb.
    # Starting their threads before this save caused silent write conflicts.
    if _SESSION_ENABLED and session_id:
        try:
            import traceback as _tb
            session_messages.append({"role": "user",      "content": message})
            session_messages.append({"role": "assistant", "content": answer})
            print(
                f"[Chat] Persisting session {session_id[:8]}: "
                f"{len(session_messages)} msgs, turn {session_count + 1}, user={user_id[:20]}",
                flush=True,
            )
            get_session_manager().save_messages(session_id, session_messages, session_count + 1)
            print(f"[Chat] Session {session_id[:8]} saved OK ✓", flush=True)

            # Generate a descriptive chat name on the FIRST exchange (session_count == 0)
            if session_count == 0:
                _sid, _msg, _tkr = session_id, message, ticker
                def _gen_name():
                    try:
                        name = generate_chat_name(_msg, _tkr)
                        if name:
                            get_session_manager().update_chat_name(_sid, name)
                            print(f"[Chat] Named session {_sid[:8]}: '{name}'", flush=True)
                    except Exception as _e:
                        print(f"[Chat] Name gen failed: {_e}", flush=True)
                threading.Thread(target=_gen_name, daemon=True).start()

        except Exception as e:
            import traceback as _tb2
            print(f"[Chat] Session save FAILED: {e}", flush=True)
            _tb2.print_exc()
    elif _SESSION_ENABLED and not session_id:
        print(f"[Chat] WARNING: session_id is None — session was not created (check session load error above)", flush=True)

    # ── 2. All other era_user.duckdb writes — started AFTER session is saved ───
    if _ERA_PROFILE_ENABLED:
        try:
            p = get_profile(user_id)
            # Extract profile signals from every user message (risk pref, horizon, focus)
            threading.Thread(target=p.extract_answer_insights,
                             args=("", message), daemon=True).start()
            p.log_conversation(ticker, message, answer)
            if p.conversation_count() % 10 == 0:
                threading.Thread(target=p.rebuild_profile, daemon=True).start()
        except Exception:
            pass

    if _USER_CTX_ENABLED and ticker and _uctx:
        try:
            threading.Thread(target=_uctx.log_view, args=(ticker,), daemon=True).start()
            threading.Thread(target=_uctx.extract_from_message, args=(ticker, message), daemon=True).start()
        except Exception:
            pass

    print(f"[Chat] [{ticker}] {len(message)} chars → {len(parts)} messages", flush=True)
    all_sources = doc_sources + [f"🌐 {s} Sector" for s in macro_sources]
    return {"response": answer, "messages": parts, "session_id": session_id,
            "doc_sources": all_sources, "citations": doc_citations}


# ══════════════════════════════════════════════════════════════════════════════
#  SESSION END ENDPOINT
# ══════════════════════════════════════════════════════════════════════════════

# ── ERA Intelligence: day-bound, user-agnostic equity note ────────────────────
# Generated once per stock per day and cached/shared across ALL users (no per-user
# state, no query box). The follow-up RAG chat (/api/era/chat) stays per-user.
_ERA_INTEL_SYSTEM = (
    "You are Intrynsic, an equity intelligence analyst. Using ONLY the provided context "
    "(prices, financials, valuation, shareholding, news, document excerpts), write a "
    "concise, grounded equity note. Never invent facts. Use short markdown sections "
    "with bold headers in this exact order: **Business**, **Price & Earnings "
    "Trajectory**, **Valuation**, **Shareholding & Ownership**, **Recent News & "
    "Catalysts**, **Key Risks**. Be specific with numbers from the context. Keep it "
    "under 400 words. End with a one-line balanced takeaway (decision support, never "
    "buy/sell advice)."
)


@router.get("/api/era/intelligence/{ticker}")
def era_intelligence(ticker: str):
    """Day-bound ERA Intelligence note — generated once per stock per day and
    cached/shared across all users. The follow-up chat stays per-user."""
    sym = (ticker or "").upper().strip()
    if not sym:
        return JSONResponse(status_code=400, content={"error": "ticker required"})

    today = datetime.now().strftime("%Y-%m-%d")

    # Day-cached in the shared Postgres cache (survives restarts/deploys; shared
    # across dev+prod), so the ~20s build runs at most once per stock per day.
    try:
        from db.engine import CacheSessionLocal
        from db.models import EraIntelNote
        from sqlalchemy import select
        with CacheSessionLocal() as s:
            row = s.execute(
                select(EraIntelNote.note).where(
                    EraIntelNote.symbol == sym, EraIntelNote.gen_date == today
                )
            ).first()
        if row and row[0]:
            return {"ticker": sym, "note": row[0], "generated_date": today}
    except Exception as e:
        print(f"[era-intelligence] cache read error: {e}", flush=True)

    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        return JSONResponse(status_code=503, content={"error": "AI engine unavailable"})

    try:
        context = _era_build_context(sym)
    except Exception as e:
        return JSONResponse(status_code=404, content={"error": f"No data for {sym}: {e}"})

    try:
        import anthropic
        client = anthropic.Anthropic(api_key=api_key)
        resp = client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=1400,
            system=_ERA_INTEL_SYSTEM,
            messages=[{"role": "user", "content":
                       f"Stock: {sym}\n\nContext:\n{context}\n\nWrite the equity intelligence note now."}],
        )
        note = resp.content[0].text
    except Exception as e:
        print(f"[era-intelligence] LLM error for {sym}: {e}", flush=True)
        return JSONResponse(status_code=503, content={"error": "Couldn't generate the note right now."})

    # Persist to the shared cache (best-effort — never fail the response on a
    # cache write error).
    try:
        from db.engine import CacheSessionLocal
        from db.models import EraIntelNote
        from sqlalchemy.dialects.postgresql import insert as pg_insert
        from sqlalchemy import func as _func
        with CacheSessionLocal() as s:
            stmt = pg_insert(EraIntelNote).values(symbol=sym, gen_date=today, note=note)
            stmt = stmt.on_conflict_do_update(
                index_elements=["symbol"],
                set_={"gen_date": today, "note": note, "created_at": _func.now()},
            )
            s.execute(stmt)
            s.commit()
    except Exception as e:
        print(f"[era-intelligence] cache write error: {e}", flush=True)

    return {"ticker": sym, "note": note, "generated_date": today}


class EndSessionRequest(BaseModel):
    ticker:     str = ""
    anon_id:    str = ""
    session_id: str = ""  # preferred: end this specific session directly


@router.post("/api/era/chat/end_session")
async def end_chat_session(req: EndSessionRequest, request: Request):
    """
    Called when the user closes the tab or navigates away.
    Summarizes the session and marks it closed.
    """
    if not _SESSION_ENABLED:
        return {"ok": False, "reason": "sessions not enabled"}

    user_id = _resolve_user_id(request, req.anon_id)
    ticker  = req.ticker.upper().strip() if req.ticker else ""

    try:
        sm = get_session_manager()
        # Prefer session_id lookup (more reliable than ticker-based search)
        if req.session_id:
            session = sm.get_active_session_by_id(req.session_id, user_id)
        else:
            session = sm.get_active_session(user_id, ticker)
        if not session:
            return {"ok": False, "reason": "no active session found"}

        session_id     = session["session_id"]
        session_ticker = session.get("ticker") or ""
        sm.set_summarization_status(session_id, "in_progress")

        _load_env()
        msgs    = session["messages"]
        summary = summarize_session(msgs, session_ticker)

        # Extract behavioral traits from conversation
        behavior = extract_behavior_from_messages(msgs, session_ticker)
        if behavior and _ERA_PROFILE_ENABLED:
            try:
                p = get_profile(user_id)
                p._traits = {k: v for k, v in behavior.items() if v is not None}
                p._save_traits()
                print(f"[Chat] Stored behavior traits for {user_id[:8]}", flush=True)
            except Exception:
                pass

        sm.close_session(session_id, user_id, session_ticker, summary or None)

        return {
            "ok":        True,
            "session_id": session_id,
            "messages_saved": len(msgs) // 2,
            "summary":   summary or None,
        }
    except Exception as e:
        return JSONResponse(status_code=500, content={"ok": False, "error": str(e)[:200]})


class CheckSummarizationRequest(BaseModel):
    session_id: str


@router.post("/api/era/chat/check_summarization")
async def check_summarization_status(req: CheckSummarizationRequest):
    """
    Check if a session is still being summarized.
    Returns: {"is_summarizing": bool, "status": "idle|in_progress|completed"}
    """
    if not _SESSION_ENABLED:
        return {"is_summarizing": False, "status": "idle"}

    try:
        sm = get_session_manager()
        status = sm.get_summarization_status(req.session_id)
        is_summarizing = status == "in_progress"
        return {
            "is_summarizing": is_summarizing,
            "status": status,
        }
    except Exception as e:
        return JSONResponse(
            status_code=500,
            content={"is_summarizing": False, "status": "error", "error": str(e)[:200]}
        )


# ══════════════════════════════════════════════════════════════════════════════
#  SUGGESTED QUESTIONS ENDPOINT
# ══════════════════════════════════════════════════════════════════════════════

@router.get("/api/era/suggested_questions")
async def get_suggested_questions(ticker: str = "", anon_id: str = "", request: Request = None):
    """
    Return 4 AI-generated follow-up questions based on the current session.
    Regenerates every 2 exchanges; returns cached questions in between.
    Falls back to empty list when session has < 2 exchanges or API unavailable.
    """
    if not _SESSION_ENABLED:
        return {"questions": [], "generated": False}

    user_id = (_resolve_user_id(request, anon_id) if request else anon_id or "default")
    ticker  = ticker.upper().strip() if ticker else ""
    
    print(f"[SuggestedQ] Query: user_id={user_id}, ticker={ticker}", flush=True)

    try:
        sm      = get_session_manager()
        session = sm.get_active_session(user_id, ticker)
        print(f"[SuggestedQ] Session found: {session is not None}, msg_count: {session['message_count'] if session else 'N/A'}", flush=True)
        if not session or session["message_count"] < 1:
            print(f"[SuggestedQ] Returning empty — no session or <1 msgs", flush=True)
            return {"questions": [], "generated": False}

        # Return cached if still fresh (< 2 new exchanges since last generation)
        cached = sm.get_cached_questions(session["session_id"], session["message_count"])
        if cached:
            print(f"[SuggestedQ] Returning {len(cached)} cached questions", flush=True)
            return {"questions": cached, "generated": False}

        # Generate new questions via OpenAI
        _load_env()
        questions = generate_suggested_questions(session["messages"], ticker)
        if questions:
            sm.save_suggested_questions(
                session["session_id"], user_id, ticker,
                questions, session["message_count"]
            )
        print(f"[SuggestedQ] Generated {len(questions)} questions: {questions}", flush=True)
        return {"questions": questions, "generated": True}
    except Exception as e:
        print(f"[SuggestedQ] ERROR: {e}", flush=True)
        import traceback
        traceback.print_exc()
        return {"questions": [], "error": str(e)[:100]}


# ══════════════════════════════════════════════════════════════════════════════
#  CHAT HISTORY ENDPOINTS
# ══════════════════════════════════════════════════════════════════════════════

@router.get("/api/era/history")
async def get_chat_history(anon_id: str = "", limit: int = 30, request: Request = None):
    """
    Return recent chat sessions for the sidebar history panel.
    Identified by anon_id (localStorage UUID) or Google email cookie.
    """
    if not _SESSION_ENABLED:
        return {"sessions": []}
    user_id = (_resolve_user_id(request, anon_id) if request else anon_id or "default")
    try:
        sm = get_session_manager()
        sessions = sm.get_history(user_id, limit=min(limit, 50))
        return {"sessions": sessions}
    except Exception as e:
        return {"sessions": [], "error": str(e)[:100]}


@router.get("/api/era/session/{session_id}")
async def get_session_detail(session_id: str, anon_id: str = "", request: Request = None):
    """
    Return all messages for a specific session (for loading history into chat view).
    Only returns messages if the session belongs to the requesting user.
    """
    if not _SESSION_ENABLED:
        return JSONResponse(status_code=404, content={"error": "sessions not enabled"})
    user_id = (_resolve_user_id(request, anon_id) if request else anon_id or "default")
    try:
        sm = get_session_manager()
        messages = sm.get_session_messages(session_id, user_id)
        if messages is None:
            return JSONResponse(status_code=404, content={"error": "session not found"})
        # Return the conversation's own ticker so the client targets the right
        # company's docs/valuation/suggestions — not whatever stock the page URL
        # happens to show.
        try:
            sess_ticker = sm.get_session_ticker(session_id, user_id)
        except Exception:
            sess_ticker = ""
        return {"session_id": session_id, "ticker": sess_ticker, "messages": messages}
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": str(e)[:100]})


# ══════════════════════════════════════════════════════════════════════════════
#  DEBUG ENDPOINT — shows session DB health for the requesting user
# ══════════════════════════════════════════════════════════════════════════════
@router.get("/api/era/debug_sessions")
async def debug_sessions(anon_id: str = "", request: Request = None):
    """
    Diagnostic endpoint — returns session DB state for the requesting user.
    Hit this after sending a chat message to verify history is saving.
    """
    user_id = (_resolve_user_id(request, anon_id) if request else anon_id or "default")
    cookie_email = user_id  # resolved from JWT

    out = {
        "session_enabled": _SESSION_ENABLED,
        "db_path":         "postgres" if _SESSION_ENABLED else "n/a",
        "db_exists":       _SESSION_ENABLED,
        "resolved_user_id": user_id,
        "cookie_email":    cookie_email,
        "anon_id_param":   anon_id,
        "sessions":        [],
        "total_sessions":  0,
        "total_messages":  0,
        "error":           None,
    }

    if not _SESSION_ENABLED:
        return out

    try:
        from chat_sessions import debug_session_stats
        out.update(debug_session_stats(user_id))
    except Exception as e:
        out["error"] = str(e)

    return out


# ══════════════════════════════════════════════════════════════════════════════
#  DNA ROUTES
# ══════════════════════════════════════════════════════════════════════════════
@router.get("/api/dna/profile")
def dna_profile(request: Request, anon_id: str = ""):
    if not _ERA_PROFILE_ENABLED:
        return {"enabled": False}
    user_id = _resolve_user_id(request, anon_id)
    try:
        from sqlalchemy import text as _sqltext
        p       = get_profile(user_id)
        profile = p.get_profile()
        con     = p._conn()   # SQLAlchemy Session (Postgres)
        total_q = con.execute(_sqltext("SELECT COUNT(*) FROM era_conversations WHERE user_id=:uid"), {"uid": user_id}).scalar()
        total_v = con.execute(_sqltext("SELECT COUNT(DISTINCT ticker) FROM era_stock_views WHERE user_id=:uid"), {"uid": user_id}).scalar()
        snaps   = con.execute(_sqltext("SELECT COUNT(*) FROM era_portfolio_snapshots WHERE user_id=:uid"), {"uid": user_id}).scalar()
        top_asked = con.execute(_sqltext(
            "SELECT ticker, COUNT(*) as n FROM era_conversations "
            "WHERE ticker != '' AND user_id=:uid GROUP BY ticker ORDER BY n DESC LIMIT 5"
        ), {"uid": user_id}).fetchall()
        con.close()
        return {
            "enabled": True, "profile": profile,
            "stats": {"conversations": total_q, "stocks_viewed": total_v, "snapshot_days": snaps},
            "top_asked": [{"symbol": r[0], "count": r[1]} for r in top_asked],
        }
    except Exception as e:
        return {"enabled": True, "error": str(e)}


@router.get("/api/dna/nudges")
def dna_nudges(request: Request, anon_id: str = ""):
    if not _ERA_PROFILE_ENABLED:
        return {"nudges": []}
    user_id = _resolve_user_id(request, anon_id)
    try:
        portfolio = _get_portfolio()
        if not portfolio:
            return {"nudges": []}
        nudges = get_profile(user_id).get_nudges(portfolio, "")
        return {"nudges": nudges}
    except Exception as e:
        return {"nudges": [], "error": str(e)}


@router.post("/api/dna/rebuild")
def dna_rebuild(request: Request, anon_id: str = ""):
    if not _ERA_PROFILE_ENABLED:
        return {"ok": False}
    user_id = _resolve_user_id(request, anon_id)
    try:
        traits = get_profile(user_id).rebuild_profile()
        return {"ok": True, "traits_updated": len(traits)}
    except Exception as e:
        return {"ok": False, "error": str(e)}


class DnaViewRequest(BaseModel):
    ticker:  str = ""
    price:   Optional[float] = None
    anon_id: str = ""


@router.post("/api/dna/view")
def dna_log_view(req: DnaViewRequest, request: Request):
    if not _ERA_PROFILE_ENABLED:
        return {"ok": False}
    user_id = _resolve_user_id(request, req.anon_id)
    try:
        portfolio = _get_portfolio()
        held = any(h["symbol"] == req.ticker for h in portfolio)
        get_profile(user_id).log_stock_view(req.ticker, held=held, price=req.price)
        return {"ok": True}
    except Exception:
        return {"ok": True}
