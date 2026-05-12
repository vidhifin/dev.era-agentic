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
                recommended_date     TEXT,
                analyst_note         TEXT,
                created_at           TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)
        # Migration: add analyst_note if missing (for older DBs)
        try:
            c.execute("ALTER TABLE recommendations ADD COLUMN analyst_note TEXT")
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
    Return all recommendations enriched with live price, return %, and days held.
    """
    with _conn() as c:
        recs = [dict(r) for r in c.execute(
            "SELECT * FROM recommendations ORDER BY recommended_date DESC, created_at DESC"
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
                recommended_at_price, iv_estimate, recommended_date, analyst_note, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (rec_id, ticker, company_name, sector, req.reason, req.source or "manual",
             price, req.iv_estimate, rec_date, req.analyst_note,
             datetime.utcnow().isoformat()),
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
#  POST /api/recommendations/sync-picks
#  Run today's stock pickers and log all results to the DB (idempotent)
# ══════════════════════════════════════════════════════════════════════════════

@router.post("/api/recommendations/sync-picks")
async def sync_picks():
    """
    Runs quality_at_reasonable_price, momentum_compounders, yesterday_dip_candidates
    and logs each result to the recommendations DB.
    Idempotent — won't create duplicates for today's date.
    """
    import sys, os
    # Make sure alerts/ dir is on path
    _alerts_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "alerts")
    if _alerts_dir not in sys.path:
        sys.path.insert(0, _alerts_dir)

    try:
        import yaml
        _cfg_path = os.path.join(_alerts_dir, "config.yaml")
        with open(_cfg_path) as f:
            cfg = yaml.safe_load(f)
        mb = cfg.get("morning_brief", {})

        from stock_picker import (
            quality_at_reasonable_price,
            momentum_compounders,
            yesterday_dip_candidates,
        )

        logged = {"qarp": 0, "momentum": 0, "dips": 0, "errors": []}

        # QARP
        try:
            qarp = quality_at_reasonable_price(mb.get("quality_ideas", {}).get("criteria", {}))
            for s in qarp:
                sym = s.get("symbol", "")
                if not sym: continue
                reason = (
                    f"QARP pick — Quality at Reasonable Price. "
                    f"Sector: {s.get('sector','?')}, P/E: {s.get('pe','?')}x, "
                    f"ROE: {s.get('roe','?')}%, PAT margin: {s.get('pat_margin','?')}%, "
                    f"D/E: {s.get('de_ratio','?')}x"
                )
                log_recommendation(
                    ticker=sym, company_name=s.get("company_name",""),
                    reason=reason, price=s.get("price"),
                    source="morning_brief", sector=s.get("sector",""),
                )
                logged["qarp"] += 1
        except Exception as e:
            logged["errors"].append(f"QARP: {e}")

        # Momentum
        try:
            momentum = momentum_compounders(mb.get("momentum_ideas", {}).get("criteria", {}))
            for s in momentum:
                sym = s.get("symbol", "")
                if not sym: continue
                reason = (
                    f"Momentum compounder — consistent growth & strong balance sheet. "
                    f"EPS growth: {s.get('eps_growth','?')}%, "
                    f"Rev growth: {s.get('rev_growth','?')}%, ROE: {s.get('roe','?')}%"
                )
                log_recommendation(
                    ticker=sym, company_name=s.get("company_name",""),
                    reason=reason, price=s.get("price"),
                    source="morning_brief", sector=s.get("sector",""),
                )
                logged["momentum"] += 1
        except Exception as e:
            logged["errors"].append(f"Momentum: {e}")

        # Dips
        try:
            dips = yesterday_dip_candidates(mb.get("yesterday_dips", {}))
            for s in dips:
                sym = s.get("symbol", "")
                if not sym: continue
                reason = (
                    f"Yesterday's dip opportunity — quality stock pulled back. "
                    f"Day change: {s.get('day_change_pct','?')}%, "
                    f"P/E: {s.get('pe','?')}x, ROE: {s.get('roe','?')}%"
                )
                log_recommendation(
                    ticker=sym, company_name=s.get("company_name",""),
                    reason=reason, price=s.get("price"),
                    source="morning_brief", sector=s.get("sector",""),
                )
                logged["dips"] += 1
        except Exception as e:
            logged["errors"].append(f"Dips: {e}")

        total = logged["qarp"] + logged["momentum"] + logged["dips"]
        print(f"[sync-picks] Logged {total} picks (QARP:{logged['qarp']} MOM:{logged['momentum']} DIPS:{logged['dips']})", flush=True)
        return {"ok": True, "logged": logged, "total": total}

    except Exception as e:
        return JSONResponse(status_code=500, content={"error": str(e)})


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
    sector: str = "",
) -> str:
    """
    Idempotent: won't add a duplicate if ticker was already recommended today.
    Returns the rec_id (new or existing).
    """
    ticker = ticker.upper().strip()
    today  = date.today().isoformat()

    with _conn() as c:
        existing = c.execute(
            "SELECT id FROM recommendations WHERE ticker = ? AND recommended_date = ?",
            [ticker, today]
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
                recommended_at_price, iv_estimate, recommended_date, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (rec_id, ticker, company_name, sector, reason, source,
             price, iv_estimate, today, datetime.utcnow().isoformat()),
        )
        c.commit()
        return rec_id
