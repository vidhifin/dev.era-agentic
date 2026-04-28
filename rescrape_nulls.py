#!/usr/bin/env python3
"""
rescrape_nulls.py
=================
Step 1: Adds cash_from_financing column to financials table (if missing).
Step 2: Finds all companies whose last 10 annual records have null eps OR null revenue.
Step 3: Re-scrapes those companies from Screener.in and upserts the data.
        The COALESCE upsert in save_financials fills nulls without overwriting existing data.

Also accepts specific symbol(s) on the command line to force-rescrape them.

Usage:
    python3 rescrape_nulls.py                     # auto-find + rescrape all null-eps symbols
    python3 rescrape_nulls.py TCS HDFCBANK        # force-rescrape specific symbols
    python3 rescrape_nulls.py --all               # rescrape ALL 2360 companies (slow!)
    python3 rescrape_nulls.py --dry-run           # show which symbols would be scraped
    python3 rescrape_nulls.py --delay 1.5         # seconds between requests (default 1.2)

Stop stock_server.py before running (it holds the write lock).
Restart stock_server.py and era-server after finishing.
"""

import sys, time, argparse, warnings
from pathlib import Path

warnings.filterwarnings("ignore")

# ── Bootstrap ─────────────────────────────────────────────────────────────────
def _pip(*pkgs):
    import subprocess
    subprocess.check_call([sys.executable, "-m", "pip", "install",
                           "--break-system-packages", "-q", *pkgs])

try:
    import duckdb
except ImportError:
    _pip("duckdb"); import duckdb

# ── Locate the ERA project root ───────────────────────────────────────────────
_THIS = Path(__file__).resolve()
# era-agentic/rescrape_nulls.py → parent is era-agentic → parent is ERA
ERA_ROOT = _THIS.parent.parent   # ~/Desktop/ERA/

DB_SEARCH = [
    ERA_ROOT / "india_market.duckdb",
    ERA_ROOT / "era-agentic" / "india_market.duckdb",
    Path.home() / "Desktop" / "ERA" / "india_market.duckdb",
]

def find_db() -> Path:
    for p in DB_SEARCH:
        if p.exists():
            return p
    raise FileNotFoundError("india_market.duckdb not found; use --db /path/to/db")


def add_column_if_missing(con, col: str, dtype: str = "DOUBLE"):
    existing = {r[0] for r in con.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_name='financials'"
    ).fetchall()}
    if col not in existing:
        con.execute(f"ALTER TABLE financials ADD COLUMN {col} {dtype}")
        print(f"  ✅ Added column: {col}")
    else:
        print(f"  ✓  Column already exists: {col}")


def find_null_symbols(con, min_year: int = 2015) -> list[str]:
    """
    Return symbols that have at least one annual record in year >= min_year
    where eps IS NULL. These are companies whose P&L scrape failed.
    """
    rows = con.execute("""
        SELECT DISTINCT symbol
        FROM financials
        WHERE period = 'annual'
          AND quarter = 0
          AND year >= ?
          AND (eps IS NULL OR revenue IS NULL)
        ORDER BY symbol
    """, [min_year]).fetchall()
    return [r[0] for r in rows]


def main():
    ap = argparse.ArgumentParser(description="Re-scrape Screener.in for null-EPS companies.")
    ap.add_argument("symbols",     nargs="*", help="Specific symbols to rescrape")
    ap.add_argument("--all",       action="store_true", help="Rescrape all companies")
    ap.add_argument("--dry-run",   action="store_true", help="Show symbols; don't scrape")
    ap.add_argument("--delay",     type=float, default=1.2)
    ap.add_argument("--db",        default="")
    ap.add_argument("--limit",     type=int,   default=0, help="Max symbols to process")
    ap.add_argument("--min-year",  type=int,   default=2015, help="Look for nulls from this year")
    args = ap.parse_args()

    db_path = Path(args.db) if args.db else find_db()
    print(f"DB: {db_path}")

    # ── Connect ───────────────────────────────────────────────────────────────
    try:
        con = duckdb.connect(str(db_path))
    except Exception as e:
        if "lock" in str(e).lower():
            print("\n❌  DB locked — stop stock_server.py first.\n"
                  "    Find PID: lsof | grep india_market.duckdb\n")
        else:
            print(f"\n❌  {e}\n")
        sys.exit(1)

    # ── Step 1: Add new columns ───────────────────────────────────────────────
    print("\n─── Step 1: Schema migration ───")
    for _col, _typ in [
        ("cash_from_financing", "DOUBLE"),
        ("interest_expense",    "DOUBLE"),
        ("other_income",        "DOUBLE"),
        ("fixed_assets",        "DOUBLE"),
        ("investments_bs",      "DOUBLE"),
        ("investing_cf",        "DOUBLE"),
        ("net_cash_flow",       "DOUBLE"),
        ("free_cash_flow",      "DOUBLE"),
        ("dividend_payout_pct", "DOUBLE"),
    ]:
        add_column_if_missing(con, _col, _typ)
    con.commit()

    # ── Step 2: Determine symbols to rescrape ─────────────────────────────────
    print("\n─── Step 2: Identify target symbols ───")
    if args.symbols:
        symbols = [s.upper() for s in args.symbols]
        print(f"  Explicit: {symbols}")
    elif args.all:
        symbols = [r[0] for r in con.execute(
            "SELECT DISTINCT symbol FROM companies ORDER BY symbol"
        ).fetchall()]
        print(f"  All companies: {len(symbols)}")
    else:
        symbols = find_null_symbols(con, args.min_year)
        print(f"  Null-EPS/revenue since FY{args.min_year}: {len(symbols)} companies")
        if symbols[:20]:
            print(f"  Sample: {symbols[:20]}")

    if args.limit and len(symbols) > args.limit:
        symbols = symbols[:args.limit]
        print(f"  (Limited to {args.limit})")

    if not symbols:
        print("  Nothing to do.")
        con.close()
        return

    if args.dry_run:
        print(f"\nDry run — would scrape {len(symbols)} symbols:")
        for s in symbols:
            print(f"  {s}")
        con.close()
        return

    # ── Step 3: Import scraper from india_market.py ───────────────────────────
    print("\n─── Step 3: Loading scraper ───")
    india_py = ERA_ROOT / "india_market.py"
    if not india_py.exists():
        india_py = ERA_ROOT / "era-agentic" / "india_market.py"
    if not india_py.exists():
        print(f"❌  india_market.py not found under {ERA_ROOT}")
        con.close()
        sys.exit(1)

    import importlib.util
    # Ensure ERA root is on sys.path so india_market.py can import db_config, etc.
    era_str = str(ERA_ROOT)
    if era_str not in sys.path:
        sys.path.insert(0, era_str)
    spec = importlib.util.spec_from_file_location("india_market", str(india_py))
    im = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(im)
    print(f"  Loaded: {india_py}")

    # ── Step 4: Scrape ────────────────────────────────────────────────────────
    print(f"\n─── Step 4: Scraping {len(symbols)} companies ───")
    print(f"  Delay: {args.delay}s  |  Est. time: {len(symbols)*args.delay/60:.1f} min\n")

    success = fail = total_rows = 0
    for i, sym in enumerate(symbols, 1):
        try:
            data = im._scrape_financials(sym)
            n = im.save_financials(sym, data)
            if n:
                success += 1
                total_rows += n
                tag = f"\033[32m+{n:3d} rows\033[0m"
            else:
                fail += 1
                tag = "\033[33m  no data\033[0m"
        except Exception as e:
            fail += 1
            tag = f"\033[31m  err: {str(e)[:40]}\033[0m"

        print(f"  [{i:4d}/{len(symbols)}] {sym:<14} {tag}")

        if i % 50 == 0:
            print(f"  ... checkpoint: {success} ok, {fail} fail, {total_rows} rows so far")

        time.sleep(args.delay)

    con.close()
    print(f"\n✅  Done — {success} companies scraped, {fail} failed, {total_rows} rows upserted.")
    print("\nNext steps:")
    print("  1. Run:  python3 backfill_eps.py --phase0-only   (fills any remaining quarterly→annual gaps)")
    print("  2. Restart stock_server.py")
    print("  3. Restart era-server  (to reload local_db_fetcher.py with cash_from_financing)")


if __name__ == "__main__":
    main()
