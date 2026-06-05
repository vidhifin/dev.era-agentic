"""
analytics_route.py — Lightweight product analytics event sink for ERA.

Routes:
  POST /api/analytics/event     — log a frontend event (fire-and-forget)
  GET  /api/analytics/summary   — admin dashboard stats (key=Admin123)

Events stored in Postgres (SQLAlchemy 2.0). Schema is owned by Alembic.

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
import os
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import func, select, text

from db.engine import SessionLocal
from db.models import AnalyticsEvent

router = APIRouter()

# ── Config ────────────────────────────────────────────────────────────────────
_ADMIN_KEY = os.getenv("ADMIN_KEY", "Admin123")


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
        props   = payload.properties or None   # JSONB column — store the dict directly
        sym     = (payload.symbol or "").upper().strip() or None

        with SessionLocal() as s:
            s.add(AnalyticsEvent(
                event_type=payload.event_type,
                symbol=sym,
                page=payload.page,
                session_id=payload.session_id,
                properties=props,
                ip_hash=ip_hash,
            ))
            s.commit()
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
        # created_at is stored as text → cast to timestamptz for time math.
        # Cutoff computed in Postgres relative to now().
        since = "created_at::timestamptz >= now() - make_interval(days => :days)"
        p = {"days": days}

        with SessionLocal() as s:
            # Total events
            total = s.execute(
                text(f"SELECT COUNT(*) FROM events WHERE {since}"), p
            ).scalar()

            # Events by type
            by_type = s.execute(
                text(f"""SELECT event_type, COUNT(*) AS n
                         FROM events WHERE {since}
                         GROUP BY event_type ORDER BY n DESC"""), p
            ).fetchall()

            # Top stocks viewed
            top_stocks = s.execute(
                text(f"""SELECT symbol, COUNT(*) AS views
                         FROM events
                         WHERE event_type = 'stock_view'
                           AND symbol IS NOT NULL
                           AND {since}
                         GROUP BY symbol ORDER BY views DESC LIMIT 20"""), p
            ).fetchall()

            # Top searches
            top_searches = s.execute(
                text(f"""SELECT symbol, COUNT(*) AS n
                         FROM events
                         WHERE event_type = 'stock_search'
                           AND symbol IS NOT NULL
                           AND {since}
                         GROUP BY symbol ORDER BY n DESC LIMIT 20"""), p
            ).fetchall()

            # Daily active sessions (unique session_ids per day)
            daily_sessions = s.execute(
                text(f"""SELECT to_char(date_trunc('day', created_at::timestamptz), 'YYYY-MM-DD') AS day,
                                COUNT(DISTINCT session_id) AS sessions
                         FROM events
                         WHERE {since}
                           AND session_id IS NOT NULL
                         GROUP BY day ORDER BY day DESC LIMIT 30"""), p
            ).fetchall()

            # Tab distribution
            tab_dist = s.execute(
                text(f"""SELECT properties ->> 'tab' AS tab, COUNT(*) AS n
                         FROM events
                         WHERE event_type IN ('tab_switch', 'val_tab_switch')
                           AND {since}
                         GROUP BY tab ORDER BY n DESC"""), p
            ).fetchall()

            # Page distribution
            page_dist = s.execute(
                text(f"""SELECT page, COUNT(*) AS n
                         FROM events WHERE {since} AND page IS NOT NULL
                         GROUP BY page ORDER BY n DESC"""), p
            ).fetchall()

            # Unique sessions total
            unique_sessions = s.execute(
                text(f"""SELECT COUNT(DISTINCT session_id) FROM events
                         WHERE {since} AND session_id IS NOT NULL"""), p
            ).scalar()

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
