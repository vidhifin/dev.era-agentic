"""
Zerodha data source — fetches live portfolio holdings from Kite Connect.
ERA server acts as a local proxy; holdings are fetched fresh each call.
"""

import os
import tempfile
import requests
from typing import Optional


KITE_BASE = "https://api.kite.trade"

# Path to the era-server .env — updated when OAuth writes a new access token
_ERA_SERVER_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_ENV_PATH = os.path.join(_ERA_SERVER_DIR, ".env")


# ── Env helpers ───────────────────────────────────────────────────────────────
def _load_env(force: bool = False) -> None:
    """
    Load key=value pairs from era-server/.env into os.environ.
    KITE_ACCESS_TOKEN is always refreshed (it expires daily at 6 AM).
    """
    if not os.path.exists(_ENV_PATH):
        return
    always_refresh = {"KITE_ACCESS_TOKEN"}
    with open(_ENV_PATH) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key and (force or key not in os.environ or key in always_refresh):
                os.environ[key] = val


def _update_env_key(key: str, value: str) -> None:
    """
    Atomically write key=value into era-server/.env and update os.environ.
    Uses temp-file + rename to avoid corruption on crash.
    """
    lines = []
    found = False
    if os.path.exists(_ENV_PATH):
        with open(_ENV_PATH) as f:
            lines = f.readlines()
        for i, line in enumerate(lines):
            if line.strip().startswith(f"{key}="):
                lines[i] = f"{key}={value}\n"
                found = True
                break
    if not found:
        lines.append(f"{key}={value}\n")

    dir_ = os.path.dirname(_ENV_PATH) or "."
    fd, tmp_path = tempfile.mkstemp(dir=dir_, prefix=".env.tmp.")
    try:
        with os.fdopen(fd, "w") as f:
            f.writelines(lines)
        os.replace(tmp_path, _ENV_PATH)
    except Exception:
        try:
            os.unlink(tmp_path)
        except Exception:
            pass
        raise

    os.environ[key] = value


# ── Request helpers ───────────────────────────────────────────────────────────
def _kite_headers() -> dict:
    """Always reads fresh from env — never caches stale token."""
    _load_env()
    key   = os.environ.get("KITE_API_KEY",      "").strip()
    token = os.environ.get("KITE_ACCESS_TOKEN", "").strip()
    return {
        "Authorization":  f"token {key}:{token}",
        "X-Kite-Version": "3",
    }


# ── Public API ────────────────────────────────────────────────────────────────
def has_credentials() -> bool:
    """
    Check if Zerodha credentials are available without printing warnings.
    Returns True if both API_KEY and ACCESS_TOKEN are set, False otherwise.
    """
    _load_env()
    api_key = os.environ.get("KITE_API_KEY",      "").strip() or os.environ.get("ZERODHA_API_KEY", "").strip()
    token   = os.environ.get("KITE_ACCESS_TOKEN", "").strip() or os.environ.get("ZERODHA_ACCESS_TOKEN", "").strip()
    return bool(api_key and token)


def get_status() -> dict:
    """
    Verify Zerodha connection by calling Kite /user/profile.
    Returns {"connected": True, "user_name": "..."} or
            {"connected": False, "reason": "..."}
    """
    _load_env()
    api_key = os.environ.get("KITE_API_KEY",      "").strip()
    token   = os.environ.get("KITE_ACCESS_TOKEN", "").strip()

    if not api_key:
        return {"connected": False, "reason": "no_api_key"}
    if not token:
        return {"connected": False, "reason": "no_token"}

    try:
        r = requests.get(
            f"{KITE_BASE}/user/profile",
            headers=_kite_headers(),
            timeout=5,
        )
        if r.status_code == 200:
            data = r.json().get("data", {})
            return {
                "connected": True,
                "user_name": data.get("user_name", ""),
                "user_id":   data.get("user_id", ""),
                "email":     data.get("email", ""),
            }
        return {"connected": False, "reason": "token_expired"}
    except Exception as e:
        return {"connected": False, "reason": str(e)}


def get_holdings(access_token: Optional[str] = None) -> list:
    """
    Fetches holdings from Zerodha Kite API.
    Returns list of holding dicts, or empty list on failure.
    Silently returns empty list if credentials are not configured.
    """
    _load_env()
    token   = access_token or os.getenv("KITE_ACCESS_TOKEN") or os.getenv("ZERODHA_ACCESS_TOKEN")
    api_key = os.getenv("KITE_API_KEY") or os.getenv("ZERODHA_API_KEY")

    if not token or not api_key:
        # Silently return empty list when credentials not configured
        return []

    try:
        resp = requests.get(
            f"{KITE_BASE}/portfolio/holdings",
            headers={
                "X-Kite-Version": "3",
                "Authorization": f"token {api_key}:{token}",
            },
            timeout=5,
        )
        resp.raise_for_status()
        data = resp.json()
        return data.get("data", [])
    except Exception as e:
        print(f"[Zerodha] Holdings fetch error: {e}")
        return []


def get_holding_for_ticker(ticker: str, access_token: Optional[str] = None) -> Optional[dict]:
    """
    Returns the holding dict for a specific ticker, or None if not held.
    Matches on tradingsymbol (e.g. 'ICICIBANK').
    """
    holdings = get_holdings(access_token)
    for h in holdings:
        if h.get("tradingsymbol", "").upper() == ticker.upper():
            qty        = h.get("quantity", 0)
            avg_price  = h.get("average_price", 0)
            last_price = h.get("last_price", 0)
            pnl        = h.get("pnl", 0)
            invested   = qty * avg_price
            pnl_pct    = round((pnl / invested) * 100, 2) if invested else 0
            day_change = h.get("day_change_percentage", 0)
            return {
                "ticker":        ticker,
                "qty":           qty,
                "avg_price":     round(avg_price, 2),
                "current_price": round(last_price, 2),
                "invested":      round(invested, 2),
                "pnl":           round(pnl, 2),
                "pnl_pct":       pnl_pct,
                "day_change_pct": round(day_change, 2),
            }
    return None
