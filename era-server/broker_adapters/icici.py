"""
ICICI Direct Breeze Connect adapter.

OAuth flow (Type A — redirect):
  1. build_oauth_url(state)
       → https://api.icicidirect.com/apiuser/login?api_key={api_key}
       ICICI redirects to the registered redirect URL with ?apisession=...
  2. exchange_token({"apisession": X})
       → breeze.generate_session(api_session=X) → session_token
       The session_token IS the access_token.

Env vars required (in era-server/.env):
    ICICIBREEZE_API_KEY     — from https://api.icicidirect.com/
    ICICIBREEZE_API_SECRET  — from the same app

Library: breeze-connect  (pip install breeze-connect --break-system-packages)
Docs: https://github.com/Idirect-Tech/Breeze-Python-SDK

Token expiry: Breeze sessions typically last until end of trading day (no hard
published expiry). ERA stores 24h as a safe upper bound.
"""

import os
from datetime import datetime, timedelta

from .base import BrokerAdapter


class ICICIAdapter(BrokerAdapter):

    @property
    def slug(self) -> str:
        return "icicibreeze"

    @property
    def display_name(self) -> str:
        return "ICICI Direct Breeze"

    @property
    def logo_emoji(self) -> str:
        return "🔵"

    # ── OAuth ─────────────────────────────────────────────────────────────────

    def build_oauth_url(self, state: str) -> str:
        api_key = os.getenv("ICICIBREEZE_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError("ICICIBREEZE_API_KEY not set in era-server/.env")
        # ICICI doesn't pass state back — ERA validates via oauth_states table timing
        return f"https://api.icicidirect.com/apiuser/login?api_key={api_key}"

    def exchange_token(self, callback_params: dict) -> dict:
        """
        callback_params expected:
            apisession: str  — from ICICI callback URL (?apisession=...)
        """
        api_session = callback_params.get("apisession", "").strip()
        if not api_session:
            raise ValueError("ICICI callback missing 'apisession' param")

        api_key    = os.getenv("ICICIBREEZE_API_KEY",    "").strip()
        api_secret = os.getenv("ICICIBREEZE_API_SECRET", "").strip()
        if not api_key or not api_secret:
            raise RuntimeError("ICICIBREEZE_API_KEY or ICICIBREEZE_API_SECRET missing in .env")

        try:
            from breeze_connect import BreezeConnect
            breeze = BreezeConnect(api_key=api_key)
            resp = breeze.generate_session(api_session=api_session, api_secret=api_secret)
        except ImportError:
            raise RuntimeError(
                "breeze-connect not installed. "
                "Run: pip install breeze-connect --break-system-packages"
            )
        except Exception as e:
            raise ValueError(f"ICICI session exchange failed: {e}") from e

        # Breeze returns {"Success": {"session_token": "..."}, "Status": 200}
        success = resp.get("Success", {}) if isinstance(resp, dict) else {}
        session_token = success.get("session_token", "")
        if not session_token:
            raise ValueError(f"ICICI returned no session_token. Response: {resp}")

        return {
            "access_token": session_token,
            "token_expiry": datetime.utcnow() + timedelta(hours=24),
            "meta": {
                "broker":      "icicibreeze",
                "customer_id": success.get("customer_id", ""),
            },
        }

    # ── Portfolio ─────────────────────────────────────────────────────────────

    def get_profile(self, access_token: str) -> dict:
        breeze = self._breeze(access_token)
        try:
            resp = breeze.get_customer_details()
            data = resp.get("Success", {}) if isinstance(resp, dict) else {}
        except Exception as e:
            raise ValueError(f"ICICI profile fetch failed: {e}") from e
        return {
            "user_id":   data.get("customer_id", ""),
            "user_name": data.get("customer_id", ""),   # Breeze doesn't return name
            "email":     "",
            "broker":    "icicibreeze",
        }

    def get_holdings(self, access_token: str) -> list[dict]:
        breeze = self._breeze(access_token)
        try:
            resp = breeze.get_portfolio_holdings()
            raw = resp.get("Success", []) if isinstance(resp, dict) else []
        except Exception as e:
            raise ValueError(f"ICICI holdings fetch failed: {e}") from e

        result = []
        for h in (raw or []):
            qty  = float(h.get("quantity", 0) or 0)
            if qty == 0:
                continue
            avg  = float(h.get("average_cost", 0) or 0)
            last = float(h.get("last_traded_price", 0) or 0)
            pnl  = (last - avg) * qty
            pnl_pct = ((last - avg) / avg * 100) if avg else 0
            result.append({
                "symbol":        h.get("stock_code", ""),
                "company_name":  h.get("stock_code", ""),
                "quantity":      qty,
                "avg_price":     round(avg, 2),
                "last_price":    round(last, 2),
                "pnl":           round(pnl, 2),
                "pnl_pct":       round(pnl_pct, 2),
                "day_change":    0.0,
                "day_change_pct":0.0,
                "isin":          h.get("isin_code", ""),
            })
        return result

    def get_positions(self, access_token: str) -> list[dict]:
        breeze = self._breeze(access_token)
        try:
            resp = breeze.get_portfolio_positions()
            raw = resp.get("Success", []) if isinstance(resp, dict) else []
        except Exception as e:
            raise ValueError(f"ICICI positions fetch failed: {e}") from e

        result = []
        for p in (raw or []):
            qty = float(p.get("quantity", 0) or 0)
            if qty == 0:
                continue
            avg  = float(p.get("average_cost", 0) or 0)
            last = float(p.get("last_traded_price", 0) or 0)
            result.append({
                "symbol":    p.get("stock_code", ""),
                "product":   p.get("segment_type", ""),
                "quantity":  qty,
                "avg_price": round(avg, 2),
                "last_price":round(last, 2),
                "pnl":       round((last - avg) * qty, 2),
            })
        return result

    # ── Internal ──────────────────────────────────────────────────────────────

    def _breeze(self, access_token: str):
        try:
            from breeze_connect import BreezeConnect
        except ImportError:
            raise RuntimeError("breeze-connect not installed.")
        api_key = os.getenv("ICICIBREEZE_API_KEY", "").strip()
        breeze = BreezeConnect(api_key=api_key)
        breeze.generate_session(api_session="", api_secret="")   # init with blank
        breeze.session_token = access_token
        return breeze
