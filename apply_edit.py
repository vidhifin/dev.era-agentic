#!/usr/bin/env python3
"""Apply manual edits / reverts to the analytics DuckDB + change-log them.

Run by the Data-Ops worker INSIDE swap_writer.copy_swap, so it operates on the
copy-swap SCRATCH (LOCAL_DB_PATH) and the atomic swap makes the change live with
no API downtime. Every change is snapshotted before/after and logged (S3 CSV +
Postgres index) so it's reviewable and revertible.

Spec JSON (via --spec):
  edit  : {"mode":"edit",   "run_id": "...", "edits": [{"table","pk":{...},"column","new_value"}]}
  revert: {"mode":"revert", "run_id": "...", "entry_ids": [<changelog_entries.id>...]}
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))
import changelog  # type: ignore

# Per-table allowlist — PK columns + the data columns an admin may edit.
ALLOW = {
    "financials": {
        "pk": ["symbol", "period", "year", "quarter"],
        "cols": ["revenue", "net_profit", "ebitda", "eps", "assets", "liabilities", "equity", "debt",
                 "operating_cash_flow", "capital_expenditure", "depreciation_amortisation",
                 "shares_outstanding", "cash_equivalents", "profit_before_tax", "tax_expense",
                 "book_value_per_share", "other_income", "interest_expense", "fixed_assets",
                 "investments_bs", "investing_cf", "cash_from_financing", "net_cash_flow",
                 "free_cash_flow", "dividend_payout_pct", "operating_profit", "ebit",
                 "equity_capital", "reserves", "cwip"],
    },
    "prices": {"pk": ["symbol", "date"], "cols": ["open", "high", "low", "close", "volume"]},
    "shareholding": {"pk": ["symbol", "quarter_end"],
                     "cols": ["promoter_pct", "fii_pct", "dii_pct", "public_pct", "total_shares"]},
}


def _coerce(v):
    """changelog old_value is stored as text; restore a numeric type when possible."""
    if v is None:
        return None
    try:
        f = float(v)
        return int(f) if f.is_integer() else f
    except (TypeError, ValueError):
        return v


def _where(table: str, pk: dict):
    keys = ALLOW[table]["pk"]
    return " AND ".join(f"{k} = ?" for k in keys), [pk[k] for k in keys]


def _validate(table: str, pk: dict, column: str):
    spec = ALLOW.get(table)
    if not spec:
        raise ValueError(f"table not editable: {table}")
    if column not in spec["cols"]:
        raise ValueError(f"column not editable: {table}.{column}")
    if set(pk.keys()) != set(spec["pk"]):
        raise ValueError(f"pk for {table} must be {spec['pk']}, got {list(pk)}")


def apply_edits(con, edits: list[dict]) -> list[dict]:
    logged = []
    for e in edits:
        table, pk, col, newv = e["table"], e["pk"], e["column"], e.get("new_value")
        _validate(table, pk, col)
        wsql, wargs = _where(table, pk)
        row = con.execute(f"SELECT {col} FROM {table} WHERE {wsql}", wargs).fetchone()
        if row is None:
            raise ValueError(f"no {table} row for pk={pk}")
        old_val = row[0]
        con.execute(f"UPDATE {table} SET {col} = ? WHERE {wsql}", [newv] + wargs)
        logged.append({"table_name": table, "pk_json": json.dumps(pk, default=str),
                       "column_name": col, "old_value": old_val, "new_value": newv})
    return logged


def _coerce_pk(table: str, pk: dict) -> dict:
    out = {}
    for k, v in pk.items():
        if k in ("year", "quarter") and v not in (None, ""):
            out[k] = int(v)
        else:
            out[k] = v
    return out


def _ensure_row(con, table: str, pk: dict):
    """Insert a bare PK row if it doesn't exist, so a gap-fill can populate cols."""
    keys = ALLOW[table]["pk"]
    cols = ", ".join(keys)
    ph = ", ".join(["?"] * len(keys))
    con.execute(
        f"INSERT INTO {table} ({cols}) VALUES ({ph}) ON CONFLICT ({cols}) DO NOTHING",
        [pk[k] for k in keys])


def _csv_to_edits(con, path: str, table: str, ensure_rows: bool = True) -> list[dict]:
    """Parse an uploaded CSV (pk columns + data columns) into edits. With
    ensure_rows, insert any missing PK row first (skipped in dry-run / read-only).
    Only allowlisted data columns are honored."""
    import csv
    spec = ALLOW[table]
    pk_keys, data_cols = spec["pk"], set(spec["cols"])
    edits = []
    with open(path, newline="") as fh:
        reader = csv.DictReader(fh)
        missing = [k for k in pk_keys if k not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f"CSV missing PK columns {missing} for {table}; header={reader.fieldnames}")
        for row in reader:
            pk = _coerce_pk(table, {k: (row.get(k) or "").strip() for k in pk_keys})
            if ensure_rows:
                _ensure_row(con, table, pk)
            for col, val in row.items():
                if col in data_cols and val not in (None, ""):
                    edits.append({"table": table, "pk": pk, "column": col, "new_value": _coerce(val)})
    return edits


def compute_diff(con, edits: list[dict]) -> list[dict]:
    """Read current values for each edit (no write) — the review preview."""
    diff = []
    for e in edits:
        table, pk, col = e["table"], e["pk"], e["column"]
        _validate(table, pk, col)
        wsql, wargs = _where(table, pk)
        row = con.execute(f"SELECT {col} FROM {table} WHERE {wsql}", wargs).fetchone()
        old = row[0] if row else None
        diff.append({"table": table, "pk": pk, "column": col,
                     "old_value": (None if old is None else str(old)),
                     "new_value": (None if e.get("new_value") is None else str(e["new_value"]))})
    return diff


def _resolve_issue(issue_key: str, resolved_by: str | None, s3: str | None):
    """Mark the DqIssue resolved after an upload-to-resolve ingest (best-effort)."""
    try:
        sys.path.insert(0, str(_HERE / "era-server"))
        from db.engine import CacheSessionLocal       # type: ignore
        from db.models import DqIssue                   # type: ignore
        from datetime import datetime, timezone
        with CacheSessionLocal() as s:
            it = s.get(DqIssue, issue_key)
            if it:
                it.resolution_status = "resolved"
                it.resolved_by = resolved_by
                it.resolved_at = datetime.now(timezone.utc)
                if s3:
                    it.assigned_file_s3 = s3
                s.commit()
    except Exception as ex:  # noqa: BLE001
        print(f"[apply_edit] resolve_issue skipped: {ex}", file=sys.stderr, flush=True)


def _resolve_revert(entry_ids: list[int]):
    """Build edits that restore old_value, from the named changelog entries."""
    sys.path.insert(0, str(_HERE / "era-server"))
    from db.engine import CacheSessionLocal       # type: ignore
    from db.models import ChangelogEntry           # type: ignore
    from sqlalchemy import select
    edits = []
    with CacheSessionLocal() as s:
        rows = s.execute(select(ChangelogEntry).where(ChangelogEntry.id.in_(entry_ids))).scalars().all()
        for e in rows:
            edits.append({"table": e.table_name, "pk": json.loads(e.pk_json),
                          "column": e.column_name, "new_value": _coerce(e.old_value)})
    return edits


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", required=True)
    ap.add_argument("--result-json", default=None)
    ap.add_argument("--dry-run", action="store_true",
                    help="compute the diff (read-only) without applying — review preview")
    args = ap.parse_args()

    spec = json.load(open(args.spec))
    run_id = spec["run_id"]
    mode = spec.get("mode", "edit")
    db = os.environ.get("LOCAL_DB_PATH")
    if not db:
        print("apply_edit: LOCAL_DB_PATH not set", file=sys.stderr)
        return 2

    import duckdb
    con = duckdb.connect(db, read_only=args.dry_run)   # read-only for a dry-run preview
    try:
        if mode == "revert":
            edits = _resolve_revert(spec["entry_ids"])
        elif mode == "ingest":
            edits = _csv_to_edits(con, spec["source"], spec.get("table", "financials"),
                                  ensure_rows=not args.dry_run)
        else:
            edits = spec["edits"]

        if args.dry_run:
            diff = compute_diff(con, edits)
        else:
            logged = apply_edits(con, edits)
    finally:
        con.close()

    if args.dry_run:
        if args.result_json:
            with open(args.result_json, "w") as fh:
                json.dump({"diff": diff, "rows_affected": len(diff), "mode": mode}, fh)
        print(f"🔍 dry-run: {len(diff)} change(s) would apply (mode={mode}); not written", flush=True)
        return 0

    s3 = changelog.write_changelog_csv(logged, run_id)
    changelog.mirror_to_postgres(logged, run_id, s3)
    if mode == "revert":
        changelog.mark_reverted(spec["entry_ids"], run_id)
    elif mode == "ingest" and spec.get("issue_key"):
        _resolve_issue(spec["issue_key"], spec.get("resolved_by"), spec.get("archive_s3"))

    if args.result_json:
        try:
            with open(args.result_json, "w") as fh:
                json.dump({"rows_affected": len(logged), "changelog_path": s3, "mode": mode}, fh)
        except Exception:
            pass
    print(f"✅ applied {len(logged)} {mode} edit(s); changelog={s3}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
