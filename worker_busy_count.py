#!/usr/bin/env python3
"""Print the count of 'running' data_runs for THIS env (role from ERA_ROLE/DB_TARGET).

Used by the deploy workflows to decide whether to reload the data-worker. The
caller reloads the worker UNLESS this prints a positive integer (a confirmed
in-flight job). On idle it prints 0; on ANY error it exits non-zero with NO count
on stdout — so the caller (which treats empty/non-numeric as "reload") never
leaves the worker stranded on stale code. Reloading mid-job is safe: the worker's
SIGTERM/SIGINT handler re-queues the running job rather than failing it.
"""
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))
sys.path.insert(0, str(_HERE / "era-server"))

try:
    import db_config  # type: ignore
    role = db_config.current_role()
    from db.engine import CacheSessionLocal  # type: ignore
    from db.models import DataRun            # type: ignore
    from sqlalchemy import select, func      # type: ignore
    with CacheSessionLocal() as s:
        n = s.execute(
            select(func.count()).select_from(DataRun).where(
                DataRun.status == "running", DataRun.env == role)).scalar()
    print(int(n or 0))
except Exception as e:  # noqa: BLE001 — error ⇒ emit no count ⇒ caller reloads
    # (idle/unknown → reload; the graceful re-queue handler protects any job, so we
    # never leave the worker on stale code because of a transient check failure).
    print(f"worker_busy_count error: {e}", file=sys.stderr)
    sys.exit(1)
