"""
ERA Chat Sessions — SQLite-based persistent chat history for anonymous users.
No auth required: each browser gets a UUID stored in localStorage.

Tables (era_user.db):
  chat_sessions  — one row per session (user+ticker+time window)
  chat_messages  — all messages, FK → chat_sessions
"""

import os
import json
import sqlite3
import time
import threading
import uuid

_ERA_SERVER_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(_ERA_SERVER_DIR, "era_user.db")
_lock = threading.Lock()


# ── DB init ────────────────────────────────────────────────────────────────────

def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=15)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA foreign_keys=ON")
    return c


def _init():
    with _conn() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS chat_sessions (
            session_id              TEXT PRIMARY KEY,
            user_id                 TEXT NOT NULL,
            ticker                  TEXT DEFAULT '',
            started_at              REAL NOT NULL,
            last_active             REAL NOT NULL,
            status                  TEXT DEFAULT 'active',
            summary                 TEXT,
            chat_name               TEXT,
            message_count           INTEGER DEFAULT 0,
            summarization_status    TEXT DEFAULT 'idle',
            suggested_questions     TEXT,
            suggested_at_count      INTEGER DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS chat_messages (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id  TEXT NOT NULL REFERENCES chat_sessions(session_id),
            role        TEXT NOT NULL,
            content     TEXT NOT NULL,
            ts          REAL NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_msgs_sid  ON chat_messages(session_id, ts);
        CREATE INDEX IF NOT EXISTS idx_ses_user  ON chat_sessions(user_id, status, last_active);
        CREATE INDEX IF NOT EXISTS idx_ses_ticker ON chat_sessions(user_id, ticker, status);
        """)


_init()

# Migrate existing DB: add chat_name column if it was created before this version
def _migrate():
    try:
        with _conn() as c:
            c.execute("ALTER TABLE chat_sessions ADD COLUMN chat_name TEXT")
    except Exception:
        pass  # column already exists

_migrate()


# ── Session Manager ────────────────────────────────────────────────────────────

class SessionManager:

    def _load_messages(self, session_id: str) -> list:
        with _conn() as c:
            rows = c.execute(
                "SELECT role, content FROM chat_messages WHERE session_id=? ORDER BY ts",
                (session_id,)
            ).fetchall()
        return [{"role": r["role"], "content": r["content"]} for r in rows]

    def get_or_create_session(self, user_id: str, ticker: str) -> dict:
        """Return the current active session for user+ticker, or create a new one."""
        ticker = ticker or ""
        with _lock:
            with _conn() as c:
                row = c.execute("""
                    SELECT * FROM chat_sessions
                    WHERE user_id=? AND ticker=? AND status='active'
                    ORDER BY last_active DESC LIMIT 1
                """, (user_id, ticker)).fetchone()

                if row:
                    d = dict(row)
                    d["messages"] = self._load_messages(d["session_id"])
                    return d

                sid = str(uuid.uuid4())
                now = time.time()
                c.execute("""
                    INSERT INTO chat_sessions
                    (session_id, user_id, ticker, started_at, last_active, status, message_count)
                    VALUES (?,?,?,?,?,'active',0)
                """, (sid, user_id, ticker, now, now))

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
        with _conn() as c:
            row = c.execute("""
                SELECT * FROM chat_sessions
                WHERE session_id=? AND user_id=? AND status='active'
            """, (session_id, user_id)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["messages"] = self._load_messages(session_id)
        return d

    def get_active_session(self, user_id: str, ticker: str) -> dict | None:
        ticker = ticker or ""
        with _conn() as c:
            row = c.execute("""
                SELECT * FROM chat_sessions
                WHERE user_id=? AND ticker=? AND status='active'
                ORDER BY last_active DESC LIMIT 1
            """, (user_id, ticker)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["messages"] = self._load_messages(d["session_id"])
        return d

    def save_messages(self, session_id: str, messages: list, count: int):
        """Persist the full message list (delete-and-reinsert for correctness)."""
        with _lock:
            with _conn() as c:
                c.execute("DELETE FROM chat_messages WHERE session_id=?", (session_id,))
                now = time.time()
                for i, m in enumerate(messages):
                    c.execute(
                        "INSERT INTO chat_messages (session_id, role, content, ts) VALUES (?,?,?,?)",
                        (session_id, m["role"], m["content"], now + i * 0.001)
                    )
                c.execute("""
                    UPDATE chat_sessions
                    SET message_count=?, last_active=?
                    WHERE session_id=?
                """, (count, now, session_id))

    def update_chat_name(self, session_id: str, name: str):
        with _lock:
            with _conn() as c:
                c.execute(
                    "UPDATE chat_sessions SET chat_name=? WHERE session_id=?",
                    (name, session_id)
                )

    def get_messages_for_claude(self, session: dict) -> list:
        """Return the last 16 messages (8 pairs) for Claude's context window."""
        return (session.get("messages") or [])[-16:]

    def close_session(self, session_id: str, user_id: str, ticker: str, summary: str | None):
        with _lock:
            with _conn() as c:
                c.execute("""
                    UPDATE chat_sessions
                    SET status='closed', summary=?, summarization_status='completed', last_active=?
                    WHERE session_id=?
                """, (summary, time.time(), session_id))

    def get_stale_sessions(self, timeout_minutes: int = 30) -> list:
        cutoff = time.time() - timeout_minutes * 60
        with _conn() as c:
            rows = c.execute("""
                SELECT * FROM chat_sessions
                WHERE status='active' AND last_active < ?
            """, (cutoff,)).fetchall()
        result = []
        for row in rows:
            d = dict(row)
            d["messages"] = self._load_messages(d["session_id"])
            result.append(d)
        return result

    def get_recent_summaries(self, user_id: str, ticker: str, limit: int = 2) -> list:
        ticker = ticker or ""
        with _conn() as c:
            rows = c.execute("""
                SELECT summary FROM chat_sessions
                WHERE user_id=? AND COALESCE(ticker,'')=? AND status='closed' AND summary IS NOT NULL
                ORDER BY last_active DESC LIMIT ?
            """, (user_id, ticker, limit)).fetchall()
        return [r["summary"] for r in rows]

    def get_recent_summaries_any_ticker(self, user_id: str, limit: int = 3) -> list:
        """Return recent summaries across ALL tickers — for injecting user-preference context."""
        with _conn() as c:
            rows = c.execute("""
                SELECT summary, COALESCE(ticker,'') as ticker FROM chat_sessions
                WHERE user_id=? AND summary IS NOT NULL
                ORDER BY last_active DESC LIMIT ?
            """, (user_id, limit)).fetchall()
        return [(r["summary"], r["ticker"]) for r in rows]

    def get_cached_questions(self, session_id: str, message_count: int) -> list | None:
        with _conn() as c:
            row = c.execute(
                "SELECT suggested_questions, suggested_at_count FROM chat_sessions WHERE session_id=?",
                (session_id,)
            ).fetchone()
        if not row or not row["suggested_questions"]:
            return None
        if message_count - (row["suggested_at_count"] or 0) < 2:
            try:
                return json.loads(row["suggested_questions"])
            except Exception:
                return None
        return None

    def save_suggested_questions(self, session_id: str, user_id: str, ticker: str,
                                  questions: list, count: int):
        with _lock:
            with _conn() as c:
                c.execute("""
                    UPDATE chat_sessions
                    SET suggested_questions=?, suggested_at_count=?
                    WHERE session_id=?
                """, (json.dumps(questions), count, session_id))

    def set_summarization_status(self, session_id: str, status: str):
        with _conn() as c:
            c.execute(
                "UPDATE chat_sessions SET summarization_status=? WHERE session_id=?",
                (status, session_id)
            )

    def get_summarization_status(self, session_id: str) -> str:
        with _conn() as c:
            row = c.execute(
                "SELECT summarization_status FROM chat_sessions WHERE session_id=?",
                (session_id,)
            ).fetchone()
        return row["summarization_status"] if row else "idle"

    def get_history(self, user_id: str, limit: int = 30) -> list:
        """Return recent sessions for the sidebar, newest first."""
        with _conn() as c:
            rows = c.execute("""
                SELECT s.session_id, s.ticker, s.started_at, s.last_active,
                       s.status, s.message_count, s.summary, s.chat_name,
                       (SELECT content FROM chat_messages
                        WHERE session_id=s.session_id AND role='user'
                        ORDER BY ts LIMIT 1) AS first_msg
                FROM chat_sessions s
                WHERE s.user_id=? AND s.message_count > 0
                ORDER BY s.last_active DESC LIMIT ?
            """, (user_id, limit)).fetchall()
        return [dict(r) for r in rows]

    def get_session_messages(self, session_id: str, user_id: str) -> list | None:
        """Load all messages for a session, verified to belong to user_id."""
        with _conn() as c:
            row = c.execute(
                "SELECT user_id FROM chat_sessions WHERE session_id=?",
                (session_id,)
            ).fetchone()
        if not row or row["user_id"] != user_id:
            return None
        return self._load_messages(session_id)

    def get_or_reactivate_session(self, session_id: str, user_id: str) -> dict | None:
        """Load a specific session by ID (verified to belong to user). Reactivates if closed."""
        with _lock:
            with _conn() as c:
                row = c.execute(
                    "SELECT * FROM chat_sessions WHERE session_id=? AND user_id=?",
                    (session_id, user_id)
                ).fetchone()
                if not row:
                    return None
                if dict(row)["status"] == "closed":
                    c.execute(
                        "UPDATE chat_sessions SET status='active', last_active=? WHERE session_id=?",
                        (time.time(), session_id)
                    )
        with _conn() as c:
            row = c.execute("SELECT * FROM chat_sessions WHERE session_id=?", (session_id,)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["messages"] = self._load_messages(session_id)
        return d

    def force_new_session(self, user_id: str, ticker: str) -> str:
        """Close any active session for user+ticker and return a fresh session_id."""
        ticker = ticker or ""
        with _lock:
            with _conn() as c:
                c.execute("""
                    UPDATE chat_sessions SET status='closed', last_active=?
                    WHERE user_id=? AND ticker=? AND status='active'
                """, (time.time(), user_id, ticker))
                sid = str(uuid.uuid4())
                now = time.time()
                c.execute("""
                    INSERT INTO chat_sessions
                    (session_id, user_id, ticker, started_at, last_active, status, message_count)
                    VALUES (?,?,?,?,?,'active',0)
                """, (sid, user_id, ticker, now, now))
        return sid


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
            f"Analyze this investor's behavior from the conversation below. "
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
            f"diversification_preference (\"low\"|\"medium\"|\"high\")\n\n"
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
            "diversification_preference": result.get("diversification_preference"),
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
        ticker_line = f"Stock being discussed: {ticker}\n" if ticker else ""
        prompt = (
            f"{ticker_line}Based on this conversation, suggest 4 short follow-up questions "
            f"that the USER would type to ask the AI analyst next. "
            f"Questions must be from the investor's perspective asking about the stock or market — "
            f"NOT questions asking the user about themselves. "
            f"Good examples: 'Is the valuation attractive at current levels?', "
            f"'How does the debt compare to sector peers?', "
            f"'What does the promoter holding trend say?'. "
            f"Bad examples: 'What is your investment thesis?', 'What is your position size?'. "
            f"Return ONLY a JSON array of 4 short strings, no explanation.\n\n{conv}"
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
