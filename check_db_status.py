#!/usr/bin/env python3
"""Quick DB status check for financial data completeness."""
import sys
from pathlib import Path

try:
    import duckdb
except ImportError:
    import subprocess; subprocess.check_call([sys.executable,"-m","pip","install","duckdb","--break-system-packages","-q"])
    import duckdb

DB = Path.home() / "Desktop" / "ERA" / "india_market.duckdb"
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

# How many companies still have null EPS since FY2015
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

# Spot-check key stocks
print("\n" + "=" * 60)
print("  SPOT CHECK — Key Stocks (Annual EPS Coverage)")
print("=" * 60)
for sym in ["TCS", "HDFCBANK", "RELIANCE", "INFY", "ICICIBANK", "WIPRO", "TATAMOTORS"]:
    rows = con.execute("""
        SELECT year, eps, revenue, cash_from_financing
        FROM financials WHERE symbol=? AND period='annual' AND quarter=0 AND year>=2015
        ORDER BY year
    """, [sym]).fetchall()
    if not rows:
        print(f"  {sym:<14} — no annual records")
        continue
    n_total = len(rows)
    n_eps   = sum(1 for r in rows if r[1] is not None)
    n_cf    = sum(1 for r in rows if r[3] is not None)
    years_null = [r[0] for r in rows if r[1] is None]
    status = "✅" if n_eps == n_total else "⚠️ "
    print(f"  {sym:<14} {status} EPS {n_eps}/{n_total}  CF {n_cf}/{n_total}"
          + (f"  null years: {years_null}" if years_null else ""))

con.close()
print("\nDone.")
