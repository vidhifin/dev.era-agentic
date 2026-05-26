"""
batch_promise_score.py — Pre-compute promise vs delivery scores for all companies
and store results in the promise_vs_delivery table in era_docs.duckdb.

Run from the era-server directory:
    python batch_promise_score.py
    python batch_promise_score.py --limit 10        # test run
    python batch_promise_score.py --no-s3           # skip S3 uploads
    python batch_promise_score.py --s3-bucket NAME  # override bucket
    python batch_promise_score.py --upload-every 50 # upload every N companies

Already-cached (symbol, promise_year, delivery_year) pairs are skipped automatically
via INSERT OR IGNORE, so re-running is safe.
"""

import asyncio
import logging
import time
import sys
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path(__file__).parent))

from promise_score_route import (
    DB_PATH,
    _chunks_for_year,
    _fwd_chunks,
    _extract_promises,
    _batch_embed,
    _sim_search,
    _score_promise,
    _save_to_cache,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-7s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

S3_BUCKET = "era-market-db"
S3_KEY    = "era_docs.duckdb"


def _upload_to_s3(bucket: str, key: str) -> bool:
    """Checkpoint DB then upload to S3. Returns True on success."""
    try:
        import boto3
    except ImportError:
        log.warning("boto3 not installed — skipping S3 upload")
        return False
    try:
        t0 = time.time()
        size_mb = DB_PATH.stat().st_size / 1e6
        log.info("  Uploading era_docs.duckdb (%.0f MB) → s3://%s/%s ...", size_mb, bucket, key)
        s3 = boto3.client("s3")
        s3.upload_file(
            str(DB_PATH), bucket, key,
            ExtraArgs={"StorageClass": "STANDARD_IA"},
        )
        log.info("  ✓ S3 upload complete — %.0fs", time.time() - t0)
        return True
    except Exception as exc:
        log.error("  S3 upload failed: %s", exc)
        return False


def _sync_ec2(bucket: str, key: str) -> bool:
    """Pull updated DB from S3 onto EC2 and restart the API."""
    import subprocess
    from dotenv import load_dotenv
    import os
    load_dotenv(Path(__file__).parent / ".env")

    host = os.getenv("EC2_HOST", "").strip()
    pem  = os.getenv("EC2_KEY",  "").strip()

    if not host or not pem:
        log.warning("  EC2_HOST / EC2_KEY not set in .env — skipping EC2 sync")
        return False

    pem = str(Path(pem).expanduser())
    cmd = (
        f"aws s3 cp s3://{bucket}/{key} ~/era_docs.duckdb "
        f"&& pm2 restart era-api"
    )
    ssh_cmd = ["ssh", "-i", pem, "-o", "StrictHostKeyChecking=no",
               "-o", "ConnectTimeout=15", host, cmd]

    log.info("  Syncing EC2 (%s) ...", host)
    try:
        t0 = time.time()
        result = subprocess.run(ssh_cmd, capture_output=True, text=True, timeout=600)
        if result.returncode == 0:
            log.info("  ✓ EC2 sync complete — %.0fs", time.time() - t0)
            return True
        else:
            log.error("  EC2 sync failed: %s", result.stderr.strip()[:200])
            return False
    except subprocess.TimeoutExpired:
        log.error("  EC2 sync timed out after 120s")
        return False
    except Exception as exc:
        log.error("  EC2 sync error: %s", exc)
        return False


def _get_year_pairs(conn: duckdb.DuckDBPyConnection) -> list[tuple[str, int, int]]:
    """
    For each company return exactly ONE pair: the latest available consecutive pair.

    Preference order (promise_year → delivery_year):
      1.  2024 → 2025   (FY2025 annual report available)
      2.  2023 → 2024   (FY2025 not yet published — fall back one year)
      3.  any other consecutive pair using the two most recent years present

    This ensures we always score the most recent management cycle, never skip a
    company just because its latest annual report isn't ingested yet.
    """
    rows = conn.execute("""
        SELECT symbol, TRY_CAST(fiscal_year AS INTEGER) AS yr
        FROM   doc_registry
        WHERE  TRY_CAST(fiscal_year AS INTEGER) IS NOT NULL
        GROUP  BY symbol, yr
        ORDER  BY symbol, yr
    """).fetchall()

    by_symbol: dict[str, list[int]] = {}
    for symbol, yr in rows:
        by_symbol.setdefault(symbol, []).append(yr)

    pairs: list[tuple[str, int, int]] = []
    for symbol, years in by_symbol.items():
        years = sorted(years)
        if len(years) < 2:
            log.warning("  %s: only 1 fiscal year in DB — need at least 2, skipping", symbol)
            continue
        # Always use the two most recent years available.
        # e.g. [2023, 2024] → (2023, 2024)
        #      [2024, 2025] → (2024, 2025)
        #      [2023, 2024, 2025] → (2024, 2025)   ← prefers latest
        pairs.append((symbol, years[-2], years[-1]))

    pairs.sort(key=lambda x: (x[0], x[1]))
    return pairs


def _already_cached(symbol: str, promise_year: int, delivery_year: int,
                    conn: duckdb.DuckDBPyConnection) -> bool:
    count = conn.execute("""
        SELECT COUNT(*) FROM promise_vs_delivery
        WHERE symbol = ? AND promise_year = ? AND delivery_year = ?
    """, [symbol, promise_year, delivery_year]).fetchone()[0]
    return count > 0


async def _run_pipeline(symbol: str, promise_year: int, delivery_year: int,
                        conn: duckdb.DuckDBPyConnection) -> list[dict]:
    all_chunks = _chunks_for_year(symbol, promise_year, conn)
    fwd = _fwd_chunks(all_chunks)
    promises = _extract_promises(symbol, fwd, promise_year)

    if not promises:
        log.info("  No promises found — skipping")
        return []

    seen: set[str] = set()
    unique: list[dict] = []
    for p in promises:
        key = p.get("metric", "").lower().strip()
        if key and key not in seen:
            seen.add(key)
            unique.append(p)

    # Sort so core financial metrics come first; CSR/ESG fallbacks go last.
    # This ensures the [:5] cap always picks the most business-relevant promises.
    _FINANCIAL_KEYWORDS = {
        "revenue", "turnover", "topline", "profit", "ebitda", "pat", "margin",
        "order", "backlog", "inflow", "capex", "capacity", "debt", "leverage",
        "cash flow", "free cash", "market share", "volume", "sales", "return",
        "roe", "roce", "roic", "dividend", "buyback", "segment", "growth",
    }
    _CSR_KEYWORDS = {
        "tree", "carbon", "emission", "water", "waste", "csr", "esg",
        "sustainability", "employee", "safety", "diversity", "award",
        "certification", "green",
    }

    def _financial_rank(p: dict) -> int:
        text = (p.get("metric", "") + " " + p.get("promise_text", "")).lower()
        if any(kw in text for kw in _CSR_KEYWORDS):
            return 2   # push to back
        if any(kw in text for kw in _FINANCIAL_KEYWORDS):
            return 0   # pull to front
        return 1       # neutral

    unique.sort(key=_financial_rank)
    promises = unique[:5]   # cap at 5 — keeps cost ~3x lower; still covers key metrics

    search_texts = [
        f"{symbol} {p.get('metric', '')} {p.get('target_value', '')} result actual"
        for p in promises
    ]

    loop = asyncio.get_event_loop()
    try:
        embeddings = await loop.run_in_executor(None, lambda: _batch_embed(search_texts))
    except Exception as exc:
        log.warning("  Embed failed: %s", exc)
        embeddings = [[] for _ in promises]

    # Step 1: DuckDB sim-searches sequentially (DuckDB is not thread-safe for reads under write lock)
    all_chunks = []
    for i, promise in enumerate(promises):
        emb = embeddings[i]
        chunks = _sim_search(symbol, emb, delivery_year, conn, top_k=3) if emb else []
        all_chunks.append(chunks)

    # Step 2: Score all promises in parallel — pure Anthropic API calls, no DuckDB
    async def _score_one(promise, chunks):
        return await loop.run_in_executor(
            None, _score_promise, symbol, promise, chunks, promise_year, delivery_year
        )

    breakdown = await asyncio.gather(*[
        _score_one(promises[i], all_chunks[i]) for i in range(len(promises))
    ])

    return list(breakdown)


async def main() -> None:
    import argparse
    parser = argparse.ArgumentParser(description="Batch promise vs delivery scoring")
    parser.add_argument("--limit",        type=int,   default=None,      help="Process only first N companies (for testing)")
    parser.add_argument("--symbols",      nargs="+",                     help="Process specific symbols only")
    parser.add_argument("--no-s3",        action="store_true",           help="Skip S3 uploads")
    parser.add_argument("--s3-bucket",    default=S3_BUCKET,             help=f"S3 bucket (default: {S3_BUCKET})")
    parser.add_argument("--upload-every", type=int,   default=100,       help="Upload to S3 every N companies (default: 100)")
    args = parser.parse_args()

    if not DB_PATH.exists():
        log.error("era_docs.duckdb not found at %s", DB_PATH)
        return

    # Single write connection for reads + writes — avoids DuckDB multi-connection conflict
    conn = duckdb.connect(str(DB_PATH), read_only=False)

    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS promise_vs_delivery (
                symbol        TEXT,
                metric        TEXT,
                promise_year  INTEGER,
                delivery_year INTEGER,
                target        TEXT,
                actual        TEXT,
                promise_text  TEXT,
                delivery_text TEXT,
                status        TEXT,
                reasoning     TEXT,
                computed_at   TIMESTAMP,
                UNIQUE (symbol, metric, promise_year, delivery_year)
            )
        """)
        conn.commit()

        pairs = _get_year_pairs(conn)
        if args.symbols:
            syms = {s.upper() for s in args.symbols}
            pairs = [(s, py, dy) for s, py, dy in pairs if s in syms]
        if args.limit:
            pairs = pairs[:args.limit]
        log.info("Found %d company-year pairs to process", len(pairs))

        # Cost accumulators — tracked directly, no log file parsing needed
        total_haiku_in  = 0
        total_haiku_out = 0
        total_companies = 0
        total_promises  = 0
        import time as _time
        run_start = _time.time()

        for i, (symbol, promise_year, delivery_year) in enumerate(pairs, 1):
            log.info("[%d/%d] %s  %d→%d", i, len(pairs), symbol, promise_year, delivery_year)

            if _already_cached(symbol, promise_year, delivery_year, conn):
                log.info("  Already cached — skipping")
                continue

            try:
                breakdown = await _run_pipeline(symbol, promise_year, delivery_year, conn)
                if breakdown:
                    saved = _save_to_cache(symbol, promise_year, delivery_year, breakdown, conn)
                    met        = sum(1 for p in breakdown if p.get("verdict") == "MET")
                    missed     = sum(1 for p in breakdown if p.get("verdict") == "MISSED")
                    unmeasured = sum(1 for p in breakdown if p.get("verdict") == "UNMEASURED")
                    if saved:
                        verify = conn.execute("""
                            SELECT COUNT(*) FROM promise_vs_delivery
                            WHERE symbol = ? AND promise_year = ? AND delivery_year = ?
                        """, [symbol, promise_year, delivery_year]).fetchone()[0]
                        if verify > 0:
                            log.info("  Saved %d promises — MET: %d  MISSED: %d  UNMEASURED: %d",
                                     len(breakdown), met, missed, unmeasured)
                        else:
                            log.error("  SAVE FAILED: inserts didn't persist (db says 0 rows)")
                    else:
                        log.warning("  Pipeline ran but cache write failed")

                    total_companies += 1
                    total_promises  += len(breakdown)

                    # Accumulate token usage directly from breakdown records
                    for p in breakdown:
                        total_haiku_in  += p.get("haiku_in_tokens",  0)
                        total_haiku_out += p.get("haiku_out_tokens", 0)

                    # S3 + EC2 sync every N companies — runs in background thread
                    if not args.no_s3 and total_companies % args.upload_every == 0:
                        conn.execute("CHECKPOINT")
                        conn.commit()
                        log.info("── S3 + EC2 sync at %d companies (background) ──", total_companies)
                        import threading
                        def _bg_sync(bucket, key):
                            if _upload_to_s3(bucket, key):
                                _sync_ec2(bucket, key)
                        threading.Thread(
                            target=_bg_sync,
                            args=(args.s3_bucket, S3_KEY),
                            daemon=True
                        ).start()

            except Exception as exc:
                log.exception("  Pipeline crash: %s", exc)

        elapsed     = _time.time() - run_start
        haiku_cost  = total_haiku_in * (0.80 / 1_000_000) + total_haiku_out * (4.00 / 1_000_000)

        log.info("")
        log.info("═" * 60)
        log.info("  BATCH COMPLETE — COST SUMMARY")
        log.info("─" * 60)
        log.info("  Companies scored : %d", total_companies)
        log.info("  Promises scored  : %d", total_promises)
        log.info("  Haiku input tok  : %s", f"{total_haiku_in:,}")
        log.info("  Haiku output tok : %s", f"{total_haiku_out:,}")
        log.info("  Haiku cost       : $%.5f  (claude-haiku-4-5)", haiku_cost)
        log.info("  Elapsed          : %.1f min", elapsed / 60)
        if total_companies > 0:
            log.info("  Avg per company  : %.1f sec  |  $%.4f", elapsed / total_companies, haiku_cost / total_companies)
        log.info("═" * 60)

        # Final S3 + EC2 sync
        if not args.no_s3 and total_companies > 0:
            conn.execute("CHECKPOINT")
            conn.commit()
            log.info("── Final S3 + EC2 sync ──")
            if _upload_to_s3(args.s3_bucket, S3_KEY):
                _sync_ec2(args.s3_bucket, S3_KEY)

    finally:
        conn.close()

    log.info("Batch complete.")


if __name__ == "__main__":
    asyncio.run(main())
