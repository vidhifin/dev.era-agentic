"""Internal (machine-to-machine) endpoints — NOT for browser/admin use.

POST /internal/db/reopen — the Data-Ops copy-swap worker calls this on
127.0.0.1:<api-port> after it renames a freshly-written DuckDB file over the
live path, so the API serves the new data without a restart. Token-gated via
the ERA_INTERNAL_TOKEN env (shared between the worker and the API on the box);
fail-closed if the token isn't configured.
"""
from __future__ import annotations

import os

from fastapi import APIRouter, Header, HTTPException

import db_connection

router = APIRouter(prefix="/internal", tags=["Internal"])


def _check_token(token: str | None) -> None:
    expected = os.getenv("ERA_INTERNAL_TOKEN", "").strip()
    if not expected:
        raise HTTPException(503, "internal endpoints disabled (ERA_INTERNAL_TOKEN unset)")
    if not token or token != expected:
        raise HTTPException(403, "bad internal token")


@router.post("/db/reopen")
def db_reopen(x_internal_token: str | None = Header(default=None)):
    """Reopen the read-only DuckDB connection after a copy-swap."""
    _check_token(x_internal_token)
    gen = db_connection.reopen_db()
    return {"reopened": True, "generation": gen}
