"""Admin Data-Quality panel API (shared-cache Postgres).

Reads the dq_issues / dq_runs tables that data_quality.py reconciles after each
validation run, and lets an admin re-run the checks on demand to confirm a fix.
All endpoints are admin-gated.
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, UploadFile, File, Form
from sqlalchemy import func, select

from user_auth_route import require_admin, require_data_admin
from admin_audit_log import audit_log
from db.engine import CacheSessionLocal
from db.models import DqIssue, DqRun, DataRun

router = APIRouter(prefix="/api/admin/dq", tags=["Data Quality (admin)"])

_REPO = Path(__file__).resolve().parent.parent
_SCRIPT = _REPO / "data_quality.py"
_MARKET_DB = _REPO / "india_market.duckdb"
_DQ_DB = _REPO / "data_quality.duckdb"
_API_ENV = (os.getenv("ERA_ROLE") or os.getenv("DB_TARGET") or "prod").strip().lower()
_UPLOAD_DIR = Path(os.getenv("ERA_UPLOAD_DIR") or (Path.home() / "era-logs" / "uploads"))
_S3_BUCKET = os.getenv("ERA_S3_BUCKET", "s3://era-market-db").rstrip("/")
_ALLOWED_UPLOAD_EXT = {".csv"}

# symbol → exchange (NSE/BSE), cached from the analytics DB. A flagged symbol not
# in `companies` (delisted/renamed, price-only) maps to None → shown as "—".
_ex_cache: dict = {}
_ex_cache_ts: float = 0.0
_EX_TTL = 600  # seconds


def _exchange_map() -> dict:
    global _ex_cache, _ex_cache_ts
    if _ex_cache and (time.time() - _ex_cache_ts) < _EX_TTL:
        return _ex_cache
    try:
        from db_connection import qry
        rows = qry("SELECT symbol, exchange FROM companies")
        _ex_cache = {sym: ex for sym, ex in rows}
        _ex_cache_ts = time.time()
    except Exception:  # noqa: BLE001 — enrichment is best-effort
        pass
    return _ex_cache


def _issue_dict(r: DqIssue, exmap: dict | None = None) -> dict:
    exmap = exmap if exmap is not None else _exchange_map()
    return {
        "issue_key": r.issue_key, "check": r.check_name, "severity": r.severity,
        "scope": r.scope, "symbol": r.symbol, "detail": r.detail, "value": r.value,
        "status": r.status,
        "exchange": (exmap.get(r.symbol) if r.symbol else None),
        "first_seen": r.first_seen.isoformat() if r.first_seen else None,
        "last_seen": r.last_seen.isoformat() if r.last_seen else None,
        "resolved_at": r.resolved_at.isoformat() if r.resolved_at else None,
    }


@router.get("/summary")
def dq_summary(_admin: dict = Depends(require_admin)):
    with CacheSessionLocal() as s:
        by = {}
        rows = s.execute(
            select(DqIssue.status, DqIssue.severity, func.count())
            .group_by(DqIssue.status, DqIssue.severity)).all()
        for status, sev, n in rows:
            by.setdefault(status or "open", {})[sev or "INFO"] = n
        last = s.execute(select(DqRun).order_by(DqRun.run_ts.desc()).limit(1)).scalars().first()
        last_run = None
        if last:
            last_run = {"run_ts": last.run_ts.isoformat(), "trigger": last.trigger,
                        "total": last.total, "errors": last.errors,
                        "warns": last.warns, "resolved": last.resolved}
        open_total = s.execute(
            select(func.count()).select_from(DqIssue).where(DqIssue.status == "open")).scalar()
    return {"counts": by, "open_total": open_total, "last_run": last_run}


@router.get("/issues")
def dq_issues(
    status:   Optional[str] = Query("open"),
    severity: Optional[str] = Query(None),
    check:    Optional[str] = Query(None),
    symbol:   Optional[str] = Query(None),
    exchange: Optional[str] = Query(None),   # NSE | BSE | NONE (— / not in companies)
    limit:    int = Query(200, le=1000),
    offset:   int = Query(0),
    _admin:   dict = Depends(require_admin),
):
    with CacheSessionLocal() as s:
        stmt = select(DqIssue)
        if status and status != "all":
            stmt = stmt.where(DqIssue.status == status)
        if severity:
            stmt = stmt.where(DqIssue.severity == severity)
        if check:
            stmt = stmt.where(DqIssue.check_name == check)
        if symbol:
            stmt = stmt.where(DqIssue.symbol == symbol.upper())
        total = s.execute(
            select(func.count()).select_from(stmt.subquery())).scalar()
        rows = s.execute(
            stmt.order_by(DqIssue.severity.desc(), DqIssue.last_seen.desc())
            .limit(limit).offset(offset)).scalars().all()
    exmap = _exchange_map()
    items = [_issue_dict(r, exmap) for r in rows]
    if exchange:
        want = exchange.upper()
        items = [i for i in items if (i["exchange"] or "NONE").upper() == want]
    return {"total": total, "items": items}


@router.post("/recheck")
def dq_recheck(symbol: Optional[str] = Query(None), _admin: dict = Depends(require_admin)):
    """Re-run the full validation now (trigger=manual), then return the issues for
    the given symbol (or the summary). Lets an admin confirm a data fix landed —
    fixed issues flip to status=resolved with a timestamp."""
    if not _SCRIPT.exists() or not _MARKET_DB.exists():
        raise HTTPException(503, "data_quality.py or india_market.duckdb not found on server")
    try:
        subprocess.run(
            [sys.executable, str(_SCRIPT), "--db", str(_MARKET_DB),
             "--dq-db", str(_DQ_DB), "--trigger", "manual", "--no-alert"],
            capture_output=True, text=True, timeout=180, check=False)
    except subprocess.TimeoutExpired:
        raise HTTPException(504, "data-quality run timed out")
    with CacheSessionLocal() as s:
        stmt = select(DqIssue)
        if symbol:
            stmt = stmt.where(DqIssue.symbol == symbol.upper())
        else:
            stmt = stmt.where(DqIssue.status == "open")
        rows = s.execute(stmt.order_by(DqIssue.last_seen.desc()).limit(200)).scalars().all()
    exmap = _exchange_map()
    return {"reran": True, "symbol": symbol, "items": [_issue_dict(r, exmap) for r in rows]}


@router.post("/{issue_key}/upload")
async def dq_upload(issue_key: str, request: Request,
                    file: UploadFile = File(...), table: str = Form("financials"),
                    note: str = Form(""), review: bool = Form(False),
                    _admin: dict = Depends(require_data_admin)):
    """Upload a CSV to resolve a flagged issue the scraper can't fetch. Stores the
    file, archives it to S3, and enqueues a `file_ingest` job that ingests the rows
    (via copy-swap + change-log) and marks the issue resolved."""
    if table not in ("financials", "prices", "shareholding"):
        raise HTTPException(422, "table must be financials|prices|shareholding")
    ext = Path(file.filename or "").suffix.lower()
    if ext not in _ALLOWED_UPLOAD_EXT:
        raise HTTPException(422, f"only {sorted(_ALLOWED_UPLOAD_EXT)} supported for ingest")
    with CacheSessionLocal() as s:
        if not s.get(DqIssue, issue_key):
            raise HTTPException(404, "issue not found")

    safe = "".join(c for c in (file.filename or "upload.csv") if c.isalnum() or c in "._-")
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dest_dir = _UPLOAD_DIR / issue_key
    dest_dir.mkdir(parents=True, exist_ok=True)
    local_path = dest_dir / f"{ts}__{safe}"
    local_path.write_bytes(await file.read())

    archive_s3 = f"{_S3_BUCKET}/uploads/{issue_key}/{ts}__{safe}"
    try:
        subprocess.run(["aws", "s3", "cp", str(local_path), archive_s3],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:  # noqa: BLE001 — archive is best-effort; local copy drives the ingest
        archive_s3 = None

    run_id = uuid.uuid4().hex
    with CacheSessionLocal() as s:
        it = s.get(DqIssue, issue_key)
        it.assigned_file_s3 = archive_s3 or str(local_path)
        it.resolution_status = "file_uploaded"
        if note:
            it.resolution_note = note
        s.add(DataRun(id=run_id, job_type="file_ingest", status="queued", trigger="manual",
                      env=_API_ENV, triggered_by=(_admin or {}).get("id"),
                      triggered_by_email=(_admin or {}).get("email"),
                      params={"mode": "ingest", "review": review, "source": str(local_path),
                              "table": table, "issue_key": issue_key,
                              "resolved_by": (_admin or {}).get("email"), "archive_s3": archive_s3},
                      queued_at=datetime.now(timezone.utc)))
        s.commit()
    audit_log(_admin, "dq.upload", request=request,
              params={"issue_key": issue_key, "table": table, "file": safe, "run_id": run_id})
    return {"ok": True, "run_id": run_id, "stored": archive_s3 or str(local_path), "status": "queued"}
