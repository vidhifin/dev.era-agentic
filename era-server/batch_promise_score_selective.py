"""
batch_promise_score_selective.py — Calculate promise vs delivery scores for 5 stocks only.

Stocks: WIPRO, HINDUNILVR, M&M, KOTAKBANK, BAJAJFINANCE

Run from the era-server directory:
    python batch_promise_score_selective.py

Recalculates and overwrites any existing scores for these 5 stocks.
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

TARGET_SYMBOLS = {"WIPRO", "HINDUNILVR", "M&M", "KOTAKBANK", "BAJAJFINANCE"}


def _get_year_pairs(conn: duckdb.DuckDBPyConnection) -> list[tuple[str, int, int]]:
    """
    Get the latest available year pair for each TARGET_SYMBOL.

    Preference order (promise_year → delivery_year):
      1.  2024 → 2025   (FY2025 annual report available)
      2.  2023 → 2024   (FY2025 not yet published — fall back one year)
      3.  any other consecutive pair using the two most recent years present
    """
    rows = conn.execute("""
        SELECT DISTINCT symbol, TRY_CAST(fiscal_year AS INTEGER) AS yr
        FROM   doc_registry
        WHERE  TRY_CAST(fiscal_year AS INTEGER) IS NOT NULL
        ORDER  BY symbol, yr
    """).fetchall()

    by_symbol: dict[str, list[int]] = {}
    for symbol, yr in rows:
        if symbol in TARGET_SYMBOLS:
            by_symbol.setdefault(symbol, []).append(yr)

    pairs: list[tuple[str, int, int]] = []
    for symbol in sorted(TARGET_SYMBOLS):
        if symbol in by_symbol:
            years = sorted(by_symbol[symbol])
            if len(years) >= 2:
                # Use only the two most recent years — never all consecutive pairs
                pairs.append((symbol, years[-2], years[-1]))
            else:
                log.warning("  %s: only 1 fiscal year in DB — skipping", symbol)

    return pairs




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
        log.info("Found %d year pairs for %d stocks", len(pairs), len(TARGET_SYMBOLS))

        if not pairs:
            log.warning("No year pairs found. Check that these stocks have documents:")
            for sym in sorted(TARGET_SYMBOLS):
                log.warning("  - %s", sym)
            return

        for i, (symbol, promise_year, delivery_year) in enumerate(pairs, 1):
            log.info("[%d/%d] %s  %d→%d", i, len(pairs), symbol, promise_year, delivery_year)

            try:
                # Delete any existing entries to force recalculation
                conn.execute("""
                    DELETE FROM promise_vs_delivery
                    WHERE symbol = ? AND promise_year = ? AND delivery_year = ?
                """, [symbol, promise_year, delivery_year])
                conn.commit()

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
                            log.info("  ✓ Saved %d promises — MET: %d  MISSED: %d  UNMEASURED: %d",
                                     len(breakdown), met, missed, unmeasured)
                        else:
                            log.error("  SAVE FAILED: inserts didn't persist")
                    else:
                        log.warning("  Pipeline ran but cache write failed")
            except Exception as exc:
                log.exception("  Pipeline crash: %s", exc)

    finally:
        conn.close()

    log.info("Batch complete.")


if __name__ == "__main__":
    asyncio.run(main())
