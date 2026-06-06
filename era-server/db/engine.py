"""Postgres engine + session management for app/transactional data.

Resolution order for the connection URL:
  1. DATABASE_URL              (explicit; e.g. RDS in prod) — wins if set
  2. DATABASE_URL_{DB_TARGET}  (DB_TARGET = dev|prod, default dev) — local convenience

The engine is created LAZILY (on first session), so importing this module never
fails or blocks even if Postgres is momentarily unreachable — preserving the
graceful boot behaviour the rest of the codebase relies on.

DuckDB analytics stay in db_connection.py and are unaffected by this module.
"""
from __future__ import annotations

import os
from pathlib import Path
from functools import lru_cache

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

# Defensive .env loading (mirrors db_connection.py / main.py) so standalone
# entrypoints — Alembic, migration scripts, CLI scrapers — resolve the URL too.
_HERE = Path(__file__).resolve().parent           # era-server/db
_SERVER = _HERE.parent                            # era-server
for _cand in (_SERVER / ".env", _SERVER.parent / ".env", _SERVER.parent.parent / ".env"):
    if _cand.exists():
        load_dotenv(_cand, override=False)


def resolve_url() -> str:
    """Return the SQLAlchemy connection URL for the active target."""
    explicit = os.getenv("DATABASE_URL", "").strip()
    if explicit:
        return explicit
    target = os.getenv("DB_TARGET", "dev").strip().lower()
    url = os.getenv(f"DATABASE_URL_{target.upper()}", "").strip()
    if not url:
        raise RuntimeError(
            "No Postgres URL configured. Set DATABASE_URL, or DATABASE_URL_DEV / "
            "DATABASE_URL_PROD plus DB_TARGET (dev|prod)."
        )
    return url


def resolve_cache_url() -> str:
    """URL for the SHARED LLM caches (news_summaries, gap_stories).

    Deliberately independent of DB_TARGET so dev and prod resolve to the SAME
    physical database — a summary computed in one env is reused by the other.

    Resolution order:
      1. CACHE_DATABASE_URL   (explicit dedicated cache DB) — wins
      2. DATABASE_URL_PROD    (canonical shared store on the dev+prod box)
      3. resolve_url()        (single-DB / local fallback)
    """
    explicit = os.getenv("CACHE_DATABASE_URL", "").strip()
    if explicit:
        return explicit
    prod = os.getenv("DATABASE_URL_PROD", "").strip()
    if prod:
        return prod
    return resolve_url()


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    """Lazily create and cache the Engine on first use."""
    return create_engine(
        resolve_url(),
        pool_pre_ping=True,     # survive idle drops (important for RDS)
        pool_recycle=1800,
        pool_size=5,
        max_overflow=10,
        future=True,
    )


@lru_cache(maxsize=1)
def _sessionmaker() -> sessionmaker:
    return sessionmaker(bind=get_engine(), expire_on_commit=False, future=True)


def SessionLocal() -> Session:
    """Return a new Session. Use as a context manager:

        with SessionLocal() as s:
            ...
            s.commit()
    """
    return _sessionmaker()()


def get_session():
    """FastAPI dependency yielding a session (read or short transaction)."""
    s = SessionLocal()
    try:
        yield s
    finally:
        s.close()


# ── Shared cache engine (news_summaries, gap_stories) ────────────────────────
@lru_cache(maxsize=1)
def get_cache_engine() -> Engine:
    """Lazily create the engine for the shared LLM caches."""
    return create_engine(
        resolve_cache_url(),
        pool_pre_ping=True,
        pool_recycle=1800,
        pool_size=3,
        max_overflow=5,
        future=True,
    )


@lru_cache(maxsize=1)
def _cache_sessionmaker() -> sessionmaker:
    return sessionmaker(bind=get_cache_engine(), expire_on_commit=False, future=True)


def CacheSessionLocal() -> Session:
    """Return a new Session bound to the shared cache database."""
    return _cache_sessionmaker()()
