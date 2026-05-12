"""
HDFC Securities SKY API adapter.

OAuth flow (Type A — redirect):
  1. build_oauth_url(state)
       → https://developer.hdfcsec.com/login?apiKey={consumer_key}&state={state}
       HDFC redirects to the registered redirect URL with ?auth_code=...
  2. exchange_token({"auth_code": X})
       → POST to HDFC token endpoint → access_token + refresh_token

Env vars required (in era-server/.env):
    HDFCSKY_API_KEY     — consumer_key from https://developer.hdfcsec.com/
    HDFCSKY_API_SECRET  — consumer_secret from the same app

HDFC SKY API docs: https://developer.hdfcsec.com/
Token expiry: HDFC access tokens expire in 24h; refresh tokens last 90 days.

Note: HDFC InvestRight API is still evolving (as of early 2026). If you hit
404 on the token endpoint, check their latest developer docs for the correct
URL — they occasionally update their endpoint paths.
"""

import os
import requests
from datetime import datetime, timedelta

from .base import BrokerAdapter

# Base URL — update if HDFC changes their API domain
_HDFC_BASE = "https://developer.hdfcsec.com"


class HDFCAdapter(BrokerAdapter):

    @property
    def slug(self) -> str:
        return "hdfcsky"

    @property
    def display_name(self) -> str:
        return "HDFC Securities SKY"

    @property
    def logo_emoji(self) -> str:
        return "🔴"

    # ── OAuth ─────────────────────────────────────────────────────────────────

    def build_oauth_url(self, state: str) -> str:
        consumer_key = os.getenv("HDFCSKY_API_KEY", "").strip()
        if not consumer_key:
            raise RuntimeError("HDFCSKY_API_KEY not set in era-server/.env")
        return f"{_HDFC_BASE}/login?apiKey={consumer_key}&state={state}"

    def exchange_token(self, callback_params: dict) -> dict:
        """
        callback_params expected:
            auth_code: str   — from HDFC callback (?auth_code=...)
            state:     str   — CSRF token (already validated by route layer)
        """
        auth_code = callback_params.get("auth_code", "").strip()
        if not auth_code:
            raise ValueError("HDFC callback missing 'auth_code' param")

        consumer_key    = os.getenv("HDFCSKY_API_KEY",    "").strip()
        consumer_secret = os.getenv("HDFCSKY_API_SECRET", "").strip()
        if not consumer_key or not consumer_secret:
            raise RuntimeError("HDFCSKY_API_KEY or HDFCSKY_API_SECRET missing in .env")

        try:
            resp = requests.post(
                f"{_HDFC_BASE}/oauth/token",
                json={
                    "grant_type":    "authorization_code",
                    "code":          auth_code,
                    "client_id":     consumer_key,
                    "client_secret": consumer_secret,
                },
                timeout=15,
            )
            resp.raise_for_status()
            data = resp.json()
        except Exception as e:
            raise ValueError(f"HDFC token exchange failed: {e}") from e

        access_token  = data.get("access_token", "")
        refresh_token = data.get("refresh_token", "")
        if not access_token:
            raise ValueError(f"HDFC returned no access_token. Response: {data}")

        return {
            "access_token":  access_token,
            "token_expiry":  datetime.utcnow() + timedelta(hours=24),
            "meta": {
                "broker":        "hdfcsky",
                "refresh_token": refresh_token,    # stored in meta for later refresh
                "client_id":     data.get("client_id", ""),
            },
        }

    def refresh_token(self, access_token: str, refresh_token_val: str) -> dict:
        """HDFC supports refresh tokens (90-day TTL)."""
        consumer_key    = os.getenv("HDFCSKY_API_KEY",    "").strip()
        consumer_secret = os.getenv("HDFCSKY_API_SECRET", "").strip()

        try:
            resp = requests.post(
                f"{_HDFC_BASE}/oauth/token",
                json={
                    "grant_type":    "refresh_token",
                    "refresh_token": refresh_token_val,
                    "client_id":     consumer_key,
                    "client_secret": consumer_secret,
                },
                timeout=15,
            )
            resp.raise_for_status()
            data = resp.json()
        except Exception as e:
            raise ValueError(f"HDFC token refresh failed: {e}") from e

        new_token = data.get("access_token", "")
        if not new_token:
            raise ValueError("HDFC refresh returned no access_token")

        return {
            "access_token": new_token,
            "token_expiry": datetime.utcnow() + timedelta(hours=24),
            "meta": {
                "broker":        "hdfcsky",
                "refresh_token": data.get("refresh_token", refresh_token_val),
            },
        }

    # ── Portfolio ─────────────────────────────────────────────────────────────

    def get_profile(self, access_token: str) -> dict:
        try:
            resp = requests.get(
                f"{_HDFC_BASE}/api/v1/user/profile",
                headers=self._auth_headers(access_token),
                timeout=10,
            )
            resp.raise_for_status()
            data = resp.json().get("data", {})
        except Exception as e:
            raise ValueError(f"HDFC profile fetch failed: {e}") from e
        return {
            "user_id":   data.get("clientId", ""),
            "user_name": data.get("clientName", ""),
            "email":     data.get("email", ""),
            "broker":    "hdfcsky",
        }

    def get_holdings(self, access_token: str) -> list[dict]:
        try:
            resp = requests.get(
                f"{_HDFC_BASE}/api/v1/portfolio/holdings",
                headers=self._auth_headers(access_token),
                timeout=10,
            )
            resp.raise_for_status()
            raw = resp.json().get("data", [])
        except Exception as e:
            raise ValueError(f"HDFC holdings fetch failed: {e}") from e

        result = []
        for h in (raw or []):
            qty  = float(h.get("quantity", 0) or 0)
            if qty == 0:
                continue
            avg  = float(h.get("averagePrice", 0) or 0)
            last = float(h.get("lastTradedPrice", 0) or 0)
            pnl  = (last - avg) * qty
            pnl_pct = ((last - avg) / avg * 100) if avg else 0
            result.append({
                "symbol":        h.get("symbol", ""),
                "company_name":  h.get("companyName", h.get("symbol", "")),
                "quantity":      qty,
                "avg_price":     round(avg, 2),
                "last_price":    round(last, 2),
                "pnl":           round(pnl, 2),
                "pnl_pct":       round(pnl_pct, 2),
                "day_change":    round(float(h.get("dayChange", 0) or 0), 2),
                "day_change_pct":round(float(h.get("dayChangePct", 0) or 0), 2),
                "isin":          h.get("isin", ""),
            })
        return result

    def get_positions(self, access_token: str) -> list[dict]:
        try:
            resp = requests.get(
                f"{_HDFC_BASE}/api/v1/portfolio/positions",
                headers=self._auth_headers(access_token),
                timeout=10,
            )
            resp.raise_for_status()
            raw = resp.json().get("data", [])
        except Exception as e:
            raise ValueError(f"HDFC positions fetch failed: {e}") from e

        result = []
        for p in (raw or []):
            qty = float(p.get("netQuantity", 0) or 0)
            if qty == 0:
                continue
            avg  = float(p.get("averagePrice", 0) or 0)
            last = float(p.get("lastTradedPrice", 0) or 0)
            result.append({
                "symbol":    p.get("symbol", ""),
                "product":   p.get("productType", ""),
                "quantity":  qty,
                "avg_price": round(avg, 2),
                "last_price":round(last, 2),
                "pnl":       round((last - avg) * qty, 2),
            })
        return result

    # ── Internal ──────────────────────────────────────────────────────────────

    def _auth_headers(self, access_token: str) -> dict:
        return {
            "Authorization": f"Bearer {access_token}",
            "Content-Type":  "application/json",
        }
