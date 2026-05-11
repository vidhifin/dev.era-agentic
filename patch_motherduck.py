"""
patch_motherduck.py
--------------------
Pushes all pending fixes to MotherDuck in one shot:
  1. Sector/industry normalisation (154 → 22 NSE sectors)
  2. Corporate actions: AHCL bonus value + remove 772GS2055 govt bond

Run once from your terminal:
    python3 /Users/mukulpandit/Desktop/ERA/era-agentic/patch_motherduck.py
"""
import os, sys
from pathlib import Path

# ── Load env ─────────────────────────────────────────────────────────────────
_ENV = Path(__file__).parent / "era-server" / ".env"
if _ENV.exists():
    with open(_ENV) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            k = k.strip(); v = v.strip().strip('"').strip("'")
            if k and k not in os.environ:
                os.environ[k] = v

TOKEN = os.getenv("MOTHERDUCK_TOKEN", "").strip()
DB    = os.getenv("MOTHERDUCK_DB", "india_market").strip()
if not TOKEN:
    sys.exit("❌  MOTHERDUCK_TOKEN not found in era-server/.env")

os.environ["motherduck_token"] = TOKEN

import duckdb

# Pull the sector mapping from normalise_sectors.py
sys.path.insert(0, str(Path(__file__).parent))
from normalise_sectors import SECTOR_MAP, INDUSTRY_OVERRIDE, MANUAL_OVERRIDES, resolve

print(f"☁️   Connecting to MotherDuck: md:{DB}")
con = duckdb.connect(f"md:{DB}")

# ── 1. Sector / industry normalisation ───────────────────────────────────────
print("\n── Step 1: Sector/industry normalisation ─────────────────────────────")
rows = con.execute("SELECT symbol, sector, industry FROM companies ORDER BY symbol").fetchall()

changes = []
for sym, sec, ind in rows:
    new_sec, new_ind = resolve(sym, sec or "", ind or "")
    if new_sec != sec or new_ind != ind:
        changes.append((sym, new_sec, new_ind))

print(f"   {len(changes)} companies to update...")
for sym, new_sec, new_ind in changes:
    con.execute("UPDATE companies SET sector=?, industry=? WHERE symbol=?",
                [new_sec, new_ind, sym])
print(f"   ✅  Sector/industry normalised — {len(changes)} companies updated.")

# Verify
sector_counts = con.execute(
    "SELECT sector, COUNT(*) as cnt FROM companies GROUP BY sector ORDER BY cnt DESC"
).fetchall()
print(f"\n   Final: {len(sector_counts)} distinct sectors")
for sec, cnt in sector_counts:
    print(f"    {cnt:5d}  {sec}")

# ── 2. Corporate actions fixes ────────────────────────────────────────────────
print("\n── Step 2: Corporate actions fixes ───────────────────────────────────")

# Fix AHCL bonus value
con.execute("""
    UPDATE corporate_actions
    SET value = 2.0,
        remarks = 'Bonus 1:1 (ratio 2.0 — share count doubles)'
    WHERE symbol='AHCL' AND date='2026-04-24' AND action_type='bonus'
""")
print("   ✅  AHCL bonus value set to 2.0")

# Remove government bond record
con.execute("DELETE FROM corporate_actions WHERE symbol='772GS2055'")
print("   ✅  772GS2055 govt bond record removed")

# Verify
remaining = con.execute(
    "SELECT symbol, action_type, value, remarks FROM corporate_actions WHERE value IS NULL ORDER BY action_type"
).fetchall()
print(f"\n   Remaining NULL-value records: {len(remaining)}")
for r in remaining:
    print(f"     {r}")

con.close()
print("\n✅  All MotherDuck patches applied.")
