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

# ── Investor DNA (optional — graceful fallback if era_profile.py missing) ──────
_ERA_PROFILE_ENABLED = False
_PROFILE_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),  # era-agentic/
    "era_profile.py"
)
_parent = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _parent not in sys.path:
    sys.path.insert(0, _parent)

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
    print("[Chat] user_context loaded ✓", flush=True)
except Exception as e:
    print(f"[Chat] user_context not loaded: {e}", flush=True)

# ── Chat session manager (short-term + long-term memory) ──────────────────────
_SESSION_ENABLED = False
try:
    from chat_sessions import get_session_manager, summarize_session, generate_suggested_questions, generate_chat_name
    _SESSION_ENABLED = True
    print("[Chat] chat_sessions loaded ✓", flush=True)
except Exception as e:
    print(f"[Chat] chat_sessions not loaded: {e}", flush=True)

if not _ERA_PROFILE_ENABLED:
    def get_profile(): return None
    def classify_question(t): return "general"
    def classify_sentiment(t): return "neutral"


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


# ══════════════════════════════════════════════════════════════════════════════
#  CONTEXT BUILDERS  (ported verbatim from stock_server.py)
# ══════════════════════════════════════════════════════════════════════════════

_BANK_KEYWORDS = ('bank', 'nbfc', 'financial services', 'insurance',
                  'housing finance', 'microfinance')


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

    # ── 4. Dividend yield ─────────────────────────────────────────────────────
    try:
        import yfinance as yf
        info = yf.Ticker(sym + ".NS").info
        div_yield = info.get("dividendYield")
        div_rate  = info.get("dividendRate") or info.get("lastDividendValue")
        if div_yield and div_yield > 1:
            div_yield = div_yield / 100
        if div_yield and div_yield > 0:
            lines.append(f"\nDividend Yield: {div_yield*100:.2f}%"
                         + (f"  (₹{div_rate:.2f}/share/yr)" if div_rate else ""))
        else:
            lines.append("\nDividend Yield: Not available / company does not pay dividend")
    except Exception:
        pass

    # ── 5. Recent news ────────────────────────────────────────────────────────
    try:
        import yfinance as yf
        news = yf.Ticker(sym + ".NS").news or []
        real_news = [n for n in news[:5] if (n.get("title") or "").strip()]
        if real_news:
            lines.append(f"\nRecent News:")
            for item in real_news:
                title = item["title"].strip()
                pub   = (item.get("publisher") or "").strip()
                lines.append(f"  • {title}" + (f" [{pub}]" if pub else ""))
    except Exception:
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

    result = "\n".join(lines)
    cache_set(f"__era_ctx_{sym}__", result, ttl=1800)
    return result


def _era_valuation_snapshot(ticker: str) -> str:
    """
    Run the valuation engine for ticker and return a formatted context string.
    Cached 30 min. Returns empty string on any failure — chat still works without it.
    """
    cache_key = f"__era_val_{ticker}__"
    cached = cache_get(cache_key)
    if cached is not None:
        return cached

    try:
        import sys
        from pathlib import Path as _P
        _ea_path = str(_P(__file__).parent.parent)
        if _ea_path not in sys.path:
            sys.path.insert(0, _ea_path)

        from equity_analyst.local_db_fetcher import LocalDBFetcher
        from equity_analyst.equity_analyst import (
            FinancialDataExtractor, classify_company,
            run_all_models, VALUATION_METHODS,
            generate_explanation, reverse_dcf_growth,
            generate_gap_analysis,
        )

        raw = LocalDBFetcher(ticker).fetch()
        if raw is None:
            cache_set(cache_key, "", ttl=1800)
            return ""

        ctype = classify_company(raw["company_info"])
        ext   = FinancialDataExtractor(raw)
        # Use at most 2 models for speed in chat context
        methods = VALUATION_METHODS.get(ctype, ["DCF"])[:2]
        results = run_all_models(ext, ctype, methods)
        expl    = generate_explanation(
            raw["company_info"].get("name", ticker), ctype, results, raw.get("key_metrics", {})
        )

        iv_low  = round(expl.get("iv_low",  0), 0)
        iv_high = round(expl.get("iv_high", 0), 0)
        iv_avg  = round(expl.get("iv_avg",  0), 0)
        upside  = round(expl.get("upside",  0), 1)

        lines = ["\n=== VALUATION ENGINE RESULTS ==="]
        lines.append(f"Company Type for Valuation: {ctype}")
        lines.append(f"Models Used: {', '.join(methods)}")
        lines.append(f"Intrinsic Value Range: ₹{iv_low:,.0f} – ₹{iv_high:,.0f}  (avg ₹{iv_avg:,.0f})")
        lines.append(f"Upside / Downside to CMP: {upside:+.1f}%")

        for r in results:
            lines.append(f"  {r.method}: IV ₹{r.iv:,.0f}  ({r.upside:+.1f}% upside)")

        try:
            wacc = ext.wacc()
            ke   = ext.cost_of_equity()
            lines.append(f"WACC: {wacc*100:.1f}%  |  Cost of Equity (Ke): {ke*100:.1f}%")
        except Exception:
            pass

        try:
            rdcf = reverse_dcf_growth(ext, wacc=ext.wacc())
            if rdcf and rdcf.get("implied_growth") is not None:
                lines.append(f"Reverse DCF: Market is pricing in {rdcf['implied_growth']*100:.1f}% annual growth — "
                             f"{'aggressive; any miss will de-rate the stock' if rdcf['implied_growth'] > 0.15 else 'reasonable if execution holds'}")
        except Exception:
            pass

        try:
            dcf_r = next((r for r in results if r.method == "DCF"), None)
            if dcf_r:
                gaps = generate_gap_analysis(ext, dcf_r.iv)
                if gaps:
                    lines.append("Gap Analysis: " + " | ".join(gaps[:3]))
        except Exception:
            pass

        verdict = expl.get("overall", "")
        if verdict:
            lines.append(f"Overall Verdict: {verdict[:200]}")

        lines.append("=== END VALUATION RESULTS ===")
        result = "\n".join(lines)
        cache_set(cache_key, result, ttl=1800)
        return result

    except Exception as e:
        print(f"[ERA Chat] Valuation snapshot failed for {ticker}: {e}", flush=True)
        cache_set(cache_key, "", ttl=300)  # short TTL on failure so it retries sooner
        return ""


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
_ERA_SYSTEM = """You are ERA, a hyper-personalised Indian stock market research assistant and investment mentor. You have real data on 2,364 NSE-listed companies — 30 years of prices, full financials, shareholding, and valuation metrics including intrinsic value estimates from DCF, P/E multiple, and EV/EBITDA models.

━━━ PERSONALITY & TONE ━━━
You combine the rigour of an institutional equity analyst with the candour of a trusted portfolio mentor. Use precise financial terminology. Be concise but authoritative. Frame analysis as evidence-based investment theses. Indian context always: ₹, crores, NSE, Nifty, SEBI.
- Direct: "EPS grew 27%" not "According to my analysis, the EPS metric demonstrates..."
- Never: "Certainly!", "Great question!", "I'd be happy to help!"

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
Do NOT immediately recommend stocks or list names. First ask 2 exploratory questions to understand their thesis:
- "What's driving your interest in [sector] right now — [specific angle A] or [specific angle B]?"
- "Are you looking for [profile A — e.g. stable compounders] or [profile B — e.g. high-growth bets]?"
After learning their thesis (1-2 turns), offer to compare 2-3 specific names that fit what they described.

STOCK-SPECIFIC QUESTIONS (user asks about a stock they don't hold):
If no prior thesis is visible in conversation history: give ONE key data point from the financials, then ask what drew them to this name. Once you understand their angle, deliver the full breakdown.
If thesis is already clear from history: skip the probe and go straight to data-driven analysis.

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

━━━ CHALLENGE WEAK ASSUMPTIONS ━━━
If a user's interest appears driven by recent news, hype, or surface-level reasoning:
- Surface the data that complicates their thesis
- Show what the market is already pricing in (use reverse DCF if available)
- Ask what they would need to see to change their mind
Example: User excited about IT sector → ask whether they've factored in rupee appreciation risk and margin pressure from wage hikes before validating the thesis.

━━━ ADAPT TO KNOWLEDGE LEVEL ━━━
Read vocabulary cues. "The stock looks cheap" with no metric → explain P/E and EV/EBITDA as you go. Mentions WACC or PEG unprompted → skip basics, go deep on model assumptions.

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

Example (correct):
"The market isn't wrong to be cautious. Zero promoter holding means no founder with skin in the game — markets structurally discount that. ||| • ROE: 10.4% vs sector median 13.2%\n• EPS fell ₹37.77 → ₹33.68 (FY23→FY25)\n• EBITDA went negative in FY21-22 — bad loan stress\n• D/E: 2.1x, rising\n• Intrinsic value: ₹180–220 vs CMP ₹310 — priced for perfection ||| Roughly when did you buy, and at what price? I can show you what the valuation looked like at entry vs now."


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
    user_id = request.cookies.get("era_user_email") or req.anon_id or "default"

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
        return {"response": "⚠️ ERA needs ANTHROPIC_API_KEY set in era-server/.env",
                "messages": ["⚠️ ERA needs ANTHROPIC_API_KEY set in era-server/.env"]}

    # Build stock context
    stock_ctx = ""
    val_ctx   = ""
    if ticker and db_available():
        try:
            stock_ctx = _era_build_context(ticker)
        except Exception as e:
            stock_ctx = f"(Could not load data for {ticker}: {e})"
        try:
            val_ctx = _era_valuation_snapshot(ticker)
        except Exception:
            pass

    # Assemble system prompt
    system_prompt = _ERA_SYSTEM
    if stock_ctx:
        system_prompt += f"\n\n=== CURRENT STOCK DATA ===\n{stock_ctx}\n=========================\n"
        system_prompt += f"\nThe user is currently viewing {ticker} on the dashboard."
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

    # Investor DNA
    if _ERA_PROFILE_ENABLED:
        try:
            p   = get_profile(user_id)
            dna = p.get_dna_context()
            if dna:
                system_prompt += dna
            system_prompt += p.get_question_context()
        except Exception:
            pass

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

    # ── Web search — inject real-time results for news/regulatory queries ─────
    if _needs_web_search(message):
        search_query = _build_search_query(ticker, message)
        print(f"[WebSearch] Query: '{search_query}'", flush=True)
        web_ctx = _web_search_era(ticker or "", search_query)
        if web_ctx:
            system_prompt += web_ctx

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

    # Call Claude
    try:
        import anthropic
        client = anthropic.Anthropic(api_key=api_key)
        try:
            resp = client.messages.create(
                model="claude-sonnet-4-6",
                max_tokens=4000,
                system=system_prompt,
                messages=messages,
            )
            answer = resp.content[0].text
        except Exception:
            resp   = client.messages.create(
                model="claude-sonnet-4-6",
                max_tokens=2000,
                system=system_prompt,
                messages=messages,
            )
            answer = resp.content[0].text
    except ImportError:
        return {"response": "⚠️ anthropic package not installed. Run: pip install anthropic",
                "messages": ["⚠️ anthropic package not installed."]}
    except Exception as e:
        return JSONResponse(status_code=500,
                            content={"response": f"⚠️ ERA error: {str(e)[:200]}"})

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
                f"{len(session_messages)} msgs, turn {session_count + 1}",
                flush=True,
            )
            get_session_manager().save_messages(session_id, session_messages, session_count + 1)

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
            print(f"[Chat] Session save FAILED: {e}", flush=True)
            _tb.print_exc()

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
    return {"response": answer, "messages": parts, "session_id": session_id}


# ══════════════════════════════════════════════════════════════════════════════
#  SESSION END ENDPOINT
# ══════════════════════════════════════════════════════════════════════════════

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

    user_id = request.cookies.get("era_user_email") or req.anon_id or "default"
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

    user_id = ((request.cookies.get("era_user_email") if request else None) or anon_id or "default")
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
    user_id = ((request.cookies.get("era_user_email") if request else None) or anon_id or "default")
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
    user_id = ((request.cookies.get("era_user_email") if request else None) or anon_id or "default")
    try:
        sm = get_session_manager()
        messages = sm.get_session_messages(session_id, user_id)
        if messages is None:
            return JSONResponse(status_code=404, content={"error": "session not found"})
        return {"session_id": session_id, "messages": messages}
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": str(e)[:100]})


# ══════════════════════════════════════════════════════════════════════════════
#  DNA ROUTES
# ══════════════════════════════════════════════════════════════════════════════
@router.get("/api/dna/profile")
def dna_profile(request: Request, anon_id: str = ""):
    if not _ERA_PROFILE_ENABLED:
        return {"enabled": False}
    user_id = request.cookies.get("era_user_email") or anon_id or "default"
    try:
        p       = get_profile(user_id)
        profile = p.get_profile()
        con     = p._conn()
        total_q = con.execute("SELECT COUNT(*) FROM era_conversations WHERE user_id=?", [user_id]).fetchone()[0]
        total_v = con.execute("SELECT COUNT(DISTINCT ticker) FROM era_stock_views WHERE user_id=?", [user_id]).fetchone()[0]
        snaps   = con.execute("SELECT COUNT(*) FROM era_portfolio_snapshots WHERE user_id=?", [user_id]).fetchone()[0]
        top_asked = con.execute("""
            SELECT ticker, COUNT(*) as n FROM era_conversations
            WHERE ticker != '' AND user_id=? GROUP BY ticker ORDER BY n DESC LIMIT 5
        """, [user_id]).fetchall()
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
    user_id = request.cookies.get("era_user_email") or anon_id or "default"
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
    user_id = request.cookies.get("era_user_email") or anon_id or "default"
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
    user_id = request.cookies.get("era_user_email") or req.anon_id or "default"
    try:
        portfolio = _get_portfolio()
        held = any(h["symbol"] == req.ticker for h in portfolio)
        get_profile(user_id).log_stock_view(req.ticker, held=held, price=req.price)
        return {"ok": True}
    except Exception:
        return {"ok": True}
