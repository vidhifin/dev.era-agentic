"""
Angel One SmartAPI adapter (Publisher login — Type A OAuth).

OAuth flow (Type A — redirect):
  1. build_oauth_url(state)
       → https://smartapi.angelbroking.com/publisher-login?api_key={api_key}&state={state}
       Angel One redirects to the registered redirect URL with ?auth_token=...&refresh_token=...
  2. exchange_token({"auth_token": X, "refresh_token": Y})
       → auth_token IS the access_token; no further exchange needed.
       (This is Angel One's publisher login shortcut — tokens arrive directly in callback.)

Env vars required (in era-server/.env):
    ANGELONE_API_KEY     — from https://smartapi.angelbroking.com/publisher
    ANGELONE_API_SECRET  — from the same app (used for checksum verification)

Library: smartapi-python (optional — used for portfolio calls)
         pip install smartapi-python --break-system-packages
Docs: https://smartapi.angelbroking.com/docs

Token expiry: Angel One auth_tokens typically expire in 24h.
Refresh tokens last 30 days and can generate new auth_tokens.
"""

import os
import requests
from datetime import datetime, timedelta

from .base import BrokerAdapter

_AO_BASE = "https://apiconnect.angelbroking.com"


class AngelOneAdapter(BrokerAdapter):

    @property
    def slug(self) -> str:
        return "angelone"

    @property
    def display_name(self) -> str:
        return "Angel One SmartAPI"

    @property
    def logo_emoji(self) -> str:
        return "🟠"

    # ── OAuth ─────────────────────────────────────────────────────────────────

    def build_oauth_url(self, state: str) -> str:
        api_key = os.getenv("ANGELONE_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError("ANGELONE_API_KEY not set in era-server/.env")
        return (
            f"https://smartapi.angelbroking.com/publisher-login"
            f"?api_key={api_key}&state={state}"
        )

    def exchange_token(self, callback_params: dict) -> dict:
        """
        Angel One publisher login returns tokens directly in the callback URL.

        callback_params expected:
            auth_token:     str  — the access token (valid ~24h)
            refresh_token:  str  — used to get new auth_token (valid ~30 days)
            feed_token:     str  — for WebSocket streaming (optional)
            state:          str  — CSRF token (validated by route layer)
        """
        auth_token    = callback_params.get("auth_token", "").strip()
        refresh_token = callback_params.get("refresh_token", "").strip()
        feed_token    = callback_params.get("feed_token", "").strip()

        if not auth_token:
            raise ValueError(
                "Angel One callback missing 'auth_token' param. "
                f"Got params: {list(callback_params.keys())}"
            )

        # Fetch user profile to get name/client_id
        user_name = ""
        client_code = ""
        try:
            profile = self.get_profile(auth_token)
            user_name  = profile.get("user_name", "")
            client_code = profile.get("user_id", "")
        except Exception:
            pass   # non-fatal — meta is supplementary

        return {
            "access_token": auth_token,
            "token_expiry": datetime.utcnow() + timedelta(hours=24),
            "meta": {
                "broker":        "angelone",
                "refresh_token": refresh_token,
                "feed_token":    feed_token,
                "client_code":   client_code,
                "user_name":     user_name,
            },
        }

    def refresh_token(self, access_token: str, refresh_token_val: str) -> dict:
        """Exchange an Angel One refresh_token for a new auth_token."""
        api_key = os.getenv("ANGELONE_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError("ANGELONE_API_KEY not set in .env")

        try:
            resp = requests.post(
                f"{_AO_BASE}/rest/auth/angelbroking/jwt/v1/generateTokens",
                json={"refreshToken": refresh_token_val},
                headers={
                    "X-ClientLocalIP":    "127.0.0.1",
                    "X-ClientPublicIP":   "127.0.0.1",
                    "X-MACAddress":       "00:00:00:00:00:00",
                    "X-PrivateKey":       api_key,
                    "Content-Type":       "application/json",
                    "Accept":             "application/json",
                },
                timeout=15,
            )
            resp.raise_for_status()
            data = resp.json().get("data", {})
        except Exception as e:
            raise ValueError(f"Angel One token refresh failed: {e}") from e

        new_auth_token    = data.get("jwtToken", "")
        new_refresh_token = data.get("refreshToken", refresh_token_val)
        if not new_auth_token:
            raise ValueError(f"Angel One refresh returned no jwtToken. Response: {data}")

        return {
            "access_token": new_auth_token,
            "token_expiry": datetime.utcnow() + timedelta(hours=24),
            "meta": {
                "broker":        "angelone",
                "refresh_token": new_refresh_token,
                "feed_token":    data.get("feedToken", ""),
            },
        }

    # ── Portfolio ─────────────────────────────────────────────────────────────

    def get_profile(self, access_token: str) -> dict:
        try:
            resp = requests.get(
                f"{_AO_BASE}/rest/secure/angelbroking/user/v1/getProfile",
                headers=self._auth_headers(access_token),
                timeout=10,
            )
            resp.raise_for_status()
            data = resp.json().get("data", {})
        except Exception as e:
            raise ValueError(f"Angel One profile fetch failed: {e}") from e
        return {
            "user_id":   data.get("clientcode", ""),
            "user_name": data.get("name", ""),
            "email":     data.get("email", ""),
            "broker":    "angelone",
        }

    def get_holdings(self, access_token: str) -> list[dict]:
        try:
            resp = requests.get(
                f"{_AO_BASE}/rest/secure/angelbroking/portfolio/v1/getHolding",
                headers=self._auth_headers(access_token),
                timeout=10,
            )
            resp.raise_for_status()
            raw = resp.json().get("data", [])
        except Exception as e:
            raise ValueError(f"Angel One holdings fetch failed: {e}") from e

        result = []
        for h in (raw or []):
            qty  = float(h.get("quantity", 0) or 0)
            if qty == 0:
                continue
            avg  = float(h.get("averageprice", 0) or 0)
            last = float(h.get("ltp", 0) or 0)
            pnl  = (last - avg) * qty
            pnl_pct = ((last - avg) / avg * 100) if avg else 0
            result.append({
                "symbol":        h.get("tradingsymbol", ""),
                "company_name":  h.get("tradingsymbol", ""),
                "quantity":      qty,
                "avg_price":     round(avg, 2),
                "last_price":    round(last, 2),
                "pnl":           round(pnl, 2),
                "pnl_pct":       round(pnl_pct, 2),
                "day_change":    0.0,
                "day_change_pct":0.0,
                "isin":          h.get("isin", ""),
            })
        return result

    def get_positions(self, access_token: str) -> list[dict]:
        try:
            resp = requests.post(
                f"{_AO_BASE}/rest/secure/angelbroking/order/v1/getPosition",
                json={},
                headers=self._auth_headers(access_token),
                timeout=10,
            )
            resp.raise_for_status()
            raw = resp.json().get("data", [])
        except Exception as e:
            raise ValueError(f"Angel One positions fetch failed: {e}") from e

        result = []
        for p in (raw or []):
            qty = float(p.get("netqty", 0) or 0)
            if qty == 0:
                continue
            avg  = float(p.get("netprice", 0) or 0)
            last = float(p.get("ltp", 0) or 0)
            result.append({
                "symbol":    p.get("tradingsymbol", ""),
                "product":   p.get("producttype", ""),
                "quantity":  qty,
                "avg_price": round(avg, 2),
                "last_price":round(last, 2),
                "pnl":       round(float(p.get("pnl", 0) or 0), 2),
            })
        return result

    # ── Internal ──────────────────────────────────────────────────────────────

    def _auth_headers(self, access_token: str) -> dict:
        api_key = os.getenv("ANGELONE_API_KEY", "").strip()
        return {
            "Authorization":   f"Bearer {access_token}",
            "X-PrivateKey":    api_key,
            "X-ClientLocalIP": "127.0.0.1",
            "X-ClientPublicIP":"127.0.0.1",
            "X-MACAddress":    "00:00:00:00:00:00",
            "Content-Type":    "application/json",
            "Accept":          "application/json",
        }
