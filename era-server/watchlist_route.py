"""
Watchlist routes — per-user stock watchlists, stored in Postgres (RDS).

Ported from main's SQLite (era_user.db) implementation to the new-stack Postgres
layer so dev + prod share watchlists via RDS (no local SQLite app data). The
market-data batch query still reads the shared DuckDB analytics file.

Routes:
  GET    /api/watchlists                        — list user's watchlists
  POST   /api/watchlists                        — create watchlist (max 5 per user)
  PATCH  /api/watchlists/{wl_id}                — rename watchlist
  DELETE /api/watchlists/{wl_id}                — delete watchlist + its stocks
  GET    /api/watchlists/{wl_id}/stocks         — stocks in watchlist with market data
  POST   /api/watchlists/{wl_id}/stocks         — add stock to watchlist
  DELETE /api/watchlists/{wl_id}/stocks/{sym}   — remove stock from watchlist

User identity: read from `era_user_email` cookie, fallback to `X-User-Id` header,
fallback to `user_id` query param. Frontend stores a UUID in localStorage and sends
it via the header / query param for anonymous users.
"""

import os
import time
import uuid
import jwt
from typing import Optional

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError

from db.engine import SessionLocal
from db.models import Watchlist, WatchlistStock

try:
    from db_connection import qry, db_available
except ImportError:
    def db_available(): return False
    def qry(*a, **kw): return []

router = APIRouter()

MAX_WATCHLISTS = 5


# ── Helpers ────────────────────────────────────────────────────────────────────

def _get_user_id(request: Request, x_user_id: Optional[str] = None, user_id: Optional[str] = None) -> str:
    # Authenticated identity comes from the era_session JWT (set at login). We key
    # watchlists by email so they're stable across devices and match legacy data.
    tok = request.cookies.get("era_session", "")
    if tok:
        secret = os.getenv("JWT_SECRET")
        if secret:
            try:
                payload = jwt.decode(tok, secret, algorithms=["HS256"])
                uid = (payload.get("email") or payload.get("sub") or "").strip()
                if uid:
                    return uid
            except Exception:
                pass
    # Legacy email cookie / anonymous fallbacks (query param or header UUID).
    uid = (
        request.cookies.get("era_user_email", "").strip().strip('"')
        or (user_id or "").strip().strip('"')
        or (x_user_id or "").strip().strip('"')
    )
    return uid or "anon"


def _safe_float(v):
    try:
        f = float(v)
        return None if (f != f) else round(f, 2)  # NaN check
    except (TypeError, ValueError):
        return None


# ── Market data batch query — single CTE (matches screener + valuation engine) ─

def _batch_quotes(symbols: list[str]) -> dict:
    """
    One DuckDB CTE fetches all metrics for the full symbol list.
    Formulas match LocalDBFetcher (valuation engine) and screen_route exactly.
    """
    if not symbols or not db_available():
        return {}

    syms = [s.upper() for s in symbols]
    ph   = ",".join("?" * len(syms))

    try:
        rows = qry(f"""
            WITH prices_latest AS (
                SELECT p.symbol, p.close AS cmp
                FROM   prices p
                JOIN   (SELECT symbol, MAX(date) AS md
                        FROM   prices WHERE symbol IN ({ph}) GROUP BY symbol) lp
                       ON p.symbol = lp.symbol AND p.date = lp.md
            ),
            fin_annual AS (
                -- Latest year with non-null EPS — identical to LocalDBFetcher
                SELECT f.symbol, f.eps, f.equity, f.debt,
                       f.shares_outstanding, f.net_profit,
                       f.depreciation_amortisation
                FROM   financials f
                JOIN   (SELECT symbol, MAX(year) AS my
                        FROM   financials
                        WHERE  symbol IN ({ph}) AND period = 'annual'
                               AND eps IS NOT NULL
                        GROUP  BY symbol) la
                       ON f.symbol = la.symbol AND f.year = la.my
                WHERE  f.period = 'annual' AND f.eps IS NOT NULL
            ),
            fin_qtr_ranked AS (
                -- Rank quarters newest-first; rn=1 is latest, rn=2 is previous
                SELECT symbol, net_profit, revenue,
                       ROW_NUMBER() OVER (
                           PARTITION BY symbol
                           ORDER BY year DESC, quarter DESC
                       ) AS rn
                FROM   financials
                WHERE  symbol IN ({ph}) AND quarter > 0
            ),
            div_data AS (
                -- Last 12 months of dividends — identical to LocalDBFetcher
                SELECT symbol, SUM(value) AS div_sum
                FROM   corporate_actions
                WHERE  symbol IN ({ph})
                  AND  action_type = 'dividend'
                  AND  YEAR(date) >= YEAR(current_date) - 1
                GROUP  BY symbol
            )
            SELECT
                co.symbol,
                COALESCE(co.company_name, co.symbol)                              AS name,
                p.cmp,
                -- P/E (matches valuation engine: price / latest annual EPS)
                ROUND(p.cmp / NULLIF(fa.eps, 0), 2)                               AS pe,
                -- Market Cap Rs.Cr. (matches LocalDBFetcher)
                ROUND(fa.shares_outstanding * p.cmp / 1e7, 2)                     AS market_cap_cr,
                -- Div yield % (matches LocalDBFetcher: last-12m dividends / CMP)
                ROUND(d.div_sum / NULLIF(p.cmp, 0) * 100, 2)                      AS div_yld,
                -- Latest quarterly net profit
                ROUND(ql.net_profit, 2)                                            AS np_qtr,
                -- QoQ profit variation %
                ROUND((ql.net_profit - qp.net_profit)
                      / NULLIF(ABS(qp.net_profit), 0) * 100, 2)                   AS qtr_profit_var,
                -- Latest quarterly revenue
                ROUND(ql.revenue, 2)                                               AS sales_qtr,
                -- QoQ sales variation %
                ROUND((ql.revenue - qp.revenue)
                      / NULLIF(qp.revenue, 0) * 100, 2)                           AS qtr_sales_var,
                -- ROCE % = (NP + D&A) / (equity + debt) — matches screener formula
                ROUND((fa.net_profit + COALESCE(fa.depreciation_amortisation, 0))
                      / NULLIF(fa.equity + fa.debt, 0) * 100, 2)                  AS roce
            FROM   companies co
            LEFT JOIN prices_latest                          p  ON co.symbol = p.symbol
            LEFT JOIN fin_annual                             fa ON co.symbol = fa.symbol
            LEFT JOIN (SELECT * FROM fin_qtr_ranked WHERE rn = 1) ql ON co.symbol = ql.symbol
            LEFT JOIN (SELECT * FROM fin_qtr_ranked WHERE rn = 2) qp ON co.symbol = qp.symbol
            LEFT JOIN div_data                               d  ON co.symbol = d.symbol
            WHERE  co.symbol IN ({ph})
        """, syms * 5)   # ph appears 5 times: prices, fin_annual, fin_qtr_ranked, div_data, WHERE

        return {
            r[0]: {
                "symbol":         r[0],
                "name":           r[1],
                "cmp":            _safe_float(r[2]),
                "pe":             _safe_float(r[3]),
                "market_cap_cr":  _safe_float(r[4]),
                "div_yld":        _safe_float(r[5]),
                "np_qtr":         _safe_float(r[6]),
                "qtr_profit_var": _safe_float(r[7]),
                "sales_qtr":      _safe_float(r[8]),
                "qtr_sales_var":  _safe_float(r[9]),
                "roce":           _safe_float(r[10]),
            }
            for r in rows
        }

    except Exception as e:
        import traceback; traceback.print_exc()
        print(f"[watchlist] batch_quotes failed: {e}")
        return {}


# ── Pydantic bodies ────────────────────────────────────────────────────────────

class CreateWatchlist(BaseModel):
    user_id: str = ""   # optional — the authenticated user comes from the JWT
    name: str = "Watchlist 1"


class RenameWatchlist(BaseModel):
    name: str


class AddStock(BaseModel):
    symbol: str


# ══════════════════════════════════════════════════════════════════════════════
#  ROUTES
# ══════════════════════════════════════════════════════════════════════════════

@router.get("/api/watchlists")
def list_watchlists(
    request: Request,
    user_id: Optional[str] = Query(None),
    x_user_id: Optional[str] = Header(None),
):
    uid = _get_user_id(request, x_user_id, user_id)
    with SessionLocal() as s:
        rows = s.scalars(
            select(Watchlist).where(Watchlist.user_id == uid).order_by(Watchlist.created_at)
        ).all()
    # Effective default: a flagged row if any, else the oldest list.
    has_flag = any(r.is_default for r in rows)
    return [
        {
            "id": r.id, "name": r.name, "created_at": r.created_at,
            "is_default": bool(r.is_default) if has_flag else (i == 0),
        }
        for i, r in enumerate(rows)
    ]


@router.post("/api/watchlists")
def create_watchlist(
    body: CreateWatchlist,
    request: Request,
    x_user_id: Optional[str] = Header(None),
):
    uid = _get_user_id(request, x_user_id, body.user_id)
    name = body.name.strip()[:60] or "Watchlist 1"

    with SessionLocal() as s:
        count = s.scalar(
            select(func.count()).select_from(Watchlist).where(Watchlist.user_id == uid)
        )
        if count >= MAX_WATCHLISTS:
            return JSONResponse(
                {"error": f"Maximum of {MAX_WATCHLISTS} watchlists reached."},
                status_code=400,
            )
        # Ensure unique name for user
        existing = s.scalar(
            select(Watchlist.id).where(Watchlist.user_id == uid, Watchlist.name == name)
        )
        if existing:
            return JSONResponse({"error": "A watchlist with that name already exists."}, status_code=400)

        wl_id = str(uuid.uuid4())
        now   = time.time()
        # The user's first watchlist becomes their default.
        is_default = (count == 0)
        s.add(Watchlist(id=wl_id, user_id=uid, name=name, created_at=now, is_default=is_default))
        s.commit()
    return {"id": wl_id, "name": name, "created_at": now, "is_default": is_default}


@router.patch("/api/watchlists/{wl_id}")
def rename_watchlist(
    wl_id: str,
    body: RenameWatchlist,
    request: Request,
    user_id: Optional[str] = Query(None),
    x_user_id: Optional[str] = Header(None),
):
    uid  = _get_user_id(request, x_user_id, user_id)
    name = body.name.strip()[:60]
    if not name:
        return JSONResponse({"error": "Name cannot be empty."}, status_code=400)

    with SessionLocal() as s:
        wl = s.get(Watchlist, wl_id)
        if not wl:
            return JSONResponse({"error": "Watchlist not found."}, status_code=404)
        if wl.user_id != uid:
            return JSONResponse({"error": "Forbidden."}, status_code=403)
        wl.name = name
        s.commit()
    return {"ok": True, "name": name}


@router.post("/api/watchlists/{wl_id}/default")
def set_default_watchlist(
    wl_id: str,
    request: Request,
    user_id: Optional[str] = Query(None),
    x_user_id: Optional[str] = Header(None),
):
    uid = _get_user_id(request, x_user_id, user_id)
    with SessionLocal() as s:
        wl = s.get(Watchlist, wl_id)
        if not wl:
            return JSONResponse({"error": "Watchlist not found."}, status_code=404)
        if wl.user_id != uid:
            return JSONResponse({"error": "Forbidden."}, status_code=403)
        # Exactly one default per user.
        s.execute(update(Watchlist).where(Watchlist.user_id == uid).values(is_default=False))
        wl.is_default = True
        s.commit()
    return {"ok": True, "id": wl_id}


@router.delete("/api/watchlists/{wl_id}")
def delete_watchlist(
    wl_id: str,
    request: Request,
    user_id: Optional[str] = Query(None),
    x_user_id: Optional[str] = Header(None),
):
    uid = _get_user_id(request, x_user_id, user_id)
    with SessionLocal() as s:
        wl = s.get(Watchlist, wl_id)
        if not wl:
            return JSONResponse({"error": "Watchlist not found."}, status_code=404)
        if wl.user_id != uid:
            return JSONResponse({"error": "Forbidden."}, status_code=403)
        # watchlist_stocks rows cascade-delete via the FK ON DELETE CASCADE.
        s.delete(wl)
        s.commit()
    return {"ok": True}


@router.get("/api/watchlists/{wl_id}/stocks")
def get_watchlist_stocks(
    wl_id: str,
    request: Request,
    user_id: Optional[str] = Query(None),
    x_user_id: Optional[str] = Header(None),
):
    uid = _get_user_id(request, x_user_id, user_id)
    with SessionLocal() as s:
        wl = s.get(Watchlist, wl_id)
        if not wl:
            return JSONResponse({"error": "Watchlist not found."}, status_code=404)
        if wl.user_id != uid:
            return JSONResponse({"error": "Forbidden."}, status_code=403)
        wl_name = wl.name
        stock_rows = s.execute(
            select(WatchlistStock.symbol, WatchlistStock.added_at)
            .where(WatchlistStock.watchlist_id == wl_id)
            .order_by(WatchlistStock.added_at)
        ).all()

    symbols      = [r[0] for r in stock_rows]
    added_at_map = {r[0]: r[1] for r in stock_rows}

    quotes = _batch_quotes(symbols) if symbols else {}

    stocks = [
        {
            "symbol":         sym,
            "name":           quotes.get(sym, {}).get("name", sym),
            "added_at":       added_at_map.get(sym),
            "cmp":            quotes.get(sym, {}).get("cmp"),
            "pe":             quotes.get(sym, {}).get("pe"),
            "market_cap_cr":  quotes.get(sym, {}).get("market_cap_cr"),
            "div_yld":        quotes.get(sym, {}).get("div_yld"),
            "np_qtr":         quotes.get(sym, {}).get("np_qtr"),
            "qtr_profit_var": quotes.get(sym, {}).get("qtr_profit_var"),
            "sales_qtr":      quotes.get(sym, {}).get("sales_qtr"),
            "qtr_sales_var":  quotes.get(sym, {}).get("qtr_sales_var"),
            "roce":           quotes.get(sym, {}).get("roce"),
        }
        for sym in symbols
    ]

    return {"watchlist_id": wl_id, "name": wl_name, "stocks": stocks}


@router.post("/api/watchlists/{wl_id}/stocks")
def add_stock(
    wl_id: str,
    body: AddStock,
    request: Request,
    user_id: Optional[str] = Query(None),
    x_user_id: Optional[str] = Header(None),
):
    uid = _get_user_id(request, x_user_id, user_id)
    sym = body.symbol.upper().strip().replace(".NS", "").replace(".BO", "")
    if not sym:
        return JSONResponse({"error": "Symbol required."}, status_code=400)

    # Only allow real NSE symbols (the picker is select-only, but enforce server-side
    # too). Skip the check only if the analytics DB is unavailable.
    if db_available():
        try:
            if not qry("SELECT 1 FROM companies WHERE symbol = ? LIMIT 1", [sym]):
                return JSONResponse({"error": f"'{sym}' is not a valid NSE symbol."}, status_code=400)
        except Exception:
            pass

    with SessionLocal() as s:
        wl = s.get(Watchlist, wl_id)
        if not wl:
            return JSONResponse({"error": "Watchlist not found."}, status_code=404)
        if wl.user_id != uid:
            return JSONResponse({"error": "Forbidden."}, status_code=403)
        s.add(WatchlistStock(watchlist_id=wl_id, symbol=sym, added_at=time.time()))
        try:
            s.commit()
        except IntegrityError:
            s.rollback()
            return JSONResponse({"error": f"{sym} is already in this watchlist."}, status_code=409)
    return {"ok": True, "symbol": sym}


@router.delete("/api/watchlists/{wl_id}/stocks/{symbol}")
def remove_stock(
    wl_id: str,
    symbol: str,
    request: Request,
    user_id: Optional[str] = Query(None),
    x_user_id: Optional[str] = Header(None),
):
    uid = _get_user_id(request, x_user_id, user_id)
    sym = symbol.upper().strip()
    with SessionLocal() as s:
        wl = s.get(Watchlist, wl_id)
        if not wl:
            return JSONResponse({"error": "Watchlist not found."}, status_code=404)
        if wl.user_id != uid:
            return JSONResponse({"error": "Forbidden."}, status_code=403)
        s.execute(
            delete(WatchlistStock).where(
                WatchlistStock.watchlist_id == wl_id, WatchlistStock.symbol == sym
            )
        )
        s.commit()
    return {"ok": True}
