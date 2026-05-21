"""
chat_sessions.py — Server-side session memory for ERA chat.

Two tables in era_user.duckdb:

  era_short_term_memory
      One row per session. Holds the raw messages JSON while the session is
      active. Marked inactive when the session ends (not deleted — kept for
      audit / replay).

  era_long_term_memory
      One row per ended session. Holds the OpenAI summary generated at session
      close. Injected into future system prompts for the same user + ticker.

Session lifecycle:
  1. First message  → create row in era_short_term_memory (is_active=TRUE)
  2. Each exchange  → append to messages JSON, bump last_message_at
  3. Tab close / 30-min timeout → summarise → write era_long_term_memory row
                                             → set is_active=FALSE in short-term
"""

import json
import os
import sqlite3
import uuid
from datetime import datetime, timedelta

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "era_user.db")

MAX_HISTORY_TURNS = 20  # exchanges sent to Claude (= 40 messages)


class ChatSessionManager:
    def __init__(self, db_path: str = DB_PATH):
        self.db_path = db_path
        self._init_db()

    def _conn(self):
        con = sqlite3.connect(self.db_path, check_same_thread=False)
        con.execute("PRAGMA journal_mode=WAL")
        return con

    def _init_db(self):
        con = self._conn()
        con.executescript("""
            CREATE TABLE IF NOT EXISTS era_short_term_memory (
                session_id         TEXT PRIMARY KEY,
                user_id            TEXT NOT NULL,
                ticker             TEXT NOT NULL DEFAULT '',
                messages           TEXT NOT NULL DEFAULT '[]',
                is_active          INTEGER NOT NULL DEFAULT 1,
                created_at         TEXT NOT NULL,
                last_message_at    TEXT NOT NULL,
                ended_at           TEXT,
                message_count      INTEGER NOT NULL DEFAULT 0,
                summarization_status TEXT DEFAULT 'idle'
            );
            CREATE TABLE IF NOT EXISTS era_long_term_memory (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id    TEXT NOT NULL,
                ticker     TEXT NOT NULL DEFAULT '',
                session_id TEXT NOT NULL,
                summary    TEXT NOT NULL,
                ended_at   TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS era_suggested_questions (
                session_id         TEXT PRIMARY KEY,
                user_id            TEXT NOT NULL,
                ticker             TEXT NOT NULL DEFAULT '',
                questions          TEXT NOT NULL DEFAULT '[]',
                generated_at_count INTEGER NOT NULL DEFAULT 0
            );
        """)
        con.close()

    # ── Session lookup / creation ─────────────────────────────────────────────

    def get_active_session(self, user_id: str, ticker: str) -> dict | None:
        """Return the current active session for (user_id, ticker), or None."""
        con = self._conn()
        row = con.execute("""
            SELECT session_id, messages, message_count
            FROM era_short_term_memory
            WHERE user_id=? AND ticker=? AND is_active=1
            ORDER BY last_message_at DESC LIMIT 1
        """, [user_id, ticker]).fetchone()
        con.close()
        if not row:
            return None
        return {
            "session_id":    row[0],
            "messages":      json.loads(row[1]),
            "message_count": row[2],
        }

    def create_session(self, user_id: str, ticker: str) -> dict:
        """Insert a fresh row into era_short_term_memory and return it."""
        sid = str(uuid.uuid4())
        now = datetime.now().isoformat()
        con = self._conn()
        con.execute("""
            INSERT INTO era_short_term_memory
                (session_id, user_id, ticker, messages, is_active,
                 created_at, last_message_at, message_count)
            VALUES (?, ?, ?, '[]', 1, ?, ?, 0)
        """, [sid, user_id, ticker, now, now])
        con.commit()
        con.close()
        return {"session_id": sid, "messages": [], "message_count": 0}

    def get_or_create_session(self, user_id: str, ticker: str) -> dict:
        session = self.get_active_session(user_id, ticker)
        return session if session else self.create_session(user_id, ticker)

    # ── Summarization status tracking ─────────────────────────────────────────

    def set_summarization_status(self, session_id: str, status: str):
        """
        Set summarization status to 'idle', 'in_progress', or 'completed'.
        """
        con = self._conn()
        con.execute(
            "UPDATE era_short_term_memory SET summarization_status=? WHERE session_id=?",
            [status, session_id]
        )
        con.commit()
        con.close()

    def get_summarization_status(self, session_id: str) -> str:
        """
        Return current summarization status: 'idle', 'in_progress', or 'completed'.
        """
        con = self._conn()
        row = con.execute(
            "SELECT summarization_status FROM era_short_term_memory WHERE session_id=?",
            [session_id]
        ).fetchone()
        con.close()
        return row[0] if row else 'idle'

    # ── Message persistence ───────────────────────────────────────────────────

    def save_messages(self, session_id: str, messages: list, message_count: int):
        """
        Overwrite the messages JSON for a session with the caller-supplied list.
        Caller is responsible for appending user + assistant turns before calling.
        No re-read from DB — eliminates read-modify-write race conditions.
        Retries up to 3 times on transient DuckDB write conflicts.
        """
        import time
        import traceback

        now           = datetime.now().isoformat()
        messages_json = json.dumps(messages)
        sid_short     = (session_id or "")[:8]

        for attempt in range(3):
            try:
                con = self._conn()
                con.execute("""
                    UPDATE era_short_term_memory
                    SET messages=?, message_count=?, last_message_at=?
                    WHERE session_id=?
                """, [messages_json, message_count, now, session_id])
                con.commit()
                con.close()
                print(
                    f"[Sessions] Saved {sid_short}: {len(messages)} msgs, "
                    f"count={message_count} (attempt {attempt + 1})",
                    flush=True,
                )
                return
            except Exception as e:
                print(
                    f"[Sessions] save_messages attempt {attempt + 1}/3 FAILED "
                    f"(session={sid_short}): {e}",
                    flush=True,
                )
                traceback.print_exc()
                try:
                    con.close()
                except Exception:
                    pass
                if attempt < 2:
                    time.sleep(0.15 * (attempt + 1))

        print(f"[Sessions] save_messages GAVE UP for session={sid_short}", flush=True)

    def get_messages_for_claude(self, session: dict) -> list:
        """Trim to last MAX_HISTORY_TURNS exchanges for the Claude messages array."""
        msgs = session.get("messages", [])
        max_items = MAX_HISTORY_TURNS * 2
        return msgs[-max_items:] if len(msgs) > max_items else msgs

    # ── Session ending ────────────────────────────────────────────────────────

    def close_session(self, session_id: str, user_id: str, ticker: str, summary: str | None):
        """
        Mark era_short_term_memory row as inactive and always write era_long_term_memory row.
        """
        now = datetime.now().isoformat()
        con = self._conn()
        con.execute("""
            UPDATE era_short_term_memory
            SET is_active=0, ended_at=?, summarization_status='completed'
            WHERE session_id=?
        """, [now, session_id])
        # Always create LTM row (even if summary is empty - indicates no API key)
        ltm_summary = summary or "[Session ended; summary unavailable - check OPENAI_API_KEY]"
        con.execute("""
            INSERT INTO era_long_term_memory (user_id, ticker, session_id, summary, ended_at)
            VALUES (?, ?, ?, ?, ?)
        """, [user_id, ticker, session_id, ltm_summary, now])
        con.commit()
        con.close()
        print(f"[Sessions] Closed {session_id[:8]} LTM saved (summary: {'yes' if summary else 'no'})", flush=True)

    def get_stale_sessions(self, timeout_minutes: int = 30) -> list:
        """Return active sessions with no activity in the last N minutes."""
        cutoff = (datetime.now() - timedelta(minutes=timeout_minutes)).isoformat()
        con = self._conn()
        rows = con.execute("""
            SELECT session_id, user_id, ticker, messages
            FROM era_short_term_memory
            WHERE is_active=1 AND last_message_at < ?
        """, [cutoff]).fetchall()
        con.close()
        return [
            {
                "session_id": r[0],
                "user_id":    r[1],
                "ticker":     r[2],
                "messages":   json.loads(r[3]),
            }
            for r in rows
        ]

    # ── Long-term memory retrieval ────────────────────────────────────────────

    def get_recent_summaries(self, user_id: str, ticker: str, limit: int = 2) -> list:
        """Return the most recent summaries from era_long_term_memory for this user+ticker."""
        con = self._conn()
        rows = con.execute("""
            SELECT summary FROM era_long_term_memory
            WHERE user_id=? AND ticker=?
            ORDER BY ended_at DESC LIMIT ?
        """, [user_id, ticker, limit]).fetchall()
        con.close()
        return [r[0] for r in rows]

    # ── Suggested questions ───────────────────────────────────────────────────

    def get_cached_questions(self, session_id: str, current_count: int) -> list | None:
        """
        Return cached questions if fewer than 2 new exchanges have happened
        since the last generation. Returns None when regeneration is due.
        """
        con = self._conn()
        row = con.execute(
            "SELECT questions, generated_at_count FROM era_suggested_questions WHERE session_id=?",
            [session_id]
        ).fetchone()
        con.close()
        if not row:
            return None
        if current_count < row[1] + 2:
            return json.loads(row[0])
        return None  # stale — caller should regenerate

    def save_suggested_questions(
        self, session_id: str, user_id: str, ticker: str,
        questions: list, count: int
    ):
        """Upsert the generated questions and the count they were generated at."""
        con = self._conn()
        con.execute("""
            INSERT INTO era_suggested_questions
                (session_id, user_id, ticker, questions, generated_at_count)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT (session_id) DO UPDATE SET
                questions          = excluded.questions,
                generated_at_count = excluded.generated_at_count
        """, [session_id, user_id, ticker, json.dumps(questions), count])
        con.commit()
        con.close()


# ── Question generation via OpenAI ───────────────────────────────────────────

def generate_suggested_questions(messages: list, ticker: str = "") -> list:
    """
    Generate 4 contextual follow-up questions using Claude Haiku.
    Returns [] if ANTHROPIC_API_KEY is not set or on any error.
    """
    if not messages:
        return []
    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not api_key:
        return []
    try:
        from anthropic import Anthropic
        client = Anthropic(api_key=api_key)
        transcript = "\n".join(
            f"{m['role'].upper()}: {m['content'][:400]}"
            for m in messages[-10:]
        )
        stock_hint = f" about {ticker}" if ticker else ""
        print(f"[Sessions] Generating questions for {len(messages)} messages, ticker={ticker}", flush=True)
        resp = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=300,
            system=(
                f"Generate follow-up research questions for an Indian stock market chat{stock_hint}. "
                "Return exactly 4 short questions the investor might ask next. "
                "Focus on: gaps in the analysis, deeper dives on topics already mentioned, "
                "comparisons not yet covered. "
                "Each question max 65 characters, conversational tone, no asterisks. "
                "Return as JSON: {\"questions\": [\"q1\", \"q2\", \"q3\", \"q4\"]}"
            ),
            messages=[
                {"role": "user", "content": f"Conversation so far:\n\n{transcript}"},
            ],
        )
        print(f"[Sessions] Claude response: {resp.content[0].text[:200]}", flush=True)
        try:
            text = resp.content[0].text.strip()
            # Handle markdown-wrapped JSON (```json ... ```)
            if text.startswith('```'):
                # Extract JSON between backticks
                text = text.split('```')[1]
                if text.startswith('json'):
                    text = text[4:]  # Remove 'json' language identifier
                text = text.strip()
            data = json.loads(text)
            qs = data.get("questions", [])
            result = [q.strip() for q in qs[:4] if q.strip()]
            print(f"[Sessions] Parsed {len(result)} questions", flush=True)
            return result
        except (json.JSONDecodeError, KeyError, IndexError) as e:
            print(f"[Sessions] JSON parsing failed: {e}, raw: {resp.content[0].text[:200]}", flush=True)
            return []
    except Exception as e:
        print(f"[Sessions] Question generation failed: {e}", flush=True)
        import traceback
        traceback.print_exc()
        return []


# ── Summarization via Claude Haiku ──────────────────────────────────────────

def summarize_session(messages: list, ticker: str = "") -> str:
    """
    Summarize a session using Claude Haiku.
    Returns '' if ANTHROPIC_API_KEY is not set or on any error.
    """
    if not messages:
        return ""
    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not api_key:
        print("[Sessions] ANTHROPIC_API_KEY not set - using fallback summary", flush=True)
        return ""
    try:
        from anthropic import Anthropic
        client = Anthropic(api_key=api_key)
        transcript = "\n".join(
            f"{m['role'].upper()}: {m['content'][:600]}"
            for m in messages[-30:]
        )
        stock_hint = f" about {ticker}" if ticker else ""
        resp = client.messages.create(
            model="claude-haiku-4-5-20251001",
<<<<<<< HEAD
            max_tokens=100,
            system=(
                f"Extract ONLY the stocks discussed and user's research intent{stock_hint}. "
                "One sentence maximum. This is a USER BEHAVIOR LOG, not investment analysis. "
                "DO NOT include: analysis, thesis, concerns, entry prices, key facts, dividends, "
                "valuation details, comparisons, recommendations, questions, or what was left open. "
                "DO NOT act like a chatbot or summarize the discussion. "
                "Format: 'Discussed [STOCK1], [STOCK2]... User focus: [one-word or two-word research area]'. "
                "Examples: "
                "'Discussed INFY, TCS. User focus: valuation.', interested sector: [sector] (if and only if the user talked about two stocks from the same sector)"
                "'Discussed RELIANCE. User focus: dividend.' "
                "'Discussed MARUTI, HYUNDAI. User focus: comparison.' "
                "Use only the stock tickers and minimal context about what the user was researching."
=======
            max_tokens=500,
            system=(
                f"Summarize this stock research chat{stock_hint}. "
                "In 3-5 sentences extract: which stock was discussed, key facts "
                "(buy price, quantity, thesis, concerns, time horizon), "
                "and what was resolved or left open. "
                "Use past tense. Be specific with numbers if mentioned."
>>>>>>> main
            ),
            messages=[
                {"role": "user", "content": transcript},
            ],
        )
        return resp.content[0].text.strip()
    except Exception as e:
        print(f"[Sessions] Summarization failed: {e}", flush=True)
        return ""


# ── Singleton ─────────────────────────────────────────────────────────────────

_manager: ChatSessionManager | None = None


def get_session_manager() -> ChatSessionManager:
    global _manager
    if _manager is None:
        _manager = ChatSessionManager()
    return _manager
