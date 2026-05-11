"""
patch_shareholding_motherduck.py
---------------------------------
Applies all shareholding NULL fixes to MotherDuck.

  1. promoter_pct / fii_pct / dii_pct  — 4-tier logic:
       Cat A: sum >= 99.0%  → set null col = 0.0
       Cat B: exactly 1 col null, sum >= 90%  → fill with residual (100 - sum)
       Cat C: BSE (no-promoter company) → promoter_pct = 0.0
       Cat D: any remaining nulls → 0.0

  2. total_shares  — backfill from financials.shares_outstanding (latest annual year)

Run from your terminal:
    python3 /Users/mukulpandit/Desktop/ERA/era-agentic/patch_shareholding_motherduck.py
"""
import os, sys
from pathlib import Path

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

print(f"☁️   Connecting to MotherDuck: md:{DB} …")
con = duckdb.connect(f"md:{DB}")
print("✅  Connected.\n")

total = con.execute("SELECT COUNT(*) FROM shareholding").fetchone()[0]
print(f"Total shareholding rows: {total:,}\n")

# ── Step 1a: Cat A — sum >= 99.0%, set null pct cols to 0.0 ──────────────────
print("── Step 1a: Cat A (sum >= 99.0% → null = 0.0) ───────────────────────────")
for col in ['promoter_pct', 'fii_pct', 'dii_pct']:
    before = con.execute(f"SELECT COUNT(*) FROM shareholding WHERE {col} IS NULL").fetchone()[0]
    con.execute(f"""
        UPDATE shareholding
        SET {col} = 0.0
        WHERE {col} IS NULL
          AND (COALESCE(promoter_pct,0)+COALESCE(fii_pct,0)+COALESCE(dii_pct,0)+COALESCE(public_pct,0)) >= 99.0
    """)
    after = con.execute(f"SELECT COUNT(*) FROM shareholding WHERE {col} IS NULL").fetchone()[0]
    print(f"  {col:<20}  fixed={before-after:>5,} → 0.0   remaining={after:>4,}")

# ── Step 1b: Cat B — exactly 1 col null, fill with residual ──────────────────
print()
print("── Step 1b: Cat B (1 col null, sum >= 90% → fill residual) ─────────────")
for col, others in [
    ('promoter_pct', ['fii_pct','dii_pct','public_pct']),
    ('fii_pct',      ['promoter_pct','dii_pct','public_pct']),
    ('dii_pct',      ['promoter_pct','fii_pct','public_pct']),
]:
    other_null_check = ' AND '.join([f'{c} IS NOT NULL' for c in others])
    other_sum        = '+'.join([f'COALESCE({c},0)' for c in others])
    before = con.execute(f"SELECT COUNT(*) FROM shareholding WHERE {col} IS NULL").fetchone()[0]
    con.execute(f"""
        UPDATE shareholding
        SET {col} = GREATEST(0.0, ROUND(100.0 - ({other_sum}), 2))
        WHERE {col} IS NULL
          AND {other_null_check}
          AND ({other_sum}) >= 90.0
    """)
    after = con.execute(f"SELECT COUNT(*) FROM shareholding WHERE {col} IS NULL").fetchone()[0]
    print(f"  {col:<20}  fixed={before-after:>5,} (residual)   remaining={after:>4,}")

# ── Step 1c: Cat C — BSE, no-promoter company ────────────────────────────────
print()
print("── Step 1c: Cat C (BSE no-promoter → promoter_pct = 0.0) ───────────────")
con.execute("UPDATE shareholding SET promoter_pct = 0.0 WHERE symbol='BSE' AND promoter_pct IS NULL")
print("  BSE promoter_pct set to 0.0")

# ── Step 1d: Cat D — any still-null pct cols → 0.0 ───────────────────────────
print()
print("── Step 1d: Cat D (remaining nulls → 0.0) ───────────────────────────────")
for col in ['promoter_pct', 'fii_pct', 'dii_pct']:
    n = con.execute(f"SELECT COUNT(*) FROM shareholding WHERE {col} IS NULL").fetchone()[0]
    if n > 0:
        con.execute(f"UPDATE shareholding SET {col} = 0.0 WHERE {col} IS NULL")
        print(f"  {col:<20}  {n} rows → 0.0")
    else:
        print(f"  {col:<20}  no remaining nulls")

# ── Step 2a: Fill NULL shares_outstanding in financials via EPS formula ───────
# shares_outstanding was never written for many companies despite EPS+net_profit
# being available. Formula: shares = net_profit * 1e7 / EPS
print()
print("── Step 2a: Fill financials.shares_outstanding (net_profit/EPS) ─────────")
before_f = con.execute("""
    SELECT COUNT(*) FROM financials
    WHERE shares_outstanding IS NULL AND period='annual' AND quarter=0
      AND eps > 0 AND net_profit IS NOT NULL AND net_profit != 0
""").fetchone()[0]
con.execute("""
    UPDATE financials
    SET shares_outstanding = CAST(ABS(net_profit) * 1e7 / eps AS BIGINT)
    WHERE shares_outstanding IS NULL
      AND period  = 'annual'
      AND quarter = 0
      AND eps IS NOT NULL AND eps > 0
      AND net_profit IS NOT NULL AND net_profit != 0
""")
after_f = con.execute("""
    SELECT COUNT(*) FROM financials
    WHERE shares_outstanding IS NULL AND period='annual' AND quarter=0
      AND eps > 0 AND net_profit IS NOT NULL AND net_profit != 0
""").fetchone()[0]
print(f"  financials: filled {before_f - after_f:,} rows via formula")

# ── Step 2b: Backfill total_shares from financials.shares_outstanding ─────────
print()
print("── Step 2b: Backfill shareholding.total_shares from financials ──────────")
before = con.execute("SELECT COUNT(*) FROM shareholding WHERE total_shares IS NULL").fetchone()[0]
con.execute("""
    UPDATE shareholding s
    SET total_shares = (
        SELECT CAST(f.shares_outstanding AS BIGINT)
        FROM financials f
        WHERE f.symbol  = s.symbol
          AND f.period  = 'annual'
          AND f.quarter = 0
          AND f.shares_outstanding IS NOT NULL
        ORDER BY f.year DESC
        LIMIT 1
    )
    WHERE s.total_shares IS NULL
""")
after  = con.execute("SELECT COUNT(*) FROM shareholding WHERE total_shares IS NULL").fetchone()[0]
print(f"  Filled {before-after:,} rows   still NULL={after:,} (no financials — MNCs/micro-caps/new listings)")

# ── Verify ────────────────────────────────────────────────────────────────────
print()
print("── Final NULL counts ────────────────────────────────────────────────────")
for col in ['promoter_pct','fii_pct','dii_pct','public_pct','total_shares']:
    n = con.execute(f"SELECT COUNT(*) FROM shareholding WHERE {col} IS NULL").fetchone()[0]
    print(f"  {col:<20}  NULL={n:>5,}  ({n/total*100:.1f}%)")

con.close()
print("\n✅  Done — shareholding patches applied to MotherDuck.")
