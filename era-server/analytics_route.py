"""
analytics_route.py — Lightweight product analytics event sink for ERA.

Routes:
  POST /api/analytics/event     — log a frontend event (fire-and-forget)
  GET  /api/analytics/summary   — admin dashboard stats (key=Admin123)

Events stored in era_analytics.db (SQLite) alongside era_user.db.
SQLite chosen over DuckDB because it handles high-frequency concurrent
writes from multiple frontend tabs without locking issues.

Event schema
────────────
  event_type  : stock_view | tab_switch | val_tab_switch | stock_search |
                chat_message | feedback_submit | page_view | waitlist_signup |
                cta_click | report_upload | promise_score_run | login | logout
  symbol      : NSE ticker (nullable)
  page        : dashboard | landing | report | era
  session_id  : random UUID generated client-side, persisted in sessionStorage
  properties  : JSON blob for extra context (tab name, search query, etc.)
  ip_hash     : SHA-256 of client IP truncated to 16 chars (privacy-safe)
  created_at  : UTC timestamp
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

router = APIRouter()

# ── DB ────────────────────────────────────────────────────────────────────────
_DB_PATH = Path(__file__).parent.parent / "era_analytics.db"
_ADMIN_KEY = os.getenv("ADMIN_KEY", "Admin123")


def _get_con() -> sqlite3.Connection:
    con = sqlite3.connect(str(_DB_PATH), check_same_thread=False)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=NORMAL")
    return con


def _init_db() -> None:
    con = _get_con()
    con.executescript("""
        CREATE TABLE IF NOT EXISTS events (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            event_type  TEXT    NOT NULL,
            symbol      TEXT,
            page        TEXT,
            session_id  TEXT,
            properties  TEXT,
            ip_hash     TEXT,
            created_at  TEXT    DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
        );
        CREATE INDEX IF NOT EXISTS idx_events_type    ON events(event_type);
        CREATE INDEX IF NOT EXISTS idx_events_symbol  ON events(symbol);
        CREATE INDEX IF NOT EXISTS idx_events_created ON events(created_at);
        CREATE INDEX IF NOT EXISTS idx_events_session ON events(session_id);
    """)
    con.commit()
    con.close()
    print(f"[Analytics] DB ready → {_DB_PATH}", flush=True)


# Initialise on import
try:
    _init_db()
except Exception as _e:
    print(f"[Analytics] DB init warning: {_e}", flush=True)


# ── Helpers ───────────────────────────────────────────────────────────────────

def _hash_ip(ip: str) -> str:
    """SHA-256 of IP, truncated to 16 hex chars — enough for dedup, not reversible."""
    return hashlib.sha256(ip.encode()).hexdigest()[:16]


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("X-Forwarded-For", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


# ── Request model ─────────────────────────────────────────────────────────────

class EventPayload(BaseModel):
    event_type:  str
    symbol:      Optional[str]  = None
    page:        Optional[str]  = None
    session_id:  Optional[str]  = None
    properties:  Optional[dict] = None


# ── Routes ────────────────────────────────────────────────────────────────────

@router.post("/api/analytics/event")
async def log_event(payload: EventPayload, request: Request):
    """
    Fire-and-forget event logger. Always returns 200 so frontend
    failures never block the user experience.
    """
    try:
        ip_hash = _hash_ip(_client_ip(request))
        props   = json.dumps(payload.properties) if payload.properties else None
        sym     = (payload.symbol or "").upper().strip() or None

        con = _get_con()
        con.execute(
            """INSERT INTO events (event_type, symbol, page, session_id, properties, ip_hash)
               VALUES (?, ?, ?, ?, ?, ?)""",
            [payload.event_type, sym, payload.page, payload.session_id, props, ip_hash],
        )
        con.commit()
        con.close()
    except Exception as e:
        print(f"[Analytics] log_event error: {e}", flush=True)

    return JSONResponse({"ok": True})


@router.get("/api/analytics/summary")
def analytics_summary(key: str = "", days: int = 30):
    """
    Admin-only summary of product analytics.
    Returns top stocks, event counts, daily active sessions, tab distribution.
    """
    if key != _ADMIN_KEY:
        return JSONResponse({"error": "Unauthorized"}, status_code=403)

    try:
        con = _get_con()

        since = f"datetime('now', '-{days} days')"

        # Total events
        total = con.execute(
            f"SELECT COUNT(*) FROM events WHERE created_at >= {since}"
        ).fetchone()[0]

        # Events by type
        by_type = con.execute(
            f"""SELECT event_type, COUNT(*) as n
                FROM events WHERE created_at >= {since}
                GROUP BY event_type ORDER BY n DESC""",
        ).fetchall()

        # Top stocks viewed
        top_stocks = con.execute(
            f"""SELECT symbol, COUNT(*) as views
                FROM events
                WHERE event_type = 'stock_view'
                  AND symbol IS NOT NULL
                  AND created_at >= {since}
                GROUP BY symbol ORDER BY views DESC LIMIT 20""",
        ).fetchall()

        # Top searches
        top_searches = con.execute(
            f"""SELECT symbol, COUNT(*) as n
                FROM events
                WHERE event_type = 'stock_search'
                  AND symbol IS NOT NULL
                  AND created_at >= {since}
                GROUP BY symbol ORDER BY n DESC LIMIT 20""",
        ).fetchall()

        # Daily active sessions (unique session_ids per day)
        daily_sessions = con.execute(
            f"""SELECT DATE(created_at) as day, COUNT(DISTINCT session_id) as sessions
                FROM events
                WHERE created_at >= {since}
                  AND session_id IS NOT NULL
                GROUP BY day ORDER BY day DESC LIMIT 30""",
        ).fetchall()

        # Tab distribution
        tab_dist = con.execute(
            f"""SELECT json_extract(properties, '$.tab') as tab, COUNT(*) as n
                FROM events
                WHERE event_type IN ('tab_switch', 'val_tab_switch')
                  AND created_at >= {since}
                GROUP BY tab ORDER BY n DESC""",
        ).fetchall()

        # Page distribution
        page_dist = con.execute(
            f"""SELECT page, COUNT(*) as n
                FROM events WHERE created_at >= {since} AND page IS NOT NULL
                GROUP BY page ORDER BY n DESC""",
        ).fetchall()

        # Unique sessions total
        unique_sessions = con.execute(
            f"""SELECT COUNT(DISTINCT session_id) FROM events
                WHERE created_at >= {since} AND session_id IS NOT NULL""",
        ).fetchone()[0]

        con.close()

        return {
            "period_days":      days,
            "total_events":     total,
            "unique_sessions":  unique_sessions,
            "events_by_type":   [{"type": r[0], "count": r[1]} for r in by_type],
            "top_stocks":       [{"symbol": r[0], "views": r[1]} for r in top_stocks],
            "top_searches":     [{"symbol": r[0], "count": r[1]} for r in top_searches],
            "daily_sessions":   [{"date": r[0], "sessions": r[1]} for r in daily_sessions],
            "tab_distribution": [{"tab": r[0], "count": r[1]} for r in tab_dist],
            "page_distribution":[{"page": r[0], "count": r[1]} for r in page_dist],
        }

    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)
