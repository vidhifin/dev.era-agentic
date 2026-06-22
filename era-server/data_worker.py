#!/usr/bin/env python3
"""Data-Ops job worker (one pm2 process per env: era-data-worker).

Drains the `data_runs` queue (shared-cache Postgres) for THIS env, running each
write job through the copy-swap engine so the API never goes down. Exactly one
worker per env + `FOR UPDATE SKIP LOCKED` claiming = a single DuckDB writer.

Env:
  ERA_ROLE / DB_TARGET   dev|prod — which env's queued rows this worker claims
  ERA_LIVE_DB            path to the live india_market.duckdb (default: realpath
                         of <repo>/india_market.duckdb)
  ERA_REOPEN_URLS        comma list of API /internal/db/reopen URLs (default by role)
  ERA_INTERNAL_TOKEN     shared token for the reopen endpoint
  ERA_WORKER_POLL        poll seconds (default 5)
"""
from __future__ import annotations

import os
import signal
import socket
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

_HERE = Path(__file__).resolve().parent          # era-server
_REPO = _HERE.parent
sys.path.insert(0, str(_HERE))

from db.engine import CacheSessionLocal           # type: ignore
from db.models import DataRun                     # type: ignore
from db.job_types import get_spec                 # type: ignore
from sqlalchemy import select

sys.path.insert(0, str(_REPO))
import swap_writer                                # type: ignore
import db_config                                  # type: ignore — single DB-path resolver

ROLE = (os.getenv("ERA_ROLE") or os.getenv("DB_TARGET") or "prod").strip().lower()
HOST = socket.gethostname()
POLL = float(os.getenv("ERA_WORKER_POLL", "5"))
TOKEN = os.getenv("ERA_INTERNAL_TOKEN", "").strip() or None
_DQ_DB = _REPO / "data_quality.duckdb"


def _live_db() -> str:
    # Single source of truth for the live DB path — role-aware, override-able,
    # never the deploy checkout symlink. (ERA_LIVE_DB → LOCAL_DB_PATH → role-
    # derived prod/dev file; see db_config.resolve_live_db.)
    return db_config.resolve_live_db(ROLE)


def _reopen_urls() -> list[str]:
    raw = os.getenv("ERA_REOPEN_URLS", "").strip()
    if raw:
        return [u.strip() for u in raw.split(",") if u.strip()]
    port = "5051" if ROLE == "dev" else "5050"
    return [f"http://127.0.0.1:{port}/internal/db/reopen"]


def _docs_db() -> str:
    # The docs DB this worker WRITES: prod → shared era_docs.duckdb, dev → its own
    # isolated era_docs_dev.duckdb (so a dev ingest never touches the prod corpus).
    # See db_config.resolve_docs_db.
    return db_config.resolve_docs_db(ROLE, for_write=True)


def _ensure_docs_db(path: str) -> None:
    """Create an EMPTY schema-only era_docs DB if it doesn't exist yet.
    Dev starts empty — we never copy the 7.7GB prod corpus; dev builds up its own
    small test corpus. Lets copy-swap have a 'live' file to copy → scratch → swap."""
    if os.path.exists(path):
        return
    try:
        import duckdb as _dd
        from ingest_company import SCHEMA_SQL   # repo root is on sys.path
        con = _dd.connect(path)
        con.execute(SCHEMA_SQL)
        con.close()
        print(f"[worker:{ROLE}] initialized empty era_docs DB at {path}", flush=True)
    except Exception as e:  # noqa: BLE001 — copy_swap will surface a clear error if still missing
        print(f"[worker:{ROLE}] could not init empty docs DB {path}: {e}", flush=True)


def _logical_db_path(db_name: str) -> str:
    """Resolve the writable live path for a logical DB name (Admin DB console).
    india_market → role-aware analytics file; era_docs → role-aware writable corpus
    (prod: shared era_docs.duckdb, dev: era_docs_dev.duckdb). Symmetric with the
    copy-swap target so backup snapshots exactly what restore would replace."""
    return _docs_db() if db_name == "era_docs" else _live_db()


def _docs_reopen_urls() -> list[str]:
    # No reopen needed for era_docs: every API consumer opens it per-request
    # read-only (no persistent/cached handle), so the atomic copy-swap rename is
    # picked up automatically on the next query. (Contrast india_market, which the
    # API holds open via a generation-counter handle and must be told to reopen.)
    return []


def _now():
    return datetime.now(timezone.utc)


_JOB_ROOT = None   # immutable code dir job subprocesses run from (Phase 2: version-pin)


def _job_root():
    """Resolve an IMMUTABLE code dir for job subprocesses (Phase 2 version-pinning).

    A deploy does `git reset --hard` on the live checkout; if jobs ran scripts
    straight from there, a deploy mid-run would swap code under a running job (the
    incident that started all this). Instead, at first use we materialize a DETACHED
    git worktree at the worker's current HEAD SHA and run every job subprocess from
    THERE. The live checkout can then move freely; an in-flight job's code is frozen.
    New code applies only when the worker is redeployed (new process → new worktree).
    Falls back to the live checkout if git/worktree is unavailable. Override the
    location with ERA_WORKTREE_BASE; disable pinning with ERA_PIN_JOB_CODE=0."""
    global _JOB_ROOT
    if _JOB_ROOT is not None:
        return _JOB_ROOT
    import subprocess
    if os.getenv("ERA_PIN_JOB_CODE", "1").strip().lower() not in ("1", "true", "yes", "on"):
        _JOB_ROOT = _REPO
        return _JOB_ROOT
    try:
        sha = subprocess.run(["git", "-C", str(_REPO), "rev-parse", "HEAD"],
                             capture_output=True, text=True, check=True).stdout.strip()
        base = Path(os.getenv("ERA_WORKTREE_BASE") or (_REPO.parent / "era-pipeline-wt"))
        wt = base / f"{ROLE}-{sha[:12]}"
        if not (wt / "batch_ingest.py").exists():
            base.mkdir(parents=True, exist_ok=True)
            subprocess.run(["git", "-C", str(_REPO), "worktree", "add", "--detach",
                            "--force", str(wt), sha], capture_output=True, text=True, check=True)
        if (wt / "batch_ingest.py").exists():
            _JOB_ROOT = wt
            print(f"[worker:{ROLE}] job code pinned to worktree {wt} @ {sha[:12]}", flush=True)
            _prune_worktrees(base, wt)
            return _JOB_ROOT
    except Exception as e:  # noqa: BLE001 — never block the worker on worktree issues
        print(f"[worker:{ROLE}] worktree pin failed ({e}); jobs run from live checkout {_REPO}", flush=True)
    _JOB_ROOT = _REPO
    return _JOB_ROOT


def _prune_worktrees(base, keep) -> None:
    """Remove stale per-SHA worktrees for THIS role (keep the current one)."""
    import subprocess
    try:
        subprocess.run(["git", "-C", str(_REPO), "worktree", "prune"],
                       capture_output=True, text=True)
        for d in base.glob(f"{ROLE}-*"):
            if d != keep and d.is_dir():
                subprocess.run(["git", "-C", str(_REPO), "worktree", "remove", "--force", str(d)],
                               capture_output=True, text=True)
    except Exception:  # noqa: BLE001
        pass


def _build_argv(spec, params: dict | None, run_id: str):
    """Return (argv, env_extra, ok_codes, result_path). Threads the conditional
    params (symbols subset, date range, merge mode, chunk size) into india_market.py
    flags per the spec's supports_* gates."""
    params = params or {}
    script = spec.argv[0]
    argv = [sys.executable, str(_job_root() / script), *spec.argv[1:]]   # Phase 2: pinned code
    ok_codes = (0,)
    result_path = None

    if spec.key == "data_quality":
        argv += ["--db", str(_live_db()), "--dq-db", str(_DQ_DB),
                 "--trigger", "manual", "--no-alert"]
        return argv, {}, (0, 2), None             # 2 = warnings verdict, not a failure

    if script == "apply_edit.py":
        # manual_edit / revert / file_ingest — write a spec file from params
        import json as _json
        result_path = f"/tmp/dataops_{run_id}.result.json"
        sp = {"mode": params.get("mode", "edit"), "run_id": run_id}
        for k in ("edits", "entry_ids", "source", "table", "issue_key", "resolved_by", "archive_s3"):
            if params.get(k) is not None:
                sp[k] = params[k]
        spec_path = f"/tmp/dataops_{run_id}.spec.json"
        with open(spec_path, "w") as fh:
            _json.dump(sp, fh)
        argv += ["--spec", spec_path, "--result-json", result_path]
        if params.get("review"):
            argv += ["--dry-run"]          # compute the diff read-only; don't apply
        return argv, {}, (0,), result_path

    if spec.key == "db_backup":
        # read-only: snapshot the live DB to versioned S3 + manifest. Worker mints
        # the timestamped key (datetime is fine here — this is the worker process).
        result_path = f"/tmp/dataops_{run_id}.result.json"
        db_name = str(params.get("db") or "india_market")
        ts = _now().strftime("%Y%m%d_%H%M%S")
        s3_key = f"backups/{db_name}/{db_name}_{ROLE}_{ts}.duckdb"
        argv += ["--db", _logical_db_path(db_name), "--logical", db_name,
                 "--env", ROLE, "--s3-key", s3_key, "--run-id", run_id,
                 "--result-json", result_path]
        if params.get("keep"):
            argv += ["--keep", str(int(params["keep"]))]
        if params.get("actor"):
            argv += ["--created-by", str(params["actor"])]
        if params.get("note"):
            argv += ["--note", str(params["note"])]
        return argv, {}, (0,), result_path

    if spec.key == "db_restore":
        # write via copy-swap: db_admin downloads the snapshot over the scratch
        # (LOCAL_DB_PATH, set by copy_swap), then the engine swaps it in.
        result_path = f"/tmp/dataops_{run_id}.result.json"
        argv += ["--s3-key", str(params.get("s3_key") or ""),
                 "--result-json", result_path]
        if params.get("expect_sha256"):
            argv += ["--expect-sha256", str(params["expect_sha256"])]
        return argv, {}, (0,), result_path

    if spec.key == "db_reset_empty":
        result_path = f"/tmp/dataops_{run_id}.result.json"
        db_name = str(params.get("db") or "era_docs")
        schema = "docs" if db_name == "era_docs" else "india"
        argv += ["--schema", schema, "--result-json", result_path]
        return argv, {}, (0,), result_path

    if spec.key == "doc_ingest":
        # batch_ingest.py writes the era_docs copy-swap scratch (<docs_live>.new) and
        # reads symbols from the role-correct india_market DB.
        result_path = f"/tmp/dataops_{run_id}.result.json"
        scratch = _docs_db() + ".new"   # matches swap_writer's scratch naming
        # --no-s3: copy-swap owns the era_docs file; batch_ingest must NOT upload the
        # whole-DB snapshot (its _upload_to_s3 targets the live prod path, not the
        # scratch). Per-PDF archival (--s3-pdf-bucket) stays on.
        argv += ["--db-path", scratch, "--india-db-path", _live_db(),
                 "--run-id", run_id, "--result-json", result_path, "--no-s3",
                 "--scope", str(params.get("scope") or "company"),
                 "--exchange", str(params.get("exchange") or "NSE")]
        if params.get("sector"):
            argv += ["--sector", str(params["sector"])]
        if params.get("symbols"):
            sym_path = f"/tmp/dataops_{run_id}.symbols"
            with open(sym_path, "w") as fh:
                fh.write("\n".join(str(s).strip() for s in params["symbols"] if str(s).strip()))
            argv += ["--symbols-file", sym_path]
        # Off-box extract+embed (Phase 3): fetch on-box (governed) → invoke the
        # era-docs-extract Lambda per doc. Default ON via env; per-run override via param.
        use_lambda = params.get("extract_via_lambda")
        if use_lambda is None:
            use_lambda = os.getenv("ERA_DOC_EXTRACT_VIA_LAMBDA", "0").strip().lower() in ("1", "true", "yes", "on")
        if use_lambda:
            argv += ["--extract-via-lambda"]
        return argv, {}, (0,), result_path

    # Conditional flags only exist on india_market.py (other scripts would reject them).
    if script == "india_market.py":
        result_path = f"/tmp/dataops_{run_id}.result.json"
        argv += ["--result-json", result_path, "--run-id", run_id]
        if spec.supports_symbols and params.get("symbols"):
            sym_path = f"/tmp/dataops_{run_id}.symbols"
            with open(sym_path, "w") as fh:
                fh.write("\n".join(str(s).strip() for s in params["symbols"] if str(s).strip()))
            argv += ["--symbols-file", sym_path]
        if spec.supports_date_range:
            if params.get("date_from"):
                argv += ["--date-from", str(params["date_from"])]
            if params.get("date_to"):
                argv += ["--date-to", str(params["date_to"])]
        if spec.supports_merge_mode and params.get("merge_mode"):
            argv += ["--merge-mode", str(params["merge_mode"])]
        if spec.key == "financials_refresh":
            if params.get("chunk_size"):
                argv += ["--chunk-size", str(params["chunk_size"])]
            if params.get("chunk_delay"):
                argv += ["--chunk-delay", str(params["chunk_delay"])]
    return argv, {}, ok_codes, result_path


def _read_result(path: str | None) -> dict | None:
    if not path or not os.path.exists(path):
        return None
    try:
        import json
        with open(path) as fh:
            return json.load(fh)
    except Exception:
        return None


def _dry_run_diff(argv: list, result_path: str | None, log_path: str) -> list:
    """Run apply_edit --dry-run (read-only) and return the proposed diff."""
    import subprocess
    env = os.environ.copy()
    env["LOCAL_DB_PATH"] = _live_db()
    env["DB_MODE"] = "local"
    with open(log_path, "a") as lf:
        subprocess.run(argv + ["--dry-run"], env=env, stdout=lf, stderr=subprocess.STDOUT)
    return (_read_result(result_path) or {}).get("diff") or []


def _is_destructive(diff: list) -> bool:
    """True if any change overwrites EXISTING good data (not a null/0 fill)."""
    for d in diff:
        old = d.get("old_value")
        if old not in (None, "", "0", "0.0") and str(old) != str(d.get("new_value")):
            return True
    return False


def _run_job(run_id: str, job_type: str, params: dict | None) -> dict:
    spec = get_spec(job_type)
    if not spec:
        return {"ok": False, "error": f"unknown job_type {job_type}"}
    params = params or {}
    argv, env_extra, ok_codes, result_path = _build_argv(spec, params, run_id)
    log_path = str(Path("/home/ubuntu/era-logs") / f"dataops_{run_id}.log") \
        if Path("/home/ubuntu/era-logs").is_dir() else f"/tmp/dataops_{run_id}.log"
    is_edit = spec.argv[0] == "apply_edit.py"

    # Explicit review-before-apply: dry-run (no swap) → park at needs_review.
    if params.get("review") and is_edit:
        diff = _dry_run_diff([a for a in argv if a != "--dry-run"], result_path, log_path)
        return {"ok": True, "rc": 0, "needs_review": True, "log_path": log_path,
                "result": {"diff": diff, "rows_affected": len(diff)}}

    # Force-review guard: an edit that OVERWRITES existing good data can't auto-apply
    # unless it's an approved child of a reviewed run.
    if is_edit and not params.get("approved"):
        diff = _dry_run_diff(argv, result_path, log_path)
        if _is_destructive(diff):
            return {"ok": True, "rc": 0, "needs_review": True, "log_path": log_path,
                    "result": {"diff": diff, "rows_affected": len(diff)}}

    if not spec.needs_write_lock:
        # read-only job (data_quality) — run in place against the live DB, no swap
        env = os.environ.copy()
        env["LOCAL_DB_PATH"] = _live_db()
        env["DB_MODE"] = "local"
        import subprocess
        with open(log_path, "a") as lf:
            rc = subprocess.run(argv, env=env, stdout=lf, stderr=subprocess.STDOUT).returncode
        return {"ok": rc in ok_codes, "rc": rc, "swapped": False,
                "log_path": log_path, "result": _read_result(result_path)}

    # write job — copy-swap (no API downtime). Target the DB this job writes:
    # era_docs (DocRAG store) for doc_ingest, else the india_market analytics DB.
    # db_restore / db_reset_empty choose their target per-run from params["db"].
    if spec.key in ("db_restore", "db_reset_empty"):
        db_name = str(params.get("db") or ("era_docs" if spec.key == "db_reset_empty"
                                           else "india_market"))
        if db_name == "era_docs":
            live_db, reopen_urls = _docs_db(), _docs_reopen_urls()
            _ensure_docs_db(live_db)
        else:
            live_db, reopen_urls = _live_db(), _reopen_urls()
    elif getattr(spec, "target_db", "india_market") == "era_docs":
        live_db, reopen_urls = _docs_db(), _docs_reopen_urls()
        _ensure_docs_db(live_db)   # dev starts empty (no 7.7GB copy)
    else:
        live_db, reopen_urls = _live_db(), _reopen_urls()
    res = swap_writer.copy_swap(
        argv, live_db=live_db, env_extra=env_extra, log_path=log_path,
        reopen_urls=reopen_urls, token=TOKEN, ok_codes=ok_codes)
    res["log_path"] = log_path
    res["result"] = _read_result(result_path)
    return res


def _pg_safe(s: str | None) -> str | None:
    """Strip NUL (0x00) bytes — PostgreSQL TEXT columns reject them and the write
    would raise (and crash the worker). tqdm/PDF output in job logs can contain NUL."""
    return s.replace("\x00", "") if s else s


def _tail(path: str, n: int = 8000) -> str:
    try:
        with open(path, "rb") as fh:
            fh.seek(0, 2); size = fh.tell(); fh.seek(max(0, size - n))
            return fh.read().decode("utf-8", "replace").replace("\x00", "")
    except Exception:
        return ""


def _reclaim_stale():
    """On startup, fail any 'running' row for this env — it was orphaned by a
    worker crash (single worker per env, so none should be legitimately running)."""
    try:
        with CacheSessionLocal() as s:
            rows = s.execute(select(DataRun).where(
                DataRun.status == "running", DataRun.env == ROLE)).scalars().all()
            for r in rows:
                r.status = "failed"
                r.error = "reclaimed: worker restarted while running"
                r.finished_at = _now()
            if rows:
                s.commit()
                print(f"[worker:{ROLE}] reclaimed {len(rows)} orphaned running rows", flush=True)
    except Exception as e:  # noqa: BLE001
        print(f"[worker:{ROLE}] reclaim skipped: {e}", flush=True)


# Concurrency lanes: ONE in-flight WRITE job per lane (single writer per DuckDB
# file) but the lanes run CONCURRENTLY — so an india_market write and an era_docs
# write progress in parallel. The read-only `compute` lane runs up to COMPUTE_MAX.
WRITE_LANES = ("india_write", "docs_write")
COMPUTE_LANE = "compute"
COMPUTE_MAX = int(os.getenv("ERA_COMPUTE_LANES", "2"))


def _claim_for_lane(lane: str):
    """Atomically claim the next queued row for this env + lane: highest priority
    first, then oldest-queued (FIFO). Returns (id, job_type, params) or None."""
    with CacheSessionLocal() as s:
        r = s.execute(
            select(DataRun)
            .where(DataRun.status == "queued", DataRun.env == ROLE, DataRun.lane == lane)
            .order_by(DataRun.priority.desc(), DataRun.queued_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        ).scalars().first()
        if not r:
            return None
        if r.cancel_requested:
            r.status = "cancelled"; r.finished_at = _now()
            s.commit()
            return None
        r.status = "running"; r.started_at = _now(); r.host = HOST; r.worker_pid = os.getpid()
        s.commit()
        return r.id, r.job_type, r.params


def _slack_webhook() -> str:
    """ERA_ALERT_WEBHOOK from the env or the repo/era-server .env (same source as
    notify_slack.sh). Empty string if not configured → notify is a no-op."""
    w = os.getenv("ERA_ALERT_WEBHOOK", "").strip()
    if w:
        return w
    for env_path in (_REPO / ".env", _HERE / ".env"):
        try:
            with open(env_path) as fh:
                for line in fh:
                    if line.startswith("ERA_ALERT_WEBHOOK="):
                        return line.partition("=")[2].strip().strip('"').strip("'")
        except OSError:
            continue
    return ""


def _notify_slack(label: str, status: str, env: str, job_type: str, run_id: str,
                  dur_s: float | None, rows_fetched, rows_affected, error: str | None):
    """Post a one-line run-completion summary to #era-data-quality. The worker is
    the SINGLE notifier for every run (console, CLI, cron) — best-effort, never
    raises, never fails the run. Disable with ERA_WORKER_SLACK=0."""
    if os.getenv("ERA_WORKER_SLACK", "1").strip() not in ("1", "true", "yes", "on"):
        return
    hook = _slack_webhook()
    if not hook:
        return
    icon = {"success": ":white_check_mark:", "failed": ":x:",
            "needs_review": ":memo:"}.get(status, ":information_source:")
    # Blocks are joined with BLANK LINES (double newline) for readability in Slack.
    blocks = [f"{icon} *ERA data run — {label}*   `{status}`  ·  {env}"]
    meta = f"job `{job_type}`  ·  id `{run_id[:8]}`"
    if dur_s is not None:
        meta += f"  ·  {dur_s:.0f}s"
    blocks.append(meta)
    extra = []
    if rows_fetched is not None:
        extra.append(f"fetched *{rows_fetched}*")
    if rows_affected is not None:
        extra.append(f"affected *{rows_affected}*")
    if extra:
        blocks.append("results: " + "  ·  ".join(extra))
    # Critical outcomes are highlighted, not buried in a trailing line.
    if status == "failed":
        blocks.append(f":rotating_light: *FAILED* — {error[:400]}" if error
                      else ":rotating_light: *FAILED* — see run log")
    elif status == "needs_review":
        blocks.append(":warning: *Needs review* — approve/reject in Admin → Data Ops")
    elif error:
        blocks.append(f"note: {error[:300]}")
    text = "\n\n".join(blocks)
    try:
        import json as _j
        import requests as _rq
        _rq.post(hook, data=_j.dumps({"text": text}),
                 headers={"Content-type": "application/json"}, timeout=10)
    except Exception as e:  # noqa: BLE001 — Slack is best-effort
        print(f"[worker:{ROLE}] slack notify failed for {run_id}: {e}", flush=True)


def _finish(run_id: str, res: dict):
    notify = None
    post = None
    with CacheSessionLocal() as s:
        r = s.get(DataRun, run_id)
        if not r:
            return
        r.status = "needs_review" if res.get("needs_review") else ("success" if res.get("ok") else "failed")
        r.finished_at = _now()
        r.exit_code = res.get("rc")
        if res.get("error"):
            r.error = _pg_safe(str(res["error"]))[:4000]
        rj = res.get("result") or {}
        if rj.get("rows_fetched") is not None:
            r.rows_fetched = rj["rows_fetched"]
        if rj.get("rows_affected") is not None:
            r.rows_affected = rj["rows_affected"]
        if rj:
            r.result = {k: v for k, v in rj.items() if k != "diff"}   # full per-run stats for the admin detail
        lp = res.get("log_path")
        if lp:
            r.log_path = lp
            r.log_excerpt = _tail(lp)[-8000:] or None
        # For a review run, stash the diff so the UI can render it for Apply/Reject.
        if res.get("needs_review") and rj.get("diff") is not None:
            import json as _j
            r.changelog_path = None
            r.log_excerpt = _pg_safe(_j.dumps({"review_diff": rj["diff"]})[:8000])
        s.commit()
        # Capture fields for the Slack summary AFTER commit (worker = single notifier).
        spec = get_spec(r.job_type)
        dur = ((r.finished_at - r.started_at).total_seconds()
               if r.started_at and r.finished_at else None)
        notify = ((spec.label if spec else r.job_type), r.status, r.env, r.job_type,
                  r.id, dur, r.rows_fetched, r.rows_affected, r.error)
        post = (r.job_type, r.status, r.env, r.rows_affected, r.id)
    if notify:
        _notify_slack(*notify)
    if post:
        _auto_backup_after_ingest(*post)


def _auto_backup_after_ingest(job_type: str, status: str, env: str,
                              rows_affected, parent_run_id: str) -> None:
    """After a successful doc_ingest, enqueue a versioned era_docs S3 backup so the
    off-box copy stays current (cadence: 'after each ingest'). Skips no-op ingests
    (0 docs changed) to avoid pointless ~23GB uploads. Disable with ERA_AUTO_DOCS_BACKUP=0.
    Retention via ERA_DOCS_BACKUP_KEEP (default 4)."""
    if job_type != "doc_ingest" or status != "success":
        return
    if os.getenv("ERA_AUTO_DOCS_BACKUP", "1").strip().lower() not in ("1", "true", "yes", "on"):
        return
    if rows_affected is not None and rows_affected <= 0:
        return                                            # nothing changed → no backup
    keep = int(os.getenv("ERA_DOCS_BACKUP_KEEP", "4"))
    try:
        import uuid
        with CacheSessionLocal() as s:
            s.add(DataRun(
                id=uuid.uuid4().hex, job_type="db_backup", status="queued", trigger="auto",
                triggered_by=f"auto:doc_ingest:{parent_run_id[:8]}", env=env,
                params={"db": "era_docs", "keep": keep, "actor": "auto",
                        "note": f"auto after doc_ingest {parent_run_id[:8]}"},
                priority=50, lane="compute", queued_at=_now()))
            s.commit()
        print(f"[worker:{ROLE}] auto-enqueued era_docs S3 backup after doc_ingest {parent_run_id[:8]}", flush=True)
    except Exception as e:  # noqa: BLE001 — auto-backup is best-effort, never fail the ingest
        print(f"[worker:{ROLE}] auto-backup enqueue failed: {e}", flush=True)


# Runs currently executing (run_id → lane). A shutdown signal re-queues them all.
_inflight: dict[str, str] = {}
_inflight_lock = threading.Lock()


def _requeue_run(rid: str, reason: str) -> None:
    """Put an in-flight run BACK on the queue so the next worker re-runs it (instead
    of it being reclaimed as 'failed'). All jobs are idempotent/resumable (re-scrape,
    copy-swap from the live file, doc dedup), so re-running from scratch is safe."""
    try:
        with CacheSessionLocal() as s:
            r = s.get(DataRun, rid)
            if r and r.status == "running":
                r.status = "queued"; r.started_at = None; r.host = None
                r.worker_pid = None; r.error = None
                s.commit()
                print(f"[worker:{ROLE}] re-queued {rid} on shutdown ({reason})", flush=True)
    except Exception as e:  # noqa: BLE001 — best-effort; a hard kill falls back to _reclaim_stale
        print(f"[worker:{ROLE}] shutdown re-queue failed for {rid}: {e}", flush=True)


def _run_and_finish(run_id: str, job_type: str, params, lane: str) -> None:
    """Run one job to completion in a lane thread, then record + clear it."""
    try:
        res = _run_job(run_id, job_type, params)
    except Exception as e:  # noqa: BLE001
        res = {"ok": False, "error": repr(e)}
    _finish(run_id, res)
    with _inflight_lock:
        _inflight.pop(run_id, None)
    print(f"[worker:{ROLE}] {job_type} ({run_id}) → {res.get('ok')}", flush=True)


# Graceful-drain state (Phase 1): a deploy reload/SIGTERM stops claiming NEW jobs and
# lets in-flight ones finish (up to ERA_WORKER_DRAIN_TIMEOUT), then exits. A second
# signal forces immediate re-queue + exit. The main loop enforces this.
_draining = False
_drain_deadline = 0.0


def _on_signal(signum, _frame):
    global _draining, _drain_deadline
    if _draining:                       # second signal → force now
        with _inflight_lock:
            rids = list(_inflight.keys())
        for rid in rids:
            _requeue_run(rid, f"signal {signum} (forced)")
        os._exit(0)
    _draining = True
    _drain_deadline = time.monotonic() + float(os.getenv("ERA_WORKER_DRAIN_TIMEOUT", "60"))
    with _inflight_lock:
        n = len(_inflight)
    print(f"[worker:{ROLE}] drain (signal {signum}): no new claims; letting {n} in-flight "
          f"job(s) finish (up to {os.getenv('ERA_WORKER_DRAIN_TIMEOUT', '60')}s)", flush=True)


def main() -> int:
    # Graceful shutdown: a deploy reload (SIGINT) or pm2 restart (SIGTERM) re-queues
    # ALL in-flight runs rather than killing them. Needs the worker's pm2
    # kill_timeout to be generous enough for the re-queue UPDATEs (see ecosystem).
    signal.signal(signal.SIGTERM, _on_signal)
    signal.signal(signal.SIGINT, _on_signal)
    print(f"[worker:{ROLE}] starting on {HOST}; live_db={_live_db()}; docs_db={_docs_db()}; "
          f"reopen={_reopen_urls()}; lanes={WRITE_LANES}+{COMPUTE_LANE}×{COMPUTE_MAX}", flush=True)
    _reclaim_stale()
    pool = ThreadPoolExecutor(max_workers=len(WRITE_LANES) + COMPUTE_MAX,
                              thread_name_prefix="lane")

    def _launch(claim, lane):
        run_id, job_type, params = claim
        with _inflight_lock:
            _inflight[run_id] = lane
        print(f"[worker:{ROLE}] running {job_type} ({run_id}) lane={lane}", flush=True)
        pool.submit(_run_and_finish, run_id, job_type, params, lane)

    while True:
        if _draining:
            with _inflight_lock:
                rids = list(_inflight.keys())
            if not rids:
                print(f"[worker:{ROLE}] drained cleanly — exiting for redeploy", flush=True)
                os._exit(0)
            if time.monotonic() >= _drain_deadline:
                for rid in rids:
                    _requeue_run(rid, "drain timeout")
                print(f"[worker:{ROLE}] drain timeout — re-queued {len(rids)} in-flight, exiting", flush=True)
                os._exit(0)
            time.sleep(1)
            continue
        with _inflight_lock:
            busy = list(_inflight.values())
        busy_write = {l for l in busy if l in WRITE_LANES}
        compute_n = sum(1 for l in busy if l == COMPUTE_LANE)
        try:
            # one in-flight job per WRITE lane (concurrent across lanes)…
            for lane in WRITE_LANES:
                if lane in busy_write:
                    continue
                claim = _claim_for_lane(lane)
                if claim:
                    _launch(claim, lane)
            # …and up to COMPUTE_MAX read-only/compute jobs in parallel.
            while compute_n < COMPUTE_MAX:
                claim = _claim_for_lane(COMPUTE_LANE)
                if not claim:
                    break
                _launch(claim, COMPUTE_LANE)
                compute_n += 1
        except Exception as e:  # noqa: BLE001 — keep the worker alive on transient PG errors
            print(f"[worker:{ROLE}] claim error: {e}", flush=True)
        time.sleep(POLL)


if __name__ == "__main__":
    sys.exit(main())
