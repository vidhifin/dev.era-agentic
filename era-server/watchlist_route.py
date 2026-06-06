"""
Watchlist routes — per-user stock watchlists stored in era_user.db.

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
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

try:
    from db_connection import qry, db_available
except ImportError:
    def db_available(): return False
    def qry(*a, **kw): return []

router = APIRouter()

# ── DB location ────────────────────────────────────────────────────────────────
_ERA_SERVER_DIR = Path(__file__).parent
_USER_DB = _ERA_SERVER_DIR / "era_user.db"
_lock = threading.Lock()

MAX_WATCHLISTS = 5


# ── Helpers ────────────────────────────────────────────────────────────────────

def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(str(_USER_DB), check_same_thread=False, timeout=15)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA foreign_keys=ON")
    return c


def _init():
    with _conn() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS watchlists (
            id         TEXT PRIMARY KEY,
            user_id    TEXT NOT NULL,
            name       TEXT NOT NULL DEFAULT 'Watchlist 1',
            created_at REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS watchlist_stocks (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            watchlist_id TEXT NOT NULL REFERENCES watchlists(id) ON DELETE CASCADE,
            symbol       TEXT NOT NULL,
            added_at     REAL NOT NULL,
            UNIQUE(watchlist_id, symbol)
        );

        CREATE INDEX IF NOT EXISTS idx_wl_user  ON watchlists(user_id, created_at);
        CREATE INDEX IF NOT EXISTS idx_wls_wid  ON watchlist_stocks(watchlist_id);
        """)


_init()


def _get_user_id(request: Request, x_user_id: Optional[str] = None, user_id: Optional[str] = None) -> str:
    # Email cookie takes priority — logged-in users must use their email as the key
    # so watchlists are consistent across devices/browsers.
    # Anonymous users fall back to the UUID sent via query param.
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
    user_id: str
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
    with _lock:
        with _conn() as c:
            rows = c.execute(
                "SELECT id, name, created_at FROM watchlists WHERE user_id=? ORDER BY created_at",
                (uid,)
            ).fetchall()
    return [{"id": r["id"], "name": r["name"], "created_at": r["created_at"]} for r in rows]


@router.post("/api/watchlists")
def create_watchlist(body: CreateWatchlist):
    uid = body.user_id.strip() or "anon"
    name = body.name.strip()[:60] or "Watchlist 1"

    with _lock:
        with _conn() as c:
            count = c.execute("SELECT COUNT(*) FROM watchlists WHERE user_id=?", (uid,)).fetchone()[0]
            if count >= MAX_WATCHLISTS:
                return JSONResponse(
                    {"error": f"Maximum of {MAX_WATCHLISTS} watchlists reached."},
                    status_code=400,
                )
            # Ensure unique name for user
            existing = c.execute(
                "SELECT id FROM watchlists WHERE user_id=? AND name=?", (uid, name)
            ).fetchone()
            if existing:
                return JSONResponse({"error": "A watchlist with that name already exists."}, status_code=400)

            wl_id = str(uuid.uuid4())
            now   = time.time()
            c.execute(
                "INSERT INTO watchlists(id, user_id, name, created_at) VALUES(?,?,?,?)",
                (wl_id, uid, name, now)
            )
    return {"id": wl_id, "name": name, "created_at": now}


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

    with _lock:
        with _conn() as c:
            row = c.execute("SELECT user_id FROM watchlists WHERE id=?", (wl_id,)).fetchone()
            if not row:
                return JSONResponse({"error": "Watchlist not found."}, status_code=404)
            if row["user_id"] != uid:
                return JSONResponse({"error": "Forbidden."}, status_code=403)
            c.execute("UPDATE watchlists SET name=? WHERE id=?", (name, wl_id))
    return {"ok": True, "name": name}


@router.delete("/api/watchlists/{wl_id}")
def delete_watchlist(
    wl_id: str,
    request: Request,
    user_id: Optional[str] = Query(None),
    x_user_id: Optional[str] = Header(None),
):
    uid = _get_user_id(request, x_user_id, user_id)
    with _lock:
        with _conn() as c:
            row = c.execute("SELECT user_id FROM watchlists WHERE id=?", (wl_id,)).fetchone()
            if not row:
                return JSONResponse({"error": "Watchlist not found."}, status_code=404)
            if row["user_id"] != uid:
                return JSONResponse({"error": "Forbidden."}, status_code=403)
            c.execute("DELETE FROM watchlists WHERE id=?", (wl_id,))
    return {"ok": True}


@router.get("/api/watchlists/{wl_id}/stocks")
def get_watchlist_stocks(
    wl_id: str,
    request: Request,
    user_id: Optional[str] = Query(None),
    x_user_id: Optional[str] = Header(None),
):
    uid = _get_user_id(request, x_user_id, user_id)
    with _lock:
        with _conn() as c:
            row = c.execute("SELECT user_id, name FROM watchlists WHERE id=?", (wl_id,)).fetchone()
            if not row:
                return JSONResponse({"error": "Watchlist not found."}, status_code=404)
            if row["user_id"] != uid:
                return JSONResponse({"error": "Forbidden."}, status_code=403)
            wl_name = row["name"]
            stock_rows = c.execute(
                "SELECT symbol, added_at FROM watchlist_stocks WHERE watchlist_id=? ORDER BY added_at",
                (wl_id,)
            ).fetchall()

    symbols      = [r["symbol"] for r in stock_rows]
    added_at_map = {r["symbol"]: r["added_at"] for r in stock_rows}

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

    with _lock:
        with _conn() as c:
            row = c.execute("SELECT user_id FROM watchlists WHERE id=?", (wl_id,)).fetchone()
            if not row:
                return JSONResponse({"error": "Watchlist not found."}, status_code=404)
            if row["user_id"] != uid:
                return JSONResponse({"error": "Forbidden."}, status_code=403)
            try:
                c.execute(
                    "INSERT INTO watchlist_stocks(watchlist_id, symbol, added_at) VALUES(?,?,?)",
                    (wl_id, sym, time.time())
                )
            except sqlite3.IntegrityError:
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
    with _lock:
        with _conn() as c:
            row = c.execute("SELECT user_id FROM watchlists WHERE id=?", (wl_id,)).fetchone()
            if not row:
                return JSONResponse({"error": "Watchlist not found."}, status_code=404)
            if row["user_id"] != uid:
                return JSONResponse({"error": "Forbidden."}, status_code=403)
            c.execute(
                "DELETE FROM watchlist_stocks WHERE watchlist_id=? AND symbol=?",
                (wl_id, sym)
            )
    return {"ok": True}
