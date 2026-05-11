"""
sync_sectors_to_motherduck.py
------------------------------
One-shot script: reads sector/industry from local india_market.duckdb
and pushes them to MotherDuck (only fills NULLs, never overwrites).

Run from ERA/ or era-agentic/ — it resolves paths automatically.
    python3 sync_sectors_to_motherduck.py
"""

import os
import sys
from pathlib import Path

# ── Resolve paths ─────────────────────────────────────────────────────────────
_SCRIPT_DIR  = Path(__file__).parent
_ERA_DIR     = _SCRIPT_DIR.parent          # ERA/
LOCAL_DB     = _ERA_DIR / "india_market.duckdb"

# Load .env from era-server (has MOTHERDUCK_TOKEN + MOTHERDUCK_DB)
_ENV_FILE = _SCRIPT_DIR / "era-server" / ".env"
if _ENV_FILE.exists():
    with open(_ENV_FILE) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            k = k.strip(); v = v.strip().strip('"').strip("'")
            if k and k not in os.environ:
                os.environ[k] = v

MOTHERDUCK_TOKEN = os.getenv("MOTHERDUCK_TOKEN", "").strip()
MOTHERDUCK_DB    = os.getenv("MOTHERDUCK_DB", "india_market").strip()

if not MOTHERDUCK_TOKEN:
    sys.exit("❌  MOTHERDUCK_TOKEN not found in era-server/.env")
if not LOCAL_DB.exists():
    sys.exit(f"❌  Local DB not found: {LOCAL_DB}")

os.environ["motherduck_token"] = MOTHERDUCK_TOKEN

import duckdb

# ── Read sector data from local DB ────────────────────────────────────────────
print(f"📂  Reading sector data from local DB: {LOCAL_DB}")
local = duckdb.connect(str(LOCAL_DB), read_only=True)
rows = local.execute("""
    SELECT symbol, sector, industry
    FROM companies
    WHERE sector IS NOT NULL AND sector != ''
""").fetchall()
local.close()
print(f"   Found {len(rows):,} companies with sector data locally.")

# ── Connect to MotherDuck ─────────────────────────────────────────────────────
print(f"\n☁️   Connecting to MotherDuck: md:{MOTHERDUCK_DB}")
md = duckdb.connect(f"md:{MOTHERDUCK_DB}")

before_null = md.execute(
    "SELECT COUNT(*) FROM companies WHERE sector IS NULL OR sector = ''"
).fetchone()[0]
total = md.execute("SELECT COUNT(*) FROM companies").fetchone()[0]
print(f"   Before: {before_null}/{total} companies missing sector ({100*before_null/total:.1f}% null)")

# ── Push updates — COALESCE semantics (never overwrite existing) ──────────────
print("\n🔄  Pushing updates (filling NULLs only)…")

updated = 0
for sym, sector, industry in rows:
    md.execute("""
        UPDATE companies
        SET sector   = COALESCE(sector,   ?),
            industry = COALESCE(industry, ?)
        WHERE symbol = ?
          AND (sector IS NULL OR sector = '')
    """, [sector, industry, sym])

after_null = md.execute(
    "SELECT COUNT(*) FROM companies WHERE sector IS NULL OR sector = ''"
).fetchone()[0]

filled = before_null - after_null
print(f"   ✅  {filled:,} companies updated in MotherDuck")
print(f"   After:  {after_null}/{total} null ({100*after_null/total:.1f}%)")

md.close()
print("\n✅  Sync complete.")
