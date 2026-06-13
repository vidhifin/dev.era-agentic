"""Admin Data-Quality panel API (shared-cache Postgres).

Reads the dq_issues / dq_runs tables that data_quality.py reconciles after each
validation run, and lets an admin re-run the checks on demand to confirm a fix.
All endpoints are admin-gated.
"""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select

from user_auth_route import require_admin
from db.engine import CacheSessionLocal
from db.models import DqIssue, DqRun

router = APIRouter(prefix="/api/admin/dq", tags=["Data Quality (admin)"])

_REPO = Path(__file__).resolve().parent.parent
_SCRIPT = _REPO / "data_quality.py"
_MARKET_DB = _REPO / "india_market.duckdb"
_DQ_DB = _REPO / "data_quality.duckdb"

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
