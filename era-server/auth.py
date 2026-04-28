"""
auth.py — Simple API-key authentication for ERA server.

Two roles:
  analyst  — can run valuations and submit feedback
  admin    — full access including feedback management

Keys are set in era-server/.env (or environment):
  ERA_ANALYST_KEY=<any random string>
  ERA_ADMIN_KEY=<any random string>

If neither key is set, auth is DISABLED (localhost dev mode).

Usage in routes:
  from auth import require_analyst, require_admin, get_role

  @router.get("/api/valuation")
  def run(req: ValuationRequest, _=Depends(require_analyst)):
      ...
"""

import os
import secrets
from functools import lru_cache
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import APIKeyQuery, APIKeyHeader

_ANALYST_KEY_ENV = "ERA_ANALYST_KEY"
_ADMIN_KEY_ENV   = "ERA_ADMIN_KEY"

_key_query  = APIKeyQuery(name="key", auto_error=False)
_key_header = APIKeyHeader(name="X-ERA-Key", auto_error=False)


@lru_cache(maxsize=1)
def _keys() -> dict:
    """Load keys once; cached for the process lifetime."""
    analyst = os.getenv(_ANALYST_KEY_ENV, "").strip()
    admin   = os.getenv(_ADMIN_KEY_ENV,   "").strip()
    if not analyst and not admin:
        print("[Auth] ⚠  No ERA_ANALYST_KEY / ERA_ADMIN_KEY set — auth DISABLED (dev mode)",
              flush=True)
    return {"analyst": analyst, "admin": admin}


def _extract_key(key_query: str, key_header: str) -> str:
    return (key_query or key_header or "").strip()


def get_role(key_query: str = Depends(_key_query),
             key_header: str = Depends(_key_header)) -> str:
    """
    Return 'admin', 'analyst', or 'public'.
    When auth is disabled (no keys configured), everyone is 'admin'.
    """
    keys = _keys()
    if not keys["analyst"] and not keys["admin"]:
        return "admin"   # dev mode

    key = _extract_key(key_query, key_header)
    if keys["admin"] and secrets.compare_digest(key, keys["admin"]):
        return "admin"
    if keys["analyst"] and secrets.compare_digest(key, keys["analyst"]):
        return "analyst"
    return "public"


def require_analyst(role: str = Depends(get_role)):
    """FastAPI dependency — allows analyst and admin."""
    if role == "public":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Valid API key required. Add ?key=YOUR_KEY to the URL.",
            headers={"WWW-Authenticate": "ApiKey"},
        )
    return role


def require_admin(role: str = Depends(get_role)):
    """FastAPI dependency — allows admin only."""
    if role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin key required.",
        )
    return role
