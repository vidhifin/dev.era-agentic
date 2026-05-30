#!/usr/bin/env python3
"""
sync_to_motherduck.py — Push daily price updates from local DuckDB → MotherDuck.

Called automatically by update_daily.sh after each NSE price pull.
Only syncs NEW rows (anything after MotherDuck's current max date) so it's
fast regardless of how large the total prices table gets.

Tables synced:
  prices         — new rows only (incremental by date)
  fetched_dates  — new rows only (tracking table)
  sector_benchmarks — full replace (small table, changes after --benchmarks)
"""

import os
import sys
from pathlib import Path

# ── Load .env ─────────────────────────────────────────────────────────────────
_script_dir = Path(__file__).parent.resolve()
# sync_to_motherduck.py lives inside era-agentic/, so era-server/.env is one level down
_env_path   = _script_dir / "era-server" / ".env"

try:
    from dotenv import load_dotenv
    load_dotenv(_env_path)
except ImportError:
    # Parse .env manually as fallback
    if _env_path.exists():
        for line in _env_path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, _, v = line.partition("=")
                os.environ.setdefault(k.strip(), v.strip())

MOTHERDUCK_TOKEN = os.getenv("MOTHERDUCK_TOKEN", "").strip()
MOTHERDUCK_DB    = os.getenv("MOTHERDUCK_DB", "india_market_updated_07052026").strip()
LOCAL_DB_PATH    = str(_script_dir / "india_market.duckdb")

# ── Pre-flight checks ─────────────────────────────────────────────────────────
if not MOTHERDUCK_TOKEN:
    print("[sync_md] MOTHERDUCK_TOKEN not set — skipping MotherDuck sync")
    sys.exit(0)

if not Path(LOCAL_DB_PATH).exists():
    print(f"[sync_md] Local DB not found: {LOCAL_DB_PATH} — skipping")
    sys.exit(0)

os.environ["MOTHERDUCK_TOKEN"] = MOTHERDUCK_TOKEN

try:
    import duckdb
except ImportError:
    print("[sync_md] duckdb not installed — skipping MotherDuck sync")
    sys.exit(0)

# ── Connect ───────────────────────────────────────────────────────────────────
print(f"[sync_md] Connecting to MotherDuck: md:{MOTHERDUCK_DB}", flush=True)
try:
    con = duckdb.connect(f"md:{MOTHERDUCK_DB}")
except Exception as e:
    print(f"[sync_md] MotherDuck connection failed: {e}")
    sys.exit(1)

print(f"[sync_md] Attaching local DB: {LOCAL_DB_PATH}", flush=True)
try:
    con.execute(f"ATTACH '{LOCAL_DB_PATH}' AS local_db (READ_ONLY)")
except Exception as e:
    print(f"[sync_md] Failed to attach local DB: {e}")
    sys.exit(1)


# ── Helper ────────────────────────────────────────────────────────────────────
def run(label: str, sql: str):
    try:
        result = con.execute(sql)
        rows   = result.rowcount if result.rowcount >= 0 else "?"
        print(f"[sync_md] {label}: {rows} rows affected", flush=True)
    except Exception as e:
        print(f"[sync_md] {label} FAILED: {e}", flush=True)


# ── 1. Prices — incremental: only rows newer than MotherDuck's current max ────
print("[sync_md] Syncing prices (incremental)…", flush=True)
run("prices", """
    INSERT INTO prices
    SELECT l.*
    FROM local_db.prices l
    WHERE l.date > (
        SELECT COALESCE(MAX(date), DATE '1900-01-01') FROM prices
    )
    ON CONFLICT DO NOTHING
""")

# ── 2. fetched_dates — incremental ───────────────────────────────────────────
print("[sync_md] Syncing fetched_dates…", flush=True)
run("fetched_dates", """
    INSERT INTO fetched_dates
    SELECT l.*
    FROM local_db.fetched_dates l
    WHERE l.date > (
        SELECT COALESCE(MAX(date), DATE '1900-01-01') FROM fetched_dates
    )
    ON CONFLICT DO NOTHING
""")

# ── 3. sector_benchmarks — full replace (tiny table, always fresh) ────────────
print("[sync_md] Syncing sector_benchmarks (full replace)…", flush=True)
run("sector_benchmarks delete", "DELETE FROM sector_benchmarks")
run("sector_benchmarks insert", """
    INSERT INTO sector_benchmarks
    SELECT * FROM local_db.sector_benchmarks
""")

# ── Done ──────────────────────────────────────────────────────────────────────
# Verify latest date in MotherDuck matches local
try:
    local_max  = con.execute("SELECT MAX(date) FROM local_db.prices").fetchone()[0]
    remote_max = con.execute("SELECT MAX(date) FROM prices").fetchone()[0]
    print(f"[sync_md] ✅ Sync complete — local max: {local_max} | MotherDuck max: {remote_max}",
          flush=True)
except Exception:
    print("[sync_md] ✅ Sync complete", flush=True)

con.close()
