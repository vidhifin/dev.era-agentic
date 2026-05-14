#!/usr/bin/env python3
"""
ingest_nifty50.py
=================
Batch-ingests all NIFTY 50 companies into era_docs.duckdb.

Wraps ingest_company.py — runs it per symbol, skips already-ingested ones,
shows live progress, logs failures without stopping the batch.

Estimated cost  : ~$0.60 in OpenAI embedding fees
Estimated time  : ~3–4 hours (sequential, NSE rate-limited)

Usage:
    python3 ingest_nifty50.py                  # ingest all missing companies
    python3 ingest_nifty50.py --dry-run        # print plan only
    python3 ingest_nifty50.py --force          # re-ingest even if already done
    python3 ingest_nifty50.py --only HDFCBANK INFY   # subset of symbols
    python3 ingest_nifty50.py --skip-concalls  # faster, skip concall PDFs
"""

import argparse
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

# ── NIFTY 50 symbols (as of May 2026) ────────────────────────────────────────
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

BASE_DIR    = Path(__file__).parent
DB_PATH     = BASE_DIR / "era_docs.duckdb"
INGEST_SCRIPT = BASE_DIR / "ingest_company.py"


def already_ingested(symbol: str) -> bool:
    """Check era_docs.duckdb — True if at least one doc is ingested for this symbol."""
    if not DB_PATH.exists():
        return False
    try:
        import duckdb
        conn = duckdb.connect(str(DB_PATH), read_only=True)
        row = conn.execute(
            "SELECT COUNT(*) FROM doc_registry WHERE symbol=? AND status='ingested'",
            [symbol]
        ).fetchone()
        conn.close()
        return (row[0] or 0) > 0
    except Exception:
        return False


def ingested_summary() -> dict:
    """Return {symbol: chunk_count} for all ingested symbols."""
    if not DB_PATH.exists():
        return {}
    try:
        import duckdb
        conn = duckdb.connect(str(DB_PATH), read_only=True)
        rows = conn.execute("""
            SELECT symbol, COUNT(*) AS docs, SUM(chunks) AS chunks
            FROM doc_registry WHERE status='ingested'
            GROUP BY symbol ORDER BY symbol
        """).fetchall()
        conn.close()
        return {r[0]: {"docs": r[1], "chunks": r[2]} for r in rows}
    except Exception:
        return {}


def run_ingest(symbol: str, force: bool, skip_concalls: bool) -> bool:
    """
    Run ingest_company.py for a single symbol.
    Returns True on success (exit code 0).
    """
    cmd = [sys.executable, str(INGEST_SCRIPT), symbol]
    if force:
        cmd.append("--force")
    if skip_concalls:
        cmd.append("--skip-concalls")

    print(f"\n{'─'*60}", flush=True)
    print(f"  ▶  {symbol}", flush=True)
    print(f"{'─'*60}", flush=True)

    t0 = time.time()
    result = subprocess.run(cmd, cwd=str(BASE_DIR))
    elapsed = time.time() - t0

    ok = result.returncode == 0
    status = "✓ done" if ok else "✗ FAILED"
    print(f"\n  {status}  ({elapsed:.0f}s)", flush=True)
    return ok


def main():
    parser = argparse.ArgumentParser(description="Batch-ingest all NIFTY 50 companies")
    parser.add_argument("--dry-run",       action="store_true",
                        help="Show plan only — no downloads or embeddings")
    parser.add_argument("--force",         action="store_true",
                        help="Re-ingest symbols that already have docs in DB")
    parser.add_argument("--skip-concalls", action="store_true",
                        help="Skip concall PDFs (faster)")
    parser.add_argument("--only",          nargs="+", metavar="SYMBOL",
                        help="Ingest only these symbols (subset of NIFTY 50)")
    args = parser.parse_args()

    symbols = [s.upper() for s in args.only] if args.only else NIFTY50

    # ── Status report ──────────────────────────────────────────────────────────
    summary = ingested_summary()
    done    = {s for s in symbols if already_ingested(s) and not args.force}
    todo    = [s for s in symbols if s not in done]

    print(f"\n{'='*60}")
    print(f"  ERA NIFTY 50 — Batch Ingest")
    print(f"{'='*60}")
    print(f"  Total symbols  : {len(symbols)}")
    print(f"  Already done   : {len(done)}")
    print(f"  To ingest      : {len(todo)}")
    if done:
        for s in sorted(done):
            info = summary.get(s, {})
            print(f"    ✓  {s:<14}  {info.get('docs',0)} docs  "
                  f"{info.get('chunks',0):,} chunks")
    if todo:
        est_min = len(todo) * 4
        est_end = datetime.now() + timedelta(minutes=est_min)
        print(f"\n  Pending        : {', '.join(todo)}")
        print(f"  Est. time      : ~{est_min} min  (finish ~{est_end.strftime('%H:%M')})")
        print(f"  Est. cost      : ~${len(todo) * 0.012:.2f} in OpenAI embeddings")

    if args.dry_run:
        print("\n[DRY RUN] Stopping here — no downloads or embeddings.")
        return

    if not todo:
        print("\n  All symbols already ingested. Use --force to re-ingest.")
        return

    print(f"\n  Starting in 3 seconds… (Ctrl+C to abort)\n")
    time.sleep(3)

    # ── Batch loop ─────────────────────────────────────────────────────────────
    results = {}
    batch_start = time.time()

    for i, symbol in enumerate(todo, 1):
        print(f"\n[{i}/{len(todo)}]  Processing {symbol}…", flush=True)
        ok = run_ingest(symbol, args.force, args.skip_concalls)
        results[symbol] = ok

        # Polite pause between companies — give NSE a breather
        if i < len(todo):
            time.sleep(2)

    # ── Final report ───────────────────────────────────────────────────────────
    elapsed = time.time() - batch_start
    succeeded = [s for s, ok in results.items() if ok]
    failed    = [s for s, ok in results.items() if not ok]

    print(f"\n{'='*60}")
    print(f"  BATCH COMPLETE")
    print(f"{'='*60}")
    print(f"  Elapsed  : {elapsed:.0f}s  ({elapsed/60:.1f} min)")
    print(f"  Success  : {len(succeeded)}")
    print(f"  Failed   : {len(failed)}")
    if failed:
        print(f"\n  Failed symbols (re-run individually to retry):")
        for s in failed:
            print(f"    python3 ingest_company.py {s}")
    print()


if __name__ == "__main__":
    main()
