"""Admin Completeness report API (shared-cache Postgres).

Reads the `stock_completeness` table that `data_quality.py`
(`check_stock_completeness`) full-replaces after each validation run. Per-stock
data-completeness score (0–100%) across financials + price + shareholding, all
active FY years, dead-date-aware. This is the pillar-1 (missing-entries) report
of the Data-Correctness Program. All endpoints are admin-gated.
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select, case, nullslast

from user_auth_route import require_admin
from db.engine import CacheSessionLocal
from db.models import StockCompleteness

router = APIRouter(prefix="/api/admin/completeness", tags=["Completeness (admin)"])


def _row_dict(r: StockCompleteness) -> dict:
    return {
        "symbol": r.symbol, "score": r.score,
        "expected": r.expected, "present": r.present,
        "missing_count": r.missing_count, "missing": r.missing_json or [],
        "first_fy": r.first_fy, "last_active_fy": r.last_active_fy,
        "is_dead": bool(r.is_dead), "exchange": r.exchange,
        "cap_category": r.cap_category,
        "computed_at": r.computed_at.isoformat() if r.computed_at else None,
    }


@router.get("/summary")
def completeness_summary(_admin: dict = Depends(require_admin)):
    """Headline stats: live/dead/never-loaded counts, avg score, score-bucket
    histogram, and when the report was last computed."""
    with CacheSessionLocal() as s:
        total = s.execute(select(func.count()).select_from(StockCompleteness)).scalar() or 0
        if not total:
            return {"total": 0, "computed_at": None, "live": 0, "dead": 0,
                    "never_loaded": 0, "avg_score": None, "buckets": {}, "missing_years": 0}

        # never-loaded = score IS NULL (no prices and no financials)
        never = s.execute(select(func.count()).select_from(StockCompleteness)
                          .where(StockCompleteness.score.is_(None))).scalar() or 0
        dead = s.execute(select(func.count()).select_from(StockCompleteness)
                         .where(StockCompleteness.is_dead.is_(True))).scalar() or 0
        # live = has a score AND not dead
        live_filter = (StockCompleteness.score.isnot(None)) & (StockCompleteness.is_dead.isnot(True))
        live = s.execute(select(func.count()).select_from(StockCompleteness)
                         .where(live_filter)).scalar() or 0
        avg = s.execute(select(func.avg(StockCompleteness.score)).where(live_filter)).scalar()
        miss_years = s.execute(select(func.count()).select_from(StockCompleteness)
                               .where(live_filter & (StockCompleteness.missing_count > 0))).scalar() or 0

        # score buckets over live stocks
        bucket = case(
            (StockCompleteness.score >= 99.999, "100"),
            (StockCompleteness.score >= 90, "90-99"),
            (StockCompleteness.score >= 75, "75-90"),
            (StockCompleteness.score >= 50, "50-75"),
            else_="<50",
        )
        brows = s.execute(
            select(bucket, func.count()).where(live_filter).group_by(bucket)).all()
        buckets = {b: n for b, n in brows}

        computed_at = s.execute(
            select(func.max(StockCompleteness.computed_at))).scalar()

    return {
        "total": total, "computed_at": computed_at.isoformat() if computed_at else None,
        "live": live, "dead": dead, "never_loaded": never,
        "avg_score": round(avg, 1) if avg is not None else None,
        "buckets": buckets, "missing_years": miss_years,
    }


@router.get("/stocks")
def completeness_stocks(
    exchange:     Optional[str] = Query(None),    # NSE | BSE
    cap_category: Optional[str] = Query(None),
    status:       Optional[str] = Query("live"),  # live | dead | never | all
    max_score:    Optional[float] = Query(None),  # only stocks at/below this score
    has_missing:  Optional[bool] = Query(None),   # missing_count > 0
    symbol:       Optional[str] = Query(None),
    sort:         str = Query("score"),           # score | missing_count | symbol
    order:        str = Query("asc"),             # asc | desc
    limit:        int = Query(200, le=2000),
    offset:       int = Query(0),
    _admin:       dict = Depends(require_admin),
):
    """Filterable, paginated per-stock list. Defaults to live stocks sorted by
    score ascending so the worst-covered ones surface first."""
    with CacheSessionLocal() as s:
        stmt = select(StockCompleteness)
        if status == "live":
            stmt = stmt.where(StockCompleteness.score.isnot(None),
                              StockCompleteness.is_dead.isnot(True))
        elif status == "dead":
            stmt = stmt.where(StockCompleteness.is_dead.is_(True))
        elif status == "never":
            stmt = stmt.where(StockCompleteness.score.is_(None))
        # status == "all" → no filter

        if exchange:
            stmt = stmt.where(StockCompleteness.exchange == exchange.upper())
        if cap_category:
            stmt = stmt.where(StockCompleteness.cap_category == cap_category)
        if max_score is not None:
            stmt = stmt.where(StockCompleteness.score <= max_score)
        if has_missing is True:
            stmt = stmt.where(StockCompleteness.missing_count > 0)
        elif has_missing is False:
            stmt = stmt.where(StockCompleteness.missing_count == 0)
        if symbol:
            stmt = stmt.where(StockCompleteness.symbol.ilike(f"%{symbol.upper()}%"))

        total = s.execute(select(func.count()).select_from(stmt.subquery())).scalar() or 0

        col = {"score": StockCompleteness.score,
               "missing_count": StockCompleteness.missing_count,
               "symbol": StockCompleteness.symbol}.get(sort, StockCompleteness.score)
        # NULLs last regardless of order, so live worst-first stays meaningful
        ordering = nullslast(col.asc()) if order == "asc" else nullslast(col.desc())
        rows = s.execute(
            stmt.order_by(ordering, StockCompleteness.symbol.asc())
            .limit(limit).offset(offset)).scalars().all()

    return {"total": total, "items": [_row_dict(r) for r in rows]}
