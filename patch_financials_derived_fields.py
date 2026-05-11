"""
patch_financials_derived_fields.py
-----------------------------------
Fills NULL financial fields that are mathematically derivable from data
already in the DB. Safe to run multiple times (COALESCE-style: never
overwrites an existing non-NULL value).

Derived fields:
  1. equity              = assets - liabilities
  2. ebitda              = profit_before_tax + depreciation + interest_expense
  3. tax_expense         = profit_before_tax - net_profit
  4. book_value_per_share= equity * 1e7 / shares_outstanding
  5. shares_outstanding  = abs(net_profit) * 1e7 / abs(eps)  [sign-consistent rows]

Run:
    python3 era-agentic/patch_financials_derived_fields.py            # local DB
    python3 era-agentic/patch_financials_derived_fields.py --motherduck
"""
import os, sys, argparse
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("--motherduck", action="store_true")
args = parser.parse_args()


def patch(con, label: str):
    print(f"\n── {label} ──────────────────────────────────────────────────────")

    steps = [
        # NOTE: equity = assets - liabilities would always yield 0.
        # The DB stores Screener.in's "Total Liabilities" (the full liabilities+equity
        # side of the balance sheet) in the liabilities column — which by accounting
        # identity always equals Total Assets. So assets - liabilities = 0 always.
        # Equity is populated directly from Screener.in; never derive it from assets-liab.

        # 1. ebitda = pbt + d&a + interest
        ("ebitda (pbt + d&a + interest)",
         """UPDATE financials
            SET ebitda = ROUND(
                profit_before_tax
                + COALESCE(depreciation_amortisation, 0)
                + COALESCE(interest_expense, 0), 2)
            WHERE ebitda IS NULL
              AND profit_before_tax IS NOT NULL
              AND depreciation_amortisation IS NOT NULL"""),

        # 3. tax_expense = pbt - pat
        ("tax_expense (pbt - pat)",
         """UPDATE financials
            SET tax_expense = ROUND(profit_before_tax - net_profit, 2)
            WHERE tax_expense IS NULL
              AND profit_before_tax IS NOT NULL
              AND net_profit IS NOT NULL"""),

        # 4. shares_outstanding from pat/eps (sign-consistent only)
        ("shares_outstanding (pat / eps)",
         """UPDATE financials
            SET shares_outstanding = CAST(ABS(net_profit) * 1e7 / ABS(eps) AS BIGINT)
            WHERE shares_outstanding IS NULL
              AND period = 'annual' AND quarter = 0
              AND eps IS NOT NULL AND eps != 0
              AND net_profit IS NOT NULL AND net_profit != 0
              AND SIGN(eps) = SIGN(net_profit)"""),

        # 5. book_value_per_share (first pass: may need equity filled first)
        ("book_value_per_share (equity * 1e7 / shares)",
         """UPDATE financials
            SET book_value_per_share = ROUND(equity * 1e7 / shares_outstanding, 2)
            WHERE book_value_per_share IS NULL
              AND equity IS NOT NULL AND equity > 0
              AND shares_outstanding IS NOT NULL AND shares_outstanding > 0"""),
    ]

    for desc, sql in steps:
        con.execute(sql)
        # Verify
        col = desc.split()[0]
        n = con.execute(
            f"SELECT COUNT(*) FROM financials WHERE {col} IS NULL "
            f"AND period='annual' AND quarter=0"
        ).fetchone()[0]
        t = con.execute(
            "SELECT COUNT(*) FROM financials WHERE period='annual' AND quarter=0"
        ).fetchone()[0]
        print(f"  {desc:<45}  remaining NULL = {n:>5,}/{t:,} ({n/t*100:.1f}%)")


import duckdb

# ── Local DB ──────────────────────────────────────────────────────────────────
local_db = Path(__file__).parent.parent / "india_market.duckdb"
if not local_db.exists():
    sys.exit(f"❌  Local DB not found: {local_db}")

con = duckdb.connect(str(local_db))
patch(con, "Local DB")
con.close()

# ── MotherDuck ────────────────────────────────────────────────────────────────
if args.motherduck:
    env = Path(__file__).parent / "era-server" / ".env"
    if env.exists():
        with open(env) as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, _, v = line.partition("=")
                k = k.strip(); v = v.strip().strip('"').strip("'")
                if k and k not in os.environ:
                    os.environ[k] = v
    token = os.getenv("MOTHERDUCK_TOKEN", "").strip()
    db    = os.getenv("MOTHERDUCK_DB", "india_market").strip()
    if not token:
        sys.exit("❌  MOTHERDUCK_TOKEN not set")
    os.environ["motherduck_token"] = token
    con_md = duckdb.connect(f"md:{db}")
    patch(con_md, f"MotherDuck: md:{db}")
    con_md.close()

print("\n✅  Done.")
