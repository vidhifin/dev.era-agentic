#!/usr/bin/env python3
"""Copy-write-swap engine for the Data-Ops worker.

Writes the analytics DuckDB WITHOUT taking the API down:

  1. copy the live DB → scratch (`<db>.new`)
  2. run the job against the scratch (LOCAL_DB_PATH override) — the API keeps
     serving the OLD file uninterrupted
  3. on success: checkpoint the scratch (fold any WAL), keep the current file as
     `<db>.prev` (hardlink → instant rollback), then `os.replace(scratch, live)`
     (atomic rename)
  4. POST the API's internal /db/reopen so it serves the new file (no restart)

On any failure the scratch is discarded and the live file is untouched. The
single-writer Data-Ops queue guarantees only one copy-swap runs at a time, so
two swaps can't clobber each other.

Usage (CLI, for testing):
  swap_writer.py --live /home/ubuntu/india_market.duckdb --log /tmp/job.log \
      --ok-codes 0 -- venv/bin/python3 india_market.py --benchmarks
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from contextlib import nullcontext
from pathlib import Path

try:
    import requests as _req
except Exception:  # noqa: BLE001
    _req = None

import db_lock  # cross-process per-file write lock (held for the whole copy→swap)


def _checkpoint(db_path: Path) -> None:
    """Fold any WAL into the file so the swapped-in DB is self-contained."""
    try:
        import duckdb
        c = duckdb.connect(str(db_path))
        c.execute("CHECKPOINT")
        c.close()
    except Exception as e:  # noqa: BLE001
        print(f"[swap] checkpoint warning: {e}", file=sys.stderr, flush=True)
    # drop a stale WAL sidecar if the engine left one
    wal = Path(str(db_path) + ".wal")
    if wal.exists():
        try:
            wal.unlink()
        except OSError:
            pass


def _post_swap_ok(db_path: Path) -> bool:
    """Cheap structural validation of the freshly-swapped DB: it must open read-only
    and every base table must be queryable (catches a truncated/half-written/corrupt
    swap). Returns True if healthy. Disable with ERA_SWAP_VERIFY=0 (then always True)."""
    if os.getenv("ERA_SWAP_VERIFY", "1").strip().lower() not in ("1", "true", "yes", "on"):
        return True
    try:
        import duckdb
        c = duckdb.connect(str(db_path), read_only=True)
        try:
            tables = [r[0] for r in c.execute("SHOW TABLES").fetchall()]
            if not tables:
                return False
            for t in tables:                              # touch each table — O(1) per
                c.execute(f'SELECT * FROM "{t}" LIMIT 1').fetchone()
        finally:
            c.close()
        return True
    except Exception as e:  # noqa: BLE001
        print(f"[swap] post-swap verify error: {e}", file=sys.stderr, flush=True)
        return False


def _reopen_api(urls: list[str], token: str | None) -> None:
    """Best-effort: tell each API process to reopen its read-only handle."""
    if not urls or _req is None:
        return
    headers = {"X-Internal-Token": token} if token else {}
    for url in urls:
        try:
            _req.post(url, headers=headers, timeout=10)
            print(f"[swap] reopened API at {url}", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"[swap] reopen failed for {url}: {e}", file=sys.stderr, flush=True)


def copy_swap(job_argv: list[str], *, live_db: str, env_extra: dict | None = None,
              log_path: str | None = None, reopen_urls: list[str] | None = None,
              token: str | None = None, ok_codes=(0,)) -> dict:
    """Run job_argv against a scratch copy of live_db, then atomically swap it in.
    Returns {ok, rc, swapped, scratch, prev}."""
    live = Path(live_db)
    if not live.is_file():
        return {"ok": False, "rc": None, "swapped": False, "error": f"live DB not found: {live}"}
    scratch = Path(str(live) + ".new")
    prev = Path(str(live) + ".prev")

    # 0) disk pre-flight — the scratch copy transiently ~doubles the DB on disk, so
    #    refuse the swap if free space < ratio × live size (default 1.3×). Prevents a
    #    swap from filling the disk (which would corrupt the copy and hang the box —
    #    the era_docs corpus is ~10 GB). Override the ratio with ERA_SWAP_MIN_FREE_RATIO.
    ratio = float(os.getenv("ERA_SWAP_MIN_FREE_RATIO", "1.3"))
    live_size = live.stat().st_size
    free = shutil.disk_usage(live.parent).free
    if free < live_size * ratio:
        msg = (f"insufficient disk for swap: free {free/1e9:.1f} GB < {ratio}× live "
               f"{live_size/1e9:.1f} GB — refusing (clean up disk or raise EBS)")
        print(f"[swap] {msg}", file=sys.stderr, flush=True)
        return {"ok": False, "rc": None, "swapped": False, "error": msg}

    # Hold the per-file write lock for the WHOLE copy→write→swap so a direct
    # writer (or a same-file job) can't clobber the live DB mid-swap. Compute the
    # job runs in a subprocess against the scratch (not a live path) — it is never
    # gated by this lock. Lanes run different files → different locks → concurrent.
    lock_timeout = float(os.getenv("ERA_SWAP_LOCK_TIMEOUT", "21600"))   # 6h
    try:
        with db_lock.live_db_lock(str(live), blocking=True, timeout=lock_timeout):
            # 1) fresh scratch copy
            for stale in (scratch, Path(str(scratch) + ".wal")):
                if stale.exists():
                    stale.unlink()
            print(f"[swap] copying {live} → {scratch} ({live.stat().st_size/1e6:.0f} MB)…", flush=True)
            shutil.copy2(live, scratch)

            # 2) run the job against the scratch (API keeps serving the live file)
            env = os.environ.copy()
            env["LOCAL_DB_PATH"] = str(scratch)
            env["DB_MODE"] = "local"                      # never accidentally hit MotherDuck
            if env_extra:
                env.update(env_extra)
            print(f"[swap] running: {' '.join(job_argv)}", flush=True)
            with (open(log_path, "a") if log_path else nullcontext()) as lf:
                rc = subprocess.run(
                    job_argv, env=env,
                    stdout=(lf or None), stderr=(subprocess.STDOUT if lf else None),
                ).returncode

            if rc not in ok_codes:
                scratch.unlink(missing_ok=True)
                print(f"[swap] job rc={rc} not in {ok_codes} — discarded scratch, live untouched", flush=True)
                return {"ok": False, "rc": rc, "swapped": False}

            # 3) checkpoint + atomic swap (keep prev as a rollback)
            _checkpoint(scratch)
            prev.unlink(missing_ok=True)
            try:
                os.link(live, prev)                       # prev → current inode (rollback)
            except OSError as e:                          # cross-device etc. — skip rollback copy
                print(f"[swap] could not hardlink prev ({e}); proceeding without rollback copy", flush=True)
            os.replace(scratch, live)                     # ATOMIC: new file is now live
            print(f"[swap] swapped in new {live}", flush=True)

            # 4) reopen the API (no restart)
            _reopen_api(reopen_urls or [], token)

            # 5) post-swap test → drop the .prev rollback by default. .prev is ONLY
            #    the rollback for THIS swap; once the new live DB opens + reads cleanly
            #    it is redundant, so reclaim the disk (era_docs .prev is ~22 GB). On a
            #    FAILED check we KEEP .prev so the swap is still revertible. Durable DR
            #    is the separate versioned S3 backup (db_backup), not .prev.
            #    Opt out with ERA_SWAP_DELETE_PREV=0.
            verified = _post_swap_ok(live)
            prev_kept = True
            if verified:
                if os.getenv("ERA_SWAP_DELETE_PREV", "1").strip().lower() in ("1", "true", "yes", "on"):
                    prev.unlink(missing_ok=True)
                    prev_kept = False
                    print(f"[swap] post-swap check OK → dropped {prev} (reclaimed rollback disk)", flush=True)
                else:
                    print(f"[swap] post-swap check OK; kept {prev} (ERA_SWAP_DELETE_PREV=0)", flush=True)
            else:
                print(f"[swap] WARNING: post-swap check FAILED on {live} — KEEPING {prev} "
                      f"(revert with: swap_writer.py --live {live} --rollback)", file=sys.stderr, flush=True)
            return {"ok": True, "rc": rc, "swapped": True, "scratch": str(scratch),
                    "prev": (str(prev) if prev_kept else None), "verified": verified}
    except db_lock.LockBusy as e:
        msg = f"could not acquire write lock for {live}: {e}"
        print(f"[swap] {msg}", file=sys.stderr, flush=True)
        return {"ok": False, "rc": None, "swapped": False, "error": msg}


def rollback(live_db: str, reopen_urls: list[str] | None = None, token: str | None = None) -> dict:
    """Swap `<db>.prev` back over the live file (instant revert of the last swap)."""
    live = Path(live_db)
    prev = Path(str(live) + ".prev")
    if not prev.is_file():
        return {"ok": False, "error": f"no rollback file at {prev}"}
    # keep the current (bad) one aside so rollback is itself reversible
    bad = Path(str(live) + ".rolledback")
    bad.unlink(missing_ok=True)
    try:
        os.link(live, bad)
    except OSError:
        pass
    os.replace(prev, live)
    _reopen_api(reopen_urls or [], token)
    return {"ok": True, "restored_from": str(prev)}


def _env_reopen_urls() -> list[str]:
    raw = os.getenv("ERA_REOPEN_URLS", "").strip()
    return [u.strip() for u in raw.split(",") if u.strip()]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", required=True, help="path to the live india_market.duckdb")
    ap.add_argument("--log", default=None)
    ap.add_argument("--ok-codes", default="0")
    ap.add_argument("--rollback", action="store_true", help="swap <db>.prev back over live")
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    args = ap.parse_args()

    urls = _env_reopen_urls()
    token = os.getenv("ERA_INTERNAL_TOKEN", "").strip() or None

    if args.rollback:
        print(rollback(args.live, urls, token))
        return 0

    cmd = args.cmd
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    if not cmd:
        print("swap_writer: no command after --", file=sys.stderr)
        return 2
    ok = {int(x) for x in str(args.ok_codes).split(",") if x.strip().lstrip("-").isdigit()}
    res = copy_swap(cmd, live_db=args.live, log_path=args.log,
                    reopen_urls=urls, token=token, ok_codes=tuple(ok) or (0,))
    print(res)
    return 0 if res.get("ok") else (res.get("rc") or 1)


if __name__ == "__main__":
    sys.exit(main())
