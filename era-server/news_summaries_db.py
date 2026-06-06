"""
News-summary cache (Postgres table `news_summaries`).

Content-addressed cache of AI-generated news summaries, keyed by sha256(url)[:24].
Migrated from the old read-write news_cache.duckdb — DuckDB only allows one
writer process per file, which broke when the dev and prod API processes both
ran on one box. The Postgres table supports concurrent writers and is SHARED
across dev+prod (see db.engine.resolve_cache_url), so a summary generated in one
environment is reused by the other.

Public API (unchanged): get_summary(url), save_summary(url, headline, summary, ...).
All DB access is best-effort — a cache failure never propagates to the caller.
"""

import hashlib

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from db.engine import CacheSessionLocal
from db.models import NewsSummary


def _hash(url: str) -> str:
    return hashlib.sha256(url.encode()).hexdigest()[:24]


def get_summary(url: str) -> str | None:
    """Return stored summary for url, incrementing hit_count. None if not cached."""
    h = _hash(url)
    try:
        with CacheSessionLocal() as s:
            row = s.execute(
                select(NewsSummary.summary).where(NewsSummary.url_hash == h)
            ).first()
            if not row:
                return None
            s.execute(
                update(NewsSummary)
                .where(NewsSummary.url_hash == h)
                .values(hit_count=NewsSummary.hit_count + 1)
            )
            s.commit()
            return row[0]
    except Exception as e:
        print(f"[news_cache] get error: {e}", flush=True)
        return None


def save_summary(url: str, headline: str, summary: str,
                 ticker: str = "", sector: str = "", model: str = "") -> None:
    """Insert summary. No-op if url_hash already exists (race-safe)."""
    h = _hash(url)
    try:
        with CacheSessionLocal() as s:
            stmt = (
                pg_insert(NewsSummary)
                .values(
                    url_hash=h, article_url=url, headline=headline or "",
                    summary=summary, ticker=ticker or "", sector=sector or "",
                    model=model or "",
                )
                .on_conflict_do_nothing(index_elements=["url_hash"])
            )
            s.execute(stmt)
            s.commit()
    except Exception as e:
        print(f"[news_cache] save error: {e}", flush=True)
