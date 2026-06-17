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

# Auto-detection candidates (always computed; used as fallback if env path is unusable)
_candidate_local  = os.path.join(_THIS_DIR, "india_market.duckdb")
_candidate_parent = os.path.join(os.path.dirname(_THIS_DIR), "india_market.duckdb")

def _autodetect_local_db() -> str:
    """Return the best auto-detected local DB path."""
    if os.path.exists(_candidate_local) and os.path.getsize(_candidate_local) > 1_000_000:
        return _candidate_local   # real DB sitting next to db_config.py
    if os.path.exists(_candidate_parent):
        return _candidate_parent  # parent ERA/ directory
    return _candidate_local       # fallback (will fail gracefully)

if _local_raw:
    # Resolve relative paths against db_config.py's own directory
    _resolved = (
        _local_raw if os.path.isabs(_local_raw)
        else os.path.abspath(os.path.join(_THIS_DIR, _local_raw))
    )
    # Validate: if the env-supplied path doesn't exist or is tiny (<1 MB),
    # it's almost certainly stale/wrong — fall back to auto-detection so a
    # misconfigured LOCAL_DB_PATH in era-server/.env (e.g. ../../india_market.duckdb
    # which resolves relative to era-agentic/ not era-server/) doesn't silently
    # break all local-DB queries.
    if os.path.exists(_resolved) and os.path.getsize(_resolved) > 1_000_000:
        LOCAL_DB_PATH = _resolved
    else:
        LOCAL_DB_PATH = _autodetect_local_db()
else:
    LOCAL_DB_PATH = _autodetect_local_db()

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


def current_role(explicit: str | None = None) -> str:
    """The env role this process acts as: 'dev' or 'prod'.
    explicit arg > ERA_ROLE > DB_TARGET > 'prod' (fail-safe to prod's own file,
    never a cross-env guess)."""
    role = (explicit or os.environ.get("ERA_ROLE") or os.environ.get("DB_TARGET")
            or "prod").strip().lower()
    return "dev" if role == "dev" else "prod"


def resolve_live_db(role: str | None = None) -> str:
    """THE single way to resolve the live analytics DuckDB path for an env role.

    Every writer (the Data-Ops worker, the swap_writer CLI, any maintenance
    entrypoint) must call this — no hardcoded `/home/.../india_market.duckdb` and
    no reading of the deploy checkout symlink (a deploy can repoint that symlink
    at the prod file, which is exactly how a dev run once clobbered prod).

    Resolution order (first hit wins), then realpath():
      1. ERA_LIVE_DB      — explicit operator override for any env.
      2. LOCAL_DB_PATH    — the file the API process itself opens (set per-env in
                            that env's pm2/.env), so the writer lands on the SAME
                            file the API serves. Honoured only if it points at a
                            real (>1 MB) DB.
      3. role-derived     — dev → <base>/india_market_dev.duckdb,
                            prod → <base>/india_market.duckdb, where <base> is the
                            directory of the auto-detected canonical DB. This makes
                            prod ALWAYS resolve to the prod file and dev to the dev
                            replica, with no symlink in the path.
    """
    r = current_role(role)
    override = os.environ.get("ERA_LIVE_DB", "").strip()
    if override:
        return os.path.realpath(override)

    raw = os.environ.get("LOCAL_DB_PATH", "").strip()
    if raw:
        p = raw if os.path.isabs(raw) else os.path.abspath(os.path.join(_THIS_DIR, raw))
        if os.path.exists(p) and os.path.getsize(p) > 1_000_000:
            return os.path.realpath(p)

    base_dir = os.path.dirname(_autodetect_local_db())
    fname = "india_market_dev.duckdb" if r == "dev" else "india_market.duckdb"
    return os.path.realpath(os.path.join(base_dir, fname))


def resolve_docs_db(role: str | None = None, *, for_write: bool = False) -> str:
    """Resolve the DocRAG `era_docs.duckdb` path — the single, no-symlink resolver
    every reader and writer of the documents store must use (no checkout-relative
    `era_docs.duckdb` hardcodes, which depend on a per-checkout symlink a deploy can
    drop). The model is **shared read-only corpus, prod is the sole writer**:

      • READS  (for_write=False, default) → the SHARED corpus `era_docs.duckdb`, for
        BOTH roles. Dev's API thus serves the full prod corpus with no copy and no
        re-embed — a bulk ingest on prod is visible to dev immediately.
      • WRITES (for_write=True) → prod writes the shared `era_docs.duckdb`; dev writes
        its OWN isolated `era_docs_dev.duckdb`, so a dev ingest/upload test never
        touches the prod corpus.

    Order (first hit wins), then realpath():
      1. ERA_DOCS_DB     — explicit operator override (e.g. flip a dev API at the
                           isolated test corpus while validating an ingest).
      2. derived         — `<base>/era_docs.duckdb` (shared) or, for a dev write,
                           `<base>/era_docs_dev.duckdb`, where <base> is the directory
                           of the env's analytics DB (`resolve_live_db`, already
                           realpath'd) — NOT the checkout dir, so the result does not
                           depend on the `era_docs` checkout symlink existing.
    """
    override = os.environ.get("ERA_DOCS_DB", "").strip()
    if override:
        return os.path.realpath(override)
    base_dir = os.path.dirname(resolve_live_db(role))
    fname = "era_docs_dev.duckdb" if (for_write and current_role(role) == "dev") \
        else "era_docs.duckdb"
    return os.path.realpath(os.path.join(base_dir, fname))


if __name__ == "__main__":
    print(f"DB_MODE          = {DB_MODE}")
    print(f"connection_string= {connection_string()!r}")
    print(f"db_target        = {db_target()}")
    print(f"current_role     = {current_role()}")
    print(f"resolve_live_db  = {resolve_live_db()}")
