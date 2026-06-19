#!/usr/bin/env python3
"""Cross-process write-lock for the live DuckDB files.

DuckDB allows many readers XOR one writer *per file*. The Data-Ops worker writes
via copy-swap (copy live → scratch → atomic rename); a stray manual
`ingest_company.py --db-path <live>` writing the live file concurrently is what
corrupted a run. This module is the single guard:

  • `live_db_lock(path)`  — an `fcntl.flock` (advisory, per-file) on `<realpath>.lock`.
      The committer (swap_writer.copy_swap) holds it for the whole copy→write→swap.
      flock auto-releases when the holding process dies (incl. SIGKILL) — no stale
      lock state to clean up.
  • `is_live_db(path)`    — True if `path` realpaths to one of the live analytics/docs
      DBs (either role), i.e. a file the worker swaps. Scratch/`.new`/temp/test files
      are NOT live, so they take no lock.
  • `guarded_connect(...)`— a context-managed DuckDB connection that enforces the
      policy: reads never lock; a *direct* write to a LIVE file refuses fast (points
      the caller to the queue) unless `force=True`; writes to non-live files just
      connect. **Compute (download/extract/embed) is never gated by this lock — only
      the connect/write is.**

Advisory note: flock only excludes *participants that also call flock*. So every
direct-writer entrypoint must go through `guarded_connect` for the guard to bite.
"""
from __future__ import annotations

import errno
import os
import sys
import time
from contextlib import contextmanager

try:
    import fcntl  # POSIX only (Linux box, mac dev) — Windows has no flock
    _HAVE_FLOCK = True
except Exception:  # noqa: BLE001
    _HAVE_FLOCK = False


class LockBusy(RuntimeError):
    """Raised when a live-DB lock is held by another writer and we won't wait."""


def _lock_path(path: str) -> str:
    return os.path.realpath(path) + ".lock"


@contextmanager
def live_db_lock(path: str, *, blocking: bool = True, timeout: float | None = None):
    """Hold an exclusive advisory lock on `<realpath(path)>.lock` for the block.

    blocking=True, timeout=None  → wait indefinitely (the committer).
    blocking=True, timeout=N     → wait up to N s (poll), else raise LockBusy.
    blocking=False               → acquire-or-raise LockBusy immediately.
    If fcntl is unavailable (non-POSIX), this is a no-op (dev laptop only).
    """
    if not _HAVE_FLOCK:
        yield
        return
    lp = _lock_path(path)
    os.makedirs(os.path.dirname(lp) or ".", exist_ok=True)
    fd = os.open(lp, os.O_CREAT | os.O_RDWR, 0o644)
    acquired = False
    try:
        if blocking and timeout is None:
            fcntl.flock(fd, fcntl.LOCK_EX)
            acquired = True
        elif blocking:
            deadline = time.monotonic() + timeout
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    acquired = True
                    break
                except OSError as e:
                    if e.errno not in (errno.EAGAIN, errno.EACCES):
                        raise
                    if time.monotonic() >= deadline:
                        raise LockBusy(f"{path} locked by another writer (waited {timeout:.0f}s)")
                    time.sleep(0.5)
        else:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                acquired = True
            except OSError as e:
                if e.errno in (errno.EAGAIN, errno.EACCES):
                    raise LockBusy(f"{path} locked by another writer")
                raise
        yield
    finally:
        if acquired:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
        os.close(fd)


def is_live_db(path: str) -> bool:
    """True if `path` is one of the live analytics/docs DB files (either role) —
    i.e. a file the worker swaps. Best-effort via db_config resolvers; on any
    resolution error returns False (don't over-block)."""
    try:
        rp = os.path.realpath(path)
    except OSError:
        return False
    targets: set[str] = set()
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import db_config  # type: ignore
        for role in ("dev", "prod"):
            try:
                targets.add(os.path.realpath(db_config.resolve_live_db(role)))
            except Exception:  # noqa: BLE001
                pass
            for fw in (True, False):
                try:
                    targets.add(os.path.realpath(db_config.resolve_docs_db(role, for_write=fw)))
                except Exception:  # noqa: BLE001
                    pass
    except Exception:  # noqa: BLE001
        return False
    return rp in targets


_USE_QUEUE_MSG = (
    "\n"
    "==============================================================\n"
    " REFUSED: direct write to the LIVE database\n"
    "   {path}\n"
    "==============================================================\n"
    "Another writer holds the lock (the Data-Ops worker is mid copy-swap), or\n"
    "this entrypoint must not write the live file directly. Two processes writing\n"
    "the live DB at once is what CORRUPTED a prod run before — so every data\n"
    "change now goes THROUGH THE QUEUE, which serialises writes safely\n"
    "(copy -> write -> atomic swap, zero downtime):\n"
    "\n"
    "   * CLI:     python3 trigger_job.py <job_type> [--symbols ... | --scope ...]\n"
    "              (e.g. trigger_job.py doc_ingest --scope all --exchange BSE)\n"
    "   * Console: Admin -> Data Ops -> Run a job   (POST /api/admin/data/run)\n"
    "\n"
    "Your run is NOT lost -- just enqueue it and the worker will execute it.\n"
    "Override anyway (NOT recommended; can corrupt the DB if the worker is\n"
    "running): pass --force-live-write  (CLI)  /  guarded_connect(..., force=True).\n"
    "=============================================================="
)


_held_fds: list[int] = []   # keep lock fds open for the process lifetime


def acquire_live_write_or_refuse(path: str, *, force: bool = False) -> bool:
    """CLI guard for direct-writer entrypoints. If `path` is a LIVE DB:
      • free            → take the write lock and HOLD it for the process lifetime
                          (the long-running CLI keeps writing; flock frees on exit).
      • held & !force   → raise LockBusy with the 'use the queue' message (refuse-fast).
      • held & force    → proceed WITHOUT the lock (loud override; caller should warn).
    Non-live path (scratch/.new/temp) or no fcntl → no-op. Returns True if a lock
    is now held. Use this at startup, before opening the DuckDB connection."""
    if not _HAVE_FLOCK or not is_live_db(path):
        return False
    lp = _lock_path(path)
    fd = os.open(lp, os.O_CREAT | os.O_RDWR, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        _held_fds.append(fd)          # never closed → held until the process exits
        return True
    except OSError as e:
        if e.errno not in (errno.EAGAIN, errno.EACCES):
            os.close(fd)
            raise
        os.close(fd)
        if force:
            return False              # override: caller proceeds unlocked
        raise LockBusy(_USE_QUEUE_MSG.format(path=path))


@contextmanager
def guarded_connect(path: str, *, read_only: bool = False, force: bool = False,
                    timeout: float = 120.0):
    """Context-managed DuckDB connection that enforces the live-DB write policy.

      • read_only           → connect read-only, no lock (many readers OK).
      • write, not live      → connect read-write, no lock (scratch/.new/temp/test).
      • write, live, !force  → REFUSE-FAST: acquire the lock non-blocking; if held,
                               raise LockBusy with the 'use the queue' message.
      • write, live, force   → acquire the lock blocking (timeout) then connect —
                               still serialized with the worker, just not refused.

    Yields a duckdb connection; closes it (and releases the lock) on exit.
    """
    import duckdb
    if read_only:
        con = duckdb.connect(str(path), read_only=True)
        try:
            yield con
        finally:
            con.close()
        return

    if not is_live_db(path):
        con = duckdb.connect(str(path), read_only=False)
        try:
            yield con
        finally:
            con.close()
        return

    # Writing a LIVE file directly: force → wait (still serialized); else refuse-fast.
    if force:
        lock_cm = live_db_lock(path, blocking=True, timeout=timeout)
    else:
        lock_cm = live_db_lock(path, blocking=False)
    try:
        with lock_cm:
            con = duckdb.connect(str(path), read_only=False)
            try:
                yield con
            finally:
                con.close()
    except LockBusy as e:
        raise LockBusy(_USE_QUEUE_MSG.format(path=path)) from e
