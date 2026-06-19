#!/usr/bin/env python3
"""Admin DB & Backup engine (Step 13).

Three sub-commands, all driven by the Data-Ops worker (never run by hand on prod):

  backup       Snapshot a live DuckDB to versioned S3 + record a db_backups manifest
               row. READ-ONLY w.r.t. the DB (a plain file copy) — runs in place, no
               copy-swap.
  restore      Download a manifest snapshot from S3 over the worker's scratch file.
               The worker wraps this in copy_swap, so writing the scratch then lets
               the engine atomically swap it in (with a .prev rollback).
  reset-empty  Write an empty schema-only DuckDB to the worker's scratch (then the
               engine swaps it in). DEV-ONLY — refuses when ERA_ROLE/DB_TARGET=prod.

S3 access reuses the project convention: the `aws` CLI (`aws s3 cp`) with bucket
`ERA_S3_BUCKET` (default s3://era-market-db). The manifest lives in the shared-cache
Postgres `db_backups` table.

The worker passes explicit paths/keys; restore/reset default the target file to
LOCAL_DB_PATH (the copy-swap scratch) when --db-path is omitted.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_S3_BUCKET = os.getenv("ERA_S3_BUCKET", "s3://era-market-db").rstrip("/")

LOGICAL_DBS = ("india_market", "era_docs")


def _role() -> str:
    return (os.getenv("ERA_ROLE") or os.getenv("DB_TARGET") or "prod").strip().lower()


def _sha256_size(path: str) -> tuple[str, int]:
    h = hashlib.sha256()
    size = 0
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8 * 1024 * 1024), b""):
            h.update(chunk)
            size += len(chunk)
    return h.hexdigest(), size


def _cache_engine():
    """Shared cache Postgres engine (era_prod) — same resolver the worker uses."""
    sys.path.insert(0, str(_HERE / "era-server"))
    from db.engine import get_cache_engine  # type: ignore
    return get_cache_engine()


def _s3_cp(src: str, dst: str) -> None:
    """aws s3 cp src dst (raises on failure)."""
    subprocess.run(["aws", "s3", "cp", src, dst], check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def _write_result(path: str | None, payload: dict) -> None:
    if not path:
        return
    try:
        with open(path, "w") as fh:
            json.dump(payload, fh)
    except Exception as e:  # noqa: BLE001
        print(f"[db_admin] could not write result json {path}: {e}", file=sys.stderr)


# ── backup ──────────────────────────────────────────────────────────────────
def do_backup(args) -> int:
    db_path = args.db
    if not db_path or not os.path.isfile(db_path):
        print(f"[db_admin] backup: live DB not found: {db_path}", file=sys.stderr)
        return 2
    s3_uri = f"{_S3_BUCKET}/{args.s3_key.lstrip('/')}"
    print(f"[db_admin] backup {db_path} → {s3_uri}", flush=True)
    sha, size = _sha256_size(db_path)
    try:
        _s3_cp(db_path, s3_uri)
    except Exception as e:  # noqa: BLE001
        print(f"[db_admin] S3 upload failed: {e}", file=sys.stderr)
        return 3

    # record the manifest row (best-effort: the file is already safely in S3)
    bucket = _S3_BUCKET.replace("s3://", "").split("/")[0]
    row = None
    try:
        from sqlalchemy import text
        eng = _cache_engine()
        with eng.begin() as cx:
            row = cx.execute(text("""
                INSERT INTO db_backups
                    (db, env, s3_bucket, s3_key, size_bytes, sha256, note, created_by, run_id)
                VALUES (:db,:env,:bucket,:key,:size,:sha,:note,:by,:run)
                RETURNING id, created_at
            """), {"db": args.logical, "env": args.env, "bucket": bucket,
                   "key": args.s3_key.lstrip("/"), "size": size, "sha": sha,
                   "note": args.note, "by": args.created_by, "run": args.run_id}).first()
    except Exception as e:  # noqa: BLE001
        print(f"[db_admin] manifest insert warning: {e}", file=sys.stderr)

    pruned = _prune_old_backups(args.logical, args.env, args.keep) if args.keep and args.keep > 0 else 0

    payload = {"ok": True, "action": "backup", "db": args.logical, "env": args.env,
               "s3_key": args.s3_key.lstrip("/"), "s3_uri": s3_uri,
               "size_bytes": size, "sha256": sha, "pruned": pruned,
               "backup_id": (row[0] if row else None)}
    _write_result(args.result_json, payload)
    print(f"[db_admin] backup ok: {size/1e6:.0f} MB, sha {sha[:12]}"
          + (f", pruned {pruned} old" if pruned else ""), flush=True)
    return 0


def _prune_old_backups(db: str, env: str, keep: int) -> int:
    """Retention: keep the newest `keep` backups for (db, env); delete older S3
    objects + their manifest rows. Best-effort (a failed delete is logged, not fatal).
    Returns the count pruned."""
    try:
        from sqlalchemy import text
        eng = _cache_engine()
        with eng.begin() as cx:
            old = cx.execute(text("""
                SELECT id, s3_bucket, s3_key FROM db_backups
                WHERE db=:db AND env=:env
                ORDER BY created_at DESC OFFSET :keep
            """), {"db": db, "env": env, "keep": keep}).fetchall()
            n = 0
            for bid, s3_bucket, s3_key in old:
                uri = f"s3://{s3_bucket}/{s3_key}"
                try:
                    subprocess.run(["aws", "s3", "rm", uri], check=True,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
                except Exception as e:  # noqa: BLE001 — keep the manifest row if S3 rm failed
                    print(f"[db_admin] prune: S3 rm failed for {uri}: {e}", file=sys.stderr)
                    continue
                cx.execute(text("DELETE FROM db_backups WHERE id=:id"), {"id": bid})
                n += 1
                print(f"[db_admin] pruned old backup {uri}", flush=True)
        return n
    except Exception as e:  # noqa: BLE001
        print(f"[db_admin] prune warning: {e}", file=sys.stderr)
        return 0


# ── restore ─────────────────────────────────────────────────────────────────
def do_restore(args) -> int:
    target = args.db_path or os.getenv("LOCAL_DB_PATH", "").strip()
    if not target:
        print("[db_admin] restore: no --db-path and no LOCAL_DB_PATH (scratch) set",
              file=sys.stderr)
        return 2
    s3_uri = f"{_S3_BUCKET}/{args.s3_key.lstrip('/')}"
    print(f"[db_admin] restore {s3_uri} → {target}", flush=True)
    # overwrite the scratch with the snapshot; copy_swap atomically swaps it in.
    tmp = target + ".dl"
    try:
        _s3_cp(s3_uri, tmp)
    except Exception as e:  # noqa: BLE001
        print(f"[db_admin] S3 download failed: {e}", file=sys.stderr)
        Path(tmp).unlink(missing_ok=True)
        return 3
    sha, size = _sha256_size(tmp)
    if args.expect_sha256 and sha != args.expect_sha256:
        print(f"[db_admin] sha mismatch: got {sha[:12]} expected {args.expect_sha256[:12]}",
              file=sys.stderr)
        Path(tmp).unlink(missing_ok=True)
        return 4
    os.replace(tmp, target)
    _write_result(args.result_json, {"ok": True, "action": "restore",
                  "s3_key": args.s3_key.lstrip("/"), "size_bytes": size, "sha256": sha,
                  "target": target})
    print(f"[db_admin] restore ok: {size/1e6:.0f} MB into scratch", flush=True)
    return 0


# ── reset-empty (dev only) ────────────────────────────────────────────────────
def do_reset_empty(args) -> int:
    if _role() == "prod":
        print("[db_admin] reset-empty is DEV-ONLY — refusing on prod", file=sys.stderr)
        return 5
    target = args.db_path or os.getenv("LOCAL_DB_PATH", "").strip()
    if not target:
        print("[db_admin] reset-empty: no --db-path and no LOCAL_DB_PATH (scratch) set",
              file=sys.stderr)
        return 2
    print(f"[db_admin] reset-empty schema={args.schema} → {target}", flush=True)
    # The scratch already exists (copy_swap copied live→scratch). Truncate it to a
    # fresh empty file, then lay down the schema only.
    Path(target).unlink(missing_ok=True)
    for side in (target + ".wal", target + ".dl"):
        Path(side).unlink(missing_ok=True)
    try:
        import duckdb
        con = duckdb.connect(target)
        if args.schema == "docs":
            from ingest_company import SCHEMA_SQL  # repo root on path
            con.execute(SCHEMA_SQL)
            con.close()
        else:  # india
            # Drive init_db() against THIS fresh connection — bypass db_config's
            # ">1 MB existing file" validation, which would otherwise reject a brand-
            # new empty path and silently autodetect the real india_market.duckdb.
            import india_market
            india_market.get_db = lambda: con   # init_db() calls get_db() once
            india_market.init_db()
            con.close()
    except Exception as e:  # noqa: BLE001
        print(f"[db_admin] reset-empty failed: {e}", file=sys.stderr)
        return 6
    size = os.path.getsize(target) if os.path.exists(target) else 0
    _write_result(args.result_json, {"ok": True, "action": "reset_empty",
                  "schema": args.schema, "target": target, "size_bytes": size})
    print(f"[db_admin] reset-empty ok: fresh {args.schema} shell ({size/1e6:.1f} MB)",
          flush=True)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Admin DB & Backup engine")
    sub = ap.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("backup")
    b.add_argument("--db", required=True, help="path to the live DuckDB to snapshot")
    b.add_argument("--logical", required=True, choices=LOGICAL_DBS)
    b.add_argument("--env", required=True, help="source env (dev|prod)")
    b.add_argument("--s3-key", required=True, help="key under the bucket")
    b.add_argument("--note", default=None)
    b.add_argument("--created-by", default=None)
    b.add_argument("--run-id", default=None)
    b.add_argument("--keep", type=int, default=0,
                   help="retention: keep newest N backups for this db+env, prune older (0=keep all)")
    b.add_argument("--result-json", default=None)

    r = sub.add_parser("restore")
    r.add_argument("--s3-key", required=True)
    r.add_argument("--db-path", default=None, help="target (defaults to LOCAL_DB_PATH scratch)")
    r.add_argument("--expect-sha256", default=None)
    r.add_argument("--result-json", default=None)

    z = sub.add_parser("reset-empty")
    z.add_argument("--schema", required=True, choices=("india", "docs"))
    z.add_argument("--db-path", default=None)
    z.add_argument("--result-json", default=None)

    args = ap.parse_args()
    if args.cmd == "backup":
        return do_backup(args)
    if args.cmd == "restore":
        return do_restore(args)
    if args.cmd == "reset-empty":
        return do_reset_empty(args)
    return 2


if __name__ == "__main__":
    sys.exit(main())
