"""SQLAlchemy 2.0 models for ERA-agentic app/transactional data (Postgres).

Schemas mirror the existing SQLite/DuckDB tables 1:1 so live data round-trips.
Timestamp columns keep their original storage type: epoch floats stay Float,
ISO-string timestamps stay String. Encrypted broker fields are stored as Text
(Fernet ciphertext is ASCII) and copied verbatim — never re-encrypted.
"""
from __future__ import annotations

from typing import Optional

from datetime import datetime

from sqlalchemy import (
    BigInteger, Boolean, DateTime, Float, ForeignKey, Integer, String, Text,
    UniqueConstraint, func, text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from db.base import Base


# ── Auth (extracted out of india_market.duckdb) ─────────────────────────────
class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[Optional[str]] = mapped_column(String)
    email: Mapped[Optional[str]] = mapped_column(String, unique=True, index=True)
    phone: Mapped[Optional[str]] = mapped_column(String, unique=True, index=True)
    # A phone is usable for login / WhatsApp ONLY once the owner has proven
    # control of it via an OTP (set in the profile verify flow). Unverified
    # numbers are never sent non-OTP WhatsApp and cannot be used to log in.
    phone_verified: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false"), default=False)
    password_hash: Mapped[Optional[str]] = mapped_column(String)
    created_at: Mapped[Optional[float]] = mapped_column(Float)
    # Access role: 'customer' (default) or 'admin'. Admins get privileged
    # features (e.g. uploading/ingesting Ticker documents). Extensible — add
    # more roles here as the admin surface grows.
    role: Mapped[str] = mapped_column(String, nullable=False, server_default="customer", default="customer")


class OtpCode(Base):
    __tablename__ = "otp_codes"
    phone: Mapped[str] = mapped_column(String, primary_key=True)
    otp: Mapped[Optional[str]] = mapped_column(String)
    expires_at: Mapped[Optional[float]] = mapped_column(Float)
    # Anti-spam + context tracking. last_sent_at gates a per-number resend
    # cooldown; send_count caps sends per rolling window; purpose ('login' |
    # 'verify' | 'reset') stops a code minted for one flow being used in another.
    last_sent_at: Mapped[Optional[float]] = mapped_column(Float)
    send_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0"), default=0)
    purpose: Mapped[Optional[str]] = mapped_column(String)


class WebAuthnCredential(Base):
    """Passkey credentials (added by the merged full-auth suite)."""
    __tablename__ = "webauthn_credentials"
    credential_id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[Optional[str]] = mapped_column(ForeignKey("users.id"))
    public_key: Mapped[Optional[str]] = mapped_column(String)
    sign_count: Mapped[Optional[int]] = mapped_column(Integer)


# ── Chat ────────────────────────────────────────────────────────────────────
class ChatSession(Base):
    __tablename__ = "chat_sessions"
    session_id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    ticker: Mapped[str] = mapped_column(String, default="", server_default="")
    started_at: Mapped[float] = mapped_column(Float, nullable=False)
    last_active: Mapped[float] = mapped_column(Float, nullable=False)
    status: Mapped[str] = mapped_column(String, default="active", server_default="active")
    summary: Mapped[Optional[str]] = mapped_column(Text)
    chat_name: Mapped[Optional[str]] = mapped_column(String)
    message_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    summarization_status: Mapped[str] = mapped_column(String, default="idle", server_default="idle")
    suggested_questions: Mapped[Optional[str]] = mapped_column(Text)
    suggested_at_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("chat_sessions.session_id"), nullable=False, index=True)
    role: Mapped[str] = mapped_column(String, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    ts: Mapped[float] = mapped_column(Float, nullable=False)


# ── Investor DNA / behaviour ────────────────────────────────────────────────
class EraInvestorProfile(Base):
    __tablename__ = "era_investor_profiles"
    user_id: Mapped[str] = mapped_column(String, primary_key=True)
    age: Mapped[Optional[int]] = mapped_column(Integer)
    net_worth_cr: Mapped[Optional[float]] = mapped_column(Float)
    monthly_surplus_k: Mapped[Optional[float]] = mapped_column(Float)
    risk_appetite: Mapped[Optional[str]] = mapped_column(String)
    holding_period_years: Mapped[Optional[int]] = mapped_column(Integer)
    objective: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[float] = mapped_column(Float, nullable=False)
    updated_at: Mapped[float] = mapped_column(Float, nullable=False)


class EraBehavioralTraits(Base):
    __tablename__ = "era_behavioral_traits"
    user_id: Mapped[str] = mapped_column(String, primary_key=True)
    risk_tolerance: Mapped[Optional[str]] = mapped_column(String)
    # behaviour scores (0..1)
    panic_sell_score: Mapped[Optional[float]] = mapped_column(Float)
    fomo_score: Mapped[Optional[float]] = mapped_column(Float)
    conviction_score: Mapped[Optional[float]] = mapped_column(Float)
    patience_score: Mapped[Optional[float]] = mapped_column(Float)
    averaging_down_score: Mapped[Optional[float]] = mapped_column(Float)
    profit_booking_score: Mapped[Optional[float]] = mapped_column(Float)
    concentration_preference: Mapped[Optional[float]] = mapped_column(Float)
    # style
    value_investor: Mapped[Optional[float]] = mapped_column(Float)
    growth_investor: Mapped[Optional[float]] = mapped_column(Float)
    quality_investor: Mapped[Optional[float]] = mapped_column(Float)
    dividend_investor: Mapped[Optional[float]] = mapped_column(Float)
    momentum_investor: Mapped[Optional[float]] = mapped_column(Float)
    turnaround_investor: Mapped[Optional[float]] = mapped_column(Float)
    # sectors
    sector_banking: Mapped[Optional[float]] = mapped_column(Float)
    sector_it: Mapped[Optional[float]] = mapped_column(Float)
    sector_pharma: Mapped[Optional[float]] = mapped_column(Float)
    sector_defence: Mapped[Optional[float]] = mapped_column(Float)
    sector_psu: Mapped[Optional[float]] = mapped_column(Float)
    # research style
    research_annual_reports: Mapped[Optional[float]] = mapped_column(Float)
    research_earnings_calls: Mapped[Optional[float]] = mapped_column(Float)
    research_youtube: Mapped[Optional[float]] = mapped_column(Float)
    research_broker_reports: Mapped[Optional[float]] = mapped_column(Float)
    research_macro: Mapped[Optional[float]] = mapped_column(Float)
    # decision making
    decision_valuation: Mapped[Optional[float]] = mapped_column(Float)
    decision_story: Mapped[Optional[float]] = mapped_column(Float)
    decision_technical: Mapped[Optional[float]] = mapped_column(Float)
    decision_fundamentals: Mapped[Optional[float]] = mapped_column(Float)
    # portfolio behaviour
    avg_holding_period_years: Mapped[Optional[float]] = mapped_column(Float)
    portfolio_turnover: Mapped[Optional[str]] = mapped_column(String)
    cash_preference: Mapped[Optional[str]] = mapped_column(String)
    # Packed JSON: {"preference": "low|medium|high", "primary_theme": "...", "related_sectors": "..."}
    diversification_preference: Mapped[Optional[str]] = mapped_column(String)
    updated_at: Mapped[float] = mapped_column(Float, nullable=False)


class EraConversation(Base):
    __tablename__ = "era_conversations"
    # original SQLite table has no explicit PK (rowid); add a surrogate.
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    ticker: Mapped[str] = mapped_column(String, default="", server_default="")
    message_type: Mapped[Optional[str]] = mapped_column(String)
    content: Mapped[Optional[str]] = mapped_column(Text)
    ts: Mapped[float] = mapped_column(Float, nullable=False)


class EraStockView(Base):
    __tablename__ = "era_stock_views"
    user_id: Mapped[str] = mapped_column(String, primary_key=True)
    ticker: Mapped[str] = mapped_column(String, primary_key=True)
    viewed_at: Mapped[Optional[float]] = mapped_column(Float)
    held: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    entry_price: Mapped[Optional[float]] = mapped_column(Float)
    reason: Mapped[Optional[str]] = mapped_column(Text)


# ── Portfolio snapshots (collision split into two tables) ────────────────────
class EraPortfolioSnapshot(Base):
    """era_profile.py shape (the table that actually persists today)."""
    __tablename__ = "era_portfolio_snapshots"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    snapshot_date: Mapped[Optional[str]] = mapped_column(String)
    holdings_json: Mapped[Optional[str]] = mapped_column(Text)
    ts: Mapped[float] = mapped_column(Float, nullable=False)


class EraPortfolioHealthSnapshot(Base):
    """era_portfolio_mgmt.py shape (was silently failing under the name clash)."""
    __tablename__ = "era_portfolio_health_snapshots"
    __table_args__ = (UniqueConstraint("user_id", "snapshot_date", name="uq_health_user_date"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    snapshot_date: Mapped[str] = mapped_column(String, nullable=False)
    portfolio_json: Mapped[str] = mapped_column(Text, nullable=False)
    total_value: Mapped[Optional[float]] = mapped_column(Float)
    total_pnl_pct: Mapped[Optional[float]] = mapped_column(Float)
    health_score: Mapped[Optional[int]] = mapped_column(Integer)
    saved_at: Mapped[str] = mapped_column(String, nullable=False)


# ── Event alerts ────────────────────────────────────────────────────────────
class EraEventAlert(Base):
    __tablename__ = "era_event_alerts"
    __table_args__ = (
        UniqueConstraint("user_id", "symbol", "event_date", "event_type", name="uq_alert"),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    symbol: Mapped[str] = mapped_column(String, nullable=False)
    event_type: Mapped[str] = mapped_column(String, nullable=False)
    event_date: Mapped[str] = mapped_column(String, nullable=False)
    purpose: Mapped[Optional[str]] = mapped_column(String)
    severity: Mapped[str] = mapped_column(String, nullable=False)
    exposure_pct: Mapped[float] = mapped_column(Float, nullable=False)
    days_away: Mapped[int] = mapped_column(Integer, nullable=False)
    computed_at: Mapped[str] = mapped_column(String, nullable=False)


# ── User stock context / search history ─────────────────────────────────────
class UserStockContext(Base):
    __tablename__ = "user_stock_context"
    user_id: Mapped[str] = mapped_column(String, primary_key=True, default="default")
    ticker: Mapped[str] = mapped_column(String, primary_key=True)
    buy_price: Mapped[Optional[float]] = mapped_column(Float)
    quantity: Mapped[Optional[int]] = mapped_column(Integer)
    buy_date: Mapped[Optional[str]] = mapped_column(String)
    thesis: Mapped[Optional[str]] = mapped_column(Text)
    time_horizon: Mapped[Optional[str]] = mapped_column(String)
    vs_peers_reason: Mapped[Optional[str]] = mapped_column(Text)
    holding_status: Mapped[str] = mapped_column(String, default="unknown", server_default="unknown")
    notes: Mapped[Optional[str]] = mapped_column(Text)
    updated_at: Mapped[Optional[str]] = mapped_column(String)


class UserSearchHistory(Base):
    __tablename__ = "user_search_history"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String, nullable=False, default="default")
    ticker: Mapped[Optional[str]] = mapped_column(String)
    viewed_at: Mapped[Optional[str]] = mapped_column(String)
    hour_of_day: Mapped[Optional[int]] = mapped_column(Integer)
    session_date: Mapped[Optional[str]] = mapped_column(String)


# ── Google profiles ─────────────────────────────────────────────────────────
class UserProfile(Base):
    __tablename__ = "user_profiles"
    user_id: Mapped[str] = mapped_column(String, primary_key=True)
    email: Mapped[Optional[str]] = mapped_column(String)
    name: Mapped[Optional[str]] = mapped_column(String)
    google_sub: Mapped[Optional[str]] = mapped_column(String)
    created_at: Mapped[Optional[str]] = mapped_column(String)
    updated_at: Mapped[Optional[str]] = mapped_column(String)


# ── Waitlist ────────────────────────────────────────────────────────────────
class Waitlist(Base):
    __tablename__ = "waitlist"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String, nullable=False)
    email: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    phone: Mapped[Optional[str]] = mapped_column(String)
    reason: Mapped[Optional[str]] = mapped_column(Text)
    heard_from: Mapped[Optional[str]] = mapped_column(String)
    referral_code: Mapped[Optional[str]] = mapped_column(String, unique=True)
    referred_by: Mapped[Optional[str]] = mapped_column(String)
    bonus: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    registered_at: Mapped[str] = mapped_column(String, nullable=False)


class WaitlistAction(Base):
    __tablename__ = "waitlist_actions"
    __table_args__ = (UniqueConstraint("email", "action_type", name="uq_waitlist_action"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(String, nullable=False)
    action_type: Mapped[str] = mapped_column(String, nullable=False)
    claimed_at: Mapped[str] = mapped_column(String, nullable=False)


# ── Broker (Fernet ciphertext stored verbatim as Text) ──────────────────────
class BrokerConnection(Base):
    __tablename__ = "broker_connections"
    user_email: Mapped[str] = mapped_column(String, primary_key=True)
    broker: Mapped[str] = mapped_column(String, primary_key=True)
    access_token: Mapped[str] = mapped_column(Text, nullable=False)  # encrypted
    token_expiry: Mapped[Optional[str]] = mapped_column(String)
    meta: Mapped[str] = mapped_column(Text, default="{}", server_default="{}")
    connected_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)


class BrokerAppConfig(Base):
    __tablename__ = "broker_app_config"
    user_email: Mapped[str] = mapped_column(String, primary_key=True)
    broker: Mapped[str] = mapped_column(String, primary_key=True)
    api_key: Mapped[str] = mapped_column(Text, nullable=False)     # encrypted
    api_secret: Mapped[str] = mapped_column(Text, nullable=False)  # encrypted
    created_at: Mapped[str] = mapped_column(String, nullable=False)


class OAuthState(Base):
    __tablename__ = "oauth_states"
    state: Mapped[str] = mapped_column(String, primary_key=True)
    broker: Mapped[str] = mapped_column(String, nullable=False)
    user_email: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)


# ── Recommendations ─────────────────────────────────────────────────────────
class Recommendation(Base):
    __tablename__ = "recommendations"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    ticker: Mapped[str] = mapped_column(String, nullable=False)
    company_name: Mapped[Optional[str]] = mapped_column(String)
    sector: Mapped[Optional[str]] = mapped_column(String)
    reason: Mapped[Optional[str]] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String, default="manual", server_default="manual")
    recommended_at_price: Mapped[Optional[float]] = mapped_column(Float)
    iv_estimate: Mapped[Optional[float]] = mapped_column(Float)
    iv_low: Mapped[Optional[float]] = mapped_column(Float)
    iv_high: Mapped[Optional[float]] = mapped_column(Float)
    recommended_date: Mapped[Optional[str]] = mapped_column(String)
    analyst_note: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[Optional[str]] = mapped_column(String, server_default=func.now())


# ── Feedback ────────────────────────────────────────────────────────────────
class Feedback(Base):
    __tablename__ = "feedback"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    ticker: Mapped[str] = mapped_column(String, nullable=False)
    company_name: Mapped[Optional[str]] = mapped_column(String)
    model_name: Mapped[Optional[str]] = mapped_column(String)
    field_name: Mapped[Optional[str]] = mapped_column(String)
    current_value: Mapped[Optional[str]] = mapped_column(String)
    suggested_value: Mapped[Optional[str]] = mapped_column(String)
    note: Mapped[str] = mapped_column(Text, nullable=False)
    valuation_json: Mapped[Optional[str]] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String, default="pending", server_default="pending")
    reviewer_note: Mapped[Optional[str]] = mapped_column(Text)
    submitted_at: Mapped[str] = mapped_column(String, nullable=False)
    reviewed_at: Mapped[Optional[str]] = mapped_column(String)


# ── Analytics (properties as JSONB) ─────────────────────────────────────────
class AnalyticsEvent(Base):
    __tablename__ = "events"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    event_type: Mapped[str] = mapped_column(String, nullable=False, index=True)
    symbol: Mapped[Optional[str]] = mapped_column(String, index=True)
    page: Mapped[Optional[str]] = mapped_column(String)
    session_id: Mapped[Optional[str]] = mapped_column(String, index=True)
    properties: Mapped[Optional[dict]] = mapped_column(JSONB)
    ip_hash: Mapped[Optional[str]] = mapped_column(String)
    created_at: Mapped[Optional[str]] = mapped_column(String, server_default=func.now(), index=True)


# ── Morning briefs ──────────────────────────────────────────────────────────
class MorningBrief(Base):
    __tablename__ = "morning_briefs"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    sent_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)
    dna_label: Mapped[Optional[str]] = mapped_column(String)
    whatsapp_text: Mapped[Optional[str]] = mapped_column(Text)
    picks: Mapped[Optional[dict]] = mapped_column(JSONB)   # {qarp, momentum, dips} symbol lists
    channel: Mapped[str] = mapped_column(String, default="whatsapp", server_default="whatsapp")
    status: Mapped[str] = mapped_column(String, default="sent", server_default="sent")  # sent|failed|dry_run


# ── NSE calendar ────────────────────────────────────────────────────────────
class NseEvent(Base):
    __tablename__ = "nse_events"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    event_type: Mapped[str] = mapped_column(String, nullable=False)
    symbol: Mapped[Optional[str]] = mapped_column(String, index=True)
    company_name: Mapped[Optional[str]] = mapped_column(String)
    event_date: Mapped[str] = mapped_column(String, nullable=False, index=True)
    purpose: Mapped[Optional[str]] = mapped_column(String)
    value: Mapped[Optional[float]] = mapped_column(Float)
    remarks: Mapped[Optional[str]] = mapped_column(Text)
    scraped_at: Mapped[str] = mapped_column(String, nullable=False)


class ScrapeMeta(Base):
    __tablename__ = "scrape_meta"
    key: Mapped[str] = mapped_column(String, primary_key=True)
    value: Mapped[Optional[str]] = mapped_column(Text)


# ── Macro ───────────────────────────────────────────────────────────────────
class MacroIndicator(Base):
    __tablename__ = "macro_indicators"
    source_key: Mapped[str] = mapped_column(String, primary_key=True)
    metric: Mapped[str] = mapped_column(String, primary_key=True)
    label: Mapped[Optional[str]] = mapped_column(String)
    value: Mapped[Optional[float]] = mapped_column(Float)
    unit: Mapped[Optional[str]] = mapped_column(String)
    period: Mapped[Optional[str]] = mapped_column(String)
    direction: Mapped[Optional[str]] = mapped_column(String)
    notes: Mapped[Optional[str]] = mapped_column(Text)
    scraped_at: Mapped[str] = mapped_column(String, nullable=False)


class MacroNarrative(Base):
    __tablename__ = "macro_narratives"
    source_key: Mapped[str] = mapped_column(String, primary_key=True)
    raw_text: Mapped[Optional[str]] = mapped_column(Text)
    summary: Mapped[Optional[str]] = mapped_column(Text)
    scraped_at: Mapped[str] = mapped_column(String, nullable=False)
    expires_at: Mapped[str] = mapped_column(String, nullable=False)


# ── Watchlists (ported from main's SQLite era_user.db → Postgres) ────────────
class Watchlist(Base):
    __tablename__ = "watchlists"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    name: Mapped[str] = mapped_column(
        String, nullable=False, default="Watchlist 1", server_default="Watchlist 1"
    )
    created_at: Mapped[float] = mapped_column(Float, nullable=False)  # unix epoch
    is_default: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )


class WatchlistStock(Base):
    __tablename__ = "watchlist_stocks"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    watchlist_id: Mapped[str] = mapped_column(
        ForeignKey("watchlists.id", ondelete="CASCADE"), nullable=False, index=True
    )
    symbol: Mapped[str] = mapped_column(String, nullable=False)
    added_at: Mapped[float] = mapped_column(Float, nullable=False)  # unix epoch
    __table_args__ = (
        UniqueConstraint("watchlist_id", "symbol", name="uq_watchlist_symbol"),
    )


# ── Shared LLM caches (ported from news_cache.duckdb / gap_story_cache.duckdb) ─
# These are content-addressed caches of LLM output, NOT per-user data. They were
# read-write DuckDB files, which can't be opened by both the dev and prod API
# processes at once (DuckDB allows one writer per file). On Postgres they support
# concurrent writers and are deliberately SHARED across dev+prod (see
# db.engine.resolve_cache_url) so a summary generated in one env serves both.
class NewsSummary(Base):
    __tablename__ = "news_summaries"
    url_hash: Mapped[str] = mapped_column(String, primary_key=True)   # sha256(url)[:24]
    article_url: Mapped[str] = mapped_column(String, nullable=False)
    headline: Mapped[str] = mapped_column(String, default="", server_default="")
    summary: Mapped[str] = mapped_column(Text, nullable=False)        # AI-generated
    ticker: Mapped[str] = mapped_column(String, default="", server_default="")
    sector: Mapped[str] = mapped_column(String, default="", server_default="")
    model: Mapped[str] = mapped_column(String, default="", server_default="")
    created_at: Mapped[Optional[str]] = mapped_column(String, server_default=func.now())
    hit_count: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    # Unified-pipeline fields (theme extraction + tagging in the same batch pass)
    source: Mapped[Optional[str]] = mapped_column(String)            # outlet name
    theme: Mapped[Optional[str]] = mapped_column(String)            # earnings/macro/…
    impact: Mapped[Optional[str]] = mapped_column(String)           # positive/negative/neutral (overall)
    timeframe: Mapped[Optional[str]] = mapped_column(String)        # immediate/long_term
    insight: Mapped[Optional[str]] = mapped_column(Text)            # one-line investor takeaway
    scope: Mapped[Optional[str]] = mapped_column(String, index=True)  # market|global|stock
    pub_date: Mapped[Optional[str]] = mapped_column(String)        # "YYYY-MM-DD" or display date
    tags: Mapped[Optional[list]] = mapped_column(JSONB)            # free-form entities/topics
    title_key: Mapped[Optional[str]] = mapped_column(String, index=True)  # normalized headline (dedup)
    image_url: Mapped[Optional[str]] = mapped_column(String)        # article image (from RSS media), if any
    long_summary: Mapped[Optional[str]] = mapped_column(Text)       # lazily-generated detailed analysis (cached)
    long_summary_at: Mapped[Optional[str]] = mapped_column(String)  # when long_summary was generated


class NewsStockLink(Base):
    """Links a news article to an NSE stock, with the LLM's per-stock impact
    direction. impact_score stays NULL until quantitative price-reaction scoring
    is added (forward-looking)."""
    __tablename__ = "news_stock_links"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    url_hash: Mapped[str] = mapped_column(
        ForeignKey("news_summaries.url_hash", ondelete="CASCADE"), nullable=False
    )
    symbol: Mapped[str] = mapped_column(String, nullable=False, index=True)
    relevance: Mapped[Optional[str]] = mapped_column(String)        # high|med|low
    impact: Mapped[Optional[str]] = mapped_column(String)           # positive/negative/neutral
    impact_score: Mapped[Optional[float]] = mapped_column(Float)    # NULL until quantified later
    created_at: Mapped[Optional[str]] = mapped_column(String, server_default=func.now())
    __table_args__ = (
        UniqueConstraint("url_hash", "symbol", name="uq_news_stock"),
    )


class NewsIngestLog(Base):
    """Per-symbol/scope last-attempt timestamp — drives the lazy-TTL staleness
    check without re-querying article dates. symbol holds a sentinel
    (__market__/__global__) for the market/global scopes."""
    __tablename__ = "news_ingest_log"
    symbol: Mapped[str] = mapped_column(String, primary_key=True)
    scope: Mapped[Optional[str]] = mapped_column(String)
    last_attempt_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class EraIntelNote(Base):
    """Day-cached ERA Intelligence equity note (one row per symbol, refreshed
    daily). Lives in the shared cache DB so it survives restarts/deploys and is
    shared across dev+prod — avoids re-running the ~20s build on every deploy."""
    __tablename__ = "era_intel_notes"
    symbol: Mapped[str] = mapped_column(String, primary_key=True)
    gen_date: Mapped[Optional[str]] = mapped_column(String)   # "YYYY-MM-DD"
    note: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class ValuationCache(Base):
    """Company valuation is the same for all users (only the AI chat is per-user),
    so cache the computed result in the shared DB, keyed by symbol + assumptions.
    Invalidated when the company's financials change (fin_stamp)."""
    __tablename__ = "valuation_cache"
    symbol: Mapped[str] = mapped_column(String, primary_key=True)
    assumptions_key: Mapped[str] = mapped_column(String, primary_key=True)
    result_json: Mapped[Optional[str]] = mapped_column(Text)
    fin_stamp: Mapped[Optional[str]] = mapped_column(String)
    name: Mapped[Optional[str]] = mapped_column(String)
    verdict: Mapped[Optional[str]] = mapped_column(String)
    iv: Mapped[Optional[float]] = mapped_column(Float)
    upside: Mapped[Optional[float]] = mapped_column(Float)
    computed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class GapStory(Base):
    __tablename__ = "gap_stories"
    symbol: Mapped[str] = mapped_column(String, primary_key=True)
    numbers_hash: Mapped[Optional[str]] = mapped_column(String)
    model: Mapped[Optional[str]] = mapped_column(String)
    story_json: Mapped[Optional[str]] = mapped_column(Text)
    computed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


# ── Data-quality panel (shared-cache Postgres) ───────────────────────────────
# Written by data_quality.py after each validation run; read by the admin
# Data-Quality panel. Lives in the shared cache DB (analytics is shared across
# dev+prod, so DQ issues are too). See data_quality.py + data_quality_route.py.
class DqRun(Base):
    __tablename__ = "dq_runs"
    run_ts:   Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    trigger:  Mapped[Optional[str]] = mapped_column(String)   # cron | manual | api
    total:    Mapped[Optional[int]] = mapped_column(Integer)
    errors:   Mapped[Optional[int]] = mapped_column(Integer)
    warns:    Mapped[Optional[int]] = mapped_column(Integer)
    resolved: Mapped[Optional[int]] = mapped_column(Integer)


class DqIssue(Base):
    __tablename__ = "dq_issues"
    # Stable key = hash(check + scope + symbol) so an issue is tracked across runs
    # and flipped to resolved (with timestamp) when it stops appearing.
    issue_key:   Mapped[str] = mapped_column(String, primary_key=True)
    check_name:  Mapped[Optional[str]] = mapped_column(String)
    severity:    Mapped[Optional[str]] = mapped_column(String)   # ERROR | WARN | INFO
    scope:       Mapped[Optional[str]] = mapped_column(String)
    symbol:      Mapped[Optional[str]] = mapped_column(String)
    detail:      Mapped[Optional[str]] = mapped_column(Text)
    value:       Mapped[Optional[float]] = mapped_column(Float)
    status:      Mapped[str] = mapped_column(String, default="open")  # open | resolved
    first_seen:  Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), server_default=func.now())
    last_seen:   Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    # Admin upload-to-resolve (an annual-report / CSV the scraper can't fetch)
    assigned_file_s3:  Mapped[Optional[str]] = mapped_column(String)
    resolution_note:   Mapped[Optional[str]] = mapped_column(Text)
    resolution_status: Mapped[Optional[str]] = mapped_column(String)  # file_uploaded|ingesting|resolved|failed
    resolved_by:       Mapped[Optional[str]] = mapped_column(String)


# ── Data change-log (before/after of every console edit to the analytics DB) ──
# Browsable index of overwrites of EXISTING data (null/0 fills are skipped); the
# durable archive is a CSV in S3 (s3_path). A revert re-applies old_value as a new
# logged change under a fresh run. Lives in the shared-cache Postgres (era_prod).
class ChangelogEntry(Base):
    __tablename__ = "changelog_entries"
    id:             Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    run_id:         Mapped[Optional[str]] = mapped_column(String, index=True)
    table_name:     Mapped[Optional[str]] = mapped_column(String)
    pk_json:        Mapped[Optional[str]] = mapped_column(Text)   # JSON of the composite PK
    column_name:    Mapped[Optional[str]] = mapped_column(String)
    old_value:      Mapped[Optional[str]] = mapped_column(Text)
    new_value:      Mapped[Optional[str]] = mapped_column(Text)
    s3_path:        Mapped[Optional[str]] = mapped_column(String)
    reverted:       Mapped[Optional[bool]] = mapped_column(Boolean, default=False)
    reverted_run_id: Mapped[Optional[str]] = mapped_column(String)
    ts:             Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True)


# ── Data-Correctness: per-stock completeness (shared-cache Postgres) ─────────
# One row per stock — its completeness score (0–100%) across all active years of
# financials + price/shareholding presence, dead-date-aware. Full-replaced each
# DQ run by check_stock_completeness in data_quality.py; read by the admin
# Completeness report (/admin/completeness). score=NULL means never-loaded.
# Per-datum fetch provenance (Data Health DH1): the last fetch ATTEMPT for each
# (symbol, data_type, period) — when, via which api/source, outcome. Lets the unified
# completeness view show "last tried <when> via <api>, status <…>" + an informed
# re-fetch. Written by the data jobs (india_market.py/_record_provenance, batch_ingest).
# period: a fiscal year ("FY2023"), "latest", "all", or a date-range for prices.
class FetchProvenance(Base):
    __tablename__ = "fetch_provenance"
    symbol:       Mapped[str] = mapped_column(String, primary_key=True)
    data_type:    Mapped[str] = mapped_column(String, primary_key=True)   # financials|shareholding|prices|docs|corp_actions
    period:       Mapped[str] = mapped_column(String, primary_key=True)
    source:       Mapped[Optional[str]] = mapped_column(String)           # screener|yfinance|nse|bse|amfi
    api:          Mapped[Optional[str]] = mapped_column(String)           # endpoint/host
    status:       Mapped[Optional[str]] = mapped_column(String, index=True)  # ok|empty|failed
    rows:         Mapped[Optional[int]] = mapped_column(Integer)
    run_id:       Mapped[Optional[str]] = mapped_column(String, index=True)
    attempted_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True)


class StockCompleteness(Base):
    __tablename__ = "stock_completeness"
    symbol:         Mapped[str] = mapped_column(String, primary_key=True)
    score:          Mapped[Optional[float]] = mapped_column(Float, index=True)   # 0–100, NULL=never-loaded
    expected:       Mapped[Optional[int]] = mapped_column(Integer)
    present:        Mapped[Optional[int]] = mapped_column(Integer)
    missing_count:  Mapped[Optional[int]] = mapped_column(Integer, index=True)
    missing_json:   Mapped[Optional[list]] = mapped_column(JSONB)   # capped list of missing-item strings
    first_fy:       Mapped[Optional[int]] = mapped_column(Integer)
    last_active_fy: Mapped[Optional[int]] = mapped_column(Integer)
    is_dead:        Mapped[Optional[bool]] = mapped_column(Boolean, index=True)
    exchange:       Mapped[Optional[str]] = mapped_column(String, index=True)
    cap_category:   Mapped[Optional[str]] = mapped_column(String, index=True)
    computed_at:    Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), server_default=func.now())


# ── Data Operations Console (shared-cache Postgres) ──────────────────────────
# One row per data-fetch run — cron or manual, dev or prod — so the admin
# Data-Ops console shows when each section last ran, how it was triggered, how
# much it fetched, whether it reached S3, and any error. Lives in the shared
# cache DB (like dq_*), with an `env` column, so both env APIs enqueue/read one
# unified history. Written by cron_run_logger.py and (later) the job worker.
class DataRun(Base):
    __tablename__ = "data_runs"
    id:                 Mapped[str] = mapped_column(String, primary_key=True)  # uuid4 hex
    job_type:           Mapped[str] = mapped_column(String, index=True)
    status:             Mapped[str] = mapped_column(
        String, nullable=False, default="queued", index=True)
    # queued | running | success | failed | cancelled | needs_review | applied
    trigger:            Mapped[Optional[str]] = mapped_column(String)          # manual | cron
    host:               Mapped[Optional[str]] = mapped_column(String)
    env:                Mapped[Optional[str]] = mapped_column(String)          # dev | prod
    triggered_by:       Mapped[Optional[str]] = mapped_column(String)          # user id | 'cron'
    triggered_by_email: Mapped[Optional[str]] = mapped_column(String)
    params:             Mapped[Optional[dict]] = mapped_column(JSONB)
    symbols_count:      Mapped[Optional[int]] = mapped_column(Integer)
    rows_fetched:       Mapped[Optional[int]] = mapped_column(Integer)
    rows_affected:      Mapped[Optional[int]] = mapped_column(Integer)
    s3_uploaded:        Mapped[Optional[bool]] = mapped_column(Boolean, default=False)
    s3_path:            Mapped[Optional[str]] = mapped_column(String)
    changelog_path:     Mapped[Optional[str]] = mapped_column(String)
    log_excerpt:        Mapped[Optional[str]] = mapped_column(Text)
    log_path:           Mapped[Optional[str]] = mapped_column(String)
    error:              Mapped[Optional[str]] = mapped_column(Text)
    exit_code:          Mapped[Optional[int]] = mapped_column(Integer)
    queued_at:          Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True)
    started_at:         Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    finished_at:        Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    cancel_requested:   Mapped[Optional[bool]] = mapped_column(Boolean, default=False)
    worker_pid:         Mapped[Optional[int]] = mapped_column(Integer)
    # Higher = more urgent. The single per-env worker claims the highest-priority
    # queued row first, then FIFO (queued_at) within a priority. It only reorders
    # QUEUED jobs — a running job is never preempted. Convention:
    #   interactive / cron = 100 (default), bulk backfills = 10, urgent ad-hoc = 200.
    priority:           Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="100", default=100, index=True)
    # Concurrency lane: 'india_write' | 'docs_write' | 'compute'. The worker runs one
    # in-flight job per WRITE lane (single writer per DuckDB file) but lanes run
    # concurrently. Set at enqueue from the job spec's effective_lane.
    lane:               Mapped[Optional[str]] = mapped_column(String, index=True)
    # Full per-run result the job wrote to --result-json (rows, docs_ok/failed,
    # embed_cost, symbols, …) — persisted so the admin detail view shows WHAT this
    # specific run did, not just global DB stats. (rows_fetched/affected above are a
    # convenience mirror of the common fields for the list table.)
    result:             Mapped[Optional[dict]] = mapped_column(JSONB)


# Append-only audit of every admin action on the Data-Ops / changelog surface
# (who / what / when / params / result). Distinct from the data change-log
# (which records DATA diffs); this records WHO-DID-WHAT. Never updated/deleted.
class AdminAudit(Base):
    __tablename__ = "admin_audit"
    id:          Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    actor:       Mapped[Optional[str]] = mapped_column(String, index=True)   # user id
    actor_email: Mapped[Optional[str]] = mapped_column(String)
    action:      Mapped[Optional[str]] = mapped_column(String)               # e.g. "data.run", "changelog.revert"
    method:      Mapped[Optional[str]] = mapped_column(String)               # HTTP verb
    endpoint:    Mapped[Optional[str]] = mapped_column(String)
    params_json: Mapped[Optional[dict]] = mapped_column(JSONB)
    result:      Mapped[Optional[str]] = mapped_column(String)               # ok | error:<status>
    ip:          Mapped[Optional[str]] = mapped_column(String)
    user_agent:  Mapped[Optional[str]] = mapped_column(String)
    ts:          Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True)


# Per-source token bucket for the distributed rate governor (rate_governor.py).
# Shared across the EC2 box + Lambda so the AGGREGATE request rate to each source
# (nse/bse/screener/…) stays within the configured limit. One row per source.
class RateBucket(Base):
    __tablename__ = "rate_buckets"
    source:     Mapped[str] = mapped_column(String, primary_key=True)
    tokens:     Mapped[float] = mapped_column(Float, nullable=False, server_default="0")
    rate:       Mapped[float] = mapped_column(Float, nullable=False)   # tokens (req) per second
    burst:      Mapped[float] = mapped_column(Float, nullable=False)   # max accrued tokens
    updated_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), server_default=func.now())


# Manifest of versioned DuckDB backups stored in S3 (Admin DB & Backup console,
# Step 13). One row per snapshot. The actual file lives at
# s3://<bucket>/backups/<db>/<db>_<ts>.duckdb; this table is the browsable +
# restorable index. `db` is the logical DB name (india_market | era_docs);
# `env` is the source env (dev | prod) the snapshot was taken from.
class DbBackup(Base):
    __tablename__ = "db_backups"
    id:         Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    db:         Mapped[str] = mapped_column(String, nullable=False, index=True)
    env:        Mapped[str] = mapped_column(String, nullable=False, index=True)
    s3_bucket:  Mapped[str] = mapped_column(String, nullable=False)
    s3_key:     Mapped[str] = mapped_column(String, nullable=False, unique=True)
    size_bytes: Mapped[Optional[int]] = mapped_column(BigInteger)
    sha256:     Mapped[Optional[str]] = mapped_column(String)
    note:       Mapped[Optional[str]] = mapped_column(Text)
    created_by: Mapped[Optional[str]] = mapped_column(String)
    run_id:     Mapped[Optional[str]] = mapped_column(String, index=True)
    created_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True)
