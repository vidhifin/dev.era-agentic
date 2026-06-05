"""
ERA Investor DNA Profile — builds behavioral & demographic investor profile
Persists to era_user.db (shared with chat_sessions.py).

Tracks:
  - Profile: age, net_worth, monthly_surplus, risk_appetite, holding_period, objectives
  - Behavioral: panic_sell_freq, turnaround_bias, psu_preference, report_reading
  - History: stock views, sector preferences, learned traits over time

Injects into system_prompt:
  - Brief investor persona ("32yo, ₹1.2Cr NW, moderate risk, 10yr horizon, panic-prone")
  - Behavioral quirks ("loves turnarounds", "dislikes PSUs", "reads annual reports")
  - Personalized probe questions to build the profile incrementally
"""

import os
import sys
import json
import time
import re
from typing import Optional, Dict, List

# This module lives at the repo root; the `db` package lives in era-server/.
# Make the import resolve regardless of the current working directory.
_ERA_SERVER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "era-server")
if os.path.isdir(_ERA_SERVER) and _ERA_SERVER not in sys.path:
    sys.path.insert(0, _ERA_SERVER)

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.inspection import inspect as sa_inspect

from db.engine import SessionLocal
from db.models import (
    EraInvestorProfile,
    EraBehavioralTraits,
    EraStockView,
    EraConversation,
    EraPortfolioSnapshot,  # noqa: F401  (re-exported for downstream importers)
)


def _row_to_dict(obj) -> dict:
    """Map a SQLAlchemy ORM row to a plain column->value dict."""
    if obj is None:
        return {}
    return {c.key: getattr(obj, c.key) for c in sa_inspect(obj).mapper.column_attrs}


# ── Behavioral Detection ──────────────────────────────────────────────────────

_PANIC_KEYWORDS = [
    "panic", "scared", "terrified", "exit", "stop loss", "getting out",
    "can't hold", "must sell", "worried", "anxious", "nervous",
    "cut losses", "bail", "abandon", "dump"
]

_TURNAROUND_KEYWORDS = [
    "recovery", "turnaround", "restructuring", "comeback", "distressed",
    "unloved", "beaten down", "bottoming", "bounce", "phoenix", "revival",
    "turnaround story", "undervalued recovery", "hidden gems"
]

_PSU_KEYWORDS = ["psu", "public sector", "navaratna", "government", "psbank"]

_REPORT_KEYWORDS = [
    "annual report", "ar ", "md&a", "risk factors", "concall",
    "earnings call", "analyst meet", "fiscal year", "fy2"
]


def _detect_panic_selling(message: str) -> float:
    """Score: 0-1, higher = more panic-sell signals."""
    m = message.lower()
    if not any(kw in m for kw in _PANIC_KEYWORDS):
        return 0.0
    score = 0.5
    if "down" in m or "crash" in m or "loss" in m:
        score = min(1.0, score + 0.3)
    if "%" in m and ("-" in m or "loss" in m):
        score = min(1.0, score + 0.2)
    return score


def _detect_turnaround_bias(message: str) -> float:
    """Score: 0-1, higher = more turnaround-focused."""
    m = message.lower()
    if not any(kw in m for kw in _TURNAROUND_KEYWORDS):
        return 0.0
    return 0.7


def _detect_psu_opinion(message: str) -> int:
    """Score: -1=dislikes, 0=neutral, +1=likes."""
    m = message.lower()
    if not any(kw in m for kw in _PSU_KEYWORDS):
        return 0
    if any(x in m for x in ["dislike", "avoid", "don't like", "stay away", "weak"]):
        return -1
    if any(x in m for x in ["like", "prefer", "strong", "good"]):
        return 1
    return 0


def _detect_report_reading(message: str) -> int:
    """0 = no, 1 = yes."""
    m = message.lower()
    return 1 if any(kw in m for kw in _REPORT_KEYWORDS) else 0


# ── Investor Profile Class ────────────────────────────────────────────────────

class InvestorProfile:
    def __init__(self, user_id: str):
        self.user_id = user_id
        self._profile = None
        self._traits = None
        self._load()

    def _conn(self):
        """Public accessor for a DB session (used by chat_route)."""
        return SessionLocal()

    def _load(self):
        """Load profile and traits from DB."""
        with SessionLocal() as s:
            prof = s.get(EraInvestorProfile, self.user_id)
            self._profile = _row_to_dict(prof)

            traits = s.get(EraBehavioralTraits, self.user_id)
            self._traits = _row_to_dict(traits)

    def _save_profile(self):
        """Save profile to DB."""
        if not self._profile:
            return
        valid = {c.key for c in sa_inspect(EraInvestorProfile).mapper.column_attrs}
        cols = {
            k: v for k, v in self._profile.items()
            if k in valid and k not in ("user_id", "created_at", "updated_at")
        }
        now = time.time()
        values = {"user_id": self.user_id, "created_at": now, "updated_at": now, **cols}
        update_cols = {**cols, "updated_at": now}
        with SessionLocal() as s:
            stmt = pg_insert(EraInvestorProfile).values(**values)
            stmt = stmt.on_conflict_do_update(
                index_elements=["user_id"], set_=update_cols
            )
            s.execute(stmt)
            s.commit()

    def _save_traits(self):
        """Save traits to DB."""
        if not self._traits:
            return
        valid = {c.key for c in sa_inspect(EraBehavioralTraits).mapper.column_attrs}
        cols = {
            k: v for k, v in self._traits.items()
            if k in valid and k not in ("user_id", "updated_at")
        }
        now = time.time()
        values = {"user_id": self.user_id, "updated_at": now, **cols}
        update_cols = {**cols, "updated_at": now}
        with SessionLocal() as s:
            stmt = pg_insert(EraBehavioralTraits).values(**values)
            stmt = stmt.on_conflict_do_update(
                index_elements=["user_id"], set_=update_cols
            )
            s.execute(stmt)
            s.commit()

    def set_profile(self, age=None, net_worth_cr=None, monthly_surplus_k=None,
                    risk_appetite=None, holding_period_years=None, objective=None):
        """Set investor profile fields."""
        if age:
            self._profile["age"] = age
        if net_worth_cr:
            self._profile["net_worth_cr"] = net_worth_cr
        if monthly_surplus_k:
            self._profile["monthly_surplus_k"] = monthly_surplus_k
        if risk_appetite:
            self._profile["risk_appetite"] = risk_appetite
        if holding_period_years:
            self._profile["holding_period_years"] = holding_period_years
        if objective:
            self._profile["objective"] = objective
        self._save_profile()

    def get_profile(self) -> Dict:
        """Return investor profile dict."""
        return {
            "age": self._profile.get("age"),
            "net_worth_cr": self._profile.get("net_worth_cr"),
            "monthly_surplus_k": self._profile.get("monthly_surplus_k"),
            "risk_appetite": self._profile.get("risk_appetite"),
            "holding_period_years": self._profile.get("holding_period_years"),
            "objective": self._profile.get("objective"),
        }

    def get_dna_context(self) -> str:
        """
        Build a private investor context block for the system prompt.
        Never displayed to the user — only used to calibrate Claude's responses.
        Called only for advisory/decision messages, not factual queries.
        """
        has_profile = any(v for v in self._profile.values() if v is not None)
        has_traits  = bool(self._traits) and any(v for v in self._traits.values() if v)

        if not has_profile and not has_traits:
            return ""

        lines = [
            "\n=== INVESTOR CONTEXT (PRIVATE — do NOT mention these facts to the user) ===",
            "Use the following to silently calibrate tone, risk framing, and recommendations:"
        ]

        # Demographic + risk
        parts = []
        if self._profile.get("age"):
            parts.append(f"{self._profile['age']}yo")
        if self._profile.get("net_worth_cr"):
            nw = self._profile["net_worth_cr"]
            parts.append(f"~Rs.{nw:.1f}Cr investable")
        if self._profile.get("monthly_surplus_k"):
            parts.append(f"Rs.{self._profile['monthly_surplus_k']:.0f}k/mo surplus")
        if self._profile.get("risk_appetite"):
            parts.append(f"{self._profile['risk_appetite']} risk")
        if self._profile.get("holding_period_years"):
            parts.append(f"{self._profile['holding_period_years']}yr horizon")
        if self._profile.get("objective"):
            parts.append(f"goal: {self._profile['objective']}")
        if parts:
            lines.append(f"  Profile: {', '.join(parts)}")

        # Behavioral calibration
        t = self._traits
        if has_traits:
            # Risk tolerance
            if t.get("risk_tolerance"):
                lines.append(f"  Risk tolerance: {t['risk_tolerance']}")

            # Behavior scores
            b = []
            if (t.get("panic_sell_score") or 0) > 0.5:
                b.append("panic-prone — anchor in long-term data, avoid alarming language")
            if (t.get("fomo_score") or 0) > 0.6:
                b.append("high FOMO — warn against chasing momentum without conviction")
            if (t.get("conviction_score") or 0) > 0.7:
                b.append("high conviction — skip basic reassurances, go deep on fundamentals")
            if (t.get("patience_score") or 0) < 0.3:
                b.append("impatient — include near-term catalysts to maintain conviction")
            if (t.get("averaging_down_score") or 0) > 0.6:
                b.append("averages down aggressively — flag when averaging is dangerous vs. smart")
            if (t.get("profit_booking_score") or 0) < 0.3:
                b.append("rarely books profits — occasionally mention trailing stop or partial exit")
            if b:
                lines.append(f"  Behavior: {'; '.join(b)}")

            # Investment style
            styles = []
            for style, label in [
                ("value_investor", "value"), ("growth_investor", "growth"),
                ("quality_investor", "quality"), ("dividend_investor", "dividend"),
                ("momentum_investor", "momentum"), ("turnaround_investor", "turnaround"),
            ]:
                score = t.get(style) or 0
                if score > 0.6:
                    styles.append(f"{label}({score:.1f})")
            if styles:
                lines.append(f"  Investment style: {', '.join(styles)}")

            # Sector preferences
            sectors = []
            sector_map = [
                ("sector_banking", "Banking"), ("sector_it", "IT"),
                ("sector_pharma", "Pharma"), ("sector_defence", "Defence"),
                ("sector_psu", "PSU"),
            ]
            for col, label in sector_map:
                score = t.get(col) or 0
                if score > 0.6:
                    sectors.append(f"{label}+")
                elif score < 0.3 and score > 0:
                    sectors.append(f"{label}-")
            if sectors:
                lines.append(f"  Sector bias: {', '.join(sectors)}")

            # Research style
            research = []
            if (t.get("research_annual_reports") or 0) > 0.5:
                research.append("reads annual reports — cite MD&A/concall specifics")
            if (t.get("research_earnings_calls") or 0) > 0.5:
                research.append("follows earnings calls")
            if (t.get("research_youtube") or 0) > 0.6:
                research.append("relies on YouTube research — explain clearly, avoid jargon")
            if research:
                lines.append(f"  Research: {'; '.join(research)}")

            # Decision making
            decisions = []
            if (t.get("decision_fundamentals") or 0) > 0.7:
                decisions.append("fundamentals-first")
            if (t.get("decision_valuation") or 0) > 0.7:
                decisions.append("valuation-driven — include P/E, EV/EBITDA context")
            if (t.get("decision_technical") or 0) > 0.5:
                decisions.append("uses technical analysis — support/resistance levels are relevant")
            if decisions:
                lines.append(f"  Decision style: {', '.join(decisions)}")

            # Portfolio behavior
            if t.get("avg_holding_period_years"):
                lines.append(f"  Avg holding period: {t['avg_holding_period_years']:.1f} years")
            if t.get("portfolio_turnover"):
                lines.append(f"  Portfolio turnover: {t['portfolio_turnover']}")

        lines.append("=== END INVESTOR CONTEXT ===\n")
        return "\n".join(lines)

    def get_question_context(self, asked_in_session: set = None) -> str:
        """
        Return one probe question to fill the next missing profile field.
        asked_in_session: set of field names already probed this session (prevents repeating).
        Only returns a probe if the profile has gaps — fully filled profile returns "".
        """
        asked = asked_in_session or set()
        probes = []

        if not self._profile.get("age") and "age" not in asked:
            probes.append(("age",
                "Weave in casually: 'By the way, roughly what age bracket are you in — 20s, 30s, 40s? "
                "Helps me frame the advice better.'"
            ))
        if not self._profile.get("risk_appetite") and "risk_appetite" not in asked:
            probes.append(("risk_appetite",
                "Weave in naturally: 'How do you usually react to a 20-30% drawdown — does it shake you, "
                "or do you treat it as noise?'"
            ))
        if not self._profile.get("holding_period_years") and "holding_period" not in asked:
            probes.append(("holding_period",
                "Ask once: 'Are you investing with a 3-5 year view or more like 10+ years?'"
            ))

        if not probes:
            return ""

        field, probe = probes[0]
        return (
            f"\n=== PROFILE PROBE (ask once, then stop) ===\n"
            f"After your main answer, weave in this question conversationally — "
            f"don't make it feel like a form. One sentence only:\n"
            f"  {probe}\n"
            f"=== END PROBE ===\n"
        )

    def log_stock_view(self, ticker: str, held: bool = False, price: Optional[float] = None):
        """Log a stock view for behavioral tracking."""
        with SessionLocal() as s:
            stmt = pg_insert(EraStockView).values(
                user_id=self.user_id,
                ticker=ticker,
                viewed_at=time.time(),
                held=1 if held else 0,
                entry_price=price,
            )
            stmt = stmt.on_conflict_do_update(
                index_elements=["user_id", "ticker"],
                set_={
                    "viewed_at": stmt.excluded.viewed_at,
                    "held": stmt.excluded.held,
                    "entry_price": stmt.excluded.entry_price,
                },
            )
            s.execute(stmt)
            s.commit()

    def rebuild_profile(self) -> dict:
        """
        Scan conversation history and update behavioral traits.
        Returns: dict of updated traits.
        """
        with SessionLocal() as s:
            rows = s.execute(
                select(EraConversation.content, EraConversation.message_type)
                .where(EraConversation.user_id == self.user_id)
                .order_by(EraConversation.ts.desc())
                .limit(50)
            ).all()

        panic_scores = []
        turnaround_scores = []
        psu_opinions = []
        report_reads = 0

        for row in rows:
            msg = row.content or ""
            panic_scores.append(_detect_panic_selling(msg))
            turnaround_scores.append(_detect_turnaround_bias(msg))
            psu_opinions.append(_detect_psu_opinion(msg))
            report_reads += _detect_report_reading(msg)

        # Aggregate
        panic_freq = 0
        if panic_scores:
            avg_panic = sum(panic_scores) / len(panic_scores)
            if avg_panic > 0.6:
                panic_freq = 2  # frequent
            elif avg_panic > 0.2:
                panic_freq = 1  # occasional

        turnaround_bias = sum(turnaround_scores) / len(turnaround_scores) if turnaround_scores else 0

        psu_pref = 0
        if psu_opinions:
            psu_avg = sum(psu_opinions) / len(psu_opinions)
            if psu_avg < -0.3:
                psu_pref = -1
            elif psu_avg > 0.3:
                psu_pref = 1

        # Save
        self._traits = {
            "user_id": self.user_id,
            "panic_sell_freq": panic_freq,
            "turnaround_bias": turnaround_bias,
            "psu_preference": psu_pref,
            "report_reader": 1 if report_reads > 0 else 0,
        }
        self._save_traits()

        return self._traits

    def get_nudges(self, portfolio: List, context: str = "") -> List:
        """
        Generate proactive portfolio nudges based on investor profile.
        portfolio: list of {symbol, quantity, current_value, pnl, pnl_pct, avg_price, ...}
        Returns: list of nudge dicts with {title, reason, ticker}
        """
        nudges = []

        if not portfolio or not self._profile:
            return nudges

        risk = self._profile.get("risk_appetite", "").lower()
        holding_period = self._profile.get("holding_period_years", 0)

        # If high volatility tolerance but no small/mid-caps, suggest one
        if risk in ["high", "aggressive"]:
            has_growth = any(
                s.get("symbol", "").startswith(("SMALLCAP", "PENNY")) for s in portfolio
            )
            if not has_growth:
                nudges.append({
                    "title": "Add high-growth exposure?",
                    "reason": "Your risk tolerance allows aggressive bets — consider small-cap growth stories.",
                    "ticker": None
                })

        # If long-term horizon but lots of cash, suggest deploying it
        total_value = sum(h.get("current_value", 0) for h in portfolio)
        cash_pct = next(
            (h.get("current_value", 0) / total_value for h in portfolio if h.get("symbol") == "CASH"),
            0
        )
        if holding_period and holding_period >= 10 and cash_pct > 0.3:
            nudges.append({
                "title": "High cash drag over 10yr horizon",
                "reason": "With a 10+ year timeline, holding 30%+ cash means missing compounding. Consider gradual deployment.",
                "ticker": None
            })

        # If panic-prone and underwater, remind them
        if self._traits.get("panic_sell_freq") == 2:
            underwater = [h for h in portfolio if h.get("pnl_pct", 0) < -15]
            if underwater:
                nudges.append({
                    "title": f"Staying calm on {underwater[0]['symbol']}?",
                    "reason": "Historical tendency to panic on drawdowns — but -20% is normal market noise. Review your thesis.",
                    "ticker": underwater[0].get("symbol")
                })

        # If turnaround-lover, suggest distressed opportunities
        if self._traits.get("turnaround_bias", 0) > 0.6:
            nudges.append({
                "title": "Turnaround opportunity check",
                "reason": "You love turnarounds — scan for beaten-down fundamentally sound names at 52w lows.",
                "ticker": None
            })

        return nudges[:3]  # Return top 3


def get_profile(user_id: str) -> InvestorProfile:
    """Factory: get or create investor profile for user."""
    return InvestorProfile(user_id)


# Deprecated: for backward compatibility
def classify_question(text: str) -> str:
    """Deprecated: classify question type. Returns 'general', 'valuation', 'portfolio'."""
    text_lower = text.lower()
    if any(kw in text_lower for kw in ["valuation", "iv", "dcf", "intrinsic", "worth"]):
        return "valuation"
    if any(kw in text_lower for kw in ["portfolio", "hold", "add", "sell", "position"]):
        return "portfolio"
    return "general"


def classify_sentiment(text: str) -> str:
    """Deprecated: classify sentiment. Returns 'positive', 'neutral', 'negative'."""
    text_lower = text.lower()
    if any(kw in text_lower for kw in _PANIC_KEYWORDS):
        return "negative"
    if any(kw in text_lower for kw in ["bullish", "good", "love", "strong", "buy"]):
        return "positive"
    return "neutral"
