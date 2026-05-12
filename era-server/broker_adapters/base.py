"""
Abstract BrokerAdapter — the common interface every broker adapter must implement.

ERA's portfolio logic (db_routes.py, portfolio_agent.py, etc.) should call
adapter methods only — never touch broker-specific SDKs directly.

Exchange token flow:
  1.  build_oauth_url(state)  → redirect user to broker login page
  2.  exchange_token(params)  → after callback, exchange code → access_token
  3.  Store result via broker_auth.save_connection()
  4.  Use get_holdings(access_token) etc. on subsequent calls

Token lifecycle:
  - token_expiry()  → when this access_token expires (UTC datetime)
  - refresh_token() → if the broker supports refresh tokens (optional)
  - ERA uses lazy re-auth: check expiry on each call, prompt user if expired
"""

import os
from abc import ABC, abstractmethod
from datetime import datetime
from typing import Optional


class BrokerAdapter(ABC):
    """
    Base class for all broker integrations.
    Each adapter is stateless — pass access_token on every call.
    """

    # ── Metadata ──────────────────────────────────────────────────────────────

    @property
    @abstractmethod
    def slug(self) -> str:
        """Short lowercase identifier: 'zerodha', 'icicibreeze', 'hdfcsky', 'angelone'."""

    @property
    @abstractmethod
    def display_name(self) -> str:
        """Human-readable name: 'Zerodha Kite', 'ICICI Breeze', etc."""

    @property
    @abstractmethod
    def logo_emoji(self) -> str:
        """Single emoji for quick UI identification."""

    # ── OAuth helpers ─────────────────────────────────────────────────────────

    @abstractmethod
    def build_oauth_url(self, state: str) -> str:
        """
        Return the full broker login URL to redirect the user to.
        `state` is a CSRF token that must be round-tripped back to the callback.
        """

    @abstractmethod
    def exchange_token(self, callback_params: dict) -> dict:
        """
        Given the query params from the OAuth callback, exchange for an access_token.

        Returns:
            {
                "access_token": str,
                "token_expiry": datetime | None,   # UTC
                "meta": dict,                       # user_name, user_id, etc.
            }

        Raises ValueError on failure (bad token, revoked, etc.).
        """

    # ── Portfolio data (per-call, stateless) ──────────────────────────────────

    @abstractmethod
    def get_profile(self, access_token: str) -> dict:
        """
        Return basic user profile.
        Expected keys: user_id, user_name, email, broker (slug)
        """

    @abstractmethod
    def get_holdings(self, access_token: str) -> list[dict]:
        """
        Return equity holdings.
        Each dict: { symbol, company_name, quantity, avg_price, last_price,
                     pnl, pnl_pct, day_change, day_change_pct }
        """

    @abstractmethod
    def get_positions(self, access_token: str) -> list[dict]:
        """
        Return intraday / F&O positions.
        Each dict: { symbol, product, quantity, avg_price, last_price, pnl }
        """

    # ── Token lifecycle ───────────────────────────────────────────────────────

    def token_expiry(self) -> Optional[datetime]:
        """
        Return the expected token expiry time in UTC (best-effort).
        Return None if the broker doesn't publish expiry.
        Subclasses can override with broker-specific logic.
        """
        return None

    def refresh_token(self, access_token: str, refresh_token_val: str) -> dict:
        """
        Attempt a token refresh (only brokers that support it).
        Returns same shape as exchange_token().
        Default: raise NotImplementedError (re-auth required).
        """
        raise NotImplementedError(
            f"{self.display_name} does not support token refresh. User must re-authenticate."
        )

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _api_key(self) -> str:
        """Read this broker's API key from .env (convenience method)."""
        key = os.getenv(f"{self.slug.upper()}_API_KEY", "").strip()
        if not key:
            raise RuntimeError(
                f"{self.slug.upper()}_API_KEY not set in era-server/.env"
            )
        return key

    def _api_secret(self) -> str:
        """Read this broker's API secret from .env (convenience method)."""
        secret = os.getenv(f"{self.slug.upper()}_API_SECRET", "").strip()
        if not secret:
            raise RuntimeError(
                f"{self.slug.upper()}_API_SECRET not set in era-server/.env"
            )
        return secret
