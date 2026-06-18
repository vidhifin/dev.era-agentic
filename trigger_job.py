#!/usr/bin/env python3
"""Enqueue a Data-Ops job for THIS env's worker — the one entrypoint every
cron/maintenance script uses instead of writing the analytics DB itself.

This is the CLI twin of the admin console's POST /api/admin/data/run: it inserts
a `data_runs` row (shared-cache Postgres) and the single per-env worker executes
it through the copy-swap engine. So there is ONE write path (the worker →
swap_writer), ONE place the live DB is resolved (db_config.resolve_live_db, by
role), and ONE audit of who/when/output (`data_runs`: trigger, triggered_by,
queued/started/finished, exit_code, host, rows_*, log_excerpt). No script
hardcodes a DB path, stops the API, or writes in place any more.

Env:
  ERA_ROLE / DB_TARGET   dev|prod — which env's queue to enqueue into (default prod)

Usage:
  trigger_job.py <job_type> [--name <caller>] [--wait] [--timeout SECS]
                 [--symbols-file F] [--date-from D] [--date-to D]
                 [--merge-mode overwrite|append|coalesce]
                 [--chunk-size N] [--chunk-delay S] [--param k=v ...]
                 [--confirm-prod-write]

  # write jobs targeting PROD refuse to enqueue without --confirm-prod-write,
  # mirroring the API guard, so a misconfigured cron can't silently hit prod.

Exit codes (with --wait): 0 success/applied; 2 needs_review; 1 failed/cancelled/
timeout/error. Without --wait: 0 once enqueued.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))
sys.path.insert(0, str(_HERE / "era-server"))

import db_config  # type: ignore — role + DB resolution (single source of truth)

_TERMINAL = {"success", "applied", "failed", "cancelled", "needs_review"}
_OK = {"success", "applied"}


def _parse_args(argv=None):
    ap = argparse.ArgumentParser(description="Enqueue a Data-Ops job for this env's worker.")
    ap.add_argument("job_type", help="registry key, e.g. price_fill_gap, financials_refresh, splits_bonuses")
    ap.add_argument("--name", default=None, help="caller label for the audit (default: argv0 basename)")
    ap.add_argument("--wait", action="store_true", help="block until the run reaches a terminal state")
    ap.add_argument("--timeout", type=int, default=7200, help="--wait timeout in seconds (default 7200)")
    ap.add_argument("--poll", type=float, default=10.0, help="--wait poll interval seconds (default 10)")
    ap.add_argument("--symbols-file", default=None, help="newline-delimited symbols to scope the job")
    ap.add_argument("--date-from", default=None)
    ap.add_argument("--date-to", default=None)
    ap.add_argument("--merge-mode", default=None, choices=("overwrite", "append", "coalesce"))
    ap.add_argument("--chunk-size", type=int, default=None)
    ap.add_argument("--chunk-delay", type=float, default=None)
    ap.add_argument("--param", action="append", default=[], metavar="k=v",
                    help="extra param (repeatable)")
    ap.add_argument("--confirm-prod-write", action="store_true",
                    help="required for a write job in the prod env")
    ap.add_argument("--priority", type=int, default=100,
                    help="queue priority; higher = picked sooner (default 100). "
                         "Use a low value (e.g. 10) for long bulk backfills so crons "
                         "and ad-hoc jobs jump ahead.")
    return ap.parse_args(argv)


def _build_params(args) -> dict:
    params: dict = {}
    if args.symbols_file:
        syms = [s.strip() for s in Path(args.symbols_file).read_text().splitlines() if s.strip()]
        if syms:
            params["symbols"] = syms
    if args.date_from:
        params["date_from"] = args.date_from
    if args.date_to:
        params["date_to"] = args.date_to
    if args.merge_mode:
        params["merge_mode"] = args.merge_mode
    if args.chunk_size is not None:
        params["chunk_size"] = args.chunk_size
    if args.chunk_delay is not None:
        params["chunk_delay"] = args.chunk_delay
    for kv in args.param:
        k, _, v = kv.partition("=")
        if k.strip():
            params[k.strip()] = v.strip()
    return params


def main(argv=None) -> int:
    args = _parse_args(argv)
    caller = args.name or Path(sys.argv[0]).name or "cron"
    role = db_config.current_role()

    # Validate job_type + enforce the prod-write guard FIRST (only needs the job
    # registry, no Postgres), so a bad invocation fails fast and cheap.
    from db.job_types import get_spec             # type: ignore
    spec = get_spec(args.job_type)
    if not spec:
        print(f"[trigger_job] unknown job_type: {args.job_type}", file=sys.stderr)
        return 1
    if spec.needs_write_lock and role == "prod" and not args.confirm_prod_write:
        print("[trigger_job] refusing: this writes the PROD market DB — pass "
              "--confirm-prod-write (or run with ERA_ROLE=dev).", file=sys.stderr)
        return 1

    # Postgres-backed imports, deferred so --help / a bad job_type need no DB.
    from db.engine import CacheSessionLocal       # type: ignore
    from db.models import DataRun                 # type: ignore

    params = _build_params(args)
    run_id = uuid.uuid4().hex
    try:
        with CacheSessionLocal() as s:
            s.add(DataRun(
                id=run_id, job_type=args.job_type, status="queued", trigger="cron",
                env=role, triggered_by=f"cron:{caller}",
                params=params or None,
                symbols_count=(len(params["symbols"]) if params.get("symbols") else None),
                priority=args.priority,
                lane=spec.effective_lane,
                queued_at=datetime.now(timezone.utc),
            ))
            s.commit()
    except Exception as e:  # noqa: BLE001
        print(f"[trigger_job] enqueue FAILED ({caller}/{role}/{args.job_type}): {e}", file=sys.stderr)
        return 1

    print(f"[trigger_job] queued {args.job_type} id={run_id} env={role} by=cron:{caller}", flush=True)
    if not args.wait:
        return 0

    # Block until terminal (the worker drives execution + records who/when/output).
    deadline = time.time() + args.timeout
    last = None
    while time.time() < deadline:
        time.sleep(args.poll)
        try:
            with CacheSessionLocal() as s:
                r = s.get(DataRun, run_id)
                status, exit_code, error, excerpt = (
                    r.status, r.exit_code, r.error, r.log_excerpt) if r else (None, None, None, None)
        except Exception as e:  # noqa: BLE001 — transient PG blip; keep waiting
            print(f"[trigger_job] poll error: {e}", file=sys.stderr)
            continue
        if status != last:
            print(f"[trigger_job] {run_id} → {status}", flush=True)
            last = status
        if status in _TERMINAL:
            if excerpt:
                print(f"[trigger_job] log excerpt:\n{excerpt[-2000:]}", flush=True)
            if status in _OK:
                return 0
            if status == "needs_review":
                print(f"[trigger_job] {run_id} parked at needs_review (not auto-applied).", file=sys.stderr)
                return 2
            print(f"[trigger_job] {run_id} {status} (rc={exit_code}): {error or ''}", file=sys.stderr)
            return 1

    print(f"[trigger_job] timed out after {args.timeout}s waiting on {run_id} "
          f"(last status={last}); the worker may still finish it.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
