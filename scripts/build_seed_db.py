"""Build tests/fixtures/seed.duckdb — a tiny DB used by CI when the real
india_market.duckdb isn't available.

Copies rows for SEED_TICKERS from the real DB:
  - companies         (full row per ticker)
  - prices            (last 5 calendar years only — keeps file small)
  - financials        (all available years for these symbols)
  - shareholding      (all rows for these symbols, if table exists)
  - corporate_actions (all rows for these symbols, if table exists)
Also copies small lookup tables in full:
  - sector_benchmarks, macro_data, index_constituents, index_prices
    (each only if present)

Re-run when schema changes or when you want fresher data. Target size < 10 MB
so the fixture commits cleanly.

Usage:  python3 scripts/build_seed_db.py [--src path/to/india_market.duckdb]
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import duckdb

SEED_TICKERS = ["RELIANCE", "INFY", "TCS", "HDFCBANK", "ITC"]
PRICE_YEARS  = 5

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SRC = REPO_ROOT / "india_market.duckdb"
DEFAULT_DST = REPO_ROOT / "tests" / "fixtures" / "seed.duckdb"


def copy_filtered(src, dst, table: str, where: str, params: list | None = None):
    """Copy rows from src.<table> into dst.<table>, preserving schema."""
    try:
        schema = src.execute(f"DESCRIBE {table}").fetchall()
    except duckdb.Error:
        print(f"  [skip] table '{table}' not in source")
        return
    cols = ", ".join(f'"{r[0]}" {r[1]}' for r in schema)
    dst.execute(f'CREATE TABLE IF NOT EXISTS "{table}" ({cols})')

    rows = src.execute(f"SELECT * FROM {table} WHERE {where}", params or []).fetchall()
    if not rows:
        print(f"  {table}: 0 rows")
        return
    placeholders = ", ".join(["?"] * len(rows[0]))
    dst.executemany(f"INSERT INTO {table} VALUES ({placeholders})", rows)
    print(f"  {table}: {len(rows):>8,} rows")


def copy_full(src, dst, table: str):
    try:
        src.execute(f"SELECT 1 FROM {table} LIMIT 1")
    except duckdb.Error:
        print(f"  [skip] table '{table}' not in source")
        return
    schema = src.execute(f"DESCRIBE {table}").fetchall()
    cols = ", ".join(f'"{r[0]}" {r[1]}' for r in schema)
    dst.execute(f'CREATE TABLE IF NOT EXISTS "{table}" ({cols})')
    rows = src.execute(f"SELECT * FROM {table}").fetchall()
    if not rows:
        print(f"  {table}: 0 rows")
        return
    placeholders = ", ".join(["?"] * len(rows[0]))
    dst.executemany(f"INSERT INTO {table} VALUES ({placeholders})", rows)
    print(f"  {table}: {len(rows):>8,} rows (full copy)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=str(DEFAULT_SRC))
    ap.add_argument("--dst", default=str(DEFAULT_DST))
    args = ap.parse_args()

    src_path = Path(args.src)
    dst_path = Path(args.dst)

    if not src_path.exists():
        sys.exit(f"source DB not found: {src_path}")

    dst_path.parent.mkdir(parents=True, exist_ok=True)
    if dst_path.exists():
        print(f"removing existing {dst_path}")
        dst_path.unlink()

    print(f"==> Building seed DB at {dst_path}")
    print(f"    Source:  {src_path}")
    print(f"    Tickers: {SEED_TICKERS}")
    print(f"    Prices:  last {PRICE_YEARS} years only")

    src = duckdb.connect(str(src_path), read_only=True)
    dst = duckdb.connect(str(dst_path))

    placeholders = ", ".join(["?"] * len(SEED_TICKERS))
    in_clause = f"symbol IN ({placeholders})"

    copy_filtered(src, dst, "companies", in_clause, SEED_TICKERS)
    copy_filtered(
        src, dst, "prices",
        f"{in_clause} AND date >= (CURRENT_DATE - INTERVAL {PRICE_YEARS} YEAR)",
        SEED_TICKERS,
    )
    copy_filtered(src, dst, "financials", in_clause, SEED_TICKERS)
    copy_filtered(src, dst, "shareholding", in_clause, SEED_TICKERS)
    copy_filtered(src, dst, "corporate_actions", in_clause, SEED_TICKERS)

    for tbl in ("sector_benchmarks", "macro_data", "index_constituents", "index_prices"):
        copy_full(src, dst, tbl)

    src.close()
    dst.close()

    size_mb = dst_path.stat().st_size / 1_048_576
    print(f"\n==> Done. {dst_path} = {size_mb:.1f} MB")
    if size_mb > 10:
        print("    WARNING: > 10 MB. Consider lowering PRICE_YEARS or trimming tickers.")


if __name__ == "__main__":
    main()
