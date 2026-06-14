"""Immutable who-did-what audit log for the admin Data-Operations surface.

Records meaningful admin ACTIONS (trigger a fetch, view a full log, edit a cell,
revert, export, upload) into the shared-cache `admin_audit` table. This is
distinct from the *data* change-log (which records before/after data diffs).

Deliberately does NOT auto-log every request — the runs table polls frequently,
so endpoints call audit_log() explicitly for actions worth recording. Best-effort:
a logging failure never breaks the request (mirrors data_quality.sync_to_postgres).
"""
from __future__ import annotations

from typing import Optional, Any

from fastapi import Request

from db.engine import CacheSessionLocal
from db.models import AdminAudit


def _client_ip(request: Optional[Request]) -> Optional[str]:
    if request is None:
        return None
    # Honor the proxy header nginx sets, else the socket peer.
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else None


def audit_log(user: dict, action: str, *, request: Optional[Request] = None,
              params: Optional[dict[str, Any]] = None, result: str = "ok") -> None:
    """Append one immutable audit row. Never raises."""
    try:
        with CacheSessionLocal() as s:
            s.add(AdminAudit(
                actor=(user or {}).get("id"),
                actor_email=(user or {}).get("email"),
                action=action,
                method=(request.method if request else None),
                endpoint=(str(request.url.path) if request else None),
                params_json=params,
                result=result,
                ip=_client_ip(request),
                user_agent=(request.headers.get("user-agent") if request else None),
            ))
            s.commit()
    except Exception:  # noqa: BLE001 — auditing must never break the action
        pass
