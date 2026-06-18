#!/usr/bin/env python3
"""
ingest_bulk.py
==============
Parallel bulk ingestion for any list of NSE symbols into era_docs.duckdb.

Architecture (avoids DuckDB single-writer limitation):
  Phase 1 — N workers run concurrently, each writing to its own temp DB:
             era_docs_tmp/era_docs_SYMBOL.duckdb
  Phase 2 — Single-threaded merge: all temp DBs → era_docs.duckdb (fast, ~1s/symbol)
  Phase 3 — Cleanup temp DBs

Workers: 5 is safe for NSE (avoid rate-limiting).
         8–10 is fine if your internet connection is fast.

Estimated time (90s/symbol, 5 workers):
  NIFTY 50  → ~15 min
  NIFTY 500 → ~2.5 hrs
  All 2374  → ~12 hrs

Cost does NOT change with parallelism — same tokens, same price.

Usage:
    python3 ingest_bulk.py --index nifty50          # 50 companies
    python3 ingest_bulk.py --index nifty500         # 500 companies
    python3 ingest_bulk.py --index all              # all 2374 companies
    python3 ingest_bulk.py --symbols INFY HDFCBANK  # specific symbols
    python3 ingest_bulk.py --index nifty50 --workers 8
    python3 ingest_bulk.py --index all --workers 10 --skip-concalls
    python3 ingest_bulk.py --dry-run --index nifty500
"""

import argparse
import os
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from pathlib import Path

# ── Paths ─────────────────────────────────────────────────────────────────────
BASE_DIR      = Path(__file__).parent
DB_PATH       = BASE_DIR / "era_docs.duckdb"
TMP_DIR       = BASE_DIR / "era_docs_tmp"
INGEST_SCRIPT = BASE_DIR / "ingest_company.py"
MARKET_DB     = BASE_DIR / "india_market.duckdb"

# ── Index definitions ─────────────────────────────────────────────────────────
NIFTY50 = [
    "ADANIENT",  "ADANIPORTS", "APOLLOHOSP", "ASIANPAINT", "AXISBANK",
    "BAJAJ-AUTO", "BAJAJFINSV", "BAJFINANCE", "BEL",        "BHARTIARTL",
    "BPCL",       "BRITANNIA",  "CIPLA",      "COALINDIA",  "DIVISLAB",
    "DRREDDY",    "EICHERMOT",  "ETERNAL",    "GRASIM",     "HCLTECH",
    "HDFCBANK",   "HDFCLIFE",   "HEROMOTOCO", "HINDALCO",   "HINDUNILVR",
    "ICICIBANK",  "INDUSINDBK", "INFY",       "ITC",        "JIOFIN",
    "JSWSTEEL",   "KOTAKBANK",  "LT",         "M&M",        "MARUTI",
    "NESTLEIND",  "NTPC",       "ONGC",       "POWERGRID",  "RELIANCE",
    "SBILIFE",    "SBIN",       "SHRIRAMFIN", "SUNPHARMA",  "TCS",
    "TATACONSUM", "TATAMOTORS", "TATASTEEL",  "TECHM",      "WIPRO",
]

# ── Progress tracker ──────────────────────────────────────────────────────────
_lock         = threading.Lock()
_done_count   = 0
_total_count  = 0
_start_time   = 0.0


def _progress(symbol: str, ok: bool, elapsed: float):
    global _done_count
    with _lock:
        _done_count += 1
        pct      = _done_count / _total_count * 100
        elapsed_total = time.time() - _start_time
        avg_per  = elapsed_total / _done_count
        remaining = avg_per * (_total_count - _done_count)
        eta       = datetime.now() + timedelta(seconds=remaining)
        status    = "✓" if ok else "✗"
        print(
            f"  {status} [{_done_count:>4}/{_total_count}] {symbol:<14} "
            f"{elapsed:>4.0f}s  |  ETA {eta.strftime('%H:%M')}  "
            f"({pct:.0f}%)",
            flush=True
        )


# ── Symbol loaders ────────────────────────────────────────────────────────────

def load_all_symbols() -> list[str]:
    """Read all symbols from india_market.duckdb companies table."""
    if not MARKET_DB.exists():
        print(f"WARNING: {MARKET_DB} not found — falling back to NIFTY 50 list")
        return NIFTY50
    try:
        import duckdb
        conn = duckdb.connect(str(MARKET_DB), read_only=True)
        rows = conn.execute(
            "SELECT symbol FROM companies ORDER BY symbol"
        ).fetchall()
        conn.close()
        return [r[0] for r in rows]
    except Exception as e:
        print(f"WARNING: could not read companies table ({e}) — falling back to NIFTY 50")
        return NIFTY50


def load_nifty500() -> list[str]:
    """
    Returns NIFTY 500 symbols from the DB (companies with largest market presence).
    Falls back to NIFTY 50 if DB unavailable.
    """
    if not MARKET_DB.exists():
        return NIFTY50
    try:
        import duckdb
        conn = duckdb.connect(str(MARKET_DB), read_only=True)
        # Use latest price × shares as a proxy for market cap, take top 500
        rows = conn.execute("""
            SELECT c.symbol
            FROM companies c
            JOIN (
                SELECT symbol, MAX(date) AS last_date
                FROM prices GROUP BY symbol
            ) lp ON c.symbol = lp.symbol
            JOIN prices p ON p.symbol = lp.symbol AND p.date = lp.last_date
            LEFT JOIN (
                SELECT symbol, shares_outstanding
                FROM financials
                WHERE period = 'annual' AND quarter = 0
                QUALIFY ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY year DESC) = 1
            ) f ON c.symbol = f.symbol
            ORDER BY p.close * COALESCE(f.shares_outstanding, 1) DESC
            LIMIT 500
        """).fetchall()
        conn.close()
        syms = [r[0] for r in rows]
        return syms if syms else NIFTY50
    except Exception as e:
        print(f"WARNING: NIFTY 500 query failed ({e}) — falling back to NIFTY 50")
        return NIFTY50


def already_ingested_set() -> set:
    """Return set of symbols that already have ingested docs in era_docs.duckdb."""
    if not DB_PATH.exists():
        return set()
    try:
        import duckdb
        conn = duckdb.connect(str(DB_PATH), read_only=True)
        rows = conn.execute(
            "SELECT DISTINCT symbol FROM doc_registry WHERE status='ingested'"
        ).fetchall()
        conn.close()
        return {r[0] for r in rows}
    except Exception:
        return set()


# ── Per-symbol worker ─────────────────────────────────────────────────────────

def ingest_one(symbol: str, force: bool, skip_concalls: bool) -> tuple[str, bool, float]:
    """Run ingest_company.py for one symbol, writing to a temp DB."""
    tmp_db = TMP_DIR / f"era_docs_{symbol}.duckdb"
    cmd = [
        sys.executable, str(INGEST_SCRIPT), symbol,
        "--db-path", str(tmp_db),
    ]
    if force:
        cmd.append("--force")
    if skip_concalls:
        cmd.append("--skip-concalls")

    t0 = time.time()
    result = subprocess.run(
        cmd,
        cwd=str(BASE_DIR),
        stdout=subprocess.DEVNULL,  # individual logs go to logs/ingest_{SYMBOL}_*.log
        stderr=subprocess.DEVNULL,
    )
    elapsed = time.time() - t0
    ok = result.returncode == 0
    return symbol, ok, elapsed


# ── Merge phase ───────────────────────────────────────────────────────────────

def merge_temp_dbs(symbols: list[str], verbose: bool = True, force_live: bool = False):
    """
    Attach each per-symbol temp DB and copy rows into the main era_docs.duckdb.
    Skips symbols where the temp DB wasn't created (worker failed early).
    """
    import duckdb
    # Guard: this is a DIRECT write to the live era_docs. Refuse if the worker
    # (copy-swap) holds the lock, pointing the caller to the queue (--force overrides).
    try:
        import db_lock
        if db_lock.acquire_live_write_or_refuse(str(DB_PATH), force=force_live):
            print(f"  [lock] holding write lock on live DB {DB_PATH}", flush=True)
    except Exception as e:  # noqa: BLE001 — LockBusy (refuse) or import issue
        print(str(e), flush=True)
        sys.exit(2)
    conn = duckdb.connect(str(DB_PATH))

    # Ensure main tables exist
    conn.execute("""
        CREATE TABLE IF NOT EXISTS doc_registry (
            doc_id VARCHAR PRIMARY KEY, symbol VARCHAR NOT NULL,
            doc_type VARCHAR NOT NULL, fiscal_year INTEGER, doc_date VARCHAR,
            label VARCHAR, url VARCHAR, filename VARCHAR, pages INTEGER,
            raw_tokens INTEGER, chunks INTEGER, status VARCHAR,
            error_msg VARCHAR, ingested_at TIMESTAMP
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS doc_chunks (
            chunk_id VARCHAR PRIMARY KEY, doc_id VARCHAR NOT NULL,
            symbol VARCHAR NOT NULL, doc_type VARCHAR NOT NULL,
            chunk_idx INTEGER NOT NULL, text VARCHAR NOT NULL,
            tokens INTEGER NOT NULL, embedding FLOAT[512],
            ingested_at TIMESTAMP
        )
    """)

    merged   = 0
    skipped  = 0
    t0       = time.time()

    for symbol in symbols:
        tmp_db = TMP_DIR / f"era_docs_{symbol}.duckdb"
        if not tmp_db.exists():
            skipped += 1
            continue
        try:
            conn.execute(f"ATTACH '{tmp_db}' AS src_{symbol}")
            conn.execute(f"""
                INSERT OR REPLACE INTO doc_registry
                SELECT * FROM src_{symbol}.doc_registry
            """)
            conn.execute(f"""
                INSERT OR REPLACE INTO doc_chunks
                SELECT * FROM src_{symbol}.doc_chunks
            """)
            conn.execute(f"DETACH src_{symbol}")
            merged += 1
            if verbose:
                print(f"  merged  {symbol}", flush=True)
        except Exception as e:
            if verbose:
                print(f"  MERGE ERROR {symbol}: {e}", flush=True)
            try:
                conn.execute(f"DETACH src_{symbol}")
            except Exception:
                pass
            skipped += 1

    conn.close()
    elapsed = time.time() - t0
    print(f"\n  Merge complete: {merged} symbols in {elapsed:.0f}s "
          f"({skipped} skipped/failed)", flush=True)


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    global _total_count, _start_time

    parser = argparse.ArgumentParser(description="Parallel bulk ingest for NSE symbols")
    grp = parser.add_mutually_exclusive_group(required=True)
    grp.add_argument("--index",   choices=["nifty50", "nifty500", "all"],
                     help="Predefined index to ingest")
    grp.add_argument("--symbols", nargs="+", metavar="SYM",
                     help="Specific symbols to ingest")

    parser.add_argument("--workers",       type=int, default=5,
                        help="Parallel workers (default 5; max ~10 before NSE throttles)")
    parser.add_argument("--force",         action="store_true",
                        help="Re-ingest even if already in DB")
    parser.add_argument("--skip-concalls", action="store_true",
                        help="Skip concall PDFs (faster)")
    parser.add_argument("--dry-run",       action="store_true",
                        help="Show plan only")
    parser.add_argument("--no-cleanup",    action="store_true",
                        help="Keep temp DBs after merge (for debugging)")
    parser.add_argument("--force-live-write", action="store_true",
                        help="Override the live-DB write guard on the merge (NOT recommended — use the queue).")
    args = parser.parse_args()

    # ── Build symbol list ──────────────────────────────────────────────────────
    if args.symbols:
        symbols = [s.upper() for s in args.symbols]
    elif args.index == "nifty50":
        symbols = NIFTY50
    elif args.index == "nifty500":
        print("Loading NIFTY 500 from market DB…", flush=True)
        symbols = load_nifty500()
    else:  # all
        print("Loading all symbols from market DB…", flush=True)
        symbols = load_all_symbols()

    # Skip already ingested (unless --force)
    done = already_ingested_set()
    if not args.force:
        todo = [s for s in symbols if s not in done]
    else:
        todo = list(symbols)

    already_done = [s for s in symbols if s in done and not args.force]

    # ── Summary ────────────────────────────────────────────────────────────────
    est_sec = len(todo) * 90 / max(args.workers, 1)
    est_end = datetime.now() + timedelta(seconds=est_sec)
    cost    = len(todo) * 0.012

    print(f"\n{'='*62}")
    print(f"  ERA Bulk Ingest — {args.index or 'custom'}")
    print(f"{'='*62}")
    print(f"  Total symbols   : {len(symbols)}")
    print(f"  Already done    : {len(already_done)}")
    print(f"  To ingest       : {len(todo)}")
    print(f"  Workers         : {args.workers}")
    print(f"  Est. time       : ~{est_sec/60:.0f} min  (finish ~{est_end.strftime('%H:%M')})")
    print(f"  Est. cost       : ~${cost:.2f}  (OpenAI embeddings — same as serial)")
    print(f"  Skip concalls   : {args.skip_concalls}")

    if args.dry_run:
        print("\n[DRY RUN] Stopping here.")
        print("Pending:", ", ".join(todo[:20]), "…" if len(todo) > 20 else "")
        return

    if not todo:
        print("\n  All symbols already ingested. Use --force to re-ingest.")
        return

    print(f"\n  Starting in 3 seconds… (Ctrl+C to abort)\n")
    time.sleep(3)

    # ── Phase 1: parallel ingestion ────────────────────────────────────────────
    TMP_DIR.mkdir(exist_ok=True)
    _total_count = len(todo)
    _start_time  = time.time()

    print(f"{'─'*62}")
    print(f"  PHASE 1  —  Parallel ingestion ({args.workers} workers)")
    print(f"{'─'*62}")

    succeeded = []
    failed    = []

    # Stagger worker starts by 2s to avoid simultaneous NSE session init
    def staggered_ingest(symbol: str, idx: int) -> tuple[str, bool, float]:
        time.sleep(idx * 2 % 10)  # spread starts, max 10s stagger
        return ingest_one(symbol, args.force, args.skip_concalls)

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {
            pool.submit(staggered_ingest, sym, i): sym
            for i, sym in enumerate(todo)
        }
        for future in as_completed(futures):
            symbol, ok, elapsed = future.result()
            _progress(symbol, ok, elapsed)
            (succeeded if ok else failed).append(symbol)

    phase1_time = time.time() - _start_time
    print(f"\n  Phase 1 done: {len(succeeded)} OK, {len(failed)} failed "
          f"in {phase1_time:.0f}s ({phase1_time/60:.1f} min)")

    # ── Phase 2: merge temp DBs into main DB ───────────────────────────────────
    print(f"\n{'─'*62}")
    print(f"  PHASE 2  —  Merging {len(succeeded)} temp DBs → era_docs.duckdb")
    print(f"{'─'*62}")
    merge_temp_dbs(succeeded, verbose=len(succeeded) <= 50, force_live=args.force_live_write)

    # ── Phase 3: cleanup ───────────────────────────────────────────────────────
    if not args.no_cleanup:
        shutil.rmtree(TMP_DIR, ignore_errors=True)
        print(f"  Temp DBs cleaned up.")

    # ── Final report ───────────────────────────────────────────────────────────
    total_time = time.time() - _start_time
    print(f"\n{'='*62}")
    print(f"  DONE")
    print(f"{'='*62}")
    print(f"  Total time  : {total_time:.0f}s  ({total_time/60:.1f} min)")
    print(f"  Succeeded   : {len(succeeded)}")
    print(f"  Failed      : {len(failed)}")
    if failed:
        print(f"\n  Failed symbols (retry individually):")
        for s in failed:
            print(f"    python3 ingest_company.py {s}")
    print()


if __name__ == "__main__":
    main()
