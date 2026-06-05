"""
feedback_route.py — Analyst feedback collection and admin review.
==================================================================

Routes (all under /api/feedback):
  POST   /api/feedback              — analyst submits feedback
  GET    /api/feedback              — admin lists all feedback (with filters)
  PATCH  /api/feedback/{id}         — admin approves / rejects
  GET    /api/feedback/{id}         — get single feedback record
  GET    /api/feedback/export/csv   — admin exports all as CSV

Storage: Postgres (SQLAlchemy 2.0). Schema is owned by Alembic.
"""

import csv
import io
import json
from datetime import datetime
from pathlib import Path
from typing import Optional, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import select, update, func

from auth import require_analyst, require_admin, get_role
from db.engine import SessionLocal
from db.models import Feedback

router = APIRouter()

# ── Paths (admin.html lives in project root) ───────────────────────────────────
_ERA_SERVER_DIR = Path(__file__).parent
_PROJECT_DIR    = _ERA_SERVER_DIR.parent

# Columns returned by the list/CSV endpoints (matches the old SELECT order).
_LIST_COLUMNS = [
    "id", "ticker", "company_name", "model_name", "field_name",
    "current_value", "suggested_value", "note",
    "status", "reviewer_note", "submitted_at", "reviewed_at",
]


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


_FULL_COLUMNS = [
    "id", "ticker", "company_name", "model_name", "field_name",
    "current_value", "suggested_value", "note", "valuation_json",
    "status", "reviewer_note", "submitted_at", "reviewed_at",
]


def _obj_to_dict(obj: Feedback, columns) -> dict:
    return {c: getattr(obj, c) for c in columns}


def _row_to_dict(obj: Feedback) -> dict:
    d = _obj_to_dict(obj, _FULL_COLUMNS)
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
    with SessionLocal() as s:
        obj = Feedback(
            ticker=ticker,
            company_name=body.company_name,
            model_name=body.model_name,
            field_name=body.field_name,
            current_value=body.current_value,
            suggested_value=body.suggested_value,
            note=body.note,
            valuation_json=vj,
            status="pending",
            submitted_at=now,
        )
        s.add(obj)
        s.flush()
        new_id = obj.id
        s.commit()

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
    conditions = []
    if status:
        conditions.append(Feedback.status == status)
    if ticker:
        conditions.append(Feedback.ticker == ticker.upper())

    with SessionLocal() as s:
        stmt = select(Feedback)
        if conditions:
            stmt = stmt.where(*conditions)
        stmt = stmt.order_by(Feedback.submitted_at.desc()).limit(limit).offset(offset)
        rows = s.scalars(stmt).all()

        count_stmt = select(func.count()).select_from(Feedback)
        if conditions:
            count_stmt = count_stmt.where(*conditions)
        total = s.scalar(count_stmt)

    return {
        "total":  total,
        "limit":  limit,
        "offset": offset,
        "items":  [_obj_to_dict(r, _LIST_COLUMNS) for r in rows],
    }


# ══════════════════════════════════════════════════════════════════════════════
#  GET /api/feedback/{id}  — single record
# ══════════════════════════════════════════════════════════════════════════════
@router.get("/api/feedback/{fid}")
def get_feedback(fid: int, _role: str = Depends(require_admin)):
    with SessionLocal() as s:
        row = s.scalar(select(Feedback).where(Feedback.id == fid))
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
    with SessionLocal() as s:
        exists = s.scalar(select(Feedback.id).where(Feedback.id == fid))
        if not exists:
            raise HTTPException(status_code=404, detail=f"Feedback #{fid} not found")
        s.execute(
            update(Feedback)
            .where(Feedback.id == fid)
            .values(status=body.status, reviewer_note=body.reviewer_note, reviewed_at=now)
        )
        s.commit()

    return {"id": fid, "status": body.status, "reviewed_at": now}


# ══════════════════════════════════════════════════════════════════════════════
#  GET /api/feedback/export/csv  — CSV export for review in Excel
# ══════════════════════════════════════════════════════════════════════════════
@router.get("/api/feedback/export/csv")
def export_feedback_csv(_role: str = Depends(require_admin)):
    """Admin: download all feedback as CSV."""
    with SessionLocal() as s:
        rows = s.scalars(
            select(Feedback).order_by(Feedback.submitted_at.desc())
        ).all()

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["ID", "Ticker", "Company", "Model", "Field",
                     "Current Value", "Suggested Value", "Note",
                     "Status", "Reviewer Note", "Submitted At", "Reviewed At"])
    for r in rows:
        writer.writerow([getattr(r, c) for c in _LIST_COLUMNS])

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
