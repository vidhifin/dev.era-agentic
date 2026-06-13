"""Admin Data-Operations console API (shared-cache Postgres).

Phase 1 (read-only): surfaces the data_runs history that cron_run_logger.py (and
later the job worker) write — so an admin sees, per section/cron, when it last
ran, how it was triggered (manual/cron), dev/prod, success/failed, rows fetched,
S3 path, and errors. All endpoints are data-admin-gated (admin ∪ data_admin),
verified server-side from the signed JWT.

Triggering, editing, revert and uploads land in later phases.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import func, select

from user_auth_route import require_data_admin
from admin_audit_log import audit_log
from db.engine import CacheSessionLocal
from db.models import DataRun
from db.job_types import all_specs, JOB_TYPES

router = APIRouter(prefix="/api/admin/data", tags=["Data Operations (admin)"])

_LOG_TAIL_BYTES = 16_384   # how much of a run's log file to return


def _run_dict(r: DataRun) -> dict:
    spec = JOB_TYPES.get(r.job_type)
    return {
        "id": r.id,
        "job_type": r.job_type,
        "label": (spec.label if spec else r.job_type),
        "status": r.status,
        "trigger": r.trigger,
        "host": r.host,
        "env": r.env,
        "triggered_by_email": r.triggered_by_email,
        "params": r.params,
        "symbols_count": r.symbols_count,
        "rows_fetched": r.rows_fetched,
        "rows_affected": r.rows_affected,
        "s3_uploaded": r.s3_uploaded,
        "s3_path": r.s3_path,
        "changelog_path": r.changelog_path,
        "error": r.error,
        "exit_code": r.exit_code,
        "queued_at": r.queued_at.isoformat() if r.queued_at else None,
        "started_at": r.started_at.isoformat() if r.started_at else None,
        "finished_at": r.finished_at.isoformat() if r.finished_at else None,
    }


@router.get("/job-types")
def list_job_types(_admin: dict = Depends(require_data_admin)):
    """The job registry — drives which inputs the trigger UI shows per job."""
    return {"job_types": all_specs()}


@router.get("/sections")
def sections(_admin: dict = Depends(require_data_admin)):
    """One row per known job type with its MOST RECENT run (or null) — the
    'last fetch per section/cron' overview."""
    latest: dict[str, DataRun] = {}
    with CacheSessionLocal() as s:
        # DISTINCT ON (job_type) … ORDER BY job_type, queued_at DESC  → latest per type
        rows = s.execute(
            select(DataRun)
            .distinct(DataRun.job_type)
            .order_by(DataRun.job_type, DataRun.queued_at.desc())
        ).scalars().all()
        for r in rows:
            latest[r.job_type] = r
    out = []
    for spec in all_specs():
        r = latest.get(spec["key"])
        out.append({
            "key": spec["key"], "label": spec["label"],
            "description": spec["description"], "schedule": spec.get("schedule"),
            "needs_write_lock": spec["needs_write_lock"],
            "last_run": _run_dict(r) if r else None,
        })
    return {"sections": out}


@router.get("/runs")
def list_runs(
    job_type: Optional[str] = Query(None),
    status:   Optional[str] = Query(None),
    trigger:  Optional[str] = Query(None),   # manual | cron
    env:      Optional[str] = Query(None),    # dev | prod
    limit:    int = Query(100, le=500),
    offset:   int = Query(0),
    _admin:   dict = Depends(require_data_admin),
):
    with CacheSessionLocal() as s:
        stmt = select(DataRun)
        if job_type:
            stmt = stmt.where(DataRun.job_type == job_type)
        if status:
            stmt = stmt.where(DataRun.status == status)
        if trigger:
            stmt = stmt.where(DataRun.trigger == trigger)
        if env:
            stmt = stmt.where(DataRun.env == env)
        total = s.execute(select(func.count()).select_from(stmt.subquery())).scalar()
        rows = s.execute(
            stmt.order_by(DataRun.queued_at.desc()).limit(limit).offset(offset)
        ).scalars().all()
        items = [_run_dict(r) for r in rows]
    return {"total": total, "items": items}


@router.get("/runs/{run_id}")
def get_run(run_id: str, _admin: dict = Depends(require_data_admin)):
    with CacheSessionLocal() as s:
        r = s.get(DataRun, run_id)
        if not r:
            raise HTTPException(404, "run not found")
        d = _run_dict(r)
        d["log_excerpt"] = r.log_excerpt
        d["log_path"] = r.log_path
    return d


@router.get("/runs/{run_id}/log")
def get_run_log(run_id: str, request: Request, _admin: dict = Depends(require_data_admin)):
    """Tail the run's full log file (server-side). Audited — viewing logs is an
    infrequent, security-relevant action (unlike the polling list endpoints)."""
    with CacheSessionLocal() as s:
        r = s.get(DataRun, run_id)
        if not r:
            raise HTTPException(404, "run not found")
        log_path = r.log_path
        excerpt = r.log_excerpt
    audit_log(_admin, "data.run.log", request=request, params={"run_id": run_id})
    tail = excerpt or ""
    if log_path:
        p = Path(log_path)
        try:
            if p.is_file():
                with p.open("rb") as fh:
                    fh.seek(0, 2)
                    size = fh.tell()
                    fh.seek(max(0, size - _LOG_TAIL_BYTES))
                    tail = fh.read().decode("utf-8", "replace")
        except Exception:  # noqa: BLE001 — fall back to the stored excerpt
            pass
    return {"run_id": run_id, "log_path": log_path, "tail": tail}
