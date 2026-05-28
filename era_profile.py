#!/usr/bin/env python3
"""
ERA Investor DNA Engine
=======================
Stores every interaction, analyses patterns, and builds a hyper-personalised
investor profile that makes ERA smarter with every conversation.

Tables (in era_user.duckdb):
  era_conversations    — every ERA chat turn
  era_stock_views      — every stock loaded in the dashboard
  era_portfolio_snapshots — daily holdings snapshots
  era_user_profile     — inferred investor DNA traits

Usage:
  from era_profile import Profile
  p = Profile()
  p.log_conversation(ticker, question, answer, question_type)
  p.log_stock_view(ticker, held, price)
  p.take_portfolio_snapshot(holdings)
  dna = p.get_dna_context()   # inject into ERA prompt
"""

import os, json, math, re, sqlite3
from datetime import datetime, date, timedelta
from typing import Optional

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "era-server", "era_user.db")


# ── Question type classifier ──────────────────────────────────────────────────
_Q_PATTERNS = {
    "valuation":    ["cheap", "expensive", "overvalued", "undervalued", "fair value",
                     "intrinsic", "p/e", "pe ratio", "ev/ebitda", "price to", "worth",
                     "valued", "multiple", "target price", "dcf"],
    "fundamentals": ["revenue", "profit", "ebitda", "fcf", "debt", "cash", "margin",
                     "growth", "eps", "earnings", "balance sheet", "cash flow",
                     "return on", "roe", "roce", "capex", "depreciation"],
    "portfolio":    ["hold", "sell", "buy more", "average", "exit", "add more",
                     "i bought", "i hold", "my portfolio", "my holding", "i'm down",
                     "i'm up", "should i", "book profit", "stop loss", "cut loss"],
    "comparison":   ["vs ", "versus", "compare", "peer", "competitor", "better than",
                     "worse than", "sector", "industry", "benchmark", "nifty"],
    "news":         ["news", "recent", "happened", "why did", "fell", "rose", "jump",
                     "crash", "announcement", "results", "quarterly", "rbi", "budget",
                     "government", "regulation", "management"],
    "macro":        ["interest rate", "inflation", "rbi", "fed", "gdp", "economy",
                     "recession", "rate cut", "rate hike", "rupee", "dollar", "oil"],
    "technical":    ["support", "resistance", "moving average", "rsi", "macd",
                     "breakout", "chart", "trend", "52 week", "all time high"],
}

def classify_question(text: str) -> str:
    """Return the most likely question type based on keyword matching."""
    text_lower = text.lower()
    scores = {qtype: 0 for qtype in _Q_PATTERNS}
    for qtype, keywords in _Q_PATTERNS.items():
        for kw in keywords:
            if kw in text_lower:
                scores[qtype] += 1
    best = max(scores, key=scores.get)
    return best if scores[best] > 0 else "general"


def classify_sentiment(text: str) -> str:
    """Infer the emotional tone of the question."""
    text_lower = text.lower()
    anxiety  = ["worried", "concerned", "scared", "panic", "down", "loss",
                "falling", "crash", "should i sell", "cut loss", "stop loss"]
    bullish  = ["opportunity", "buying", "add more", "average down", "conviction",
                "strong", "growing", "upside", "target"]
    bearish  = ["sell", "exit", "book profit", "overvalued", "expensive", "risky"]
    curious  = ["what", "how", "why", "explain", "tell me", "understand"]

    if any(w in text_lower for w in anxiety):  return "anxious"
    if any(w in text_lower for w in bullish):   return "bullish"
    if any(w in text_lower for w in bearish):   return "bearish"
    if any(w in text_lower for w in curious):   return "curious"
    return "neutral"


# ── Profile class ─────────────────────────────────────────────────────────────
class Profile:
    def __init__(self, db_path: str = DB_PATH, user_id: str = "default"):
        self.db_path = db_path
        self.user_id = user_id
        self._init_db()

    def _conn(self):
        con = sqlite3.connect(self.db_path, check_same_thread=False)
        con.execute("PRAGMA journal_mode=WAL")
        return con

    def _init_db(self):
        con = self._conn()
        con.executescript("""
            CREATE TABLE IF NOT EXISTS era_conversations (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                ts            TEXT DEFAULT (datetime('now')),
                ticker        TEXT,
                question      TEXT,
                answer        TEXT,
                question_type TEXT,
                sentiment     TEXT
            );
            CREATE TABLE IF NOT EXISTS era_stock_views (
                id      INTEGER PRIMARY KEY AUTOINCREMENT,
                ts      TEXT DEFAULT (datetime('now')),
                ticker  TEXT,
                held    INTEGER,
                price   REAL,
                session TEXT
            );
            CREATE TABLE IF NOT EXISTS era_portfolio_snapshots (
                snapshot_date  TEXT PRIMARY KEY,
                holdings_json  TEXT,
                total_value    REAL,
                total_invested REAL,
                total_pnl_pct  REAL
            );
            CREATE TABLE IF NOT EXISTS era_user_profile (
                trait      TEXT PRIMARY KEY,
                value      TEXT,
                confidence REAL,
                evidence   TEXT,
                updated_at TEXT DEFAULT (datetime('now'))
            );
        """)
        con.close()

    # ── Logging ───────────────────────────────────────────────────────────────

    def log_conversation(self, ticker: str, question: str, answer: str,
                         question_type: str = None, sentiment: str = None):
        qtype = question_type or classify_question(question)
        sent  = sentiment     or classify_sentiment(question)
        con = self._conn()
        con.execute("""
            INSERT INTO era_conversations (ticker, question, answer, question_type, sentiment, user_id)
            VALUES (?, ?, ?, ?, ?, ?)
        """, [ticker or "", question[:5000], answer[:10000], qtype, sent, self.user_id])
        con.commit()
        con.close()

    def log_stock_view(self, ticker: str, held: bool = False,
                       price: float = None, session: str = ""):
        con = self._conn()
        con.execute("""
            INSERT INTO era_stock_views (ticker, held, price, session, user_id)
            VALUES (?, ?, ?, ?, ?)
        """, [ticker, held, price, session, self.user_id])
        con.commit()
        con.close()

    def take_portfolio_snapshot(self, holdings: list):
        """Store a daily snapshot of holdings. Safe to call multiple times per day."""
        if not holdings:
            return
        today = date.today().isoformat()
        total_v = sum(h.get("current_value", 0) for h in holdings)
        total_i = sum(h.get("invested_value", 0) for h in holdings)
        pnl_pct = (total_v - total_i) / total_i * 100 if total_i > 0 else 0
        con = self._conn()
        # Use INSERT OR REPLACE (ON CONFLICT) to update if already exists today
        con.execute("""
            INSERT INTO era_portfolio_snapshots
                (snapshot_date, holdings_json, total_value, total_invested, total_pnl_pct, user_id)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT (snapshot_date) DO UPDATE SET
                holdings_json  = excluded.holdings_json,
                total_value    = excluded.total_value,
                total_invested = excluded.total_invested,
                total_pnl_pct  = excluded.total_pnl_pct
        """, [today, json.dumps(holdings), total_v, total_i, pnl_pct, self.user_id])
        con.commit()
        con.close()

    # ── Profile engine ────────────────────────────────────────────────────────

    def rebuild_profile(self):
        """
        Analyse all stored interactions and update era_user_profile.
        Called automatically after every 10 conversations or on demand.
        """
        con = self._conn()
        traits = {}

        # ── 1. Question style → investing style ──────────────────────────────
        qtypes = con.execute("""
            SELECT question_type, COUNT(*) as n
            FROM era_conversations
            WHERE user_id=?
            GROUP BY question_type ORDER BY n DESC
        """, [self.user_id]).fetchall()
        if qtypes:
            top_type = qtypes[0][0]
            total_q  = sum(r[1] for r in qtypes)
            type_map = {
                "valuation":    "value-focused",
                "fundamentals": "fundamentals-driven",
                "technical":    "technically-oriented",
                "news":         "news-sensitive",
                "macro":        "macro-aware",
                "portfolio":    "portfolio-centric",
            }
            if top_type in type_map and total_q >= 5:
                pct = next(r[1] for r in qtypes if r[0] == top_type) / total_q
                traits["question_style"] = (
                    type_map[top_type],
                    min(pct, 0.95),
                    f"{int(pct*100)}% of questions are {top_type}-type"
                )

        # ── 2. Sentiment pattern → risk behaviour ────────────────────────────
        sentiments = con.execute("""
            SELECT sentiment, COUNT(*) as n FROM era_conversations
            WHERE user_id=?
            GROUP BY sentiment ORDER BY n DESC
        """, [self.user_id]).fetchall()
        sent_dict = {r[0]: r[1] for r in sentiments}
        total_s   = sum(sent_dict.values()) or 1
        anxious_pct = sent_dict.get("anxious", 0) / total_s
        if total_s >= 10:
            if anxious_pct > 0.35:
                traits["risk_behaviour"] = (
                    "anxiety-prone — asks ERA frequently when stocks are down",
                    min(anxious_pct * 2, 0.9),
                    f"{int(anxious_pct*100)}% of questions show anxiety signals"
                )
            elif sent_dict.get("bullish", 0) / total_s > 0.3:
                traits["risk_behaviour"] = (
                    "conviction buyer — tends to look for reasons to hold or add",
                    0.7,
                    f"{int(sent_dict.get('bullish',0)/total_s*100)}% bullish-sentiment questions"
                )
            else:
                traits["risk_behaviour"] = (
                    "analytical — asks ERA for data before acting",
                    0.65,
                    "balanced mix of sentiment types"
                )

        # ── 3. Stock obsession → potential confirmation bias ──────────────────
        top_asked = con.execute("""
            SELECT ticker, COUNT(*) as n FROM era_conversations
            WHERE ticker != '' AND user_id=?
            GROUP BY ticker ORDER BY n DESC LIMIT 5
        """, [self.user_id]).fetchall()
        if top_asked and top_asked[0][1] >= 5:
            most_asked_sym = top_asked[0][0]
            most_asked_n   = top_asked[0][1]
            traits["most_researched_stock"] = (
                f"{most_asked_sym} ({most_asked_n} questions)",
                0.99,
                "most frequently asked about stock"
            )

        # ── 4. Research-to-hold ratio → decisiveness ─────────────────────────
        viewed_not_held = con.execute("""
            SELECT COUNT(DISTINCT ticker) FROM era_stock_views WHERE held = false AND user_id=?
        """, [self.user_id]).fetchone()[0]
        viewed_held = con.execute("""
            SELECT COUNT(DISTINCT ticker) FROM era_stock_views WHERE held = true AND user_id=?
        """, [self.user_id]).fetchone()[0]
        if viewed_not_held + viewed_held >= 10:
            ratio = viewed_not_held / (viewed_held + 1)
            if ratio > 4:
                traits["research_style"] = (
                    f"researches broadly — views {viewed_not_held} stocks vs {viewed_held} held",
                    0.8,
                    "high research-to-hold ratio suggests careful/selective buyer"
                )

        # ── 5. Portfolio concentration ────────────────────────────────────────
        latest_snap = con.execute("""
            SELECT holdings_json FROM era_portfolio_snapshots
            WHERE user_id=?
            ORDER BY snapshot_date DESC LIMIT 1
        """, [self.user_id]).fetchone()
        if latest_snap:
            holdings = json.loads(latest_snap[0])
            if holdings:
                total_v    = sum(h.get("current_value", 0) for h in holdings)
                top3_v     = sum(h.get("current_value", 0)
                                  for h in sorted(holdings,
                                                  key=lambda x: -x.get("current_value", 0))[:3])
                concentration = top3_v / total_v * 100 if total_v > 0 else 0
                if concentration > 60:
                    traits["concentration_style"] = (
                        f"high conviction — top 3 positions = {concentration:.0f}% of portfolio",
                        0.9,
                        f"top 3 holdings are {concentration:.0f}% of total value"
                    )
                else:
                    traits["concentration_style"] = (
                        f"diversified — top 3 positions = {concentration:.0f}% of portfolio",
                        0.85,
                        f"portfolio spread across {len(holdings)} positions"
                    )

        # ── 6. Best/worst performing sectors ──────────────────────────────────
        if latest_snap:
            holdings = json.loads(latest_snap[0])
            sector_pnl = {}
            for h in holdings:
                s   = h.get("sector") or "Unknown"
                pnl = h.get("pnl_pct", 0)
                if s not in sector_pnl:
                    sector_pnl[s] = []
                sector_pnl[s].append(pnl)
            if sector_pnl:
                sector_avg = {s: sum(v)/len(v) for s, v in sector_pnl.items() if len(v) >= 1}
                if sector_avg:
                    best_s  = max(sector_avg, key=sector_avg.get)
                    worst_s = min(sector_avg, key=sector_avg.get)
                    traits["best_sector"] = (
                        f"{best_s} ({sector_avg[best_s]:+.1f}% avg P&L)",
                        0.85,
                        "sector with best portfolio performance"
                    )
                    traits["worst_sector"] = (
                        f"{worst_s} ({sector_avg[worst_s]:+.1f}% avg P&L)",
                        0.85,
                        "sector with weakest portfolio performance"
                    )

        # ── 7. Portfolio trend ────────────────────────────────────────────────
        snaps = con.execute("""
            SELECT snapshot_date, total_pnl_pct FROM era_portfolio_snapshots
            WHERE user_id=?
            ORDER BY snapshot_date DESC LIMIT 30
        """, [self.user_id]).fetchall()
        if len(snaps) >= 7:
            recent = [r[1] for r in snaps[:7]]
            older  = [r[1] for r in snaps[7:]]
            if older:
                trend = sum(recent)/len(recent) - sum(older)/len(older)
                traits["portfolio_momentum"] = (
                    "improving" if trend > 0 else "declining",
                    min(abs(trend) / 10, 0.9),
                    f"P&L trend: {trend:+.1f}% over last 30 days"
                )

        # Write to DB
        now = datetime.now().isoformat()
        for trait, (value, confidence, evidence) in traits.items():
            con.execute("""
                INSERT INTO era_user_profile (trait, value, confidence, evidence, updated_at, user_id)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT (user_id, trait) DO UPDATE SET
                    value      = excluded.value,
                    confidence = excluded.confidence,
                    evidence   = excluded.evidence,
                    updated_at = excluded.updated_at
            """, [trait, value, confidence, evidence, now, self.user_id])

        con.close()
        return traits

    def get_profile(self) -> dict:
        con = self._conn()
        rows = con.execute("""
            SELECT trait, value, confidence, evidence
            FROM era_user_profile WHERE user_id=? ORDER BY confidence DESC
        """, [self.user_id]).fetchall()
        con.close()
        return {r[0]: {"value": r[1], "confidence": r[2], "evidence": r[3]}
                for r in rows}

    def get_dna_context(self) -> str:
        """
        Return a compact investor DNA string to inject into ERA's system prompt.
        Only includes high-confidence traits (>0.6).
        """
        profile = self.get_profile()
        if not profile:
            return ""

        lines = ["\n=== INVESTOR DNA PROFILE ==="]
        lines.append("ERA has observed the following about this investor "
                     "(use this to personalise every answer):")

        for trait, data in profile.items():
            if data["confidence"] >= 0.6:
                lines.append(f"  • {trait.replace('_',' ').title()}: {data['value']}")

        # Add interaction stats
        con = self._conn()
        total_q = con.execute("SELECT COUNT(*) FROM era_conversations WHERE user_id=?", [self.user_id]).fetchone()[0]
        total_v = con.execute("SELECT COUNT(DISTINCT ticker) FROM era_stock_views WHERE user_id=?", [self.user_id]).fetchone()[0]
        snap_count = con.execute("SELECT COUNT(*) FROM era_portfolio_snapshots WHERE user_id=?", [self.user_id]).fetchone()[0]
        con.close()

        lines.append(f"\n  Total ERA conversations: {total_q}")
        lines.append(f"  Unique stocks researched: {total_v}")
        lines.append(f"  Portfolio snapshots: {snap_count} days")
        lines.append("=== END DNA ===\n")
        return "\n".join(lines)

    def get_nudges(self, holdings: list, db_path: str) -> list:
        """
        Generate proactive insights based on portfolio + interaction history.
        Returns list of nudge strings for the dashboard.
        """
        nudges = []
        con_p = self._conn()

        try:
            import duckdb as _duckdb
            con_m = _duckdb.connect(db_path, read_only=True)

            for h in holdings:
                sym = h["symbol"]
                avg = h["avg_price"]
                cur = h["current_price"]
                pnl = h["pnl_pct"]

                # Nudge 1: Stock asked about repeatedly while in loss
                ask_count = con_p.execute("""
                    SELECT COUNT(*) FROM era_conversations
                    WHERE ticker=? AND user_id=? AND ts >= datetime('now', '-14 days')
                """, [sym, self.user_id]).fetchone()[0]

                if ask_count >= 4 and pnl < -5:
                    nudges.append({
                        "type": "behaviour",
                        "ticker": sym,
                        "message": f"You've asked ERA about {sym} {ask_count} times "
                                   f"in 2 weeks while it's down {pnl:.1f}%. "
                                   f"That's a stress signal — worth deciding your exit "
                                   f"or conviction level clearly."
                    })

                # Nudge 2: Promoter holding change (market DB — stays DuckDB)
                sh = con_m.execute("""
                    SELECT quarter_end, promoter_pct FROM shareholding
                    WHERE symbol=? ORDER BY quarter_end DESC LIMIT 2
                """, [sym]).fetchall()
                if len(sh) == 2:
                    delta = (sh[0][1] or 0) - (sh[1][1] or 0)
                    if abs(delta) >= 1.5:
                        direction = "increased" if delta > 0 else "reduced"
                        nudges.append({
                            "type": "alert",
                            "ticker": sym,
                            "message": f"{sym}: Promoter {direction} holding by "
                                       f"{abs(delta):.1f}% last quarter. "
                                       f"You hold this — worth noting."
                        })

                # Nudge 3: Near 52-week high/low (market DB — stays DuckDB)
                rng = con_m.execute("""
                    SELECT MAX(high), MIN(low) FROM prices
                    WHERE symbol=? AND date >= CURRENT_DATE - INTERVAL 365 DAYS
                """, [sym]).fetchone()
                if rng and rng[0] and rng[1]:
                    high_52w, low_52w = rng
                    if cur >= high_52w * 0.97:
                        nudges.append({
                            "type": "price",
                            "ticker": sym,
                            "message": f"{sym} is within 3% of its 52-week high "
                                       f"(₹{high_52w:,.2f}). You're up {pnl:+.1f}%."
                        })
                    elif cur <= low_52w * 1.05:
                        nudges.append({
                            "type": "price",
                            "ticker": sym,
                            "message": f"{sym} is near its 52-week low "
                                       f"(₹{low_52w:,.2f}). You're at {pnl:+.1f}% P&L."
                        })

            con_m.close()

        except Exception:
            pass

        con_p.close()
        return nudges[:5]

    def conversation_count(self) -> int:
        con = self._conn()
        n = con.execute("SELECT COUNT(*) FROM era_conversations WHERE user_id=?", [self.user_id]).fetchone()[0]
        con.close()
        return n

    def questions_asked_recently(self, within_n: int = 5) -> bool:
        """
        Returns True if ERA asked a question in the last N conversation turns.
        Detected by checking if the answer text ends with '?'
        """
        con = self._conn()
        recent = con.execute("""
            SELECT answer FROM era_conversations
            WHERE user_id=?
            ORDER BY ts DESC LIMIT ?
        """, [self.user_id, within_n]).fetchall()
        con.close()
        for (answer,) in recent:
            if answer and answer.rstrip().endswith("?"):
                return True
        return False

    def get_question_context(self) -> str:
        """
        Returns a context string for ERA's prompt about question-asking state.
        Tells ERA how many conversations since it last asked, and what profile
        gaps still exist.
        """
        profile = self.get_profile()
        known_traits = set(profile.keys())

        gaps = []
        if "investment_horizon" not in known_traits:
            gaps.append("investment horizon (short-term trade vs long-term hold)")
        if "question_style" not in known_traits:
            gaps.append("what aspects of a stock matter most to them")
        if "risk_behaviour" not in known_traits:
            gaps.append("how they handle losses")

        recently_asked = self.questions_asked_recently(within_n=5)
        total_q = self.conversation_count()

        ctx = f"\nQuestion state: {'Asked recently — do NOT ask again yet.' if recently_asked else 'Have not asked recently — ok to ask if moment is right.'}"
        ctx += f" Total conversations: {total_q}."

        if gaps and not recently_asked and total_q >= 3:
            ctx += f"\nProfile gaps worth filling (if natural): {', '.join(gaps[:2])}."

        return ctx

    def extract_answer_insights(self, question: str, answer: str):
        """
        Extract and store investor profile signals from any user message.
        Called for every user message — signals are captured whether user is
        responding to a direct question or volunteering info unprompted.
        """
        a = answer.lower()
        snippet = f"User said: '{answer[:120]}'"

        # ── Investment horizon ────────────────────────────────────────────────
        if any(w in a for w in ["long term", "long-term", "5 year", "10 year",
                                 "hold for years", "retirement", "wealth creation",
                                 "compounding", "very long"]):
            self._store_trait("investment_horizon", "long-term (3+ years)", 0.85, snippet)
        elif any(w in a for w in ["3 year", "3-year", "few years", "medium term",
                                   "2 year", "hold for"]):
            self._store_trait("investment_horizon", "medium-term (1–3 years)", 0.8, snippet)
        elif any(w in a for w in ["short term", "short-term", "trading", "swing",
                                   "6 month", "1 year", "quick profit", "momentum"]):
            self._store_trait("investment_horizon", "short-to-medium term (< 1 year)", 0.85, snippet)

        # ── Risk preference ───────────────────────────────────────────────────
        conservative_signals = ["safe", "conservative", "low risk", "stable", "protect capital",
                                 "sleep well", "no volatility", "steady", "secure",
                                 "not comfortable with risk", "uncomfortable with risk",
                                 "don't like risk", "avoid risk", "risk averse"]
        growth_signals = ["aggressive", "high risk", "comfortable with risk", "multibagger",
                          "10x", "high return", "big upside", "growth investor",
                          "risk taker", "volatile is fine", "ok with risk", "fine with risk",
                          "not risk averse", "comfortable with volatility"]
        if any(w in a for w in conservative_signals):
            self._store_trait("stated_risk_preference", "conservative — prefers stability",
                              0.9, snippet)
        elif any(w in a for w in growth_signals):
            self._store_trait("stated_risk_preference", "growth-oriented — comfortable with risk",
                              0.9, snippet)

        # ── Primary focus ─────────────────────────────────────────────────────
        dividend_signals = ["dividend", "income", "yield", "regular income", "cash flow"]
        growth_focus     = ["growth stock", "revenue growth", "market share", "expanding",
                            "high growth", "growth story", "growth play"]
        value_signals    = ["value investing", "value investor", "undervalued", "margin of safety",
                            "cheap stock", "low pe", "low p/e", "below fair value"]
        if any(w in a for w in dividend_signals):
            self._store_trait("primary_focus", "dividend income", 0.8, snippet)
        elif any(w in a for w in growth_focus):
            self._store_trait("primary_focus", "business growth", 0.8, snippet)
        elif any(w in a for w in value_signals):
            self._store_trait("primary_focus", "value investing", 0.8, snippet)

    def _store_trait(self, trait: str, value: str, confidence: float, evidence: str):
        con = self._conn()
        con.execute("""
            INSERT INTO era_user_profile (trait, value, confidence, evidence, updated_at, user_id)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT (user_id, trait) DO UPDATE SET
                value      = excluded.value,
                confidence = excluded.confidence,
                evidence   = excluded.evidence,
                updated_at = excluded.updated_at
        """, [trait, value, confidence, evidence, datetime.now().isoformat(), self.user_id])
        con.commit()
        con.close()


# ── Module-level factory (per-user, no singleton) ────────────────────────────
def get_profile(user_id: str = "default") -> Profile:
    """Return a fresh Profile scoped to the given user_id. Lightweight — no caching needed."""
    return Profile(user_id=user_id)
