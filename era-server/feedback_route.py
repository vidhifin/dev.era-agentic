"""
feedback_route.py — Analyst feedback collection and admin review.
==================================================================

Routes (all under /api/feedback):
  POST   /api/feedback              — analyst submits feedback
  GET    /api/feedback              — admin lists all feedback (with filters)
  PATCH  /api/feedback/{id}         — admin approves / rejects
  GET    /api/feedback/{id}         — get single feedback record
  GET    /api/feedback/export/csv   — admin exports all as CSV

Storage: SQLite (era_feedback.db alongside india_market.duckdb).
Separate from DuckDB so writes never block the read-only market DB.
"""

import csv
import io
import json
import os
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Optional, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from auth import require_analyst, require_admin, get_role

router = APIRouter()

# ── DB location ───────────────────────────────────────────────────────────────
_ERA_SERVER_DIR = Path(__file__).parent
_PROJECT_DIR    = _ERA_SERVER_DIR.parent

def _find_feedback_db() -> Path:
    """Place era_feedback.db next to india_market.duckdb."""
    candidates = [
        _PROJECT_DIR / "era_feedback.db",
        _PROJECT_DIR.parent / "era_feedback.db",
        Path.home() / "Desktop" / "ERA" / "era_feedback.db",
    ]
    # Use the first that exists OR the first whose parent directory exists
    for c in candidates:
        if c.exists():
            return c
    for c in candidates:
        if c.parent.exists():
            return c
    return candidates[0]

_FEEDBACK_DB = _find_feedback_db()
_db_lock = threading.Lock()


# ── Schema ────────────────────────────────────────────────────────────────────
_SCHEMA = """
CREATE TABLE IF NOT EXISTS feedback (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    ticker          TEXT    NOT NULL,
    company_name    TEXT,
    model_name      TEXT,
    field_name      TEXT,
    current_value   TEXT,
    suggested_value TEXT,
    note            TEXT    NOT NULL,
    valuation_json  TEXT,
    status          TEXT    NOT NULL DEFAULT 'pending',
    reviewer_note   TEXT,
    submitted_at    TEXT    NOT NULL,
    reviewed_at     TEXT
);
"""

def _get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(str(_FEEDBACK_DB))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute(_SCHEMA)
    conn.commit()
    return conn


# ── Pydantic models ───────────────────────────────────────────────────────────
class FeedbackSubmit(BaseModel):
    ticker:          Optional[str] = None   # optional — defaults to "GENERAL" when no stock loaded
    company_name:    Optional[str] = None
    model_name:      Optional[str] = None   # e.g. "Bank FCFE DCF"
    field_name:      Optional[str] = None   # e.g. "ERR", "Terminal Growth"
    current_value:   Optional[str] = None   # what the model shows
    suggested_value: Optional[str] = None   # analyst's preferred value
    note:            str                    # free-form comment (required)
    valuation_json:  Optional[str] = None   # full valuation JSON snapshot


class FeedbackReview(BaseModel):
    status:        Literal["approved", "rejected"]
    reviewer_note: Optional[str] = None


def _row_to_dict(row) -> dict:
    d = dict(row)
    # Parse valuation_json back to object for API response
    if d.get("valuation_json"):
        try:
            d["valuation_json"] = json.loads(d["valuation_json"])
        except Exception:
            pass
    return d


# ══════════════════════════════════════════════════════════════════════════════
#  POST /api/feedback  — submit feedback
# ══════════════════════════════════════════════════════════════════════════════
@router.post("/api/feedback", status_code=201)
def submit_feedback(body: FeedbackSubmit, role: str = Depends(require_analyst)):
    """Analyst submits feedback on a valuation model result."""
    ticker = (body.ticker or "GENERAL").upper().strip() or "GENERAL"
    if not body.note.strip():
        raise HTTPException(status_code=400, detail="note is required")

    vj = None
    if body.valuation_json:
        # Normalise — accept dict or string
        if isinstance(body.valuation_json, str):
            vj = body.valuation_json
        else:
            vj = json.dumps(body.valuation_json)

    now = datetime.utcnow().isoformat()
    with _db_lock:
        conn = _get_conn()
        cur = conn.execute("""
            INSERT INTO feedback
              (ticker, company_name, model_name, field_name,
               current_value, suggested_value, note,
               valuation_json, status, submitted_at)
            VALUES (?,?,?,?,?,?,?,?,'pending',?)
        """, (ticker, body.company_name, body.model_name, body.field_name,
              body.current_value, body.suggested_value, body.note,
              vj, now))
        new_id = cur.lastrowid
        conn.commit()
        conn.close()

    return {"id": new_id, "status": "pending", "message": "Feedback submitted. Thank you!"}


# ══════════════════════════════════════════════════════════════════════════════
#  GET /api/feedback  — list (admin)
# ══════════════════════════════════════════════════════════════════════════════
@router.get("/api/feedback")
def list_feedback(
    status:  Optional[str] = Query(None, description="pending|approved|rejected"),
    ticker:  Optional[str] = Query(None),
    limit:   int           = Query(100, le=500),
    offset:  int           = Query(0),
    _role:   str           = Depends(require_admin),
):
    """Admin: list all feedback, optionally filtered by status or ticker."""
    conditions, params = [], []
    if status:
        conditions.append("status = ?"); params.append(status)
    if ticker:
        conditions.append("ticker = ?"); params.append(ticker.upper())

    where = ("WHERE " + " AND ".join(conditions)) if conditions else ""
    params += [limit, offset]

    with _db_lock:
        conn = _get_conn()
        rows = conn.execute(f"""
            SELECT id, ticker, company_name, model_name, field_name,
                   current_value, suggested_value, note,
                   status, reviewer_note, submitted_at, reviewed_at
            FROM feedback
            {where}
            ORDER BY submitted_at DESC
            LIMIT ? OFFSET ?
        """, params).fetchall()
        total = conn.execute(
            f"SELECT COUNT(*) FROM feedback {where}", params[:-2]
        ).fetchone()[0]
        conn.close()

    return {
        "total":  total,
        "limit":  limit,
        "offset": offset,
        "items":  [dict(r) for r in rows],
    }


# ══════════════════════════════════════════════════════════════════════════════
#  GET /api/feedback/{id}  — single record
# ══════════════════════════════════════════════════════════════════════════════
@router.get("/api/feedback/{fid}")
def get_feedback(fid: int, _role: str = Depends(require_admin)):
    with _db_lock:
        conn = _get_conn()
        row = conn.execute("SELECT * FROM feedback WHERE id = ?", [fid]).fetchone()
        conn.close()
    if not row:
        raise HTTPException(status_code=404, detail=f"Feedback #{fid} not found")
    return _row_to_dict(row)


# ══════════════════════════════════════════════════════════════════════════════
#  PATCH /api/feedback/{id}  — approve / reject
# ══════════════════════════════════════════════════════════════════════════════
@router.patch("/api/feedback/{fid}")
def review_feedback(fid: int, body: FeedbackReview, _role: str = Depends(require_admin)):
    """Admin: approve or reject a feedback item."""
    now = datetime.utcnow().isoformat()
    with _db_lock:
        conn = _get_conn()
        result = conn.execute(
            "SELECT id FROM feedback WHERE id = ?", [fid]
        ).fetchone()
        if not result:
            conn.close()
            raise HTTPException(status_code=404, detail=f"Feedback #{fid} not found")
        conn.execute("""
            UPDATE feedback
            SET status = ?, reviewer_note = ?, reviewed_at = ?
            WHERE id = ?
        """, (body.status, body.reviewer_note, now, fid))
        conn.commit()
        conn.close()

    return {"id": fid, "status": body.status, "reviewed_at": now}


# ══════════════════════════════════════════════════════════════════════════════
#  GET /api/feedback/export/csv  — CSV export for review in Excel
# ══════════════════════════════════════════════════════════════════════════════
@router.get("/api/feedback/export/csv")
def export_feedback_csv(_role: str = Depends(require_admin)):
    """Admin: download all feedback as CSV."""
    with _db_lock:
        conn = _get_conn()
        rows = conn.execute("""
            SELECT id, ticker, company_name, model_name, field_name,
                   current_value, suggested_value, note,
                   status, reviewer_note, submitted_at, reviewed_at
            FROM feedback ORDER BY submitted_at DESC
        """).fetchall()
        conn.close()

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["ID", "Ticker", "Company", "Model", "Field",
                     "Current Value", "Suggested Value", "Note",
                     "Status", "Reviewer Note", "Submitted At", "Reviewed At"])
    for r in rows:
        writer.writerow(list(r))

    buf.seek(0)
    fname = f"era_feedback_{datetime.utcnow().strftime('%Y%m%d')}.csv"
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


# ══════════════════════════════════════════════════════════════════════════════
#  GET /admin  — serve admin panel HTML
# ══════════════════════════════════════════════════════════════════════════════
@router.get("/admin")
def admin_page(_role: str = Depends(require_admin)):
    from fastapi.responses import FileResponse
    p = _PROJECT_DIR / "admin.html"
    if p.exists():
        return FileResponse(str(p))
    from fastapi.responses import HTMLResponse
    return HTMLResponse("<h2>admin.html not found in project root</h2>", status_code=404)
