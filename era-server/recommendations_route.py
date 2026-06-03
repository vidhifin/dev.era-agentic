"""
Recommendations Tracker - FastAPI routes for storing & tracking ERA stock picks.

Routes:
  GET    /api/recommendations              -> list all, enriched with live DuckDB price
  POST   /api/recommendations              -> add new recommendation
  PATCH  /api/recommendations/{id}         -> update note / price
  DELETE /api/recommendations/{id}         -> remove
  POST   /api/recommendations/sync-picks   -> run weekly pick engine (Pipeline 2)

Storage: SQLite (era_recommendations.db in era-server/)
Live prices fetched from india_market.duckdb at list time.
"""

import os
import sqlite3
import uuid
from datetime import datetime, date
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from db_connection import qry as _duckdb_qry   # reads from india_market.duckdb

router = APIRouter()

# -- SQLite setup --------------------------------------------------------------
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
        for col, typ in [
            ("analyst_note", "TEXT"),
            ("iv_low",       "REAL"),
            ("iv_high",      "REAL"),
            ("user_id",      "TEXT"),   # added: per-user recommendation tracking
        ]:
            try:
                c.execute(f"ALTER TABLE recommendations ADD COLUMN {col} {typ}")
            except Exception:
                pass
        c.commit()


_init_db()


# -- Helpers -------------------------------------------------------------------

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


# ==============================================================================
#  GET /api/recommendations
# ==============================================================================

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
        return {"recommendations": []}

    tickers    = list({r["ticker"] for r in recs})
    prices_now = _live_prices(tickers)

    today    = date.today()
    enriched = []
    for r in recs:
        sym        = r["ticker"]
        price_then = r.get("recommended_at_price") or 0
        price_now  = prices_now.get(sym, 0)
        ret_pct    = ((price_now - price_then) / price_then * 100) if price_then and price_now else None

        rec_date_str = r.get("recommended_date") or r.get("created_at", "")[:10]
        days_held    = None
        try:
            rec_dt    = datetime.strptime(rec_date_str[:10], "%Y-%m-%d").date()
            days_held = (today - rec_dt).days
        except Exception:
            pass

        upside_to_iv = None
        iv = r.get("iv_estimate")
        if iv and price_now and price_now > 0:
            upside_to_iv = round((iv - price_now) / price_now * 100, 1)

        enriched.append({
            **r,
            "price_now":    round(price_now, 2) if price_now else None,
            "return_pct":   round(ret_pct, 2) if ret_pct is not None else None,
            "days_held":    days_held,
            "upside_to_iv": upside_to_iv,
        })

    return {"recommendations": enriched}


# ==============================================================================
#  DELETE /api/recommendations/{id}
# ==============================================================================

@router.delete("/api/recommendations/{rec_id}")
async def delete_recommendation(rec_id: str):
    with _conn() as c:
        c.execute("DELETE FROM recommendations WHERE id = ?", [rec_id])
        c.commit()
    return {"ok": True}


# ==============================================================================
#  VALUATION HELPER  - run equity models for a ticker, return IV range
# ==============================================================================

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


# ==============================================================================
#  POST /api/recommendations/sync-picks
#  Weekly picks - max 4 companies, with valuation IV range. Weekly cadence.
# ==============================================================================

PICKS_PER_WEEK = 4   # hard cap on total recommendations per weekly sync


def _gather_candidates(mb: dict, sector_fn, dips_fn,
                       symbol_filter: list | None = None) -> list[tuple]:
    """
    Run sector-aware scoring + dip candidates, return a flat candidate list.

    Each candidate is a tuple:
        (symbol, company_name, sector, price, reason_str, div_yield)

    sector_fn replaces the old QARP + Momentum pair.
    symbol_filter: when provided, screeners only consider those tickers.
    """
    candidates = []

    # Sector-aware 5-pillar picks (replaces QARP + Momentum)
    try:
        from stock_picker import _reason as _build_reason
        picks = sector_fn(
            mb.get("sector_picks", {}),
            symbol_filter=symbol_filter,
        )
        for s in (picks or []):
            sym = s.get("symbol", "")
            if not sym:
                continue
            candidates.append((
                sym,
                s.get("company_name", ""),
                s.get("sector", ""),
                s.get("price"),
                _build_reason(s),
                s.get("div_yield") or 0,
            ))
    except Exception as e:
        print(f"[sync-picks] Sector picks error (filter={bool(symbol_filter)}): {e}", flush=True)

    # Dip candidates (unchanged)
    try:
        dips = dips_fn(
            mb.get("yesterday_dips", {}),
            symbol_filter=symbol_filter,
        )
        for s in (dips or [])[:1]:
            sym = s.get("symbol", "")
            if not sym:
                continue
            candidates.append((
                sym, s.get("company_name", ""), s.get("sector", ""), s.get("price"),
                (f"Dip opportunity - quality stock pulled back. "
                 f"Day change: {s.get('day_change_pct', '?')}%, "
                 f"P/E: {s.get('pe', '?')}x, ROE: {s.get('roe', '?')}%"),
                0,
            ))
    except Exception as e:
        print(f"[sync-picks] Dips error (filter={bool(symbol_filter)}): {e}", flush=True)

    return candidates


def _execute_weekly_picks(user_id: str, force: bool = False) -> dict:
    """
    Core weekly pick engine — shared by the sync-picks API route and
    run_weekly_picks.py. Neither duplicates this logic.

    Steps:
      1. Weekly gate: skip if already ran this Mon–Sun cycle (unless force=True)
      2. Layer 0: build user-behavior candidate universe (user_signals.py)
      3. Gather: sector-aware scoring (Pass 1: user filter, Pass 2: global fallback)
      4. Valuation gate: skip any stock where Model IV < CMP
      5. Log up to PICKS_PER_WEEK results to era_recommendations.db

    Returns a result dict (always safe to return — never raises).
    """
    import sys
    from datetime import timedelta

    today       = date.today()
    monday      = today - timedelta(days=today.weekday())
    next_monday = monday + timedelta(days=7)

    # -- Weekly gate -----------------------------------------------------------
    with _conn() as c:
        week_count = c.execute(
            "SELECT COUNT(*) FROM recommendations "
            "WHERE source='morning_brief' AND recommended_date >= ?",
            [monday.isoformat()],
        ).fetchone()[0]

    if week_count > 0 and not force:
        return {
            "ok": True,
            "already_synced_this_week": True,
            "week_start":  monday.isoformat(),
            "next_sync":   next_monday.isoformat(),
            "total": 0,
        }

    if week_count > 0 and force:
        with _conn() as c:
            c.execute(
                "DELETE FROM recommendations "
                "WHERE source='morning_brief' AND recommended_date >= ?",
                [monday.isoformat()],
            )
            c.commit()
        print(f"[weekly-picks] Force-cleared {week_count} pick(s) for week of {monday}", flush=True)

    # -- Load pickers ----------------------------------------------------------
    _alerts_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "alerts")
    if _alerts_dir not in sys.path:
        sys.path.insert(0, _alerts_dir)

    try:
        import yaml
        _cfg_path = os.path.join(_alerts_dir, "config.yaml")
        with open(_cfg_path, encoding="utf-8") as f:
            cfg = yaml.safe_load(f)
        mb = cfg.get("morning_brief", {})

        from stock_picker import (
            sector_quality_picks     as _sector_picks,
            yesterday_dip_candidates as _dips,
        )
    except Exception as e:
        return {"ok": False, "error": f"Picker load failed: {e}"}

    # -- Layer 0: user-behavior candidate universe ----------------------------
    user_filter   = None
    universe_meta = {"is_new_user": True, "priority_1": [], "priority_2": []}
    try:
        from user_signals import build_user_candidate_universe
        universe      = build_user_candidate_universe(user_id)
        universe_meta = universe
        if not universe["is_new_user"]:
            p1       = universe["priority_1"]
            p2       = universe["priority_2"]
            combined = p1 + [t for t in p2 if t not in set(p1)]
            if combined:
                user_filter = combined
                print(
                    f"[weekly-picks] Layer 0: user={user_id!r} | "
                    f"P1={len(p1)} | P2={len(p2)} | filter={len(combined)}",
                    flush=True,
                )
    except Exception as e:
        print(f"[weekly-picks] Layer 0 error (non-fatal, full universe): {e}", flush=True)

    # -- Gather candidates -----------------------------------------------------
    # Pass 1: user-filtered universe (or full universe for new users)
    candidates = _gather_candidates(mb, _sector_picks, _dips, symbol_filter=user_filter)

    # Pass 2: always append global picks as fallback so IV gate always has
    # enough candidates even if every user-filtered pick is overvalued.
    if user_filter:
        try:
            global_candidates = _gather_candidates(mb, _sector_picks, _dips, symbol_filter=None)
            seen_syms = {c[0] for c in candidates}
            added = 0
            for cand in global_candidates:
                if cand[0] not in seen_syms:
                    candidates.append(cand)
                    seen_syms.add(cand[0])
                    added += 1
            if added:
                print(f"[weekly-picks] +{added} global fallback candidates", flush=True)
        except Exception as e:
            print(f"[weekly-picks] Global fallback error (non-fatal): {e}", flush=True)

    # Deduplicate, cap at 5× PICKS_PER_WEEK to give IV gate room to work
    seen, picks = set(), []
    for cand in candidates:
        if cand[0] not in seen:
            seen.add(cand[0])
            picks.append(cand)
        if len(picks) >= PICKS_PER_WEEK * 5:
            break

    # -- Valuation gate + log -------------------------------------------------
    logged, errors = 0, []
    for sym, company_name, sector, price, reason, div_yield in picks:
        if logged >= PICKS_PER_WEEK:
            break
        try:
            print(f"[weekly-picks] Valuing {sym}…", flush=True)
            val    = _run_valuation(sym)
            iv_avg = val.get("iv_avg", 0)

            if price and iv_avg and iv_avg < price:
                print(
                    f"[weekly-picks] Skip {sym} — IV ₹{iv_avg:,.0f} < CMP ₹{price:,.0f}",
                    flush=True,
                )
                continue

            log_recommendation(
                ticker=sym, company_name=company_name,
                reason=reason, price=price,
                source="morning_brief", sector=sector,
                iv_estimate=val.get("iv_avg"),
                iv_low=val.get("iv_low"),
                iv_high=val.get("iv_high"),
                user_id=user_id,
            )
            logged += 1
        except Exception as e:
            errors.append(f"{sym}: {e}")

    print(f"[weekly-picks] Week of {monday} — {logged}/{len(picks)} picks logged", flush=True)
    return {
        "ok":              True,
        "total":           logged,
        "week_start":      monday.isoformat(),
        "next_sync":       next_monday.isoformat(),
        "errors":          errors,
        "user_id":         user_id,
        "step0_active":    user_filter is not None,
        "step0_p1_count":  len(universe_meta.get("priority_1", [])),
        "step0_p2_count":  len(universe_meta.get("priority_2", [])),
    }


@router.post("/api/recommendations/sync-picks")
async def sync_picks(request: Request, force: bool = False):
    """
    Trigger the weekly pick engine via HTTP.
    All logic lives in _execute_weekly_picks() — shared with run_weekly_picks.py.
    """
    user_id = (
        request.cookies.get("era_user_email", "").strip()
        or request.query_params.get("anon_id", "").strip()
        or "default"
    )
    result = _execute_weekly_picks(user_id=user_id, force=force)
    if not result.get("ok"):
        return JSONResponse(status_code=500, content=result)
    return result


# ==============================================================================
#  GET /api/recommendations/user-signals  - debug endpoint
#  Returns the Step 0 candidate universe for the current user.
# ==============================================================================

@router.get("/api/recommendations/user-signals")
async def get_user_signals(request: Request):
    """
    Debug endpoint: returns the Step 0 candidate universe computed from
    user activity (stock views, chat history, analytics events, behavioral traits).

    Useful for inspecting why certain stocks were or weren't recommended.
    """
    user_id = (
        request.cookies.get("era_user_email", "").strip()
        or request.query_params.get("anon_id", "").strip()
        or "default"
    )
    try:
        from user_signals import build_user_candidate_universe
        universe = build_user_candidate_universe(user_id)
        return {
            "user_id":     user_id,
            "is_new_user": universe["is_new_user"],
            "priority_1":  universe["priority_1"][:50],   # cap for readability
            "priority_2_count": len(universe["priority_2"]),
            "priority_2_sample": universe["priority_2"][:20],
            "sector_bias": universe["sector_bias"],
            "signals":     universe["signals"],
        }
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": str(e), "user_id": user_id})


# ==============================================================================
#  UTILITY - log a pick to the recommendations DB
# ==============================================================================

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
    user_id: str = "",
) -> str:
    """
    Idempotent: won't add a duplicate if ticker was already recommended this week.
    Returns the rec_id (new or existing).
    """
    from datetime import timedelta
    ticker = ticker.upper().strip()
    today  = date.today()
    monday = today - timedelta(days=today.weekday())

    with _conn() as c:
        existing = c.execute(
            "SELECT id FROM recommendations WHERE ticker = ? AND recommended_date >= ?",
            [ticker, monday.isoformat()]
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
            "INSERT INTO recommendations"
            " (id, ticker, company_name, sector, reason, source,"
            "  recommended_at_price, iv_estimate, iv_low, iv_high,"
            "  recommended_date, user_id)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                rec_id, ticker, company_name, sector, reason, source,
                price, iv_estimate, iv_low, iv_high,
                today.isoformat(), user_id or "",
            ],
        )
        c.commit()
    return rec_id


# ==============================================================================
#  POST /api/recommendations
# ==============================================================================

@router.post("/api/recommendations")
async def add_recommendation(request: Request):
    """Manually add a new recommendation."""
    try:
        body = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"error": "Invalid JSON"})

    ticker = (body.get("ticker") or "").upper().strip()
    if not ticker:
        return JSONResponse(status_code=400, content={"error": "ticker is required"})

    rec_id = log_recommendation(
        ticker       = ticker,
        company_name = body.get("company_name", ""),
        reason       = body.get("reason", ""),
        price        = body.get("recommended_at_price"),
        source       = body.get("source", "manual"),
        iv_estimate  = body.get("iv_estimate"),
        iv_low       = body.get("iv_low"),
        iv_high      = body.get("iv_high"),
        sector       = body.get("sector", ""),
        user_id      = body.get("user_id", ""),
    )
    return {"ok": True, "id": rec_id}


# ==============================================================================
#  PATCH /api/recommendations/{id}
# ==============================================================================

@router.patch("/api/recommendations/{rec_id}")
async def update_recommendation(rec_id: str, request: Request):
    """Update analyst_note or price on an existing recommendation."""
    try:
        body = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"error": "Invalid JSON"})

    allowed = {"analyst_note", "recommended_at_price", "reason", "iv_estimate", "iv_low", "iv_high"}
    updates = {k: v for k, v in body.items() if k in allowed}
    if not updates:
        return JSONResponse(status_code=400, content={"error": "No updatable fields provided"})

    set_clause = ", ".join(k + " = ?" for k in updates)
    values     = list(updates.values()) + [rec_id]

    with _conn() as c:
        c.execute(
            "UPDATE recommendations SET " + set_clause + " WHERE id = ?",
            values,
        )
        c.commit()
    return {"ok": True}
