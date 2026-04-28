#!/usr/bin/env python3
"""Quick DB status check for financial data completeness.

Usage:
    python3 check_db_status.py                   # auto-locate india_market.duckdb
    python3 check_db_status.py --db /path/to.db  # explicit path
"""
import sys, argparse
from pathlib import Path

try:
    import duckdb
except ImportError:
    import subprocess; subprocess.check_call([sys.executable,"-m","pip","install","duckdb","--break-system-packages","-q"])
    import duckdb

_SEARCH = [
    Path(__file__).resolve().parent.parent / "india_market.duckdb",  # ERA/india_market.duckdb
    Path(__file__).resolve().parent / "india_market.duckdb",         # era-agentic/india_market.duckdb
    Path.home() / "Desktop" / "ERA" / "india_market.duckdb",
]

parser = argparse.ArgumentParser()
parser.add_argument("--db", default=None, help="Path to india_market.duckdb")
args = parser.parse_args()

if args.db:
    DB = Path(args.db)
else:
    DB = next((p for p in _SEARCH if p.exists()), None)
    if DB is None:
        print("ERROR: india_market.duckdb not found. Use --db /path/to.db")
        sys.exit(1)

print(f"DB: {DB}\n")
con = duckdb.connect(str(DB), read_only=True)

print("=" * 60)
print("  FINANCIAL DATA COMPLETENESS STATUS")
print("=" * 60)

# Overall null EPS counts
total_ann, null_eps, null_rev = con.execute("""
    SELECT COUNT(*),
           SUM(CASE WHEN eps IS NULL THEN 1 ELSE 0 END),
           SUM(CASE WHEN revenue IS NULL THEN 1 ELSE 0 END)
    FROM financials WHERE period='annual' AND quarter=0
""").fetchone()
print(f"\nAll annual records:  {total_ann:,}")
print(f"  Null EPS:          {null_eps:,}  ({100*null_eps/total_ann:.1f}%)")
print(f"  Null Revenue:      {null_rev:,}  ({100*null_rev/total_ann:.1f}%)")

# Recent years (FY2015+)
total_r, null_eps_r, null_rev_r = con.execute("""
    SELECT COUNT(*),
           SUM(CASE WHEN eps IS NULL THEN 1 ELSE 0 END),
           SUM(CASE WHEN revenue IS NULL THEN 1 ELSE 0 END)
    FROM financials WHERE period='annual' AND quarter=0 AND year >= 2015
""").fetchone()
print(f"\nSince FY2015 ({total_r:,} records):")
print(f"  Null EPS:          {null_eps_r:,}  ({100*null_eps_r/total_r:.1f}%)")
print(f"  Null Revenue:      {null_rev_r:,}  ({100*null_rev_r/total_r:.1f}%)")

# Cash equivalents (the main gap)
ce_total, ce_null = con.execute("""
    SELECT COUNT(*),
           SUM(CASE WHEN cash_equivalents IS NULL THEN 1 ELSE 0 END)
    FROM financials WHERE period='annual' AND quarter=0 AND year >= 2021
""").fetchone()
print(f"\nCash equivalents (FY2021+, {ce_total:,} records):")
print(f"  Null cash_equiv:  {ce_null:,}  ({100*ce_null/ce_total:.1f}%)")

# Per-year cash breakdown
print(f"\n  By year:")
yr_rows = con.execute("""
    SELECT year,
           COUNT(*) total,
           SUM(CASE WHEN cash_equivalents IS NULL THEN 1 ELSE 0 END) null_count
    FROM financials WHERE period='annual' AND quarter=0 AND year >= 2021
    GROUP BY year ORDER BY year
""").fetchall()
for yr, tot, nc in yr_rows:
    bar = "█" * int(20 * (1 - nc/tot)) + "░" * int(20 * nc/tot)
    print(f"    FY{yr}  {bar}  {tot-nc:4d}/{tot} filled  ({100*nc/tot:.0f}% null)")

# Cash flow coverage
cf_total, cf_ocf_null, cf_fin_null = con.execute("""
    SELECT COUNT(*),
           SUM(CASE WHEN operating_cash_flow IS NULL THEN 1 ELSE 0 END),
           SUM(CASE WHEN cash_from_financing IS NULL THEN 1 ELSE 0 END)
    FROM financials WHERE period='annual' AND quarter=0 AND year >= 2015
""").fetchone()
print(f"\nCash flow (FY2015+):")
print(f"  Null OCF:              {cf_ocf_null:,}  ({100*cf_ocf_null/cf_total:.1f}%)")
print(f"  Null cash_from_fin:    {cf_fin_null:,}  ({100*cf_fin_null/cf_total:.1f}%)")

# Shares outstanding
sh_null = con.execute("""
    SELECT SUM(CASE WHEN shares_outstanding IS NULL THEN 1 ELSE 0 END), COUNT(*)
    FROM financials WHERE period='annual' AND quarter=0 AND year >= 2015
""").fetchone()
print(f"  Null shares_out:       {sh_null[0]:,}  ({100*sh_null[0]/sh_null[1]:.1f}%)")

# Companies status
null_syms = con.execute("""
    SELECT COUNT(DISTINCT symbol) FROM financials
    WHERE period='annual' AND quarter=0 AND year >= 2015
      AND (eps IS NULL OR revenue IS NULL)
""").fetchone()[0]
total_syms = con.execute("""
    SELECT COUNT(DISTINCT symbol) FROM financials
    WHERE period='annual' AND quarter=0 AND year >= 2015
""").fetchone()[0]
print(f"\nCompanies with any null EPS/rev (FY2015+): {null_syms} / {total_syms}")

stale = con.execute("""
    SELECT COUNT(DISTINCT symbol) FROM (
        SELECT symbol, MAX(year) as max_year
        FROM financials WHERE period='annual' AND quarter=0
        GROUP BY symbol
    ) WHERE max_year < 2024
""").fetchone()[0]
print(f"Companies whose latest annual year < FY2024 (stale): {stale}")

# Price coverage
latest_price = con.execute('SELECT MAX(date) FROM prices').fetchone()[0]
price_cos = con.execute('SELECT COUNT(DISTINCT symbol) FROM prices').fetchone()[0]
total_rows = con.execute('SELECT COUNT(*) FROM prices').fetchone()[0]
print(f"\nPrices: {price_cos} symbols, {total_rows:,} rows, latest: {latest_price}")

# Dividends
try:
    div_cos = con.execute("SELECT COUNT(DISTINCT symbol) FROM corporate_actions WHERE action_type='dividend'").fetchone()[0]
    div_rows = con.execute("SELECT COUNT(*) FROM corporate_actions WHERE action_type='dividend'").fetchone()[0]
    total_cos = con.execute('SELECT COUNT(*) FROM companies').fetchone()[0]
    print(f"Dividends: {div_cos}/{total_cos} companies, {div_rows:,} records")
except Exception:
    pass

# Spot-check key stocks
print("\n" + "=" * 60)
print("  SPOT CHECK — Key Stocks")
print("=" * 60)
for sym in ["TCS", "HDFCBANK", "RELIANCE", "INFY", "ICICIBANK", "WIPRO", "TATAMOTORS", "BAJFINANCE"]:
    rows = con.execute("""
        SELECT year, eps, revenue, cash_equivalents, operating_cash_flow, shares_outstanding
        FROM financials WHERE symbol=? AND period='annual' AND quarter=0 AND year>=2021
        ORDER BY year
    """, [sym]).fetchall()
    if not rows:
        print(f"  {sym:<14} — no annual records FY2021+")
        continue
    n_total = len(rows)
    n_eps   = sum(1 for r in rows if r[1] is not None)
    n_cash  = sum(1 for r in rows if r[3] is not None)
    n_ocf   = sum(1 for r in rows if r[4] is not None)
    n_sh    = sum(1 for r in rows if r[5] is not None)
    status = "✅" if n_eps == n_total and n_cash >= n_total - 1 else "⚠️ "
    print(f"  {sym:<14} {status} EPS {n_eps}/{n_total}  Cash {n_cash}/{n_total}  OCF {n_ocf}/{n_total}  Shares {n_sh}/{n_total}")

con.close()
print("\nDone.")
