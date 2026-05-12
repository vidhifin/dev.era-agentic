"""
Zerodha Kite Connect adapter.

OAuth flow (Type A — proper redirect):
  1. build_oauth_url(state)
       → https://kite.zerodha.com/connect/login?api_key=...&v=3
       Note: Kite doesn't use a custom `state` param in their login URL,
             so we pass it via the redirect_uri query param as ?era_state=...
  2. Kite redirects to: /brokers/zerodha/callback?request_token=X&status=success
  3. exchange_token({"request_token": X})
       → kite.generate_session(request_token, api_secret) → access_token

Env vars required (in era-server/.env):
    KITE_API_KEY     — from https://developers.kite.trade
    KITE_API_SECRET  — from the same app

Token expiry: Kite tokens expire at 07:30 IST the next calendar day.
"""

import os
from datetime import datetime, timedelta
from typing import Optional

from .base import BrokerAdapter


class ZerodhaAdapter(BrokerAdapter):

    @property
    def slug(self) -> str:
        return "zerodha"

    @property
    def display_name(self) -> str:
        return "Zerodha Kite"

    @property
    def logo_emoji(self) -> str:
        return "🟣"

    # ── OAuth ─────────────────────────────────────────────────────────────────

    def build_oauth_url(self, state: str) -> str:
        api_key = os.getenv("KITE_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError("KITE_API_KEY not set in era-server/.env")
        # Kite doesn't support a `state` param natively; we embed it in the
        # redirect_params using the callback URL. Since ERA's redirect URL is
        # fixed in the Kite app settings, we store state in the oauth_states
        # table and validate on callback arrival — no round-trip needed.
        return f"https://kite.zerodha.com/connect/login?api_key={api_key}&v=3"

    def exchange_token(self, callback_params: dict) -> dict:
        """
        callback_params expected:
            request_token: str   — from Kite callback URL
            status:        str   — must be "success"
        """
        status = callback_params.get("status", "")
        request_token = callback_params.get("request_token", "").strip()

        if status != "success" or not request_token:
            raise ValueError(
                f"Zerodha callback error — status={status!r}, "
                f"request_token present: {bool(request_token)}"
            )

        api_key    = os.getenv("KITE_API_KEY",    "").strip()
        api_secret = os.getenv("KITE_API_SECRET", "").strip()
        if not api_key or not api_secret:
            raise RuntimeError("KITE_API_KEY or KITE_API_SECRET missing in .env")

        try:
            from kiteconnect import KiteConnect
            kite = KiteConnect(api_key=api_key)
            session = kite.generate_session(request_token, api_secret=api_secret)
        except Exception as e:
            raise ValueError(f"Kite session exchange failed: {e}") from e

        access_token = session.get("access_token", "")
        if not access_token:
            raise ValueError("Kite returned no access_token in session data")

        expiry = self._next_expiry_utc()

        return {
            "access_token": access_token,
            "token_expiry": expiry,
            "meta": {
                "user_name":  session.get("user_name", ""),
                "user_id":    session.get("user_id", ""),
                "email":      session.get("email", ""),
                "broker":     "zerodha",
            },
        }

    # ── Portfolio ─────────────────────────────────────────────────────────────

    def get_profile(self, access_token: str) -> dict:
        kite = self._kite(access_token)
        try:
            p = kite.profile()
            return {
                "user_id":    p.get("user_id", ""),
                "user_name":  p.get("user_name", ""),
                "email":      p.get("email", ""),
                "broker":     "zerodha",
            }
        except Exception as e:
            raise ValueError(f"Zerodha profile fetch failed: {e}") from e

    def get_holdings(self, access_token: str) -> list[dict]:
        kite = self._kite(access_token)
        try:
            raw = kite.holdings()
        except Exception as e:
            raise ValueError(f"Zerodha holdings fetch failed: {e}") from e

        result = []
        for h in raw:
            qty = h.get("quantity", 0)
            if qty == 0:
                continue
            avg  = h.get("average_price", 0) or 0
            last = h.get("last_price", 0) or 0
            pnl  = (last - avg) * qty
            pnl_pct = ((last - avg) / avg * 100) if avg else 0
            result.append({
                "symbol":        h.get("tradingsymbol", ""),
                "company_name":  h.get("tradingsymbol", ""),   # Kite doesn't return full name
                "quantity":      qty,
                "avg_price":     round(avg, 2),
                "last_price":    round(last, 2),
                "pnl":           round(pnl, 2),
                "pnl_pct":       round(pnl_pct, 2),
                "day_change":    round(h.get("day_change", 0) or 0, 2),
                "day_change_pct":round(h.get("day_change_percentage", 0) or 0, 2),
                "isin":          h.get("isin", ""),
            })
        return result

    def get_positions(self, access_token: str) -> list[dict]:
        kite = self._kite(access_token)
        try:
            raw = kite.positions()
        except Exception as e:
            raise ValueError(f"Zerodha positions fetch failed: {e}") from e

        result = []
        for pos in raw.get("net", []):
            qty = pos.get("quantity", 0)
            if qty == 0:
                continue
            avg  = pos.get("average_price", 0) or 0
            last = pos.get("last_price", 0) or 0
            result.append({
                "symbol":    pos.get("tradingsymbol", ""),
                "product":   pos.get("product", ""),
                "quantity":  qty,
                "avg_price": round(avg, 2),
                "last_price":round(last, 2),
                "pnl":       round(pos.get("pnl", 0) or 0, 2),
            })
        return result

    # ── Internal ──────────────────────────────────────────────────────────────

    def _kite(self, access_token: str):
        from kiteconnect import KiteConnect
        api_key = os.getenv("KITE_API_KEY", "").strip()
        kite = KiteConnect(api_key=api_key)
        kite.set_access_token(access_token)
        return kite

    @staticmethod
    def _next_expiry_utc() -> datetime:
        """Kite tokens expire at 07:30 IST the next calendar day (in UTC: 02:00 UTC)."""
        try:
            import pytz
            ist = pytz.timezone("Asia/Kolkata")
            now_ist = datetime.now(ist)
            expiry_ist = (now_ist + timedelta(days=1)).replace(
                hour=7, minute=30, second=0, microsecond=0
            )
            from datetime import timezone
            return expiry_ist.astimezone(timezone.utc).replace(tzinfo=None)
        except ImportError:
            # pytz not available — approximate
            return datetime.utcnow() + timedelta(hours=20)
