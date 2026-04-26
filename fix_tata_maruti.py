#!/usr/bin/env python3
"""
fix_tata_maruti.py
==================
Fixes two known data gaps:

1. TATAMOTORS — not in companies table; has price data 2003-2024.
   Action: Add to companies table, scrape financials from Screener.in,
   also scrape TMCV (commercial vehicles, listed Nov 2025).

2. MARUTI (Maruti Suzuki) — revenue/profit/EPS null for FY2014-2023.
   Action: Re-scrape from Screener.in.

Usage:
    python3 fix_tata_maruti.py              # fix both
    python3 fix_tata_maruti.py --tata-only
    python3 fix_tata_maruti.py --maruti-only
    python3 fix_tata_maruti.py --dry-run    # show plan, don't scrape
    python3 fix_tata_maruti.py --db /path/to/india_market.duckdb
"""

import sys, time, argparse
from pathlib import Path

# ── Bootstrap duckdb ──────────────────────────────────────────────────────────
def _pip(*pkgs):
    import subprocess
    subprocess.check_call([sys.executable, "-m", "pip", "install",
                           "--break-system-packages", "-q", *pkgs])

try:
    import duckdb
except ImportError:
    _pip("duckdb"); import duckdb

_THIS   = Path(__file__).resolve()
ERA_ROOT = _THIS.parent.parent          # era-agentic/ → ERA/

DB_SEARCH = [
    ERA_ROOT / "india_market.duckdb",
    ERA_ROOT / "era-agentic" / "india_market.duckdb",
]

def find_db() -> Path:
    for p in DB_SEARCH:
        if p.exists():
            return p
    raise FileNotFoundError("india_market.duckdb not found; pass --db /path/to/db")


# ── Companies table helper ────────────────────────────────────────────────────
def ensure_company(con, symbol: str, name: str, sector: str, industry: str,
                   isin: str, listing_date: str) -> bool:
    """Insert the company row if it does not already exist. Returns True if inserted."""
    exists = con.execute(
        "SELECT 1 FROM companies WHERE symbol = ?", [symbol]
    ).fetchone()
    if exists:
        print(f"  ✓  {symbol} already in companies table")
        return False
    con.execute("""
        INSERT INTO companies (symbol, company_name, sector, industry, isin, listing_date)
        VALUES (?, ?, ?, ?, ?, ?)
    """, [symbol, name, sector, industry, isin, listing_date])
    con.commit()
    print(f"  ✅ Inserted {symbol} → companies table")
    return True


# ── Load scraper from india_market.py ─────────────────────────────────────────
def load_india_market(era_root: Path):
    india_py = era_root / "india_market.py"
    if not india_py.exists():
        india_py = era_root / "era-agentic" / "india_market.py"
    if not india_py.exists():
        raise FileNotFoundError(f"india_market.py not found under {era_root}")

    import importlib.util
    era_str = str(era_root)
    if era_str not in sys.path:
        sys.path.insert(0, era_str)

    spec = importlib.util.spec_from_file_location("india_market", str(india_py))
    im = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(im)
    print(f"  Loaded scraper: {india_py}")
    return im


# ── Scrape + save helper ───────────────────────────────────────────────────────
def scrape_symbol(im, symbol: str, delay: float = 1.2) -> int:
    """Scrape Screener.in for symbol and upsert. Returns rows written (0 = failure)."""
    try:
        data = im._scrape_financials(symbol)
        n = im.save_financials(symbol, data)
        return n or 0
    except Exception as e:
        print(f"    ⚠️  Scrape error for {symbol}: {e}")
        return 0


# ── Main ──────────────────────────────────────────────────────────────────────
def main():
    ap = argparse.ArgumentParser(description="Fix TATAMOTORS and MARUTI data gaps.")
    ap.add_argument("--tata-only",   action="store_true")
    ap.add_argument("--maruti-only", action="store_true")
    ap.add_argument("--dry-run",     action="store_true")
    ap.add_argument("--delay",       type=float, default=1.5,
                    help="Seconds between Screener.in requests (default 1.5)")
    ap.add_argument("--db",          default="")
    args = ap.parse_args()

    db_path = Path(args.db) if args.db else find_db()
    print(f"\nDB: {db_path}")

    try:
        con = duckdb.connect(str(db_path))
    except Exception as e:
        if "lock" in str(e).lower():
            print("\n❌  DB locked — stop stock_server.py first.")
        else:
            print(f"\n❌  {e}")
        sys.exit(1)

    if args.dry_run:
        print("\n[Dry run — no changes will be made]\n")
        if not args.maruti_only:
            print("Would do:")
            print("  1. Add TATAMOTORS to companies table (if missing)")
            print("  2. Scrape TATAMOTORS from Screener.in (consolidated pre-split data)")
            print("  3. Scrape TMCV from Screener.in (commercial vehicles, listed Nov 2025)")
            print("  4. Scrape TMPV from Screener.in (passenger vehicles)")
        if not args.tata_only:
            print("  5. Re-scrape MARUTI to fill null FY2014-2023 rows")
        con.close()
        return

    im = load_india_market(ERA_ROOT)

    # ─── TATAMOTORS fix ───────────────────────────────────────────────────────
    if not args.maruti_only:
        print("\n═══ TATAMOTORS / Tata Motors ═══")

        # 1. Add TATAMOTORS to companies if missing
        #    Use TMPV's ISIN (INE155A01022) — the old entity's ISIN
        ensure_company(
            con,
            symbol       = "TATAMOTORS",
            name         = "Tata Motors Limited",
            sector       = "Automobile and Auto Components",
            industry     = "Automobile and Auto Components",
            isin         = "INE155A01022",
            listing_date = "12-JUL-2004",   # original listing on NSE
        )

        # 2. Scrape TATAMOTORS consolidated financials
        #    Screener.in may still serve historical consolidated P&L for TATAMOTORS
        print("\n  Scraping TATAMOTORS …")
        n = scrape_symbol(im, "TATAMOTORS", args.delay)
        if n:
            print(f"  ✅ TATAMOTORS: {n} rows upserted")
        else:
            print("  ⚠️  TATAMOTORS: Screener.in returned no data (symbol may have been retired)")
            print("       Historical analysis will rely on TMPV financials.")
        time.sleep(args.delay)

        # 3. Scrape TMCV (new commercial vehicles entity)
        print("\n  Scraping TMCV (commercial vehicles, listed Nov 2025) …")
        n = scrape_symbol(im, "TMCV", args.delay)
        if n:
            print(f"  ✅ TMCV: {n} rows upserted")
        else:
            print("  ℹ️  TMCV: no financial data yet (listed Nov 2025 — may be too new)")
        time.sleep(args.delay)

        # 4. Scrape TMPV (passenger vehicles — has some data already, fill gaps)
        print("\n  Scraping TMPV (passenger vehicles) …")
        n = scrape_symbol(im, "TMPV", args.delay)
        if n:
            print(f"  ✅ TMPV: {n} rows upserted")
        else:
            print("  ⚠️  TMPV: scrape returned no data")
        time.sleep(args.delay)

    # ─── MARUTI fix ──────────────────────────────────────────────────────────
    if not args.tata_only:
        print("\n═══ MARUTI (Maruti Suzuki India) ═══")
        print("\n  Scraping MARUTI …")
        n = scrape_symbol(im, "MARUTI", args.delay)
        if n:
            print(f"  ✅ MARUTI: {n} rows upserted")
        else:
            print("  ⚠️  MARUTI: scrape returned no data — check Screener.in manually")

    # ─── Verify ──────────────────────────────────────────────────────────────
    print("\n═══ Verification ═══")
    for sym in ["TATAMOTORS", "TMCV", "TMPV", "MARUTI"]:
        r = con.execute("""
            SELECT COUNT(*), MIN(year), MAX(year),
                   SUM(CASE WHEN eps IS NOT NULL THEN 1 ELSE 0 END) AS eps_filled
            FROM financials
            WHERE symbol = ? AND period = 'annual'
        """, [sym]).fetchone()
        cnt, miny, maxy, eps_ok = r
        in_co = con.execute("SELECT 1 FROM companies WHERE symbol=?", [sym]).fetchone()
        print(f"  {sym:<14} companies={'yes' if in_co else 'NO':3s}  "
              f"annual_rows={cnt:3d}  years={miny}–{maxy}  eps_filled={eps_ok}")

    con.close()
    print("\n✅  Done.")
    print("\nNext steps:")
    print("  1. Restart stock_server.py to reload DB")
    print("  2. Open TATAMOTORS / TMCV / TMPV / MARUTI in the dashboard")
    print("  3. Sync DB to S3:  aws s3 cp ~/Desktop/ERA/india_market.duckdb "
          "s3://era-market-db/india_market.duckdb --storage-class STANDARD_IA")


if __name__ == "__main__":
    main()
