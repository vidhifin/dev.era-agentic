#!/usr/bin/env python3
"""Wrap a cron/data-fetch command so its run is recorded in the Data-Ops console.

Creates a `data_runs` row (status=running) before the job, runs the job, then
updates the row (success/failed, finished_at, exit code, a tail of the job's log,
and best-effort S3 path / row counts). Composes with the existing Slack summary
(`cron_notify.sh`/the .sh scripts post Slack themselves) — this only adds the
structured run-history row the console reads.

Usage (from crontab):
  cron_run_logger.py --job-type price_fill_gap --log /home/ubuntu/era-agentic/server_update.log \
      -- bash /home/ubuntu/era-agentic/server_update.sh

Graceful: if Postgres/era-server is unreachable, the JOB STILL RUNS — logging is
best-effort and never blocks or fails the underlying job. Exits with the job's
own exit code so cron/alerting still sees failures.
"""
from __future__ import annotations

import argparse
import os
import re
import socket
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

_HERE = Path(__file__).resolve().parent


def _load_env() -> None:
    """Load .env from the levels the rest of the stack uses (era-server/, repo root,
    $HOME) so DATABASE_URL_* resolve under cron's bare environment."""
    try:
        from dotenv import load_dotenv  # type: ignore
    except Exception:
        return
    for p in (_HERE / "era-server" / ".env", _HERE / ".env", Path.home() / ".env"):
        if p.exists():
            load_dotenv(p, override=False)


def _session_and_model():
    """Import the shared-cache session + DataRun model (era-server on path)."""
    sys.path.insert(0, str(_HERE / "era-server"))
    from db.engine import CacheSessionLocal       # type: ignore
    from db.models import DataRun                  # type: ignore
    return CacheSessionLocal, DataRun


def _now():
    return datetime.now(timezone.utc)


def _tail(path: str | None, nbytes: int = 8192) -> str:
    if not path:
        return ""
    p = Path(path)
    try:
        if not p.is_file():
            return ""
        with p.open("rb") as fh:
            fh.seek(0, 2)
            size = fh.tell()
            fh.seek(max(0, size - nbytes))
            return fh.read().decode("utf-8", "replace")
    except Exception:
        return ""


def _parse_signals(text: str) -> dict:
    """Best-effort scrape of an S3 path + a row count from the job's log tail.
    Structured results arrive via the Phase-2 worker; this is a heuristic."""
    out: dict = {}
    m = re.search(r"(s3://[^\s'\"]+)", text)
    if m:
        out["s3_path"] = m.group(1)
        out["s3_uploaded"] = True
    m = re.search(r"([\d,]+)\s+(?:rows|companies|split/bonus rows)\b", text)
    if m:
        try:
            out["rows_fetched"] = int(m.group(1).replace(",", ""))
        except ValueError:
            pass
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--job-type", required=True)
    ap.add_argument("--log", default=None, help="job's own logfile to tail for the excerpt")
    ap.add_argument("--trigger", default="cron")
    ap.add_argument("--ok-codes", default="0",
                    help="comma-separated exit codes treated as success (e.g. data_quality "
                         "exits 2 for a 'warnings' verdict — use --ok-codes 0,2)")
    ap.add_argument("cmd", nargs=argparse.REMAINDER,
                    help="the command to run, after a literal --")
    args = ap.parse_args()

    cmd = args.cmd
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    if not cmd:
        print("cron_run_logger: no command given after --", file=sys.stderr)
        return 2

    _load_env()
    run_id = uuid.uuid4().hex
    env = (os.getenv("ERA_ROLE") or os.getenv("DB_TARGET") or "").strip().lower() or None
    host = socket.gethostname()

    CacheSessionLocal = DataRun = None
    try:
        CacheSessionLocal, DataRun = _session_and_model()
    except Exception:
        CacheSessionLocal = None  # logging disabled; job still runs

    # 1) record start (best-effort)
    if CacheSessionLocal:
        try:
            with CacheSessionLocal() as s:
                s.add(DataRun(
                    id=run_id, job_type=args.job_type, status="running",
                    trigger=args.trigger, host=host, env=env,
                    triggered_by="cron", log_path=args.log,
                    queued_at=_now(), started_at=_now(),
                ))
                s.commit()
        except Exception:
            CacheSessionLocal = None  # don't try again on finish

    # 2) run the job (inherit stdout/stderr so the script's own redirects + Slack work)
    try:
        rc = subprocess.run(cmd).returncode
    except Exception as e:  # noqa: BLE001
        rc = 1
        sys.stderr.write(f"cron_run_logger: failed to launch job: {e}\n")

    ok_codes = {int(x) for x in str(args.ok_codes).split(",") if x.strip().lstrip("-").isdigit()}

    # 3) record finish (best-effort)
    if CacheSessionLocal:
        try:
            tail = _tail(args.log)
            sig = _parse_signals(tail)
            with CacheSessionLocal() as s:
                r = s.get(DataRun, run_id)
                if r:
                    r.status = "success" if rc in ok_codes else "failed"
                    r.finished_at = _now()
                    r.exit_code = rc
                    r.log_excerpt = tail[-8000:] if tail else None
                    if sig.get("s3_path"):
                        r.s3_path = sig["s3_path"]
                        r.s3_uploaded = True
                    if sig.get("rows_fetched") is not None:
                        r.rows_fetched = sig["rows_fetched"]
                    s.commit()
        except Exception:
            pass

    return rc


if __name__ == "__main__":
    sys.exit(main())
