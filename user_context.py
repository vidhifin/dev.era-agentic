"""
user_context.py — Per-stock investment context for hyper-personalised ERA chat.

Stores structured investment facts the user reveals through conversation:
  • buy_price, quantity, buy_date, thesis, time_horizon, vs_peers_reason

Also tracks search/view history so the morning brief can be personalised
even when no Zerodha portfolio is connected.

DB: era_user.duckdb  (same file as era_profile.py — just new tables)
"""

import os
import sys
import re
from datetime import datetime, timedelta

# This module lives at the repo root; the `db` package lives in era-server/.
# Make the import resolve regardless of the current working directory.
_ERA_SERVER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "era-server")
if os.path.isdir(_ERA_SERVER) and _ERA_SERVER not in sys.path:
    sys.path.insert(0, _ERA_SERVER)

from sqlalchemy import select, func
from sqlalchemy.dialects.postgresql import insert as pg_insert

from db.engine import SessionLocal
from db.models import UserStockContext, UserSearchHistory

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "era_user.db")

_STOCK_CONTEXT_COLS = [
    "ticker", "buy_price", "quantity", "buy_date", "thesis",
    "time_horizon", "vs_peers_reason", "holding_status", "notes", "updated_at",
]


class UserContext:
    def __init__(self, db_path: str = DB_PATH, user_id: str = "default"):
        self.db_path = db_path
        self.user_id = user_id

    def _conn(self):
        return SessionLocal()

    # ── Stock context CRUD ────────────────────────────────────────────────────

    def get_stock_context(self, ticker: str) -> dict:
        """Return known investment context for a ticker, or {}."""
        with SessionLocal() as s:
            row = s.get(UserStockContext, (self.user_id, ticker))
            if not row:
                return {}
            return {c: getattr(row, c) for c in _STOCK_CONTEXT_COLS}

    def save_stock_context(self, ticker: str, **kwargs):
        """Upsert investment context for a ticker. Only overwrites non-None fields."""
        existing = self.get_stock_context(ticker)
        merged = {**existing, **{k: v for k, v in kwargs.items() if v is not None}}
        merged["ticker"]     = ticker
        merged["updated_at"] = datetime.now().isoformat()
        with SessionLocal() as s:
            stmt = pg_insert(UserStockContext).values(
                user_id=self.user_id,
                ticker=ticker,
                buy_price=merged.get("buy_price"),
                quantity=merged.get("quantity"),
                buy_date=merged.get("buy_date"),
                thesis=merged.get("thesis"),
                time_horizon=merged.get("time_horizon"),
                vs_peers_reason=merged.get("vs_peers_reason"),
                holding_status=merged.get("holding_status", "unknown"),
                notes=merged.get("notes"),
                updated_at=merged["updated_at"],
            )
            stmt = stmt.on_conflict_do_update(
                index_elements=["user_id", "ticker"],
                set_={
                    "buy_price":       func.coalesce(stmt.excluded.buy_price,       UserStockContext.buy_price),
                    "quantity":        func.coalesce(stmt.excluded.quantity,        UserStockContext.quantity),
                    "buy_date":        func.coalesce(stmt.excluded.buy_date,        UserStockContext.buy_date),
                    "thesis":          func.coalesce(stmt.excluded.thesis,          UserStockContext.thesis),
                    "time_horizon":    func.coalesce(stmt.excluded.time_horizon,    UserStockContext.time_horizon),
                    "vs_peers_reason": func.coalesce(stmt.excluded.vs_peers_reason, UserStockContext.vs_peers_reason),
                    "holding_status":  func.coalesce(stmt.excluded.holding_status,  UserStockContext.holding_status),
                    "notes":           func.coalesce(stmt.excluded.notes,           UserStockContext.notes),
                    "updated_at":      stmt.excluded.updated_at,
                },
            )
            s.execute(stmt)
            s.commit()

    def get_all_contexts(self) -> list:
        """Return all saved stock contexts for this user (for morning brief / profile)."""
        with SessionLocal() as s:
            rows = s.execute(
                select(UserStockContext)
                .where(UserStockContext.user_id == self.user_id)
                .order_by(UserStockContext.updated_at.desc())
            ).scalars().all()
        return [{c: getattr(r, c) for c in _STOCK_CONTEXT_COLS} for r in rows]

    # ── Search history ────────────────────────────────────────────────────────

    def log_view(self, ticker: str):
        """Log a stock view event for personalisation tracking."""
        now = datetime.now()
        with SessionLocal() as s:
            s.add(UserSearchHistory(
                user_id=self.user_id,
                ticker=ticker,
                viewed_at=now.isoformat(),
                hour_of_day=now.hour,
                session_date=now.strftime("%Y-%m-%d"),
            ))
            s.commit()

    def get_top_searched(self, days: int = 7, limit: int = 10) -> list:
        """Return most-viewed tickers in the last N days — used as brief fallback."""
        cutoff = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
        with SessionLocal() as s:
            rows = s.execute(
                select(UserSearchHistory.ticker, func.count().label("views"))
                .where(
                    UserSearchHistory.user_id == self.user_id,
                    UserSearchHistory.session_date >= cutoff,
                )
                .group_by(UserSearchHistory.ticker)
                .order_by(func.count().desc())
                .limit(limit)
            ).all()
        return [{"ticker": r[0], "views": r[1]} for r in rows]

    def get_typical_visit_hour(self) -> int | None:
        """Return the most common hour the user visits ERA (for alert timing)."""
        with SessionLocal() as s:
            row = s.execute(
                select(UserSearchHistory.hour_of_day, func.count().label("c"))
                .where(UserSearchHistory.user_id == self.user_id)
                .group_by(UserSearchHistory.hour_of_day)
                .order_by(func.count().desc())
                .limit(1)
            ).first()
        return row[0] if row else None

    # ── Missing fields & probing ──────────────────────────────────────────────

    def get_missing_fields(self, ticker: str, holding_status: str = None) -> list:
        """
        Return a prioritised list of fields we still need for this ticker.
        Priority: holding_status → thesis → time_horizon → buy_price → quantity
        """
        ctx = self.get_stock_context(ticker)
        status = holding_status or ctx.get("holding_status", "unknown")
        missing = []

        if status == "unknown":
            missing.append("holding_status")
        if not ctx.get("thesis"):
            missing.append("thesis")
        if not ctx.get("time_horizon"):
            missing.append("time_horizon")
        if status == "holding" and not ctx.get("buy_price"):
            missing.append("buy_price")
        if status == "holding" and not ctx.get("quantity"):
            missing.append("quantity")

        return missing

    def get_next_probe_question(self, ticker: str, holding_status: str = None) -> str | None:
        """
        Return ONE natural probe question for the most important missing field.
        Returns None if we know enough about this stock already.
        """
        missing = self.get_missing_fields(ticker, holding_status)
        if not missing:
            return None

        field = missing[0]  # highest priority first

        questions = {
            "holding_status": (
                f"Quick one — do you hold {ticker}, or is it on your watchlist?"
            ),
            "thesis":  (
                f"What's the core idea behind {ticker} for you — "
                f"what made you interested in it over other options?"
            ),
            "time_horizon": (
                f"Are you thinking short-term trade, medium term (1-2 years), "
                f"or a long-term hold on {ticker}?"
            ),
            "buy_price": (
                f"Do you remember your average buy price for {ticker}? "
                f"Helps me frame the analysis in context of your entry."
            ),
            "quantity": (
                f"How many shares of {ticker} do you hold? "
                f"I'll size the analysis to your position."
            ),
        }
        return questions.get(field)

    # ── Extract facts from user messages ─────────────────────────────────────

    def extract_from_message(self, ticker: str, message: str) -> dict:
        """
        Parse investment facts from a user message and save them.
        No LLM needed — simple regex + keyword matching.
        Returns dict of what was extracted (empty if nothing found).
        """
        msg = message.lower()
        updates: dict = {}

        # ── Holding status ────────────────────────────────────────────────────
        if any(w in msg for w in ["i hold", "i own", "i bought", "holding", "i have", "i purchased", "have been holding"]):
            updates["holding_status"] = "holding"
        elif any(w in msg for w in ["watchlist", "watching", "looking to buy", "thinking of buying", "want to buy", "considering"]):
            updates["holding_status"] = "watchlist"
        elif any(w in msg for w in ["i sold", "exited", "booked profit", "no longer hold", "already sold"]):
            updates["holding_status"] = "exited"

        # ── Buy price ─────────────────────────────────────────────────────────
        price_patterns = [
            r'bought\s+at\s+[₹rs\.]*\s*([\d,]+(?:\.\d+)?)',
            r'(?:average|avg|cost)\s+(?:price|buy)?\s*(?:is|of|at|=)?\s*[₹rs\.]*\s*([\d,]+(?:\.\d+)?)',
            r'at\s+(?:a price of\s+)?[₹rs\.]*\s*([\d,]+(?:\.\d+)?)\s*(?:per\s+share|each)',
            r'[₹]\s*([\d,]+(?:\.\d+)?)',
        ]
        for pat in price_patterns:
            m = re.search(pat, msg)
            if m:
                try:
                    price = float(m.group(1).replace(",", ""))
                    if 1 < price < 1_000_000:
                        updates["buy_price"] = price
                        break
                except Exception:
                    pass

        # ── Quantity ──────────────────────────────────────────────────────────
        qty_patterns = [
            r'(\d[\d,]*)\s+shares?',
            r'(?:bought|hold|own|have)\s+(\d[\d,]*)',
            r'(\d[\d,]*)\s+(?:units?|qty)',
        ]
        for pat in qty_patterns:
            m = re.search(pat, msg)
            if m:
                try:
                    qty = int(m.group(1).replace(",", ""))
                    if 1 <= qty <= 10_000_000:
                        updates["quantity"] = qty
                        break
                except Exception:
                    pass

        # ── Time horizon ──────────────────────────────────────────────────────
        long_kw  = ["long term", "long-term", "3 year", "5 year", "10 year", "retirement", "decade", "very long"]
        med_kw   = ["medium term", "medium-term", "1-2 year", "1 to 2", "2 year", "18 month", "couple of year"]
        short_kw = ["short term", "short-term", "few month", "6 month", "trading", "swing", "quarterly"]

        if any(w in msg for w in long_kw):
            updates["time_horizon"] = "long (3+ years)"
        elif any(w in msg for w in med_kw):
            updates["time_horizon"] = "medium (1-3 years)"
        elif any(w in msg for w in short_kw):
            updates["time_horizon"] = "short (<1 year)"

        # ── Thesis (capture raw if they explain why) ──────────────────────────
        # Heuristic: if message is long enough and contains investment keywords,
        # treat it as a thesis statement for this ticker
        thesis_triggers = ["because", "thesis is", "reason is", "story is", "i like", "i believe",
                           "growth", "margin expansion", "turnaround", "undervalued", "moat",
                           "sector tailwind", "management", "market share", "ai", "re-rating"]
        if len(message) > 60 and any(w in msg for w in thesis_triggers):
            # Save first 2000 chars of the user's message as thesis
            updates["thesis"] = message[:2000]

        if updates:
            self.save_stock_context(ticker, **updates)

        return updates

    # ── Prompt injection ──────────────────────────────────────────────────────

    def build_context_prompt(self, ticker: str) -> str:
        """Build context block for injection into ERA system prompt."""
        ctx = self.get_stock_context(ticker)
        if not ctx:
            return ""

        lines = [f"\n=== WHAT WE KNOW ABOUT THIS USER + {ticker} ==="]
        status = ctx.get("holding_status", "unknown")
        if status and status != "unknown":
            lines.append(f"Status: User is {status} {ticker}")
        if ctx.get("buy_price"):
            lines.append(f"Their avg buy price: ₹{ctx['buy_price']}")
        if ctx.get("quantity"):
            lines.append(f"Quantity held: {ctx['quantity']} shares")
        if ctx.get("buy_date"):
            lines.append(f"Bought around: {ctx['buy_date']}")
        if ctx.get("thesis"):
            lines.append(f"Their investment thesis: {ctx['thesis']}")
        if ctx.get("time_horizon"):
            lines.append(f"Time horizon: {ctx['time_horizon']}")
        if ctx.get("vs_peers_reason"):
            lines.append(f"Why this over peers: {ctx['vs_peers_reason']}")
        lines.append(
            "\nUSE THIS CONTEXT: Reference their thesis and entry price in your answers. "
            "Never ask for information already listed above."
        )
        lines.append("=== END USER CONTEXT ===\n")
        return "\n".join(lines)


# ── Singleton cache (per user_id) ─────────────────────────────────────────────
_uctx_cache: dict = {}


def get_user_context(user_id: str = "default") -> "UserContext":
    """Return a UserContext instance for the given user_id (cached per user)."""
    global _uctx_cache
    if user_id not in _uctx_cache:
        _uctx_cache[user_id] = UserContext(user_id=user_id)
    return _uctx_cache[user_id]
