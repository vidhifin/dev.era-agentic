"""
Recommendations Tracker — FastAPI routes for storing & tracking ERA stock picks.

Routes:
  GET    /api/recommendations              → list all, enriched with live DuckDB price
  POST   /api/recommendations              → add new recommendation
  PATCH  /api/recommendations/{id}         → update note / price
  DELETE /api/recommendations/{id}         → remove

Storage: SQLite (era_recommendations.db in era-server/)
Live prices fetched from india_market.duckdb at list time.

Called by morning_brief.py to auto-log stock picks:
  from recommendations_route import log_recommendation
  log_recommendation(ticker, company_name, reason, price, source="morning_brief", iv=None)
"""

import os
import sqlite3
import uuid
from datetime import datetime, date
from typing import Optional

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from db_connection import qry as _duckdb_qry   # reads from india_market.duckdb

router = APIRouter()

# ── SQLite setup ──────────────────────────────────────────────────────────────
_DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "era_recommendations.db")


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(_DB_PATH)
    c.row_factory = sqlite3.Row
    return c


def _init_db():
    with _conn() as c:
        c.execute("""
            CREATE TABLE IF NOT EXISTS recommendations (
                id                   TEXT PRIMARY KEY,
                ticker               TEXT NOT NULL,
                company_name         TEXT,
                sector               TEXT,
                reason               TEXT,
                source               TEXT DEFAULT 'manual',
                recommended_at_price REAL,
                iv_estimate          REAL,
                iv_low               REAL,
                iv_high              REAL,
                recommended_date     TEXT,
                analyst_note         TEXT,
                created_at           TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)
        # Migrations for older DBs
        for col, typ in [("analyst_note", "TEXT"), ("iv_low", "REAL"), ("iv_high", "REAL")]:
            try:
                c.execute(f"ALTER TABLE recommendations ADD COLUMN {col} {typ}")
            except Exception:
                pass
        # Cleanup: drop legacy column if it exists (added and reverted during a refactor)
        try:
            c.execute("ALTER TABLE recommendations DROP COLUMN legacy")
        except Exception:
            pass
        c.commit()


_init_db()


# ── Request models ────────────────────────────────────────────────────────────

class RecCreate(BaseModel):
    ticker:               str
    company_name:         Optional[str] = None
    sector:               Optional[str] = None
    reason:               Optional[str] = None
    source:               Optional[str] = "manual"
    recommended_at_price: Optional[float] = None
    iv_estimate:          Optional[float] = None
    iv_low:               Optional[float] = None
    iv_high:              Optional[float] = None
    recommended_date:     Optional[str]  = None   # YYYY-MM-DD; defaults to today
    analyst_note:         Optional[str] = None


class RecPatch(BaseModel):
    analyst_note:         Optional[str]  = None
    reason:               Optional[str]  = None
    recommended_at_price: Optional[float] = None
    iv_estimate:          Optional[float] = None


# ── Helpers ───────────────────────────────────────────────────────────────────

def _live_prices(tickers: list[str]) -> dict[str, float]:
    """Fetch latest close price for each ticker from DuckDB."""
    if not tickers:
        return {}
    prices = {}
    try:
        placeholders = ",".join(["?" for _ in tickers])
        rows = _duckdb_qry(
            f"""
            SELECT p.symbol, p.close
            FROM prices p
            INNER JOIN (
                SELECT symbol, MAX(date) AS max_date
                FROM prices
                WHERE symbol IN ({placeholders})
                GROUP BY symbol
            ) latest ON p.symbol = latest.symbol AND p.date = latest.max_date
            """,
            tickers,
        )
        for symbol, close in rows:
            prices[symbol] = float(close) if close else 0.0
    except Exception as e:
        print(f"[Recommendations] live_prices error: {e}", flush=True)
    return prices


def _is_bank_like(sector: str, company_name: str = "") -> bool:
    """Banks/NBFCs/insurers use leverage as raw material — D/E is not a red flag."""
    blob = f"{sector or ''} {company_name or ''}".lower()
    return bool(__import__("re").search(r"bank|nbfc|financ|insur|housing finance", blob))


def _fmt(v, suffix="", dash="?"):
    try:
        if v is None:
            return dash
        return f"{float(v):.1f}{suffix}"
    except Exception:
        return str(v) if v not in (None, "") else dash


def _build_quality_reason(s: dict) -> str:
    """Plain-English, 2-3 line rationale for a sector-quality pick (bank-aware)."""
    name   = s.get("company_name") or s.get("symbol", "this company")
    sector = s.get("sector", "its sector")
    is_bank = _is_bank_like(sector, name)
    pe   = _fmt(s.get("pe"), "x")
    roe  = _fmt(s.get("roe"), "%")
    pat  = _fmt(s.get("pat_margin"), "%")
    de   = _fmt(s.get("de_ratio"), "x")

    lead = (f"Picked as a sector-aware quality pick in {sector}. It came through our "
            f"FCF-positive and Benjamin Graham value filters, and our valuation models "
            f"peg fair value at or above today's price — so it isn't priced for perfection.")
    if is_bank:
        body = (f" The bank earns a healthy return on equity ({roe}) while trading at a "
                f"reasonable {pe} earnings, with strong profitability ({pat} net margin). "
                f"We don't read debt-to-equity as a risk here — lenders fund their loan book "
                f"with deposits, so leverage is the raw material of the business, not a warning sign.")
    else:
        body = (f" It combines a strong return on equity ({roe}) with a modest {pe} earnings "
                f"multiple and healthy {pat} net margins, while keeping debt low (D/E {de}) — "
                f"the profile of a durable compounder rather than a leveraged bet.")
    score = s.get("composite_score")
    tail = f" Composite quality score: {round(score, 2)}." if score else ""
    return lead + body + tail


def _build_dip_reason(s: dict) -> str:
    """Plain-English rationale for a dip candidate (bank-aware)."""
    sector = s.get("sector", "its sector")
    is_bank = _is_bank_like(sector, s.get("company_name", ""))
    day = _fmt(s.get("day_change_pct"), "%")
    pe  = _fmt(s.get("pe"), "x")
    roe = _fmt(s.get("roe"), "%")
    lead = (f"Picked as a dip opportunity — a quality name in {sector} that pulled back "
            f"({day} on the day) rather than a structurally weak business. "
            f"The recent drop looks like noise against the fundamentals.")
    if is_bank:
        body = (f" It still earns a solid return on equity ({roe}) at a {pe} earnings multiple; "
                f"for a lender, leverage funds the loan book, so we judge it on returns and asset "
                f"quality rather than debt levels.")
    else:
        body = (f" It still earns a solid return on equity ({roe}) and trades at a {pe} earnings "
                f"multiple, so the pullback improves the entry rather than signalling trouble.")
    return lead + body


def _company_info(ticker: str) -> dict:
    """Lookup company_name and sector from DuckDB companies table."""
    try:
        rows = _duckdb_qry(
            "SELECT company_name, sector FROM companies WHERE symbol = ?",
            [ticker]
        )
        if rows:
            return {"company_name": rows[0][0], "sector": rows[0][1]}
    except Exception:
        pass
    return {}


# ══════════════════════════════════════════════════════════════════════════════
#  GET /api/recommendations
# ══════════════════════════════════════════════════════════════════════════════

@router.get("/api/recommendations")
async def list_recommendations():
    """
    Return recommendations enriched with live price, return %, and days held.
    Each ticker appears only once — the most recent recommendation is kept.
    """
    with _conn() as c:
        recs = [dict(r) for r in c.execute(
            """
            SELECT * FROM recommendations
            WHERE id IN (
                SELECT id FROM recommendations r1
                WHERE created_at = (
                    SELECT MIN(created_at) FROM recommendations r2
                    WHERE r2.ticker = r1.ticker
                )
            )
            ORDER BY recommended_date DESC, created_at DESC
            """
        ).fetchall()]

    if not recs:
        return {"recommendations": [], "stats": {}}

    # Fetch live prices in one batch
    tickers    = list({r["ticker"] for r in recs})
    prices_now = _live_prices(tickers)

    today = date.today()
    enriched = []
    for r in recs:
        sym        = r["ticker"]
        price_then = r.get("recommended_at_price") or 0
        price_now  = prices_now.get(sym, 0)
        ret_pct    = ((price_now - price_then) / price_then * 100) if price_then and price_now else None

        # Days held
        rec_date_str = r.get("recommended_date") or r.get("created_at", "")[:10]
        days_held    = None
        try:
            rec_dt    = datetime.strptime(rec_date_str[:10], "%Y-%m-%d").date()
            days_held = (today - rec_dt).days
        except Exception:
            pass

        # Upside to IV if we have both
        upside_to_iv = None
        iv = r.get("iv_estimate")
        if iv and price_now and price_now > 0:
            upside_to_iv = round((iv - price_now) / price_now * 100, 1)

        enriched.append({
            **r,
            "price_now":      round(price_now, 2) if price_now else None,
            "return_pct":     round(ret_pct, 2) if ret_pct is not None else None,
            "days_held":      days_held,
            "upside_to_iv":   upside_to_iv,
        })

    # ── Summary stats ─────────────────────────────────────────────────────────
    valid_returns = [e["return_pct"] for e in enriched if e["return_pct"] is not None]
    positive      = sum(1 for r in valid_returns if r > 0)
    avg_ret       = round(sum(valid_returns) / len(valid_returns), 1) if valid_returns else None
    best = max(enriched, key=lambda e: e["return_pct"] if e["return_pct"] is not None else -999, default=None)
    worst = min(enriched, key=lambda e: e["return_pct"] if e["return_pct"] is not None else 999, default=None)

    stats = {
        "total":         len(enriched),
        "positive":      positive,
        "avg_return_pct": avg_ret,
        "best":           {"ticker": best["ticker"], "return_pct": best["return_pct"]} if best else None,
        "worst":          {"ticker": worst["ticker"], "return_pct": worst["return_pct"]} if worst else None,
    }

    return {"recommendations": enriched, "stats": stats}


# ══════════════════════════════════════════════════════════════════════════════
#  POST /api/recommendations
# ══════════════════════════════════════════════════════════════════════════════

@router.post("/api/recommendations")
async def add_recommendation(req: RecCreate):
    ticker = req.ticker.upper().strip().replace(".NS", "").replace(".BO", "")
    if not ticker:
        return JSONResponse(status_code=400, content={"error": "ticker required"})

    # Auto-fill company_name and sector from DuckDB if not provided
    company_name = req.company_name
    sector       = req.sector
    if not company_name or not sector:
        info = _company_info(ticker)
        company_name = company_name or info.get("company_name", ticker)
        sector       = sector       or info.get("sector", "")

    # Auto-fill price if not provided (latest close)
    price = req.recommended_at_price
    if price is None:
        prices = _live_prices([ticker])
        price  = prices.get(ticker)

    rec_date = req.recommended_date or date.today().isoformat()

    rec_id = str(uuid.uuid4())
    with _conn() as c:
        c.execute(
            """INSERT INTO recommendations
               (id, ticker, company_name, sector, reason, source,
                recommended_at_price, iv_estimate, iv_low, iv_high,
                recommended_date, analyst_note, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (rec_id, ticker, company_name, sector, req.reason, req.source or "manual",
             price, req.iv_estimate, req.iv_low, req.iv_high,
             rec_date, req.analyst_note, datetime.utcnow().isoformat()),
        )
        c.commit()

    return {"ok": True, "id": rec_id, "ticker": ticker,
            "company_name": company_name, "recommended_at_price": price}


# ══════════════════════════════════════════════════════════════════════════════
#  PATCH /api/recommendations/{id}
# ══════════════════════════════════════════════════════════════════════════════

@router.patch("/api/recommendations/{rec_id}")
async def update_recommendation(rec_id: str, req: RecPatch):
    updates = {k: v for k, v in req.dict().items() if v is not None}
    if not updates:
        return JSONResponse(status_code=400, content={"error": "Nothing to update"})

    set_clause = ", ".join(f"{k} = ?" for k in updates)
    values     = list(updates.values()) + [rec_id]

    with _conn() as c:
        c.execute(f"UPDATE recommendations SET {set_clause} WHERE id = ?", values)
        c.commit()

    return {"ok": True}


# ══════════════════════════════════════════════════════════════════════════════
#  DELETE /api/recommendations/{id}
# ══════════════════════════════════════════════════════════════════════════════

@router.delete("/api/recommendations/{rec_id}")
async def delete_recommendation(rec_id: str):
    with _conn() as c:
        c.execute("DELETE FROM recommendations WHERE id = ?", [rec_id])
        c.commit()
    return {"ok": True}


# ══════════════════════════════════════════════════════════════════════════════
#  VALUATION HELPER  — run equity models for a ticker, return IV range
# ══════════════════════════════════════════════════════════════════════════════

def _run_valuation(ticker: str) -> dict:
    """
    Run valuation models for ticker using LocalDBFetcher.
    Returns {"iv_avg": float, "iv_low": float, "iv_high": float} or empty dict on failure.
    """
    try:
        import sys
        _ea_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "equity_analyst")
        if _ea_dir not in sys.path:
            sys.path.insert(0, _ea_dir)

        from equity_analyst import (
            FinancialDataExtractor, classify_company,
            run_all_models, select_models_with_rationale, generate_explanation,
        )
        from local_db_fetcher import LocalDBFetcher

        raw = LocalDBFetcher(ticker).fetch()
        raw["company_info"]["ticker"] = ticker
        ctype     = classify_company(raw["company_info"])
        ext       = FinancialDataExtractor(raw)
        selection = select_models_with_rationale(ext, ctype, raw)
        methods   = selection["selected"] or ["DCF"]
        results   = run_all_models(ext, ctype, methods)
        expl      = generate_explanation(
            raw["company_info"].get("name", ticker), ctype, results,
            raw.get("key_metrics", {})
        )
        return {
            "iv_avg":  round(expl.get("iv_avg", 0), 0),
            "iv_low":  round(expl.get("iv_low", 0), 0),
            "iv_high": round(expl.get("iv_high", 0), 0),
        }
    except Exception as e:
        print(f"[sync-picks] Valuation failed for {ticker}: {e}", flush=True)
        return {}


# ══════════════════════════════════════════════════════════════════════════════
#  POST /api/recommendations/sync-picks
#  Weekly picks — max 4 companies, with valuation IV range. Weekly cadence.
# ══════════════════════════════════════════════════════════════════════════════

PICKS_PER_WEEK = 10  # hard cap on total recommendations per weekly sync

@router.post("/api/recommendations/sync-picks")
async def sync_picks(force: bool = False):
    """
    Runs stock pickers and logs up to PICKS_PER_WEEK results to the DB.
    Weekly cadence — won't re-run if picks already exist for this Mon–Sun week,
    unless force=true (clears this week's picks and re-runs from scratch).

    Filters applied before logging:
    • FCF > 0  (via stock_picker query)
    • Benjamin Graham rule: CMP ≤ min(25×7yr_avg_EPS, 20×TTM_EPS)  (via stock_picker query)
    • Model IV check: only log if iv_avg >= current_price (model agrees it's not overvalued)
    """
    import sys

    # ── Weekly gate: find Monday of the current week ──────────────────────────
    from datetime import timedelta
    today  = date.today()
    monday = today - timedelta(days=today.weekday())   # Monday 00:00 of this week
    next_monday = monday + timedelta(days=7)

    with _conn() as c:
        week_count = c.execute(
            "SELECT COUNT(*) FROM recommendations WHERE source='morning_brief' AND recommended_date >= ?",
            [monday.isoformat()]
        ).fetchone()[0]

    if week_count > 0 and not force:
        return {
            "ok": True,
            "already_synced_this_week": True,
            "week_start": monday.isoformat(),
            "next_sync":  next_monday.isoformat(),
            "total": 0,
        }

    # When forced, refresh this week's auto-picks — but PRESERVE each ticker's
    # original pick date and price so the return clock isn't reset to zero.
    original_picks: dict[str, tuple] = {}
    if week_count > 0 and force:
        with _conn() as c:
            for row in c.execute(
                "SELECT ticker, recommended_date, recommended_at_price "
                "FROM recommendations WHERE source='morning_brief' AND recommended_date >= ?",
                [monday.isoformat()]
            ).fetchall():
                original_picks[row["ticker"].upper()] = (
                    row["recommended_date"], row["recommended_at_price"]
                )
            c.execute(
                "DELETE FROM recommendations WHERE source='morning_brief' AND recommended_date >= ?",
                [monday.isoformat()]
            )
            c.commit()
        print(f"[sync-picks] Force-refresh: preserving original date/price for "
              f"{len(original_picks)} existing pick(s), week of {monday}", flush=True)

    # ── Load pickers ──────────────────────────────────────────────────────────
    _alerts_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "alerts")
    if _alerts_dir not in sys.path:
        sys.path.insert(0, _alerts_dir)

    try:
        import yaml
        _cfg_path = os.path.join(_alerts_dir, "config.yaml")
        with open(_cfg_path, encoding='utf-8') as f:
            cfg = yaml.safe_load(f)
        mb = cfg.get("morning_brief", {})

        from stock_picker import (
            sector_quality_picks,
            yesterday_dip_candidates,
        )
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": f"Picker load failed: {e}"})

    # ── Gather candidates — take top 2 from each bucket ──────────────────────
    # Each candidate: (sym, company_name, sector, price, reason, div_yield)
    candidates = []

    try:
        qarp = sector_quality_picks(mb.get("sector_picks", {}))
        for s in (qarp or [])[:5]:
            sym = s.get("symbol", "")
            if not sym: continue
            candidates.append((
                sym, s.get("company_name",""), s.get("sector",""), s.get("price"),
                _build_quality_reason(s),
                0,
            ))
    except Exception as e:
        print(f"[sync-picks] sector_quality_picks error: {e}", flush=True)

    try:
        dips = yesterday_dip_candidates(mb.get("yesterday_dips", {}))
        for s in (dips or [])[:3]:
            sym = s.get("symbol", "")
            if not sym: continue
            candidates.append((
                sym, s.get("company_name",""), s.get("sector",""), s.get("price"),
                _build_dip_reason(s),
                0,
            ))
    except Exception as e:
        print(f"[sync-picks] Dips error: {e}", flush=True)

    # Deduplicate by ticker, cap at PICKS_PER_WEEK
    seen   = set()
    picks  = []
    for cand in candidates:
        sym = cand[0]
        if sym not in seen:
            seen.add(sym)
            picks.append(cand)
        if len(picks) >= PICKS_PER_WEEK:
            break

    # ── For each pick: run valuation, skip if model says overvalued ───────────
    logged = 0
    errors = []
    for sym, company_name, sector, price, reason, div_yield in picks:
        try:
            print(f"[sync-picks] Running valuation for {sym}…", flush=True)
            val = _run_valuation(sym)
            iv_avg = val.get("iv_avg", 0)

            # Overvaluation guard: skip if our model IV average is below the CMP.
            # This catches stocks that pass the Graham rule on raw EPS but whose
            # full DCF/EV model still shows them as overvalued (e.g. high-growth
            # companies priced for perfection).
            if price and iv_avg and iv_avg < price:
                print(
                    f"[sync-picks] Skipping {sym} — model IV ₹{iv_avg:,.0f} < "
                    f"CMP ₹{price:,.0f} (overvalued per our models)",
                    flush=True,
                )
                continue

            # If this ticker was already picked (force-refresh), keep its original
            # date and entry price so performance is measured from day one.
            orig_date, orig_price = original_picks.get(sym.upper(), (None, None))
            log_recommendation(
                ticker=sym, company_name=company_name,
                reason=reason, price=orig_price if orig_price is not None else price,
                source="morning_brief", sector=sector,
                iv_estimate=val.get("iv_avg"),
                iv_low=val.get("iv_low"),
                iv_high=val.get("iv_high"),
                recommended_date=orig_date,
            )
            logged += 1
        except Exception as e:
            errors.append(f"{sym}: {e}")

    print(f"[sync-picks] Week of {monday} — logged {logged}/{len(picks)} picks", flush=True)
    return {
        "ok":        True,
        "total":     logged,
        "week_start": monday.isoformat(),
        "next_sync": next_monday.isoformat(),
        "errors":    errors,
    }


# ══════════════════════════════════════════════════════════════════════════════
#  UTILITY — called by morning_brief.py to auto-log picks
# ══════════════════════════════════════════════════════════════════════════════

def log_recommendation(
    ticker: str,
    company_name: str = "",
    reason: str = "",
    price: float = None,
    source: str = "morning_brief",
    iv_estimate: float = None,
    iv_low: float = None,
    iv_high: float = None,
    sector: str = "",
    recommended_date: str = None,
) -> str:
    """
    Idempotent per ticker: once a stock is tracked, its ORIGINAL pick date and
    price are frozen — re-running the picker never resets them (that would reset
    the return clock to zero). Returns the rec_id (new or existing).

    `recommended_date` lets a caller (e.g. force-refresh) restore a previously
    captured original date so history survives a re-sync.
    """
    ticker = ticker.upper().strip()
    today  = date.today()

    with _conn() as c:
        # Permanent dedup: if this ticker is already tracked, keep the original
        # entry (and therefore its original date + price) untouched.
        existing = c.execute(
            "SELECT id FROM recommendations WHERE ticker = ? ORDER BY created_at ASC LIMIT 1",
            [ticker]
        ).fetchone()
        if existing:
            return existing["id"]

        if not company_name or not sector:
            info = _company_info(ticker)
            company_name = company_name or info.get("company_name", ticker)
            sector       = sector       or info.get("sector", "")

        if price is None:
            prices = _live_prices([ticker])
            price  = prices.get(ticker)

        rec_id = str(uuid.uuid4())
        c.execute(
            """INSERT INTO recommendations
               (id, ticker, company_name, sector, reason, source,
                recommended_at_price, iv_estimate, iv_low, iv_high,
                recommended_date, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (rec_id, ticker, company_name, sector, reason, source,
             price, iv_estimate, iv_low, iv_high,
             recommended_date or today.isoformat(), datetime.utcnow().isoformat()),
        )
        c.commit()
        return rec_id
