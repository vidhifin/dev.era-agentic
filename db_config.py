#!/usr/bin/env python3
"""
Shared DB configuration for india_market data — local DuckDB or MotherDuck.

Reads from .env (in this directory):

    DB_MODE             local | online      (default: local)

    # ── Local DuckDB ────────────────────────────────────────────
    LOCAL_DB_PATH       Path to .duckdb file
                        (default: ./india_market.duckdb)

    # ── Online (MotherDuck) ─────────────────────────────────────
    ONLINE_DB_NAME      MotherDuck database name
                        (default: india_market)
    MOTHERDUCK_TOKEN    Auth token from https://app.motherduck.com/

Public surface:
    DB_MODE                       — "local" or "online"
    connection_string()           — string to pass to duckdb.connect()
    connect(read_only=False)      — opens and returns a duckdb connection
    assert_db_exists()            — raises FileNotFoundError for missing local DB
    db_target()                   — human-readable label for banners/logs
"""

import os

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
_ENV_PATH = os.path.join(_THIS_DIR, ".env")


def _load_dotenv() -> None:
    if not os.path.exists(_ENV_PATH):
        return
    with open(_ENV_PATH) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = val


_load_dotenv()

DB_MODE = os.environ.get("DB_MODE", "local").strip().lower() or "local"

_local_raw = os.environ.get("LOCAL_DB_PATH", "").strip()
if not _local_raw:
    # Default: look for india_market.duckdb in this directory first,
    # then fall back to the parent ERA/ directory (the real data store).
    _candidate_local = os.path.join(_THIS_DIR, "india_market.duckdb")
    _candidate_parent = os.path.join(os.path.dirname(_THIS_DIR), "india_market.duckdb")
    if os.path.exists(_candidate_local) and os.path.getsize(_candidate_local) > 1_000_000:
        _local_raw = _candidate_local   # local copy is real (>1MB)
    elif os.path.exists(_candidate_parent):
        _local_raw = _candidate_parent  # use parent ERA/ DB
    else:
        _local_raw = _candidate_local   # fallback to local (will fail gracefully)
LOCAL_DB_PATH = (
    _local_raw if os.path.isabs(_local_raw)
    else os.path.abspath(os.path.join(_THIS_DIR, _local_raw))
)

ONLINE_DB_NAME = os.environ.get("ONLINE_DB_NAME", "").strip() or "india_market"
MOTHERDUCK_TOKEN = os.environ.get("MOTHERDUCK_TOKEN", "").strip()


def connection_string() -> str:
    """Return the string to pass to duckdb.connect() for the configured mode."""
    if DB_MODE == "online":
        if not MOTHERDUCK_TOKEN:
            raise RuntimeError(
                "DB_MODE=online but MOTHERDUCK_TOKEN is not set in .env"
            )
        # The DuckDB MotherDuck extension reads the token from this env var.
        os.environ["motherduck_token"] = MOTHERDUCK_TOKEN
        return f"md:{ONLINE_DB_NAME}"
    return LOCAL_DB_PATH


def connect(read_only: bool = False):
    """Open and return a duckdb connection for the configured mode."""
    import duckdb
    return duckdb.connect(connection_string(), read_only=read_only)


def assert_db_exists() -> None:
    """For local mode, raise if the DB file is missing. No-op for online mode."""
    if DB_MODE == "local" and not os.path.exists(LOCAL_DB_PATH):
        raise FileNotFoundError(f"Database not found: {LOCAL_DB_PATH}")


def db_target() -> str:
    """Human-readable label for banners/logs."""
    if DB_MODE == "online":
        return f"MotherDuck (md:{ONLINE_DB_NAME})"
    return LOCAL_DB_PATH


if __name__ == "__main__":
    print(f"DB_MODE          = {DB_MODE}")
    print(f"connection_string= {connection_string()!r}")
    print(f"db_target        = {db_target()}")
