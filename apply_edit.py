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
    args = ap.parse_args()

    spec = json.load(open(args.spec))
    run_id = spec["run_id"]
    mode = spec.get("mode", "edit")
    db = os.environ.get("LOCAL_DB_PATH")
    if not db:
        print("apply_edit: LOCAL_DB_PATH not set", file=sys.stderr)
        return 2

    if mode == "revert":
        edits = _resolve_revert(spec["entry_ids"])
    else:
        edits = spec["edits"]

    import duckdb
    con = duckdb.connect(db)          # read-write on the copy-swap scratch
    try:
        logged = apply_edits(con, edits)
    finally:
        con.close()

    s3 = changelog.write_changelog_csv(logged, run_id)
    changelog.mirror_to_postgres(logged, run_id, s3)
    if mode == "revert":
        changelog.mark_reverted(spec["entry_ids"], run_id)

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
