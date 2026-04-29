#!/usr/bin/env python3
"""
scrape_book_value.py
====================
Adds book_value_per_share to the financials table and populates it via two passes:

  Pass 1 — Screener.in scrape:
    Re-scrapes annual financials for target companies. The updated _scrape_financials()
    captures "Book Value" from Screener.in's Ratios table (per-share, ₹).

  Pass 2 — Computed fallback:
    For companies where book_value_per_share is still NULL after scraping,
    computes it as: equity (₹ Cr) × 1e7 ÷ shares_outstanding.
    This covers companies whose Screener.in Ratios table doesn't expose Book Value,
    but whose equity and shares_outstanding are already in the DB.

Usage:
    python3 scrape_book_value.py                    # rescrape nulls, then compute fallback
    python3 scrape_book_value.py TCS HDFCBANK       # targeted rescrape of specific symbols
    python3 scrape_book_value.py --all              # rescrape all 2360 companies (slow!)
    python3 scrape_book_value.py --fallback-only    # skip scraping, only compute fallback
    python3 scrape_book_value.py --dry-run          # show target symbols, don't scrape
    python3 scrape_book_value.py --delay 1.5        # seconds between requests (default 1.2)

Stop stock_server.py before running.
Restart stock_server.py after finishing.

Runtime estimates:
  --all:        ~2360 × 1.2s ≈ 47 min
  null-only:    varies — typically ~300–600 companies × 1.2s ≈ 6–12 min
  --fallback-only: <30 seconds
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
_THIS   = Path(__file__).resolve()
ERA_ROOT = _THIS.parent.parent   # era-agentic/ → ERA/

DB_SEARCH = [
    ERA_ROOT / "india_market.duckdb",
    ERA_ROOT / "era-agentic" / "india_market.duckdb",
    Path.home() / "Desktop" / "ERA" / "india_market.duckdb",
]


def find_db() -> Path:
    for p in DB_SEARCH:
        if p.exists():
            return p
    raise FileNotFoundError("india_market.duckdb not found")


def add_column_if_missing(con, col: str, dtype: str = "DOUBLE"):
    existing = {r[0] for r in con.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_name='financials'"
    ).fetchall()}
    if col not in existing:
        con.execute(f"ALTER TABLE financials ADD COLUMN {col} {dtype}")
        print(f"  ✅ Added column: financials.{col}")
    else:
        print(f"  ✓  Column already present: financials.{col}")


def find_null_symbols(con, min_year: int = 2015) -> list[str]:
    """Symbols with at least one annual record missing book_value_per_share since min_year."""
    rows = con.execute("""
        SELECT DISTINCT symbol
        FROM financials
        WHERE period  = 'annual'
          AND quarter = 0
          AND year    >= ?
          AND book_value_per_share IS NULL
        ORDER BY symbol
    """, [min_year]).fetchall()
    return [r[0] for r in rows]


def compute_fallback(con, min_year: int = 2015) -> int:
    """
    Pass 2: fill still-null book_value_per_share from equity / shares_outstanding.
    equity is in ₹ Crores; multiply × 1e7 to convert to ₹, then divide by shares.
    Returns number of rows updated.
    """
    n = con.execute("""
        UPDATE financials
        SET book_value_per_share = ROUND(equity * 1e7 / shares_outstanding, 2)
        WHERE period  = 'annual'
          AND quarter = 0
          AND year    >= ?
          AND book_value_per_share IS NULL
          AND equity IS NOT NULL
          AND shares_outstanding IS NOT NULL
          AND shares_outstanding > 0
    """, [min_year]).rowcount
    con.commit()
    return n or 0


def main():
    ap = argparse.ArgumentParser(
        description="Scrape and populate book_value_per_share in financials table."
    )
    ap.add_argument("symbols",       nargs="*", help="Specific symbols to rescrape")
    ap.add_argument("--all",         action="store_true",
                    help="Rescrape ALL companies (slow — ~47 min)")
    ap.add_argument("--fallback-only", action="store_true",
                    help="Skip Screener.in scrape; only compute equity/shares fallback")
    ap.add_argument("--dry-run",     action="store_true",
                    help="Show target symbols without scraping")
    ap.add_argument("--delay",       type=float, default=1.2,
                    help="Seconds between Screener.in requests (default 1.2)")
    ap.add_argument("--db",          default="",  help="Override DB path")
    ap.add_argument("--limit",       type=int,    default=0,
                    help="Max symbols to scrape (0 = no limit)")
    ap.add_argument("--min-year",    type=int,    default=2015,
                    help="Minimum year to consider for null detection (default 2015)")
    args = ap.parse_args()

    db_path = Path(args.db) if args.db else find_db()
    print(f"\n📚  scrape_book_value.py")
    print(f"    DB: {db_path}\n")

    # ── Connect ───────────────────────────────────────────────────────────────
    try:
        con = duckdb.connect(str(db_path))
    except Exception as e:
        if "lock" in str(e).lower():
            print("\n❌  DB locked — stop stock_server.py first.\n"
                  "    Find PID:  lsof | grep india_market.duckdb\n")
        else:
            print(f"\n❌  {e}\n")
        sys.exit(1)

    # ── Step 1: Schema migration ───────────────────────────────────────────────
    print("─── Step 1: Schema migration ───")
    add_column_if_missing(con, "book_value_per_share", "DOUBLE")
    con.commit()

    if args.fallback_only:
        # Skip straight to fallback computation
        print("\n─── Fallback-only mode ───")
        n = compute_fallback(con, args.min_year)
        print(f"  ✅  Computed fallback for {n} rows  (equity × 1e7 ÷ shares_outstanding)")
        _print_coverage(con, args.min_year)
        con.close()
        return

    # ── Step 2: Determine symbols to scrape ───────────────────────────────────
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
        print(f"  Companies with null book_value_per_share (FY≥{args.min_year}): {len(symbols)}")
        if symbols[:20]:
            print(f"  Sample: {symbols[:20]}")

    if args.limit and len(symbols) > args.limit:
        symbols = symbols[:args.limit]
        print(f"  (Limited to first {args.limit})")

    if not symbols:
        print("  Nothing to scrape.")
    elif args.dry_run:
        print(f"\nDry run — would scrape {len(symbols)} symbols:")
        for s in symbols:
            print(f"  {s}")
        con.close()
        return
    else:
        # ── Step 3: Load scraper from india_market.py ─────────────────────────
        print("\n─── Step 3: Loading india_market.py scraper ───")
        india_py = ERA_ROOT / "india_market.py"
        if not india_py.exists():
            india_py = ERA_ROOT / "era-agentic" / "india_market.py"
        if not india_py.exists():
            print(f"❌  india_market.py not found under {ERA_ROOT}")
            con.close()
            sys.exit(1)

        import importlib.util
        era_str = str(ERA_ROOT)
        if era_str not in sys.path:
            sys.path.insert(0, era_str)
        spec = importlib.util.spec_from_file_location("india_market", str(india_py))
        im   = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(im)
        print(f"  Loaded: {india_py}")

        # ── Step 4: Scrape ────────────────────────────────────────────────────
        print(f"\n─── Step 4: Scraping {len(symbols)} companies ───")
        est_min = len(symbols) * args.delay / 60
        print(f"  Delay: {args.delay}s  |  Est. time: {est_min:.1f} min\n")

        success = fail = total_rows = scraped_bv = 0
        for i, sym in enumerate(symbols, 1):
            try:
                data = im._scrape_financials(sym)
                n    = im.save_financials(sym, data)
                bv_count = sum(
                    1 for r in data.get("annual", [])
                    if r.get("book_value_per_share") is not None
                )
                if n:
                    success += 1
                    total_rows += n
                    scraped_bv += bv_count
                    tag = (f"\033[32m+{n:3d} rows  bv:{bv_count:2d}\033[0m"
                           if bv_count else f"\033[33m+{n:3d} rows  bv: 0\033[0m")
                else:
                    fail += 1
                    tag = "\033[33m  no data\033[0m"
            except Exception as e:
                fail += 1
                tag = f"\033[31m  err: {str(e)[:50]}\033[0m"

            print(f"  [{i:4d}/{len(symbols)}] {sym:<14} {tag}")

            if i % 100 == 0:
                print(f"\n  ── checkpoint: {success} ok, {fail} fail, "
                      f"{total_rows} rows, {scraped_bv} bv scraped ──\n")

            time.sleep(args.delay)

        print(f"\n  Scrape done — {success} companies ok, {fail} failed, "
              f"{total_rows} rows upserted, {scraped_bv} book-value years scraped.")

    # ── Step 5: Fallback computation ──────────────────────────────────────────
    print("\n─── Step 5: Fallback computation ───")
    print("  (Filling still-null book_value_per_share from equity ÷ shares_outstanding…)")
    n = compute_fallback(con, args.min_year)
    print(f"  ✅  Computed fallback for {n:,} rows")

    # ── Coverage report ────────────────────────────────────────────────────────
    _print_coverage(con, args.min_year)
    con.close()

    print("\nNext steps:")
    print("  1. Restart stock_server.py  (to serve the new book_value_per_share data)")
    print("  2. Optionally run:  python3 india_market.py --benchmarks")
    print("     (to recompute sector benchmarks with updated P/B data)\n")


def _print_coverage(con, min_year: int):
    """Print null-% summary for book_value_per_share."""
    row = con.execute("""
        SELECT
            COUNT(*) AS total,
            SUM(CASE WHEN book_value_per_share IS NULL THEN 1 ELSE 0 END) AS null_cnt
        FROM financials
        WHERE period = 'annual' AND quarter = 0 AND year >= ?
    """, [min_year]).fetchone()
    if row and row[0]:
        pct = row[1] / row[0] * 100
        print(f"\n  Coverage (FY≥{min_year}): "
              f"{row[0] - row[1]:,} / {row[0]:,} rows populated  "
              f"({100 - pct:.1f}% coverage, {pct:.1f}% null)")
    else:
        print("\n  (No annual records found)")


if __name__ == "__main__":
    main()
