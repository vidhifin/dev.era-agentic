"""
Manages the news_summaries table in its own news_cache.duckdb.

Table: news_summaries
  url_hash    VARCHAR PRIMARY KEY  -- SHA-256(article_url)[:24]
  article_url VARCHAR NOT NULL
  headline    VARCHAR DEFAULT ''
  summary     VARCHAR NOT NULL     -- AI-generated paragraph
  ticker      VARCHAR DEFAULT ''
  sector      VARCHAR DEFAULT ''
  model       VARCHAR DEFAULT ''
  created_at  TIMESTAMP DEFAULT current_timestamp
  hit_count   INTEGER  DEFAULT 1

Thread-safe: single lock around all DuckDB writes.
Separate from india_market.duckdb (which is read-only).
"""

import hashlib
import os
import threading

import duckdb

_HERE    = os.path.dirname(os.path.abspath(__file__))
# Own dedicated cache file — NOT era_docs.duckdb. This module holds a persistent
# read-write connection; sharing era_docs (which guidance/macro/doc_chat open
# read-only) would trip DuckDB's "one configuration per file per process" rule
# and break the Forward tab. A standalone file has no such contention.
_DB_PATH = os.path.join(_HERE, "news_cache.duckdb")

_lock = threading.Lock()
_conn: duckdb.DuckDBPyConnection | None = None


def _get_conn() -> duckdb.DuckDBPyConnection:
    global _conn
    if _conn is None:
        _conn = duckdb.connect(_DB_PATH)
        _conn.execute("""
            CREATE TABLE IF NOT EXISTS news_summaries (
                url_hash    VARCHAR PRIMARY KEY,
                article_url VARCHAR NOT NULL,
                headline    VARCHAR DEFAULT '',
                summary     VARCHAR NOT NULL,
                ticker      VARCHAR DEFAULT '',
                sector      VARCHAR DEFAULT '',
                model       VARCHAR DEFAULT '',
                created_at  TIMESTAMP DEFAULT current_timestamp,
                hit_count   INTEGER   DEFAULT 1
            )
        """)
    return _conn


def _hash(url: str) -> str:
    return hashlib.sha256(url.encode()).hexdigest()[:24]


def get_summary(url: str) -> str | None:
    """Return stored summary for url, incrementing hit_count. Returns None if not cached."""
    h = _hash(url)
    with _lock:
        conn = _get_conn()
        rows = conn.execute(
            "SELECT summary FROM news_summaries WHERE url_hash = ?", [h]
        ).fetchall()
        if rows:
            conn.execute(
                "UPDATE news_summaries SET hit_count = hit_count + 1 WHERE url_hash = ?", [h]
            )
            return rows[0][0]
    return None


def save_summary(url: str, headline: str, summary: str,
                 ticker: str = "", sector: str = "", model: str = "") -> None:
    """Insert summary. Silently ignores if url_hash already exists (race-safe)."""
    h = _hash(url)
    with _lock:
        _get_conn().execute(
            """
            INSERT INTO news_summaries
                (url_hash, article_url, headline, summary, ticker, sector, model)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (url_hash) DO NOTHING
            """,
            [h, url, headline, summary, ticker, sector, model],
        )
