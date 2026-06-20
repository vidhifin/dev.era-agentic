"""Admin Data-Operations console API (shared-cache Postgres).

Phase 1 (read-only): surfaces the data_runs history that cron_run_logger.py (and
later the job worker) write — so an admin sees, per section/cron, when it last
ran, how it was triggered (manual/cron), dev/prod, success/failed, rows fetched,
S3 path, and errors. All endpoints are data-admin-gated (admin ∪ data_admin),
verified server-side from the signed JWT.

Triggering, editing, revert and uploads land in later phases.
"""
from __future__ import annotations

import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Any

import csv
import io
import json as _json

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, UploadFile, File
from pydantic import BaseModel
from sqlalchemy import func, select, update

from user_auth_route import require_data_admin, require_step_up
from admin_audit_log import audit_log
from db.engine import CacheSessionLocal
from db.models import DataRun, ChangelogEntry
from db.job_types import all_specs, JOB_TYPES, get_spec

# Editable table/column allowlist lives with the applier (repo root).
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    from apply_edit import ALLOW as _EDIT_ALLOW       # type: ignore
except Exception:  # noqa: BLE001 — keep the router importable even if optional dep missing
    _EDIT_ALLOW = {}

router = APIRouter(prefix="/api/admin/data", tags=["Data Operations (admin)"])

_LOG_TAIL_BYTES = 16_384   # how much of a run's log file to return
# This API's environment — recorded on enqueued runs so the matching per-env
# worker (era-data-worker) claims them and writes that env's DB.
_API_ENV = (os.getenv("ERA_ROLE") or os.getenv("DB_TARGET") or "prod").strip().lower()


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
        "result": r.result,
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


@router.get("/doc-coverage")
def doc_coverage(_admin: dict = Depends(require_data_admin)):
    """DocRAG coverage from era_docs (read-only): per exchange + doc_type the counts
    by status, distinct symbols, latest doc_date; plus per-exchange ingested/failed
    totals and total chunks. Feeds the admin coverage view + the retry-failed job."""
    import duckdb  # noqa: PLC0415
    import db_config  # noqa: PLC0415 — repo root on sys.path (above)
    path = db_config.resolve_docs_db(for_write=False)
    if not os.path.exists(path):
        return {"error": "era_docs not found", "db": path}
    con = duckdb.connect(path, read_only=True)
    try:
        by = con.execute("""
            SELECT COALESCE(exchange,'?') AS exchange, doc_type, status,
                   COUNT(*) AS docs, COUNT(DISTINCT symbol) AS symbols, MAX(doc_date) AS latest
            FROM doc_registry GROUP BY 1,2,3 ORDER BY 1,2,3
        """).fetchall()
        totals = con.execute("""
            SELECT COALESCE(exchange,'?') AS exchange,
                   COUNT(*) FILTER (WHERE status='ingested')  AS ingested,
                   COUNT(*) FILTER (WHERE status<>'ingested') AS failed,
                   COUNT(DISTINCT symbol) AS symbols
            FROM doc_registry GROUP BY 1 ORDER BY 1
        """).fetchall()
        chunks = con.execute("SELECT COUNT(*) FROM doc_chunks").fetchone()[0]
    finally:
        con.close()
    bc = ["exchange", "doc_type", "status", "docs", "symbols", "latest"]
    tc = ["exchange", "ingested", "failed", "symbols"]
    return {
        "by_exchange_type":  [dict(zip(bc, r)) for r in by],
        "totals_by_exchange": [dict(zip(tc, r)) for r in totals],
        "total_chunks": chunks, "db": path,
    }


# ── Admin DB & Backup console (Step 13) ───────────────────────────────────────
def _live_paths() -> dict[str, str]:
    """The two writable live DuckDB files for THIS env (Admin DB console targets)."""
    import db_config  # repo root on sys.path
    return {
        "india_market": db_config.resolve_live_db(_API_ENV),
        "era_docs":     db_config.resolve_docs_db(_API_ENV, for_write=True),
    }


@router.get("/disk")
def disk(_admin: dict = Depends(require_data_admin)):
    """Live server-disk usage for the analytics-DB volume + each live DB's size.
    Always shown in the console so an admin can see headroom before a swap/restore."""
    import shutil  # noqa: PLC0415
    paths = _live_paths()
    anchor = os.path.dirname(paths["india_market"])
    du = shutil.disk_usage(anchor)
    dbs = []
    for name, p in paths.items():
        sz = os.path.getsize(p) if os.path.exists(p) else None
        dbs.append({"db": name, "path": p, "exists": sz is not None, "size_bytes": sz})
    return {
        "env": _API_ENV, "mount": anchor,
        "total_bytes": du.total, "used_bytes": du.used, "free_bytes": du.free,
        "used_pct": round(du.used / du.total * 100, 1) if du.total else None,
        "databases": dbs,
    }


@router.get("/backups")
def list_backups(db: Optional[str] = Query(None, description="filter: india_market|era_docs"),
                 limit: int = Query(50, le=200),
                 _admin: dict = Depends(require_data_admin)):
    """Versioned S3 backup manifest (newest first), optionally filtered by DB.
    Restorable in any env (a prod snapshot can seed dev and vice-versa)."""
    from db.models import DbBackup  # noqa: PLC0415
    out = []
    with CacheSessionLocal() as s:
        q = select(DbBackup).order_by(DbBackup.created_at.desc()).limit(limit)
        if db:
            q = select(DbBackup).where(DbBackup.db == db).order_by(
                DbBackup.created_at.desc()).limit(limit)
        for b in s.execute(q).scalars().all():
            out.append({
                "id": b.id, "db": b.db, "env": b.env,
                "s3_bucket": b.s3_bucket, "s3_key": b.s3_key,
                "size_bytes": b.size_bytes, "sha256": b.sha256,
                "note": b.note, "created_by": b.created_by, "run_id": b.run_id,
                "created_at": b.created_at.isoformat() if b.created_at else None,
            })
    return {"backups": out, "env": _API_ENV}


def _enqueue(job_type: str, params: dict, admin: dict, request: Request,
             *, lane: str) -> dict:
    """Insert a queued DataRun for this env's worker and audit it."""
    run_id = uuid.uuid4().hex
    with CacheSessionLocal() as s:
        s.add(DataRun(
            id=run_id, job_type=job_type, status="queued", trigger="manual",
            env=_API_ENV, triggered_by=(admin or {}).get("id"),
            triggered_by_email=(admin or {}).get("email"),
            params=params or None, priority=params.get("priority", 100), lane=lane,
            queued_at=datetime.now(timezone.utc)))
        s.commit()
    audit_log(admin, f"data.{job_type}", request=request,
              params={"run_id": run_id, **{k: params.get(k) for k in ("db", "s3_key")}})
    return {"id": run_id, "status": "queued", "env": _API_ENV}


class BackupRequest(BaseModel):
    db: str                                   # india_market | era_docs
    note: Optional[str] = None


@router.post("/db/backup")
def db_backup(req: BackupRequest, request: Request,
              _admin: dict = Depends(require_data_admin)):
    """Snapshot a live DB to versioned S3 (read-only, no downtime)."""
    if req.db not in ("india_market", "era_docs"):
        raise HTTPException(422, "db must be india_market | era_docs")
    params = {"db": req.db, "actor": (_admin or {}).get("email")}
    if req.note:
        params["note"] = req.note
    return _enqueue("db_backup", params, _admin, request, lane="compute")


class RestoreRequest(BaseModel):
    db: str                                   # india_market | era_docs
    s3_key: str
    expect_sha256: Optional[str] = None
    confirm_prod_write: bool = False


@router.post("/db/restore")
def db_restore(req: RestoreRequest, request: Request,
               _admin: dict = Depends(require_step_up)):   # destructive → step-up
    """Restore a versioned S3 snapshot over the live DB (atomic swap, .prev rollback).
    Destructive: step-up token required; prod also needs confirm_prod_write; refuses
    if the volume lacks headroom for the copy-swap + download."""
    if req.db not in ("india_market", "era_docs"):
        raise HTTPException(422, "db must be india_market | era_docs")
    if _API_ENV == "prod" and not req.confirm_prod_write:
        raise HTTPException(422, "restore overwrites the PRODUCTION DB — set confirm_prod_write=true")
    # disk pre-flight: copy-swap copies live→scratch and db_admin downloads the
    # snapshot — peak ~ (1 copy + 1 download) on top of live. Refuse early if tight.
    import shutil  # noqa: PLC0415
    target = _live_paths()[req.db]
    ratio = float(os.getenv("ERA_RESTORE_MIN_FREE_RATIO", "2.4"))
    if os.path.exists(target):
        live_sz = os.path.getsize(target)
        free = shutil.disk_usage(os.path.dirname(target)).free
        if free < live_sz * ratio:
            raise HTTPException(409,
                f"insufficient disk for restore: free {free/1e9:.1f} GB < "
                f"{ratio}× live {live_sz/1e9:.1f} GB")
    lane = "docs_write" if req.db == "era_docs" else "india_write"
    params = {"db": req.db, "s3_key": req.s3_key, "priority": 100}
    if req.expect_sha256:
        params["expect_sha256"] = req.expect_sha256
    return _enqueue("db_restore", params, _admin, request, lane=lane)


class ResetEmptyRequest(BaseModel):
    db: str                                   # india_market | era_docs


@router.post("/db/reset-empty")
def db_reset_empty(req: ResetEmptyRequest, request: Request,
                   _admin: dict = Depends(require_step_up)):   # destructive → step-up
    """Replace a live DB with a fresh schema-only shell. DEV-ONLY."""
    if _API_ENV == "prod":
        raise HTTPException(403, "reset-to-empty is DEV-ONLY — refused on prod")
    if req.db not in ("india_market", "era_docs"):
        raise HTTPException(422, "db must be india_market | era_docs")
    lane = "docs_write" if req.db == "era_docs" else "india_write"
    return _enqueue("db_reset_empty", {"db": req.db, "priority": 100},
                    _admin, request, lane=lane)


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


class RunRequest(BaseModel):
    job_type: str
    confirm_prod_write: bool = False
    # Phase-3 conditional inputs (accepted + stored now; honored by the worker later)
    symbols: Optional[list[str]] = None
    saved_filter_id: Optional[str] = None
    date_from: Optional[str] = None
    date_to: Optional[str] = None
    merge_mode: Optional[str] = None          # overwrite | append | coalesce
    review: bool = False
    chunk_size: Optional[int] = None
    chunk_delay: Optional[float] = None
    # doc_ingest (DocRAG) scoping — threaded to the worker via params
    scope: Optional[str] = None               # company | sector | all
    sector: Optional[str] = None              # sector name when scope=sector (NSE only)
    exchange: Optional[str] = None            # NSE | BSE (P1 = NSE)
    priority: int = 100                       # higher = picked sooner; bulk backfills use low (e.g. 10)


@router.post("/run")
def trigger_run(req: RunRequest, request: Request, _admin: dict = Depends(require_data_admin)):
    """Enqueue a data-fetch run for this env's worker. Never blocks — the worker
    executes it (via copy-swap for write jobs). Write jobs targeting PROD require
    an explicit confirm_prod_write."""
    spec = get_spec(req.job_type)
    if not spec:
        raise HTTPException(422, f"unknown job_type: {req.job_type}")
    if spec.needs_write_lock and _API_ENV == "prod" and not req.confirm_prod_write:
        raise HTTPException(422, "this writes the PRODUCTION market DB — set confirm_prod_write=true")
    if req.merge_mode and req.merge_mode not in ("overwrite", "append", "coalesce"):
        raise HTTPException(422, "merge_mode must be overwrite | append | coalesce")

    run_id = uuid.uuid4().hex
    params = req.model_dump(exclude_none=True)
    params.pop("confirm_prod_write", None)
    params.pop("priority", None)              # a real column, not a worker param
    with CacheSessionLocal() as s:
        s.add(DataRun(
            id=run_id, job_type=req.job_type, status="queued", trigger="manual",
            env=_API_ENV, triggered_by=(_admin or {}).get("id"),
            triggered_by_email=(_admin or {}).get("email"),
            params=params or None,
            symbols_count=(len(req.symbols) if req.symbols else None),
            priority=req.priority,
            lane=spec.effective_lane,
            queued_at=datetime.now(timezone.utc),
        ))
        s.commit()
        ahead = s.execute(
            select(func.count()).select_from(DataRun)
            .where(DataRun.status == "queued", DataRun.env == _API_ENV)).scalar()
    audit_log(_admin, "data.run.enqueue", request=request,
              params={"run_id": run_id, "job_type": req.job_type, "env": _API_ENV,
                      "merge_mode": req.merge_mode, "symbols_count": params.get("symbols") and len(params["symbols"])})
    return {"id": run_id, "status": "queued", "env": _API_ENV, "queue_depth": ahead}


@router.post("/runs/{run_id}/cancel")
def cancel_run(run_id: str, request: Request, _admin: dict = Depends(require_data_admin)):
    """Request cancellation. Queued → cancelled immediately; running → flagged
    (the worker stops at the next safe point)."""
    with CacheSessionLocal() as s:
        r = s.get(DataRun, run_id)
        if not r:
            raise HTTPException(404, "run not found")
        if r.status == "queued":
            r.status = "cancelled"
            r.finished_at = datetime.now(timezone.utc)
        elif r.status == "running":
            r.cancel_requested = True
        s.commit()
        status = r.status
    audit_log(_admin, "data.run.cancel", request=request, params={"run_id": run_id})
    return {"id": run_id, "status": status, "cancel_requested": True}


@router.post("/runs/{run_id}/apply")
def apply_reviewed(run_id: str, request: Request, _admin: dict = Depends(require_step_up)):
    """Approve a needs_review run → enqueue a child run that actually applies it.
    Destructive → requires a fresh step-up token (X-Step-Up)."""
    with CacheSessionLocal() as s:
        r = s.get(DataRun, run_id)
        if not r:
            raise HTTPException(404, "run not found")
        if r.status != "needs_review":
            raise HTTPException(409, f"run is {r.status}, not needs_review")
        child_id = uuid.uuid4().hex
        params = dict(r.params or {})
        params["review"] = False                     # the real apply
        params["approved"] = True                    # bypass the force-review guard
        params["parent_id"] = run_id
        s.add(DataRun(id=child_id, job_type=r.job_type, status="queued", trigger="manual",
                      env=r.env, triggered_by=(_admin or {}).get("id"),
                      triggered_by_email=(_admin or {}).get("email"), params=params,
                      queued_at=datetime.now(timezone.utc)))
        r.status = "applied"
        s.commit()
    audit_log(_admin, "data.run.apply", request=request, params={"run_id": run_id, "child_id": child_id})
    return {"id": run_id, "status": "applied", "child_id": child_id}


@router.post("/runs/{run_id}/reject")
def reject_reviewed(run_id: str, request: Request, _admin: dict = Depends(require_data_admin)):
    with CacheSessionLocal() as s:
        r = s.get(DataRun, run_id)
        if not r:
            raise HTTPException(404, "run not found")
        if r.status != "needs_review":
            raise HTTPException(409, f"run is {r.status}, not needs_review")
        r.status = "cancelled"
        r.finished_at = datetime.now(timezone.utc)
        s.commit()
    audit_log(_admin, "data.run.reject", request=request, params={"run_id": run_id})
    return {"id": run_id, "status": "cancelled"}


class EditRequest(BaseModel):
    table: str
    pk: dict
    column: str
    new_value: Any = None
    confirm: bool = False        # required when editing prod (overwrite of existing data)
    review: bool = False         # dry-run first → needs_review → apply/reject


@router.post("/edit")
def edit_value(req: EditRequest, request: Request, _admin: dict = Depends(require_data_admin)):
    """Enqueue a single-cell edit. The worker applies it via copy-swap with a
    before/after change-log entry (so it's reviewable + revertible)."""
    spec = _EDIT_ALLOW.get(req.table)
    if not spec:
        raise HTTPException(422, f"table not editable: {req.table}")
    if req.column not in spec["cols"]:
        raise HTTPException(422, f"column not editable: {req.table}.{req.column}")
    if set(req.pk.keys()) != set(spec["pk"]):
        raise HTTPException(422, f"pk for {req.table} must be {spec['pk']}")
    if _API_ENV == "prod" and not req.confirm:
        raise HTTPException(422, "editing PROD data requires confirm=true")

    run_id = uuid.uuid4().hex
    params = {"mode": "edit", "review": req.review, "edits": [
        {"table": req.table, "pk": req.pk, "column": req.column, "new_value": req.new_value}]}
    with CacheSessionLocal() as s:
        s.add(DataRun(id=run_id, job_type="manual_edit", status="queued", trigger="manual",
                      env=_API_ENV, triggered_by=(_admin or {}).get("id"),
                      triggered_by_email=(_admin or {}).get("email"), params=params,
                      queued_at=datetime.now(timezone.utc)))
        s.commit()
    audit_log(_admin, "data.edit", request=request,
              params={"run_id": run_id, "table": req.table, "pk": req.pk, "column": req.column})
    return {"id": run_id, "status": "queued"}


@router.get("/changelog")
def list_changelog(
    run_id: Optional[str] = Query(None),
    table:  Optional[str] = Query(None),
    symbol: Optional[str] = Query(None),
    limit:  int = Query(100, le=500),
    offset: int = Query(0),
    _admin: dict = Depends(require_data_admin),
):
    with CacheSessionLocal() as s:
        stmt = select(ChangelogEntry)
        if run_id:
            stmt = stmt.where(ChangelogEntry.run_id == run_id)
        if table:
            stmt = stmt.where(ChangelogEntry.table_name == table)
        if symbol:
            stmt = stmt.where(ChangelogEntry.pk_json.ilike(f'%"{symbol.upper()}"%'))
        total = s.execute(select(func.count()).select_from(stmt.subquery())).scalar()
        rows = s.execute(stmt.order_by(ChangelogEntry.ts.desc()).limit(limit).offset(offset)).scalars().all()
        items = [{"id": r.id, "run_id": r.run_id, "table": r.table_name, "pk": r.pk_json,
                  "column": r.column_name, "old_value": r.old_value, "new_value": r.new_value,
                  "s3_path": r.s3_path, "reverted": r.reverted, "reverted_run_id": r.reverted_run_id,
                  "ts": r.ts.isoformat() if r.ts else None} for r in rows]
    return {"total": total, "items": items}


class RevertRequest(BaseModel):
    entry_ids: list[int]
    confirm: bool = False


@router.post("/changelog/revert")
def revert_changes(req: RevertRequest, request: Request, _admin: dict = Depends(require_step_up)):
    """Enqueue a revert — re-applies the previous value(s) as a NEW logged change
    (itself revertible). Destructive → requires a fresh step-up token (X-Step-Up)."""
    if not req.entry_ids:
        raise HTTPException(422, "no entry_ids")
    if _API_ENV == "prod" and not req.confirm:
        raise HTTPException(422, "reverting PROD data requires confirm=true")
    run_id = uuid.uuid4().hex
    params = {"mode": "revert", "entry_ids": req.entry_ids}
    with CacheSessionLocal() as s:
        s.add(DataRun(id=run_id, job_type="revert", status="queued", trigger="manual",
                      env=_API_ENV, triggered_by=(_admin or {}).get("id"),
                      triggered_by_email=(_admin or {}).get("email"), params=params,
                      queued_at=datetime.now(timezone.utc)))
        s.commit()
    audit_log(_admin, "data.revert", request=request,
              params={"run_id": run_id, "entry_ids": req.entry_ids})
    return {"id": run_id, "status": "queued"}


@router.get("/runs/{run_id}/review.csv")
def export_review(run_id: str, _admin: dict = Depends(require_data_admin)):
    """Download a needs_review run's proposed changes as CSV for offline review
    (edit the new_value column, then re-upload via /review-apply)."""
    with CacheSessionLocal() as s:
        r = s.get(DataRun, run_id)
        if not r:
            raise HTTPException(404, "run not found")
        diff = []
        try:
            diff = _json.loads(r.log_excerpt or "{}").get("review_diff") or []
        except Exception:
            pass
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["table", "pk_json", "column", "old_value", "new_value"])
    for d in diff:
        w.writerow([d.get("table"), _json.dumps(d.get("pk")), d.get("column"),
                    d.get("old_value"), d.get("new_value")])
    return Response(content=buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="review_{run_id[:8]}.csv"'})


@router.post("/runs/{run_id}/review-apply")
async def review_apply_file(run_id: str, request: Request, file: UploadFile = File(...),
                            _admin: dict = Depends(require_step_up)):
    """Re-upload an edited review CSV → apply exactly those rows (change-logged).
    Destructive → step-up required."""
    with CacheSessionLocal() as s:
        r = s.get(DataRun, run_id)
        if not r:
            raise HTTPException(404, "run not found")
        if r.status != "needs_review":
            raise HTTPException(409, f"run is {r.status}, not needs_review")
        env = r.env
    text = (await file.read()).decode("utf-8", "replace")
    edits = []
    for row in csv.DictReader(io.StringIO(text)):
        try:
            pk = _json.loads(row["pk_json"])
        except Exception:
            raise HTTPException(422, "pk_json column is not valid JSON")
        nv = (row.get("new_value") or "").strip()
        edits.append({"table": row["table"], "pk": pk, "column": row["column"],
                      "new_value": (None if nv == "" else (float(nv) if _isnum(nv) else nv))})
    if not edits:
        raise HTTPException(422, "no rows in uploaded CSV")
    child_id = uuid.uuid4().hex
    with CacheSessionLocal() as s:
        s.add(DataRun(id=child_id, job_type="manual_edit", status="queued", trigger="manual",
                      env=env, triggered_by=(_admin or {}).get("id"),
                      triggered_by_email=(_admin or {}).get("email"),
                      params={"mode": "edit", "review": False, "approved": True,
                              "parent_id": run_id, "edits": edits},
                      queued_at=datetime.now(timezone.utc)))
        r = s.get(DataRun, run_id)
        r.status = "applied"
        s.commit()
    audit_log(_admin, "data.review.apply_file", request=request,
              params={"run_id": run_id, "child_id": child_id, "rows": len(edits)})
    return {"id": run_id, "status": "applied", "child_id": child_id, "rows": len(edits)}


def _isnum(s: str) -> bool:
    try:
        float(s)
        return True
    except ValueError:
        return False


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
