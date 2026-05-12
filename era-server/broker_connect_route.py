"""
ERA Broker Connect Routes — multi-broker OAuth 2.0 (Type A redirect only).

Routes:
  GET  /brokers                          → serve broker_connect.html
  GET  /brokers/status                   → JSON: per-broker connection status for current user
  POST /brokers/{broker}/config          → save user's api_key + api_secret (encrypted in DB)
  GET  /brokers/{broker}/connect         → redirect to broker OAuth login page
  GET  /brokers/{broker}/callback        → handle OAuth callback, store token in DB
  POST /brokers/{broker}/disconnect      → delete token from DB
  GET  /brokers/{broker}/holdings        → normalised holdings for connected user+broker
  GET  /brokers/{broker}/positions       → normalised positions for connected user+broker
  GET  /brokers/holdings/all             → merged holdings across all connected brokers

User identity:
  Reads era_user_email cookie (set by Google auth). Falls back to ERA_ADMIN_EMAIL
  env var (or 'era-local-user') when not signed in — so single-user / dev mode
  works without Google auth being configured.

Supported broker slugs:  zerodha | icicibreeze | hdfcsky | angelone
"""

import os
from pathlib import Path
from datetime import datetime

from fastapi import APIRouter, Cookie, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel

from broker_auth import (
    create_oauth_state,
    consume_oauth_state,
    save_connection,
    get_connection,
    delete_connection,
    list_connections,
    save_app_config,
    get_app_config,
    has_app_config,
    current_user,
    SUPPORTED_BROKERS,
)
from broker_adapters import get_adapter

router = APIRouter()

_SERVER_DIR  = Path(__file__).parent
_PROJECT_DIR = _SERVER_DIR.parent   # era-agentic/


# ── User helper ───────────────────────────────────────────────────────────────

def _user(era_user_email: str | None) -> str:
    """Always returns a valid user string — falls back to local user."""
    return current_user(era_user_email)


# ══════════════════════════════════════════════════════════════════════════════
#  HTML page
# ══════════════════════════════════════════════════════════════════════════════

@router.get("/brokers", response_class=HTMLResponse)
def brokers_page():
    p = _PROJECT_DIR / "broker_connect.html"
    if p.exists():
        return HTMLResponse(p.read_text())
    return HTMLResponse("<h3>broker_connect.html not found.</h3>", status_code=404)


# ══════════════════════════════════════════════════════════════════════════════
#  Status
# ══════════════════════════════════════════════════════════════════════════════

@router.get("/brokers/status")
def brokers_status(era_user_email: str | None = Cookie(default=None)):
    user = _user(era_user_email)
    connected = {c["broker"]: c for c in list_connections(user)}

    result = {}
    for broker in SUPPORTED_BROKERS:
        cfg_ready = has_app_config(user, broker)
        if broker in connected:
            c = connected[broker]
            result[broker] = {
                "connected":    True,
                "expired":      c["is_expired"],
                "expires_at":   c["expires_at"],
                "connected_at": c["connected_at"],
                "user_name":    c["meta"].get("user_name", ""),
                "user_id":      c["meta"].get("user_id", c["meta"].get("client_code", "")),
                "cfg_ready":    True,
            }
        else:
            result[broker] = {
                "connected": False,
                "expired":   False,
                "cfg_ready": cfg_ready,
            }
    return result


# ══════════════════════════════════════════════════════════════════════════════
#  Save API credentials (per-user, encrypted in DB)
# ══════════════════════════════════════════════════════════════════════════════

class AppConfigRequest(BaseModel):
    api_key:    str
    api_secret: str


@router.post("/brokers/{broker}/config")
def save_broker_config(
    broker: str,
    body: AppConfigRequest,
    era_user_email: str | None = Cookie(default=None),
):
    """Save a user's broker api_key + api_secret to the encrypted DB."""
    user   = _user(era_user_email)
    broker = broker.lower()

    if broker not in SUPPORTED_BROKERS:
        raise HTTPException(status_code=400, detail=f"Unknown broker: {broker}")

    api_key    = body.api_key.strip()
    api_secret = body.api_secret.strip()
    if not api_key or not api_secret:
        raise HTTPException(status_code=400, detail="api_key and api_secret are required")

    save_app_config(user, broker, api_key, api_secret)
    print(f"[broker_connect] 🔑 Saved {broker} credentials for {user}", flush=True)
    return {"ok": True, "broker": broker, "message": "Credentials saved. You can now connect."}


# ══════════════════════════════════════════════════════════════════════════════
#  Connect (initiate OAuth)
# ══════════════════════════════════════════════════════════════════════════════

@router.get("/brokers/{broker}/connect")
def broker_connect(
    broker: str,
    request: Request,
    era_user_email: str | None = Cookie(default=None),
):
    """Redirect user to the broker's OAuth login page."""
    user   = _user(era_user_email)
    broker = broker.lower()

    if broker not in SUPPORTED_BROKERS:
        raise HTTPException(status_code=400, detail=f"Unknown broker: {broker}")

    # Load credentials (DB first, then .env fallback)
    cfg = get_app_config(user, broker)
    if not cfg:
        return _config_missing_page(broker)

    # Temporarily set env vars so the adapter can find them
    # (adapters read from os.environ; DB credentials take precedence)
    _inject_env(broker, cfg)

    try:
        adapter   = get_adapter(broker)
        state     = create_oauth_state(broker, user)
        oauth_url = adapter.build_oauth_url(state)
    except RuntimeError as e:
        return _error_page(broker, str(e))

    print(f"[broker_connect] {user} → {broker} OAuth", flush=True)
    return RedirectResponse(oauth_url, status_code=302)


# ══════════════════════════════════════════════════════════════════════════════
#  Callback (exchange token, store in DB)
# ══════════════════════════════════════════════════════════════════════════════

@router.get("/brokers/{broker}/callback")
def broker_callback(
    broker:  str,
    request: Request,
    era_user_email: str | None = Cookie(default=None),
):
    broker = broker.lower()
    params = dict(request.query_params)

    # Zerodha: check for error status
    if broker == "zerodha":
        status = params.get("status", "")
        if status != "success":
            return _error_page(broker, f"Zerodha returned status={status!r}. Please try again.")

    # CSRF state validation (non-fatal if broker doesn't round-trip state)
    state = params.get("state", "")
    state_data = consume_oauth_state(state) if state else None

    # Determine user
    if state_data:
        user = state_data["user_email"]
    else:
        user = _user(era_user_email)

    # Load stored credentials and inject into env for adapter
    cfg = get_app_config(user, broker)
    if cfg:
        _inject_env(broker, cfg)

    # Exchange token
    try:
        adapter = get_adapter(broker)
        result  = adapter.exchange_token(params)
    except (ValueError, RuntimeError) as e:
        return _error_page(broker, str(e))
    except Exception as e:
        return _error_page(broker, f"Unexpected error: {e}")

    # Store token in DB
    try:
        save_connection(
            user_email   = user,
            broker       = broker,
            access_token = result["access_token"],
            token_expiry = result.get("token_expiry"),
            meta         = result.get("meta", {}),
        )
    except Exception as e:
        return _error_page(broker, f"Failed to save token: {e}")

    user_name = result.get("meta", {}).get("user_name", "")
    label = f" — {user_name}" if user_name else ""
    print(f"[broker_connect] ✅ {broker}{label} connected for {user}", flush=True)

    return RedirectResponse(f"/brokers?connected={broker}", status_code=302)


# ══════════════════════════════════════════════════════════════════════════════
#  Disconnect
# ══════════════════════════════════════════════════════════════════════════════

@router.post("/brokers/{broker}/disconnect")
def broker_disconnect(
    broker: str,
    era_user_email: str | None = Cookie(default=None),
):
    user   = _user(era_user_email)
    broker = broker.lower()
    deleted = delete_connection(user, broker)
    print(f"[broker_connect] {'🗑 disconnected' if deleted else 'no-op'}: {broker} for {user}", flush=True)
    return {"ok": True, "disconnected": deleted}


# ══════════════════════════════════════════════════════════════════════════════
#  Portfolio data
# ══════════════════════════════════════════════════════════════════════════════

@router.get("/brokers/{broker}/holdings")
def broker_holdings(
    broker: str,
    era_user_email: str | None = Cookie(default=None),
):
    user   = _user(era_user_email)
    broker = broker.lower()
    conn   = get_connection(user, broker)
    if not conn:
        raise HTTPException(status_code=404, detail=f"{broker} not connected")
    expiry = conn.get("token_expiry")
    if expiry and expiry < datetime.utcnow():
        raise HTTPException(status_code=401, detail=f"{broker} token expired. Reconnect at /brokers")
    try:
        adapter  = get_adapter(broker)
        holdings = adapter.get_holdings(conn["access_token"])
    except ValueError as e:
        raise HTTPException(status_code=502, detail=str(e))
    return {"broker": broker, "holdings": holdings, "count": len(holdings)}


@router.get("/brokers/{broker}/positions")
def broker_positions(
    broker: str,
    era_user_email: str | None = Cookie(default=None),
):
    user   = _user(era_user_email)
    broker = broker.lower()
    conn   = get_connection(user, broker)
    if not conn:
        raise HTTPException(status_code=404, detail=f"{broker} not connected")
    try:
        adapter   = get_adapter(broker)
        positions = adapter.get_positions(conn["access_token"])
    except ValueError as e:
        raise HTTPException(status_code=502, detail=str(e))
    return {"broker": broker, "positions": positions, "count": len(positions)}


@router.get("/brokers/holdings/all")
def all_holdings(era_user_email: str | None = Cookie(default=None)):
    user        = _user(era_user_email)
    connections = list_connections(user)
    merged: list[dict] = []
    errors: dict[str, str] = {}

    for c in connections:
        broker = c["broker"]
        if c["is_expired"]:
            errors[broker] = "token_expired"
            continue
        conn = get_connection(user, broker)
        if not conn:
            continue
        try:
            adapter  = get_adapter(broker)
            holdings = adapter.get_holdings(conn["access_token"])
            for h in holdings:
                h["_broker"] = broker
            merged.extend(holdings)
        except Exception as e:
            errors[broker] = str(e)

    return {
        "holdings":        merged,
        "total_count":     len(merged),
        "brokers_fetched": [c["broker"] for c in connections if c["broker"] not in errors],
        "errors":          errors,
    }


# ── Helpers ───────────────────────────────────────────────────────────────────

def _inject_env(broker: str, cfg: dict) -> None:
    """Temporarily inject DB credentials into os.environ for adapters to pick up."""
    env_map = {
        "zerodha":     ("KITE_API_KEY",       "KITE_API_SECRET"),
        "icicibreeze": ("ICICIBREEZE_API_KEY", "ICICIBREEZE_API_SECRET"),
        "hdfcsky":     ("HDFCSKY_API_KEY",     "HDFCSKY_API_SECRET"),
        "angelone":    ("ANGELONE_API_KEY",    "ANGELONE_API_SECRET"),
    }
    keys = env_map.get(broker)
    if keys and cfg:
        os.environ[keys[0]] = cfg["api_key"]
        os.environ[keys[1]] = cfg["api_secret"]


def _config_missing_page(broker: str) -> HTMLResponse:
    names = {
        "zerodha":     "Zerodha Kite Connect",
        "icicibreeze": "ICICI Direct Breeze",
        "hdfcsky":     "HDFC Securities SKY",
        "angelone":    "Angel One SmartAPI",
    }
    dev_links = {
        "zerodha":     "https://developers.kite.trade",
        "icicibreeze": "https://api.icicidirect.com/",
        "hdfcsky":     "https://developer.hdfcsec.com/",
        "angelone":    "https://smartapi.angelbroking.com/publisher",
    }
    name = names.get(broker, broker)
    link = dev_links.get(broker, "#")
    return HTMLResponse(f"""<!DOCTYPE html>
<html>
<body style="background:#0d1117;color:#e6edf3;font-family:sans-serif;padding:40px;max-width:500px;margin:auto">
<h3 style="color:#f85149">API credentials not set — {name}</h3>
<p style="color:#8b949e;margin:12px 0">
  You need your own <strong style="color:#e6edf3">{name}</strong> developer app credentials.<br><br>
  Register a free app at <a href="{link}" target="_blank" style="color:#58a6ff">{link}</a>
  and enter your <code>API Key</code> + <code>API Secret</code> on the
  <a href="/brokers" style="color:#58a6ff">brokers page</a> before connecting.
</p>
<a href="/brokers" style="display:inline-block;margin-top:12px;color:#58a6ff">← Back to brokers</a>
</body></html>""", status_code=400)


def _error_page(broker: str, message: str) -> HTMLResponse:
    return HTMLResponse(f"""<!DOCTYPE html>
<html>
<body style="background:#0d1117;color:#e6edf3;font-family:sans-serif;padding:40px;max-width:540px;margin:auto">
<h3 style="color:#f85149">Connection failed — {broker}</h3>
<pre style="background:#161b22;border:1px solid #30363d;border-radius:8px;
            padding:16px;font-size:.8rem;white-space:pre-wrap">{message}</pre>
<p style="color:#8b949e">The login link is single-use and expires quickly.<br>
Please <a href="/brokers/{broker}/connect" style="color:#58a6ff">try again</a> or
<a href="/brokers" style="color:#58a6ff">go back to brokers</a>.</p>
</body></html>""", status_code=400)
