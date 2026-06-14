"""Change-log helpers for Data-Ops edits/reverts.

A change-log entry records a before/after of an overwrite of EXISTING analytics
data. The durable archive is a CSV in S3 (`s3://…/changelogs/<date>/<run>.csv`);
a browsable index is mirrored into the shared-cache Postgres `changelog_entries`.
Used by apply_edit.py (and, in Phase 5, the batch writers).
"""
from __future__ import annotations

import csv
import io
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

_S3_BUCKET = os.getenv("ERA_S3_BUCKET", "s3://era-market-db").rstrip("/")
_HERE = Path(__file__).resolve().parent


def should_log(old, new) -> bool:
    """True only for an overwrite of EXISTING good data — skip null/0 fills
    (the benign backfill case). Used by the batch writers; manual edits always log."""
    if old is None:
        return False
    try:
        if float(old) == 0.0:
            return False
    except (TypeError, ValueError):
        pass
    return str(old) != str(new)


def _s(v):
    return None if v is None else str(v)


def write_changelog_csv(entries: list[dict], run_id: str) -> str | None:
    """Write the before/after CSV to S3 (or a local ./changelogs fallback).
    entries: dicts with table_name, pk_json, column_name, old_value, new_value."""
    if not entries:
        return None
    now = datetime.now(timezone.utc)
    s3_path = f"{_S3_BUCKET}/changelogs/{now.strftime('%Y-%m-%d')}/{run_id}.csv"
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["table", "pk", "column", "old_value", "new_value", "run_id", "ts"])
    ts = now.isoformat()
    for e in entries:
        w.writerow([e["table_name"], e["pk_json"], e["column_name"],
                    _s(e["old_value"]), _s(e["new_value"]), run_id, ts])
    data = buf.getvalue().encode()
    try:
        subprocess.run(["aws", "s3", "cp", "-", s3_path], input=data, check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return s3_path
    except Exception:                       # aws missing / no creds → local fallback
        try:
            d = _HERE / "changelogs"
            d.mkdir(exist_ok=True)
            p = d / f"{run_id}.csv"
            p.write_bytes(data)
            return str(p)
        except Exception:
            return None


def mirror_to_postgres(entries: list[dict], run_id: str, s3_path: str | None) -> None:
    """Insert the entries into the browsable changelog_entries index (best-effort)."""
    if not entries:
        return
    try:
        sys.path.insert(0, str(_HERE / "era-server"))
        from db.engine import CacheSessionLocal       # type: ignore
        from db.models import ChangelogEntry           # type: ignore
        with CacheSessionLocal() as s:
            for e in entries:
                s.add(ChangelogEntry(
                    run_id=run_id, table_name=e["table_name"], pk_json=e["pk_json"],
                    column_name=e["column_name"], old_value=_s(e["old_value"]),
                    new_value=_s(e["new_value"]), s3_path=s3_path))
            s.commit()
    except Exception as ex:  # noqa: BLE001
        print(f"[changelog] postgres mirror skipped: {ex}", file=sys.stderr, flush=True)


def mark_reverted(entry_ids: list[int], reverted_run_id: str) -> None:
    """Flag the original entries as reverted (best-effort)."""
    if not entry_ids:
        return
    try:
        sys.path.insert(0, str(_HERE / "era-server"))
        from db.engine import CacheSessionLocal       # type: ignore
        from db.models import ChangelogEntry           # type: ignore
        from sqlalchemy import update
        with CacheSessionLocal() as s:
            s.execute(update(ChangelogEntry).where(ChangelogEntry.id.in_(entry_ids))
                      .values(reverted=True, reverted_run_id=reverted_run_id))
            s.commit()
    except Exception as ex:  # noqa: BLE001
        print(f"[changelog] mark_reverted skipped: {ex}", file=sys.stderr, flush=True)
