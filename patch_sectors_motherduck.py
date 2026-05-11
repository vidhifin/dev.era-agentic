"""
patch_sectors_motherduck.py
----------------------------
One-shot: apply manual sector/industry corrections to MotherDuck companies table.
Run once then delete.

    python3 patch_sectors_motherduck.py
"""
import os, sys
from pathlib import Path

_ENV_FILE = Path(__file__).parent / "era-server" / ".env"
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

TOKEN = os.getenv("MOTHERDUCK_TOKEN", "").strip()
DB    = os.getenv("MOTHERDUCK_DB", "india_market").strip()
if not TOKEN:
    sys.exit("❌  MOTHERDUCK_TOKEN not found in era-server/.env")

os.environ["motherduck_token"] = TOKEN

import duckdb

UPDATES = [
    ("ATGL",      "Gas Distribution", "City Gas Distribution"),
    ("ETERNAL",   "Retail - Online",  "Food Delivery"),
    ("MAHAPE-RE", "Realty",           "Government Real Estate"),
]

print(f"☁️   Connecting to MotherDuck: md:{DB}")
con = duckdb.connect(f"md:{DB}")

for sym, sector, industry in UPDATES:
    row = con.execute(
        "SELECT symbol, company_name, sector, industry FROM companies WHERE symbol=?", [sym]
    ).fetchone()
    if not row:
        print(f"  ⚠️  {sym} not found in MotherDuck — skipped")
        continue
    print(f"  Before: {row}")
    con.execute(
        "UPDATE companies SET sector=?, industry=? WHERE symbol=?",
        [sector, industry, sym]
    )
    row = con.execute(
        "SELECT symbol, company_name, sector, industry FROM companies WHERE symbol=?", [sym]
    ).fetchone()
    print(f"  After:  {row}")
    print()

con.close()
print("✅  MotherDuck patch complete.")
