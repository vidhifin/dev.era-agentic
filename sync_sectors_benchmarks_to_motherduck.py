#!/usr/bin/env python3
"""
sync_sectors_benchmarks_to_motherduck.py
-----------------------------------------
One-shot sync: pushes two changes made on 2026-05-13 to MotherDuck:

  1. companies.sector — Financial Services split into Banks / Finance / Insurance
  2. sector_benchmarks — full replace with cleaned local table

Run from ERA/ or era-agentic/:
    python3 era-agentic/sync_sectors_benchmarks_to_motherduck.py
"""

import os, sys, duckdb
from pathlib import Path

# ── Load .env ─────────────────────────────────────────────────────────────────
_ENV = Path(__file__).parent / "era-server" / ".env"
if _ENV.exists():
    for line in _ENV.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        k = k.strip(); v = v.strip().strip('"').strip("'")
        if k and k not in os.environ:
            os.environ[k] = v

TOKEN = os.environ.get("MOTHERDUCK_TOKEN", "").strip()
DB    = os.environ.get("MOTHERDUCK_DB", "india_market").strip()

if not TOKEN:
    sys.exit("❌  MOTHERDUCK_TOKEN not set in era-server/.env")

os.environ["motherduck_token"] = TOKEN

LOCAL_DB = Path(__file__).parent.parent / "india_market.duckdb"
if not LOCAL_DB.exists():
    sys.exit(f"❌  Local DB not found: {LOCAL_DB}")

# ── Connect ───────────────────────────────────────────────────────────────────
print(f"☁️   Connecting to MotherDuck: md:{DB}")
md = duckdb.connect(f"md:{DB}")

# ── 1. Update companies.sector ────────────────────────────────────────────────
print("\n📋  Updating companies.sector (Financial Services → Banks/Finance/Insurance)...")
for new_sector, industry in [("Banks", "Banks"), ("Insurance", "Insurance"), ("Finance", "Finance")]:
    md.execute(
        "UPDATE companies SET sector=? WHERE industry=? AND sector='Financial Services'",
        [new_sector, industry]
    )
    n = md.execute("SELECT COUNT(*) FROM companies WHERE sector=?", [new_sector]).fetchone()[0]
    print(f"   {new_sector:<12}: {n} companies in MotherDuck")

# ── 2. Full replace sector_benchmarks ────────────────────────────────────────
print("\n📊  Replacing sector_benchmarks (full replace)...")
local = duckdb.connect(str(LOCAL_DB), read_only=True)
rows  = local.execute("SELECT sector, metric, value, updated_date FROM sector_benchmarks").fetchall()
local.close()

md.execute("DELETE FROM sector_benchmarks")
md.executemany("INSERT INTO sector_benchmarks VALUES (?,?,?,?)", rows)
print(f"   Inserted {len(rows)} rows")

# ── Verify ────────────────────────────────────────────────────────────────────
print("\n✅  Verification:")
bm = md.execute(
    "SELECT sector, metric, value FROM sector_benchmarks "
    "WHERE sector IN ('Banks','Finance','Insurance') ORDER BY sector, metric"
).fetchall()
for r in bm:
    print(f"   {r[0]:<12} {r[1]:<25} {r[2]}")

md.close()
print("\n✅  Sync complete.")
