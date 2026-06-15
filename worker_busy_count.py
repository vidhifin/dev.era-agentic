#!/usr/bin/env python3
"""Print the count of 'running' data_runs for THIS env (role from ERA_ROLE/DB_TARGET).

Used by the deploy workflows to decide whether to reload the data-worker: reload
only when this prints 0 (idle), so a deploy never kills an in-flight copy-swap.
On ANY error it prints a large sentinel (999) so the caller treats the worker as
busy and skips the reload — we never reload a worker we can't prove is idle.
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
except Exception as e:  # noqa: BLE001 — fail safe: unknown ⇒ "busy" ⇒ skip reload
    print(f"worker_busy_count error: {e}", file=sys.stderr)
    print(999)
