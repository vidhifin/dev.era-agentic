"""
ERA Chat Sessions — Postgres-backed persistent chat history for anonymous users.
No auth required: each browser gets a UUID stored in localStorage.

Tables (Postgres, schema owned by Alembic):
  chat_sessions  — one row per session (user+ticker+time window)
  chat_messages  — all messages, FK → chat_sessions

Concurrency: there is no process-local lock. The get-or-create-active-session
race is guarded at the DB level — the candidate active row is locked with
SELECT ... FOR UPDATE inside a transaction, so two concurrent calls for the
same (user_id, ticker) cannot create two active sessions.
"""

import os
import json
import time
import uuid

from sqlalchemy import select, update, delete, func

from db.engine import SessionLocal
from db.models import ChatSession, ChatMessage

_ERA_SERVER_DIR = os.path.dirname(os.path.abspath(__file__))


# ── Row → dict helpers ───────────────────────────────────────────────────────

_SESSION_COLUMNS = (
    "session_id", "user_id", "ticker", "started_at", "last_active",
    "status", "summary", "chat_name", "message_count",
    "summarization_status", "suggested_questions", "suggested_at_count",
)


def _session_to_dict(s: ChatSession) -> dict:
    """Mirror the column shape the old `dict(sqlite3.Row)` produced."""
    return {col: getattr(s, col) for col in _SESSION_COLUMNS}


# ── Session Manager ────────────────────────────────────────────────────────────

class SessionManager:

    def _load_messages(self, session_id: str) -> list:
        with SessionLocal() as s:
            rows = s.execute(
                select(ChatMessage.role, ChatMessage.content)
                .where(ChatMessage.session_id == session_id)
                .order_by(ChatMessage.ts)
            ).all()
        return [{"role": r.role, "content": r.content} for r in rows]

    def get_or_create_session(self, user_id: str, ticker: str) -> dict:
        """Return the current active session for user+ticker, or create a new one."""
        ticker = ticker or ""
        with SessionLocal() as s:
            # Lock the candidate active row (if any) so a concurrent call for the
            # same (user_id, ticker) blocks here instead of creating a duplicate.
            row = s.execute(
                select(ChatSession)
                .where(
                    ChatSession.user_id == user_id,
                    ChatSession.ticker == ticker,
                    ChatSession.status == "active",
                )
                .order_by(ChatSession.last_active.desc())
                .limit(1)
                .with_for_update()
            ).scalar_one_or_none()

            if row:
                d = _session_to_dict(row)
                s.commit()
                d["messages"] = self._load_messages(d["session_id"])
                return d

            sid = str(uuid.uuid4())
            now = time.time()
            s.add(ChatSession(
                session_id=sid, user_id=user_id, ticker=ticker,
                started_at=now, last_active=now, status="active", message_count=0,
            ))
            s.commit()

        return {
            "session_id":    sid,
            "user_id":       user_id,
            "ticker":        ticker,
            "messages":      [],
            "message_count": 0,
            "status":        "active",
            "started_at":    now,
            "last_active":   now,
        }

    def get_active_session_by_id(self, session_id: str, user_id: str) -> dict | None:
        """Get a specific active session by ID, verified to belong to user_id."""
        with SessionLocal() as s:
            row = s.execute(
                select(ChatSession).where(
                    ChatSession.session_id == session_id,
                    ChatSession.user_id == user_id,
                    ChatSession.status == "active",
                )
            ).scalar_one_or_none()
        if not row:
            return None
        d = _session_to_dict(row)
        d["messages"] = self._load_messages(session_id)
        return d

    def get_active_session(self, user_id: str, ticker: str) -> dict | None:
        ticker = ticker or ""
        with SessionLocal() as s:
            # FOR UPDATE so a concurrent get_or_create_session serialises against
            # this read and cannot spawn a second active session.
            row = s.execute(
                select(ChatSession)
                .where(
                    ChatSession.user_id == user_id,
                    ChatSession.ticker == ticker,
                    ChatSession.status == "active",
                )
                .order_by(ChatSession.last_active.desc())
                .limit(1)
                .with_for_update()
            ).scalar_one_or_none()
            if not row:
                return None
            d = _session_to_dict(row)
            s.commit()
        d["messages"] = self._load_messages(d["session_id"])
        return d

    def save_messages(self, session_id: str, messages: list, count: int):
        """Persist the full message list (delete-and-reinsert for correctness)."""
        with SessionLocal() as s:
            s.execute(delete(ChatMessage).where(ChatMessage.session_id == session_id))
            now = time.time()
            for i, m in enumerate(messages):
                s.add(ChatMessage(
                    session_id=session_id, role=m["role"], content=m["content"],
                    ts=now + i * 0.001,
                ))
            s.execute(
                update(ChatSession)
                .where(ChatSession.session_id == session_id)
                .values(message_count=count, last_active=now)
            )
            s.commit()

    def update_chat_name(self, session_id: str, name: str):
        with SessionLocal() as s:
            s.execute(
                update(ChatSession)
                .where(ChatSession.session_id == session_id)
                .values(chat_name=name)
            )
            s.commit()

    def get_messages_for_claude(self, session: dict) -> list:
        """Return the last 16 messages (8 pairs) for Claude's context window."""
        return (session.get("messages") or [])[-16:]

    def close_session(self, session_id: str, user_id: str, ticker: str, summary: str | None):
        with SessionLocal() as s:
            s.execute(
                update(ChatSession)
                .where(ChatSession.session_id == session_id)
                .values(
                    status="closed", summary=summary,
                    summarization_status="completed", last_active=time.time(),
                )
            )
            s.commit()

    def get_stale_sessions(self, timeout_minutes: int = 30) -> list:
        cutoff = time.time() - timeout_minutes * 60
        with SessionLocal() as s:
            rows = s.execute(
                select(ChatSession).where(
                    ChatSession.status == "active",
                    ChatSession.last_active < cutoff,
                )
            ).scalars().all()
            dicts = [_session_to_dict(r) for r in rows]
        result = []
        for d in dicts:
            d["messages"] = self._load_messages(d["session_id"])
            result.append(d)
        return result

    def get_recent_summaries(self, user_id: str, ticker: str, limit: int = 2) -> list:
        ticker = ticker or ""
        with SessionLocal() as s:
            rows = s.execute(
                select(ChatSession.summary)
                .where(
                    ChatSession.user_id == user_id,
                    func.coalesce(ChatSession.ticker, "") == ticker,
                    ChatSession.status == "closed",
                    ChatSession.summary.is_not(None),
                )
                .order_by(ChatSession.last_active.desc())
                .limit(limit)
            ).all()
        return [r.summary for r in rows]

    def get_recent_summaries_any_ticker(self, user_id: str, limit: int = 3) -> list:
        """Return recent summaries across ALL tickers — for injecting user-preference context."""
        with SessionLocal() as s:
            rows = s.execute(
                select(ChatSession.summary, func.coalesce(ChatSession.ticker, "").label("ticker"))
                .where(
                    ChatSession.user_id == user_id,
                    ChatSession.summary.is_not(None),
                )
                .order_by(ChatSession.last_active.desc())
                .limit(limit)
            ).all()
        return [(r.summary, r.ticker) for r in rows]

    def get_cached_questions(self, session_id: str, message_count: int) -> list | None:
        with SessionLocal() as s:
            row = s.execute(
                select(ChatSession.suggested_questions, ChatSession.suggested_at_count)
                .where(ChatSession.session_id == session_id)
            ).first()
        if not row or not row.suggested_questions:
            return None
        if message_count - (row.suggested_at_count or 0) < 2:
            try:
                return json.loads(row.suggested_questions)
            except Exception:
                return None
        return None

    def save_suggested_questions(self, session_id: str, user_id: str, ticker: str,
                                  questions: list, count: int):
        with SessionLocal() as s:
            s.execute(
                update(ChatSession)
                .where(ChatSession.session_id == session_id)
                .values(suggested_questions=json.dumps(questions), suggested_at_count=count)
            )
            s.commit()

    def set_summarization_status(self, session_id: str, status: str):
        with SessionLocal() as s:
            s.execute(
                update(ChatSession)
                .where(ChatSession.session_id == session_id)
                .values(summarization_status=status)
            )
            s.commit()

    def get_summarization_status(self, session_id: str) -> str:
        with SessionLocal() as s:
            row = s.execute(
                select(ChatSession.summarization_status)
                .where(ChatSession.session_id == session_id)
            ).first()
        return row.summarization_status if row else "idle"

    def get_history(self, user_id: str, limit: int = 30) -> list:
        """Return recent sessions for the sidebar, newest first."""
        first_msg = (
            select(ChatMessage.content)
            .where(
                ChatMessage.session_id == ChatSession.session_id,
                ChatMessage.role == "user",
            )
            .order_by(ChatMessage.ts)
            .limit(1)
            .scalar_subquery()
        )
        with SessionLocal() as s:
            rows = s.execute(
                select(
                    ChatSession.session_id, ChatSession.ticker, ChatSession.started_at,
                    ChatSession.last_active, ChatSession.status, ChatSession.message_count,
                    ChatSession.summary, ChatSession.chat_name,
                    first_msg.label("first_msg"),
                )
                .where(
                    ChatSession.user_id == user_id,
                    ChatSession.message_count > 0,
                )
                .order_by(ChatSession.last_active.desc())
                .limit(limit)
            ).all()
        return [dict(r._mapping) for r in rows]

    def get_session_messages(self, session_id: str, user_id: str) -> list | None:
        """Load all messages for a session, verified to belong to user_id."""
        with SessionLocal() as s:
            row = s.execute(
                select(ChatSession.user_id).where(ChatSession.session_id == session_id)
            ).first()
        if not row or row.user_id != user_id:
            return None
        return self._load_messages(session_id)

    def get_session_ticker(self, session_id: str, user_id: str) -> str:
        """Return the ticker a session belongs to (verified to user), or ''."""
        with SessionLocal() as s:
            row = s.execute(
                select(ChatSession.user_id, ChatSession.ticker)
                .where(ChatSession.session_id == session_id)
            ).first()
        if not row or row.user_id != user_id:
            return ""
        return row.ticker or ""

    def get_or_reactivate_session(self, session_id: str, user_id: str) -> dict | None:
        """Load a specific session by ID (verified to belong to user). Reactivates if closed."""
        with SessionLocal() as s:
            # Lock the row so concurrent reactivations serialise.
            row = s.execute(
                select(ChatSession)
                .where(
                    ChatSession.session_id == session_id,
                    ChatSession.user_id == user_id,
                )
                .with_for_update()
            ).scalar_one_or_none()
            if not row:
                return None
            if row.status == "closed":
                row.status = "active"
                row.last_active = time.time()
            d = _session_to_dict(row)
            s.commit()
        d["messages"] = self._load_messages(session_id)
        return d

    def force_new_session(self, user_id: str, ticker: str) -> str:
        """Close any active session for user+ticker and return a fresh session_id."""
        ticker = ticker or ""
        with SessionLocal() as s:
            s.execute(
                update(ChatSession)
                .where(
                    ChatSession.user_id == user_id,
                    ChatSession.ticker == ticker,
                    ChatSession.status == "active",
                )
                .values(status="closed", last_active=time.time())
            )
            sid = str(uuid.uuid4())
            now = time.time()
            s.add(ChatSession(
                session_id=sid, user_id=user_id, ticker=ticker,
                started_at=now, last_active=now, status="active", message_count=0,
            ))
            s.commit()
        return sid


def debug_session_stats(user_id: str) -> dict:
    """Diagnostic helper for the debug_sessions endpoint (replaces the old
    raw-sqlite DB_PATH inspection). Returns counts + recent sessions for user."""
    out = {
        "total_sessions": 0,
        "total_messages": 0,
        "sessions":       [],
        "all_user_ids":   [],
    }
    with SessionLocal() as s:
        out["total_sessions"] = s.execute(
            select(func.count()).select_from(ChatSession)
        ).scalar_one()
        out["total_messages"] = s.execute(
            select(func.count()).select_from(ChatMessage)
        ).scalar_one()

        rows = s.execute(
            select(
                ChatSession.session_id, ChatSession.user_id, ChatSession.ticker,
                ChatSession.status, ChatSession.message_count,
                ChatSession.last_active, ChatSession.chat_name,
            )
            .where(ChatSession.user_id == user_id)
            .order_by(ChatSession.last_active.desc())
            .limit(10)
        ).all()
        out["sessions"] = [dict(r._mapping) for r in rows]

        uid_rows = s.execute(
            select(ChatSession.user_id, func.count().label("n"))
            .group_by(ChatSession.user_id)
        ).all()
        out["all_user_ids"] = [{"user_id": r.user_id[:30], "sessions": r.n} for r in uid_rows]

    return out


_manager = SessionManager()


def get_session_manager() -> SessionManager:
    return _manager


# ── AI helpers ─────────────────────────────────────────────────────────────────

def _get_anthropic_client():
    from dotenv import load_dotenv
    load_dotenv(os.path.join(_ERA_SERVER_DIR, ".env"))
    import anthropic
    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not api_key:
        return None
    return anthropic.Anthropic(api_key=api_key)


def generate_chat_name(first_user_msg: str, ticker: str) -> str:
    """
    Generate a short 4-6 word chat title using Claude Haiku.
    Returns a plain string like "LIC dividend vs peers" or "IT sector growth thesis".
    Falls back to ticker or 'General Chat' if API is unavailable.
    """
    fallback = ticker if ticker else "General Chat"
    try:
        client = _get_anthropic_client()
        if not client:
            return fallback
        ticker_hint = f"Stock context: {ticker}\n" if ticker else ""
        prompt = (
            f"{ticker_hint}User's first message: \"{first_user_msg[:200]}\"\n\n"
            "Write a 4-6 word chat title for this conversation. "
            "Be specific — use the stock name, topic, or key question. "
            "No quotes, no punctuation at end. Examples: "
            "'LIC dividend vs private peers', 'Infosys margin pressure thesis', "
            "'IT sector AI tailwinds', 'HDFC Bank valuation check'. "
            "Reply with ONLY the title, nothing else."
        )
        resp = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=30,
            messages=[{"role": "user", "content": prompt}]
        )
        name = resp.content[0].text.strip().strip('"').strip("'")
        return name if name else fallback
    except Exception as e:
        print(f"[Sessions] generate_chat_name error: {e}", flush=True)
        return fallback


def summarize_session(messages: list, ticker: str) -> str | None:
    """Summarize a session with Claude Haiku. Returns None on failure."""
    if not messages:
        return None
    try:
        client = _get_anthropic_client()
        if not client:
            return None
        conv = "\n".join(
            f"{m['role'].upper()}: {m['content'][:300]}"
            for m in messages[-20:]
        )
        ticker_line = f"Stock discussed: {ticker}\n" if ticker else ""
        prompt = (
            f"{ticker_line}Summarize this conversation focusing ONLY on the user — not the stock. "
            f"In 2-3 sentences cover: what the user was trying to decide (buy/sell/hold/research), "
            f"their angle and concerns (e.g. worried about valuation, bullish on growth story, "
            f"checking before adding more), any investment preferences revealed "
            f"(risk appetite, time horizon, style), and any follow-up intent they mentioned. "
            f"Do NOT include stock prices, P/E ratios, or market data — those change. "
            f"Focus only on what we learned about this user's thinking and goals.\n\n{conv}"
        )
        resp = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=200,
            messages=[{"role": "user", "content": prompt}]
        )
        return resp.content[0].text.strip()
    except Exception as e:
        print(f"[Sessions] summarize_session error: {e}", flush=True)
        return None


def extract_behavior_from_messages(messages: list, ticker: str) -> dict | None:
    """
    Ask Haiku to analyze conversation and extract rich behavioral traits.
    All scores 0.0-1.0 unless noted. Use null for fields with insufficient evidence.
    """
    if not messages or len(messages) < 2:
        return None
    try:
        client = _get_anthropic_client()
        if not client:
            return None
        conv = "\n".join(
            f"{m['role'].upper()}: {m['content'][:250]}"
            for m in messages[-25:]
        )
        ticker_line = f"Stock discussed: {ticker}\n" if ticker else ""
        prompt = (
            f"{ticker_line}"
            f"Analyze this investor's behavior and investment themes from the conversation below. "
            f"Return ONLY a valid JSON object. Use null for any field where there is insufficient evidence.\n\n"
            f"Fields to extract:\n"
            f"- risk_tolerance: \"Conservative\" | \"Moderate\" | \"Aggressive\" | null\n"
            f"- behavior: panic_sell_score, fomo_score, conviction_score, patience_score, "
            f"averaging_down_score, profit_booking_score, concentration_preference (each 0.0-1.0)\n"
            f"- investment_style: value_investor, growth_investor, quality_investor, "
            f"dividend_investor, momentum_investor, turnaround_investor (each 0.0-1.0)\n"
            f"- sector_preferences: banking, it, pharma, defence, psu (each 0.0-1.0)\n"
            f"- research_style: annual_reports, earnings_calls, youtube_research, "
            f"broker_reports, macro_research (each 0.0-1.0)\n"
            f"- decision_making: valuation_driven, story_driven, technical_analysis, "
            f"fundamentals (each 0.0-1.0)\n"
            f"- portfolio_behavior: avg_holding_period_years (float), "
            f"portfolio_turnover (\"low\"|\"medium\"|\"high\"), "
            f"cash_preference (\"low\"|\"medium\"|\"high\"), "
            f"diversification_preference: a JSON object (not a plain string) with exactly these 3 keys: "
            f"{{\"preference\": \"low|medium|high\", "
            f"\"primary_theme\": \"their core investment angle e.g. AI infrastructure plays / "
            f"dividend aristocrats / PSU turnarounds / high-growth tech / valuation arbitrage — or null\", "
            f"\"related_sectors\": \"comma-separated sectors they'd also be interested in based on their theme "
            f"e.g. data_centers,semiconductors,cloud_infra — or null\"}}\n\n"
            f"Return flat JSON with keys matching the DB column names exactly:\n"
            f"risk_tolerance, panic_sell_score, fomo_score, conviction_score, patience_score, "
            f"averaging_down_score, profit_booking_score, concentration_preference, "
            f"value_investor, growth_investor, quality_investor, dividend_investor, "
            f"momentum_investor, turnaround_investor, "
            f"sector_banking, sector_it, sector_pharma, sector_defence, sector_psu, "
            f"research_annual_reports, research_earnings_calls, research_youtube, "
            f"research_broker_reports, research_macro, "
            f"decision_valuation, decision_story, decision_technical, decision_fundamentals, "
            f"avg_holding_period_years, portfolio_turnover, cash_preference, diversification_preference\n\n"
            f"ONLY return the JSON object, no explanation.\n\n"
            f"CONVERSATION:\n{conv}"
        )
        resp = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=600,
            messages=[{"role": "user", "content": prompt}]
        )
        text = resp.content[0].text.strip()
        import re
        json_match = re.search(r'\{.*\}', text, re.DOTALL)
        if json_match:
            text = json_match.group(0)
        result = json.loads(text)

        # Map to DB column names
        return {
            "risk_tolerance":             result.get("risk_tolerance"),
            "panic_sell_score":           result.get("panic_sell_score"),
            "fomo_score":                 result.get("fomo_score"),
            "conviction_score":           result.get("conviction_score"),
            "patience_score":             result.get("patience_score"),
            "averaging_down_score":       result.get("averaging_down_score"),
            "profit_booking_score":       result.get("profit_booking_score"),
            "concentration_preference":   result.get("concentration_preference"),
            "value_investor":             result.get("value_investor"),
            "growth_investor":            result.get("growth_investor"),
            "quality_investor":           result.get("quality_investor"),
            "dividend_investor":          result.get("dividend_investor"),
            "momentum_investor":          result.get("momentum_investor"),
            "turnaround_investor":        result.get("turnaround_investor"),
            "sector_banking":             result.get("sector_banking"),
            "sector_it":                  result.get("sector_it"),
            "sector_pharma":              result.get("sector_pharma"),
            "sector_defence":             result.get("sector_defence"),
            "sector_psu":                 result.get("sector_psu"),
            "research_annual_reports":    result.get("research_annual_reports"),
            "research_earnings_calls":    result.get("research_earnings_calls"),
            "research_youtube":           result.get("research_youtube"),
            "research_broker_reports":    result.get("research_broker_reports"),
            "research_macro":             result.get("research_macro"),
            "decision_valuation":         result.get("decision_valuation"),
            "decision_story":             result.get("decision_story"),
            "decision_technical":         result.get("decision_technical"),
            "decision_fundamentals":      result.get("decision_fundamentals"),
            "avg_holding_period_years":   result.get("avg_holding_period_years"),
            "portfolio_turnover":         result.get("portfolio_turnover"),
            "cash_preference":            result.get("cash_preference"),
            # Stored as JSON string — packs diversification level + primary_theme + related_sectors
            "diversification_preference": (
                json.dumps(result["diversification_preference"])
                if isinstance(result.get("diversification_preference"), dict)
                else result.get("diversification_preference")
            ),
        }
    except json.JSONDecodeError as e:
        print(f"[Sessions] extract_behavior JSON error: {e}", flush=True)
        return None
    except Exception as e:
        print(f"[Sessions] extract_behavior_from_messages error: {e}", flush=True)
        return None


def generate_suggested_questions(messages: list, ticker: str) -> list:
    """Generate 4 AI-suggested follow-up questions using Claude Haiku."""
    if not messages or len(messages) < 2:
        return []
    try:
        client = _get_anthropic_client()
        if not client:
            return []
        conv = "\n".join(
            f"{m['role'].upper()}: {m['content'][:200]}"
            for m in messages[-10:]
        )
        # The page may have been opened for a ticker, but the conversation can drift to
        # a theme or other companies — follow-ups must track what's ACTUALLY being
        # discussed, not the page ticker. Pass the ticker only as soft context.
        ticker_line = (
            f"(Context: the page was opened for {ticker}, but if the conversation has moved "
            f"to a different company, sector or theme, follow THAT — do not force questions "
            f"back to {ticker}.)\n" if ticker else ""
        )
        prompt = (
            f"Based on the conversation below, suggest 4 short follow-up questions the USER "
            f"would naturally type next, about the SAME companies, sectors or themes actually "
            f"being discussed in the conversation. "
            f"From the investor's perspective, asking the AI analyst — NOT questions asking the "
            f"user about themselves. "
            f"Good examples: 'Which of these has the strongest revenue growth?', "
            f"'Is the valuation attractive at current levels?', "
            f"'How does the debt compare to sector peers?'. "
            f"Bad examples: 'What is your investment thesis?', 'What is your position size?'. "
            f"Return ONLY a JSON array of 4 short strings, no explanation.\n\n{ticker_line}{conv}"
        )
        resp = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=250,
            messages=[{"role": "user", "content": prompt}]
        )
        text = resp.content[0].text.strip()
        import re
        m = re.search(r'\[.*\]', text, re.DOTALL)
        if m:
            qs = json.loads(m.group())
            return [q.strip() for q in qs[:4] if isinstance(q, str)]
        return []
    except Exception as e:
        print(f"[Sessions] generate_suggested_questions error: {e}", flush=True)
        return []
