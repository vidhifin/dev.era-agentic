"""
ERA Recommendation Engine v2 -- Layer 0 User Universe Builder.
Logic sourced from ERA_Sector_Filter_Framework.xlsx (hardcoded).
Do not apply generic cutoffs. See FOUR RULES in stock_picker.py.

Layer 0 defines the CANDIDATE POOL fed into the screener.
The screener never sees stocks outside this pool (unless the pool is empty,
in which case recommendations_route.py falls back to the full universe).

Two signals are combined -- BOTH matter:
  Search history  -- what stocks the user has explicitly looked up.
                     Explicit, low-friction intent: the user wanted data.
  Chat history    -- what stocks the user has discussed with ERA.
                     Deeper engagement: the user was thinking hard enough
                     to ask questions, analyse, or compare. A stock discussed
                     in 10 messages carries more conviction than a single glance.

Both signals are merged into a single weighted signal_score per ticker.
The ranked result becomes Priority 1 (directly-interacted tickers).
Priority 2 expands to sector + industry peers of P1.

Signal score formula (hardcoded):
  raw_score = (search_count   x 1.0)           -- explicit search = direct intent
            + (view_count     x 0.8)           -- page view (can be incidental; slightly lower)
            + (chat_sessions  x 3.0)           -- full chat = strongest conviction signal
            + (min(total_messages, 30) x 0.5)  -- chat depth compounds session signal

  recency_multiplier = max(0.3, 1.0 - (days_since_last_interaction / 60) x 0.7)
    linear decay: 1.0 (today) -> 0.3 (60 days ago)

  signal_score = raw_score x recency_multiplier
"""

import time

from sqlalchemy import func, select, text

from db.engine import SessionLocal
from db.models import AnalyticsEvent, ChatSession, EraStockView

# ---------------------------------------------------------------------------
# CONFIG
# ---------------------------------------------------------------------------
# 60-day lookback window for all signals
SIGNAL_WINDOW_DAYS = 60


# ---------------------------------------------------------------------------
# SOURCE A -- Platform searches  (era_analytics.db -> events)
# Only 'stock_search' events; 'stock_view' events are captured in Source B.
# Analytics events use session_id, not user_id -- queried globally.
# For a single-user install this is correct. Multi-user gets a slight global
# bias, which is still a useful platform-interest signal.
# ---------------------------------------------------------------------------

def _query_analytics_events(user_id: str) -> dict:
    """Return {ticker: {search_count, last_searched_ts}} from the Postgres events table.

    events.created_at is stored as text but is timestamptz-castable (matches
    analytics_route's time math). Analytics events key on session_id, not user_id,
    so this is a GLOBAL stock_search signal — correct for a single-user install,
    a slight global bias for multi-user (still a useful platform-interest signal).
    """
    try:
        with SessionLocal() as s:
            rows = s.execute(
                text(
                    "SELECT symbol, COUNT(*) AS search_count, "
                    "       EXTRACT(EPOCH FROM MAX(created_at::timestamptz)) AS last_ts "
                    "FROM events "
                    "WHERE event_type = 'stock_search' "
                    "  AND symbol IS NOT NULL AND symbol <> '' "
                    "  AND created_at::timestamptz >= now() - make_interval(days => :days) "
                    "GROUP BY symbol"
                ),
                {"days": SIGNAL_WINDOW_DAYS},
            ).all()
        return {
            r[0]: {"search_count": r[1], "last_searched_ts": float(r[2] or 0.0)}
            for r in rows
        }
    except Exception as e:
        print("[user_signals] analytics events error: {}".format(e), flush=True)
        return {}


# ---------------------------------------------------------------------------
# SOURCE B -- Stock page views  (era_user.db -> era_stock_views)
# ---------------------------------------------------------------------------

def _query_stock_views(user_id: str) -> dict:
    """Return {ticker: {view_count, last_viewed_ts}} from era_stock_views (60-day window)."""
    cutoff = time.time() - SIGNAL_WINDOW_DAYS * 86400
    try:
        with SessionLocal() as s:
            rows = s.execute(
                select(
                    EraStockView.ticker,
                    func.count().label("view_count"),
                    func.max(EraStockView.viewed_at).label("last_viewed"),
                )
                .where(
                    EraStockView.user_id == user_id,
                    EraStockView.viewed_at > cutoff,
                    EraStockView.ticker.isnot(None),
                    EraStockView.ticker != "",
                )
                .group_by(EraStockView.ticker)
            ).all()
        return {
            r[0]: {"view_count": r[1], "last_viewed_ts": float(r[2] or 0)}
            for r in rows
        }
    except Exception as e:
        print("[user_signals] stock_views error: {}".format(e), flush=True)
        return {}


# ---------------------------------------------------------------------------
# SOURCE C -- Chat sessions  (era_user.db -> chat_sessions)
# chat_sessions x 3.0 is the highest-weighted signal: a full conversation
# about a stock signals real conviction, not just a passing glance.
# total_messages x 0.5 (capped at 30) compounds depth on top of sessions.
# ---------------------------------------------------------------------------

def _query_chat_sessions(user_id: str) -> dict:
    """Return {ticker: {chat_sessions, total_messages, last_chatted_ts}}.

    chat_sessions.last_active is stored as Float (unix epoch) in Postgres, so the
    cutoff is a unix float and the comparison is numeric.
    """
    cutoff_unix = time.time() - SIGNAL_WINDOW_DAYS * 86400
    try:
        with SessionLocal() as s:
            rows = s.execute(
                select(
                    ChatSession.ticker,
                    func.count().label("chat_sessions"),
                    func.coalesce(func.sum(ChatSession.message_count), 0).label("total_messages"),
                    func.max(ChatSession.last_active).label("last_chatted"),
                )
                .where(
                    ChatSession.user_id == user_id,
                    ChatSession.ticker.isnot(None),
                    ChatSession.ticker != "",
                    ChatSession.last_active > cutoff_unix,
                )
                .group_by(ChatSession.ticker)
            ).all()
        result = {}
        for ticker, chats, msgs, last_val in rows:
            result[ticker] = {
                "chat_sessions":   chats,
                "total_messages":  int(msgs or 0),
                "last_chatted_ts": float(last_val) if last_val else 0.0,
            }
        return result
    except Exception as e:
        print("[user_signals] chat_sessions error: {}".format(e), flush=True)
        return {}


# ---------------------------------------------------------------------------
# SIGNAL SCORE FORMULA
# ---------------------------------------------------------------------------

def _compute_signal_score(
    search_count: int,
    view_count: int,
    chat_sessions: int,
    total_messages: int,
    last_interaction_ts: float,
    now: float,
) -> float:
    """
    Composite user-interest score. Higher = stronger conviction about this ticker.

    raw_score weights (hardcoded):
      chat_sessions  x 3.0 -- full session = strongest conviction signal; highest weight
      total_messages x 0.5 -- depth of chat (capped at 30) compounds the session signal
      search_count   x 1.0 -- explicit search is direct intent; base weight
      view_count     x 0.8 -- page view slightly below search (can be incidental)

    recency_multiplier: linear decay 1.0 (today) -> 0.3 (60 days ago)
      = max(0.3, 1.0 - (days_since / SIGNAL_WINDOW_DAYS) x 0.7)

    signal_score = raw_score x recency_multiplier
    """
    raw = (
        search_count       * 1.0
        + view_count       * 0.8
        + chat_sessions    * 3.0
        + min(total_messages, 30) * 0.5
    )
    if last_interaction_ts > 0:
        days_since = max(0.0, (now - last_interaction_ts) / 86400.0)
    else:
        days_since = float(SIGNAL_WINDOW_DAYS)

    recency = max(0.3, 1.0 - (days_since / SIGNAL_WINDOW_DAYS) * 0.7)
    return round(raw * recency, 3)


# ---------------------------------------------------------------------------
# DUCKDB LOOKUPS
# ---------------------------------------------------------------------------

def _sectors_for_tickers(tickers: list) -> dict:
    """Return {ticker: sector} from DuckDB companies table."""
    if not tickers:
        return {}
    try:
        from db_connection import qry
        ph   = ",".join(["?" for _ in tickers])
        rows = qry(
            "SELECT symbol, sector FROM companies WHERE symbol IN ({})".format(ph),
            tickers,
        )
        return {r[0]: (r[1] or "") for r in rows}
    except Exception as e:
        print("[user_signals] sector lookup error: {}".format(e), flush=True)
        return {}


def _industries_for_tickers(tickers: list) -> dict:
    """
    Return {ticker: industry} from DuckDB companies table.
    Falls back to empty dict if the 'industry' column does not exist
    in the current DB deployment (older schema).
    TODO: ensure 'industry' column is present in companies table.
    """
    if not tickers:
        return {}
    try:
        from db_connection import qry, get_db
        conn = get_db()
        # Use information_schema to safely check column existence (DuckDB compatible)
        col_rows = conn.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_name = 'companies'"
        ).fetchall()
        cols = {r[0] for r in col_rows}
        if "industry" not in cols:
            return {}
        ph   = ",".join(["?" for _ in tickers])
        rows = qry(
            "SELECT symbol, industry FROM companies WHERE symbol IN ({})".format(ph),
            tickers,
        )
        return {r[0]: (r[1] or "") for r in rows}
    except Exception as e:
        print("[user_signals] industry lookup error: {}".format(e), flush=True)
        return {}


def _tickers_for_sector_or_industry(sectors: list, industries: list, exclude: set) -> list:
    """
    Return all tickers where sector IN (sectors) OR industry IN (industries),
    excluding tickers already in Priority 1.
    Falls back to sector-only if 'industry' column is absent.
    """
    if not sectors and not industries:
        return []
    try:
        from db_connection import qry, get_db
        conn = get_db()
        col_rows = conn.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_name = 'companies'"
        ).fetchall()
        has_industry = "industry" in {r[0] for r in col_rows}

        conditions = []
        params     = []
        if sectors:
            s_ph = ",".join(["?" for _ in sectors])
            conditions.append("sector IN ({})".format(s_ph))
            params.extend(sectors)
        if industries and has_industry:
            i_ph = ",".join(["?" for _ in industries])
            conditions.append("industry IN ({})".format(i_ph))
            params.extend(industries)

        if not conditions:
            return []

        where = " OR ".join(conditions)
        rows  = qry(
            "SELECT symbol FROM companies WHERE {}".format(where),
            params,
        )
        return [r[0] for r in rows if r[0] and r[0] not in exclude]
    except Exception as e:
        print("[user_signals] sector/industry tickers lookup error: {}".format(e), flush=True)
        return []


# ---------------------------------------------------------------------------
# MAIN PUBLIC FUNCTION
# ---------------------------------------------------------------------------

def build_user_candidate_universe(user_id: str) -> dict:
    """
    Build a behavior-driven candidate stock universe for user_id.

    Merges three signals (search, view, chat) into a single signal_score
    per ticker using the formula above. Priority 1 = all tickers with
    signal_score > 0, sorted descending. Priority 2 = sector + industry
    peers of P1 tickers not already in P1.

    If no signals are found, sets is_new_user=True and the caller
    (recommendations_route.py) runs the screener against the full universe.

    Returns:
      priority_1  list[str]  -- tickers sorted by signal_score descending
      priority_2  list[str]  -- sector+industry peer tickers, not in P1
      signals     dict       -- {ticker: {signal_score, search_count, view_count,
                                          chat_sessions, total_messages,
                                          last_interaction_days_ago,
                                          sector, industry}}
      sector_bias dict       -- always {} (kept for API compatibility)
      is_new_user bool       -- True when no signals found
    """
    now = time.time()

    # Collect all three sources independently
    searches_data = _query_analytics_events(user_id)
    views_data    = _query_stock_views(user_id)
    chats_data    = _query_chat_sessions(user_id)

    all_tickers = set(searches_data) | set(views_data) | set(chats_data)

    if not all_tickers:
        return {
            "priority_1":  [],
            "priority_2":  [],
            "signals":     {},
            "sector_bias": {},
            "is_new_user": True,
        }

    # Resolve sector and industry for all tickers in one DuckDB call each
    ticker_sectors    = _sectors_for_tickers(list(all_tickers))
    ticker_industries = _industries_for_tickers(list(all_tickers))

    # Score each ticker using the combined formula
    scored = {}
    for ticker in all_tickers:
        s = searches_data.get(ticker, {})
        v = views_data.get(ticker, {})
        c = chats_data.get(ticker, {})

        # last_interaction_ts = max across all sources
        last_ts = max(
            s.get("last_searched_ts", 0.0) or 0.0,
            v.get("last_viewed_ts",   0.0) or 0.0,
            c.get("last_chatted_ts",  0.0) or 0.0,
        )
        score    = _compute_signal_score(
            search_count   = s.get("search_count",   0),
            view_count     = v.get("view_count",     0),
            chat_sessions  = c.get("chat_sessions",  0),
            total_messages = c.get("total_messages", 0),
            last_interaction_ts = last_ts,
            now            = now,
        )
        days_ago = round((now - last_ts) / 86400.0, 1) if last_ts > 0 else float(SIGNAL_WINDOW_DAYS)

        scored[ticker] = {
            "signal_score":              score,
            "search_count":              s.get("search_count",   0),
            "view_count":                v.get("view_count",     0),
            "chat_sessions":             c.get("chat_sessions",  0),
            "total_messages":            c.get("total_messages", 0),
            "last_interaction_days_ago": days_ago,
            "sector":                    ticker_sectors.get(ticker, ""),
            "industry":                  ticker_industries.get(ticker, ""),
        }

    # Priority 1: all tickers with signal_score > 0, sorted descending
    priority_1 = sorted(
        [t for t, sig in scored.items() if sig["signal_score"] > 0],
        key=lambda t: scored[t]["signal_score"],
        reverse=True,
    )

    # Priority 2: sector + industry peers of P1, not already in P1
    p1_sectors    = list({scored[t]["sector"]   for t in priority_1 if scored[t]["sector"]})
    p1_industries = list({scored[t]["industry"] for t in priority_1 if scored[t]["industry"]})
    priority_2    = _tickers_for_sector_or_industry(
        p1_sectors, p1_industries, exclude=set(priority_1)
    )

    print(
        "[user_signals] user={!r} | P1={} tickers | P2={} sector/industry peers | sectors={}".format(
            user_id, len(priority_1), len(priority_2), p1_sectors[:5]
        ),
        flush=True,
    )

    return {
        "priority_1":  priority_1,
        "priority_2":  priority_2,
        "signals":     scored,
        "sector_bias": {},   # always empty -- kept for API compatibility
        "is_new_user": False,
    }
