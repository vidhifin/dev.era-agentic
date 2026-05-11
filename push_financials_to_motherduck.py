"""
push_financials_to_motherduck.py
----------------------------------
Replaces the entire financials table on MotherDuck with the local DB version.
This is the correct fix when MotherDuck has stale/pre-enrich data.

Strategy:
  1. Export local financials to a temp CSV
  2. Truncate MotherDuck financials
  3. Bulk-insert from CSV

Run from your terminal:
    python3 /Users/mukulpandit/Desktop/ERA/era-agentic/push_financials_to_motherduck.py
"""
import os, sys
from pathlib import Path

# ── Load env ──────────────────────────────────────────────────────────────────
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

LOCAL_DB = Path(__file__).parent.parent / "india_market.duckdb"
if not LOCAL_DB.exists():
    sys.exit(f"❌  Local DB not found: {LOCAL_DB}")

CSV = Path(__file__).parent / "financials_export.csv"

# ── Step 1: Export local financials to CSV ────────────────────────────────────
print(f"📤  Exporting local financials → {CSV.name} …")
con_local = duckdb.connect(str(LOCAL_DB), read_only=True)
n_local = con_local.execute("SELECT COUNT(*) FROM financials").fetchone()[0]
print(f"    Local rows: {n_local:,}")
con_local.execute(f"COPY financials TO '{CSV}' (HEADER, DELIMITER ',')")
con_local.close()
print(f"    Exported ✅")

# ── Step 2: Connect to MotherDuck ─────────────────────────────────────────────
print(f"\n☁️   Connecting to MotherDuck: md:{DB} …")
con_md = duckdb.connect(f"md:{DB}")
n_before = con_md.execute("SELECT COUNT(*) FROM financials").fetchone()[0]
print(f"    MotherDuck rows before: {n_before:,}")

# ── Step 3: Truncate and reload ───────────────────────────────────────────────
print(f"\n🗑️   Truncating MotherDuck financials …")
con_md.execute("DELETE FROM financials")

print(f"📥  Inserting from CSV …")
con_md.execute(f"""
    INSERT INTO financials
    SELECT
        symbol, period,
        TRY_CAST(year    AS INTEGER),
        TRY_CAST(quarter AS INTEGER),
        TRY_CAST(revenue                    AS DOUBLE),
        TRY_CAST(net_profit                 AS DOUBLE),
        TRY_CAST(ebitda                     AS DOUBLE),
        TRY_CAST(eps                        AS DOUBLE),
        TRY_CAST(assets                     AS DOUBLE),
        TRY_CAST(liabilities                AS DOUBLE),
        TRY_CAST(equity                     AS DOUBLE),
        TRY_CAST(debt                       AS DOUBLE),
        TRY_CAST(operating_cash_flow        AS DOUBLE),
        TRY_CAST(capital_expenditure        AS DOUBLE),
        TRY_CAST(depreciation_amortisation  AS DOUBLE),
        TRY_CAST(shares_outstanding         AS DOUBLE),
        TRY_CAST(cash_equivalents           AS DOUBLE),
        TRY_CAST(profit_before_tax          AS DOUBLE),
        TRY_CAST(tax_expense                AS DOUBLE),
        TRY_CAST(cash_from_financing        AS DOUBLE),
        TRY_CAST(interest_expense           AS DOUBLE),
        TRY_CAST(other_income               AS DOUBLE),
        TRY_CAST(fixed_assets               AS DOUBLE),
        TRY_CAST(investments_bs             AS DOUBLE),
        TRY_CAST(investing_cf               AS DOUBLE),
        TRY_CAST(net_cash_flow              AS DOUBLE),
        TRY_CAST(free_cash_flow             AS DOUBLE),
        TRY_CAST(dividend_payout_pct        AS DOUBLE),
        TRY_CAST(book_value_per_share       AS DOUBLE)
    FROM read_csv_auto('{CSV}', header=true, nullstr='')
""")

n_after = con_md.execute("SELECT COUNT(*) FROM financials").fetchone()[0]
print(f"    MotherDuck rows after:  {n_after:,}")

# ── Step 4: Verify NULL rates ─────────────────────────────────────────────────
print(f"\n── NULL rates on MotherDuck (FY2022+ annual) ──────────────────────────")
t = con_md.execute(
    "SELECT COUNT(*) FROM financials WHERE period='annual' AND quarter=0 AND year>=2022"
).fetchone()[0]

cols = ['revenue','net_profit','ebitda','eps',
        'assets','liabilities','equity','debt',
        'operating_cash_flow','capital_expenditure','depreciation_amortisation',
        'profit_before_tax','shares_outstanding','cash_equivalents',
        'book_value_per_share','fixed_assets','investments_bs']

for col in cols:
    n = con_md.execute(
        f"SELECT COUNT(*) FROM financials WHERE period='annual' AND quarter=0 "
        f"AND year>=2022 AND {col} IS NULL"
    ).fetchone()[0]
    bar = "✅" if n/t < 0.10 else "⚠️"
    print(f"  {bar} {col:<35}  {n:>5,}/{t:,}  ({n/t*100:.1f}%)")

con_md.close()

# ── Cleanup CSV ───────────────────────────────────────────────────────────────
CSV.unlink(missing_ok=True)
print(f"\n✅  Done — financials pushed to MotherDuck: md:{DB}")
