"""
batch_promise_score.py — Pre-compute promise vs delivery scores for all companies
and store results in the promise_vs_delivery table in era_docs.duckdb.

Run from the era-server directory:
    python batch_promise_score.py

Already-cached (symbol, promise_year, delivery_year) pairs are skipped automatically
via INSERT OR IGNORE, so re-running is safe.
"""

import asyncio
import logging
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
    promises = unique[:15]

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

    # Sequential scoring to avoid concurrent DuckDB access across threads
    breakdown: list[dict] = []
    for i, promise in enumerate(promises):
        emb = embeddings[i]
        actual_chunks = _sim_search(symbol, emb, delivery_year, conn) if emb else []
        result = await loop.run_in_executor(
            None, _score_promise, symbol, promise, actual_chunks, promise_year, delivery_year
        )
        breakdown.append(result)

    return breakdown


async def main() -> None:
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
        log.info("Found %d company-year pairs to process", len(pairs))

        # Cost accumulators
        total_haiku_in  = 0
        total_haiku_out = 0
        total_companies = 0
        total_promises  = 0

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

                    # Tally actual token usage from log records written by promise_score_route
                    total_companies += 1
                    total_promises  += len(breakdown)

            except Exception as exc:
                log.exception("  Pipeline crash: %s", exc)

        # ── Cost summary (parsed from log lines emitted by promise_score_route) ──
        # Read token counts directly from the log file for this run
        import re
        log_path = None
        for h in log.handlers:
            if hasattr(h, 'baseFilename'):
                log_path = h.baseFilename
                break

        haiku_in_total = haiku_out_total = 0
        if log_path:
            try:
                with open(log_path) as f:
                    for line in f:
                        m = re.search(r'haiku tokens\s+in=(\d+)\s+out=(\d+)', line)
                        if m:
                            haiku_in_total  += int(m.group(1))
                            haiku_out_total += int(m.group(2))
            except Exception:
                pass

        haiku_cost = haiku_in_total * (0.80 / 1_000_000) + haiku_out_total * (4.00 / 1_000_000)

        log.info("")
        log.info("═" * 60)
        log.info("  BATCH COMPLETE — COST SUMMARY")
        log.info("─" * 60)
        log.info("  Companies scored : %d", total_companies)
        log.info("  Promises scored  : %d", total_promises)
        log.info("  Haiku input tok  : %s", f"{haiku_in_total:,}")
        log.info("  Haiku output tok : %s", f"{haiku_out_total:,}")
        log.info("  Haiku cost       : $%.5f  (claude-haiku-4-5)", haiku_cost)
        log.info("═" * 60)

    finally:
        conn.close()

    log.info("Batch complete.")


if __name__ == "__main__":
    asyncio.run(main())
