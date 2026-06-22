"""
morning_brief.py — Assembles and sends the ERA Morning Brief.

New in this version:
  • Claude-generated personalised narrative — reads your investment history
    from user_context.py, derives your Investor DNA, then writes a tailored
    intro + per-section rationale explaining why each pick suits YOU specifically.
  • Email: elaborate 1-pager with narrative, Investor DNA card, sections with prose.
  • WhatsApp: exactly 6-7 bullets, personalised, name from account / config.
  • Better WhatsApp error logging + clear guidance on Plivo session window.
"""

import json
import os
import sys
from collections import Counter
from datetime import datetime, date, timedelta

import yaml

# era-server/ and era-agentic/ both need to be on the path
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))                # era-server/
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))  # era-agentic/

from alerts.stock_picker import (
    quality_at_reasonable_price,
    momentum_compounders,
    yesterday_dip_candidates,
)
from alerts.notifier import send_email, send_whatsapp

def _log_picks_to_db(qarp, momentum, dips):
    """Silently log all morning brief picks to the recommendations DB."""
    try:
        from recommendations_route import log_recommendation
        for s in qarp:
            sym = s.get('symbol', '')
            if not sym: continue
            reason = (
                f"QARP pick — Quality at Reasonable Price. "
                f"Sector: {s.get('sector','?')}, P/E: {s.get('pe','?')}x, "
                f"ROE: {s.get('roe','?')}%, PAT margin: {s.get('pat_margin','?')}%, "
                f"D/E: {s.get('de_ratio','?')}x"
            )
            log_recommendation(
                ticker=sym,
                company_name=s.get('company_name', ''),
                reason=reason,
                price=s.get('price'),
                source='morning_brief',
                sector=s.get('sector', ''),
            )
        for s in momentum:
            sym = s.get('symbol', '')
            if not sym: continue
            reason = (
                f"Momentum compounder — consistent growth & strong balance sheet. "
                f"EPS growth: {s.get('eps_growth','?')}%, Rev growth: {s.get('rev_growth','?')}%, "
                f"ROE: {s.get('roe','?')}%"
            )
            log_recommendation(
                ticker=sym,
                company_name=s.get('company_name', ''),
                reason=reason,
                price=s.get('price'),
                source='morning_brief',
                sector=s.get('sector', ''),
            )
        for s in dips:
            sym = s.get('symbol', '')
            if not sym: continue
            reason = (
                f"Yesterday's dip opportunity — quality stock pulled back. "
                f"Day change: {s.get('day_change_pct','?')}%, P/E: {s.get('pe','?')}x, "
                f"ROE: {s.get('roe','?')}%"
            )
            log_recommendation(
                ticker=sym,
                company_name=s.get('company_name', ''),
                reason=reason,
                price=s.get('price'),
                source='morning_brief',
                sector=s.get('sector', ''),
            )
        total = len(qarp) + len(momentum) + len(dips)
        print(f"[morning_brief] Logged {total} picks to recommendations DB", flush=True)
    except Exception as e:
        print(f"[morning_brief] Warning: could not log picks to recommendations DB: {e}", flush=True)

_CFG_PATH = os.path.join(os.path.dirname(__file__), "config.yaml")


def _log_brief_to_db(user_id, narrative, wa_text, qarp, momentum, dips, status="sent"):
    try:
        from db.engine import SessionLocal
        from sqlalchemy import text
        picks = {
            "qarp":     [s.get("symbol") for s in (qarp or [])],
            "momentum": [s.get("symbol") for s in (momentum or [])],
            "dips":     [s.get("symbol") for s in (dips or [])],
        }
        with SessionLocal() as s:
            s.execute(text("""
                INSERT INTO morning_briefs (user_id, dna_label, whatsapp_text, picks, channel, status)
                VALUES (:uid, :label, :wa, CAST(:picks AS jsonb), 'whatsapp', :status)
            """), {
                "uid":    user_id,
                "label":  (narrative or {}).get("dna_label"),
                "wa":     wa_text,
                "picks":  json.dumps(picks),
                "status": status,
            })
            s.commit()
        print(f"[morning_brief] Brief logged to DB for user={user_id[:8]}", flush=True)
    except Exception as e:
        print(f"[morning_brief] Warning: could not log brief to DB: {e}", flush=True)


def _bias_by_sectors(stocks: list, primary_sectors: list, secondary_sectors: list, count: int) -> list:
    """
    Re-order stocks with sector weighting.
    - With secondary_sectors: ~60% from primary, ~40% from secondary, rest fill.
    - Without secondary_sectors: simple primary-first ordering.
    """
    if not primary_sectors and not secondary_sectors:
        return stocks[:count]

    primary_set   = set(primary_sectors)
    secondary_set = set(secondary_sectors)

    if not secondary_sectors:
        preferred = [s for s in stocks if s.get("sector") in primary_set]
        others    = [s for s in stocks if s.get("sector") not in primary_set]
        return (preferred + others)[:count]

    # 60/40 split
    primary_cap   = max(1, round(count * 0.6))
    secondary_cap = count - primary_cap

    primary_picks   = [s for s in stocks if s.get("sector") in primary_set][:primary_cap]
    secondary_picks = [s for s in stocks if s.get("sector") in secondary_set][:secondary_cap]
    others          = [s for s in stocks if s.get("sector") not in primary_set
                       and s.get("sector") not in secondary_set]

    return (primary_picks + secondary_picks + others)[:count]


def _compute_sector_bias(dna: dict) -> tuple:
    """
    Returns (primary_sectors, secondary_sectors) based on signal overlap and recency.

    - Overlap between view sectors and chat sectors → overlap = primary, rest = secondary
    - No overlap → more recent signal (view vs chat) = primary (60%), other = secondary (40%)
    - No engagement data → fall back to holdings-based sectors
    """
    view_sectors = dna.get("view_sectors", [])
    chat_sectors = dna.get("chat_sectors", [])

    if not view_sectors and not chat_sectors:
        # Fall back to holdings-derived sectors
        holdings = [s for s in (dna.get("top_sectors") or [])]
        return holdings, []

    view_set = set(view_sectors)
    chat_set = set(chat_sectors)
    overlap  = view_set & chat_set

    if overlap:
        # Both signals agree → overlapping sectors are the strongest signal
        primary   = [s for s in view_sectors if s in overlap]
        _seen_primary = set(primary)
        secondary = (
            [s for s in view_sectors if s not in overlap] +
            [s for s in chat_sectors if s not in overlap and s not in _seen_primary]
        )
        return primary, secondary

    # No overlap — compare recency to decide which signal gets 60%
    last_view_at = dna.get("last_view_at")   # float epoch or None
    last_chat_at = dna.get("last_chat_at")   # float epoch or None

    if last_view_at is not None and last_chat_at is not None:
        view_is_primary = last_view_at >= last_chat_at
    elif last_view_at is None:
        view_is_primary = False   # only chat data exists
    else:
        view_is_primary = True    # only view data, or chat timestamp missing

    if view_is_primary:
        return view_sectors, chat_sectors
    else:
        return chat_sectors, view_sectors


def _get_recently_recommended(user_id: str, days: int = 7) -> set:
    """Return all tickers recommended to this user in the last N days (excludes dry_run)."""
    try:
        from db.engine import SessionLocal
        from sqlalchemy import text
        with SessionLocal() as s:
            rows = s.execute(text(f"""
                SELECT picks FROM morning_briefs
                WHERE user_id = :uid
                  AND sent_at >= NOW() - INTERVAL '{days} days'
            """), {"uid": user_id}).fetchall()
        excluded = set()
        for row in rows:
            p = row[0] or {}
            for section in ("qarp", "momentum", "dips"):
                for sym in (p.get(section) or []):
                    if sym:
                        excluded.add(sym)
        if excluded:
            print(f"[morning_brief] Excluding {len(excluded)} recently recommended tickers: {sorted(excluded)}", flush=True)
        return excluded
    except Exception as e:
        print(f"[morning_brief] Warning: could not fetch recent recommendations: {e}", flush=True)
        return set()


def load_cfg() -> dict:
    with open(_CFG_PATH) as f:
        return yaml.safe_load(f)


# ── User name resolution ──────────────────────────────────────────────────────

def _get_user_name(cfg: dict, user_id: str = "default") -> str:
    """
    Look up user's name from Postgres — UserProfile first (Google/email),
    then users.name (phone signup). Falls back to config.yaml user.name.
    """
    if user_id and user_id != "default":
        try:
            from sqlalchemy import text
            from db.engine import SessionLocal

            with SessionLocal() as s:
                # Try user_profiles first (Google/email sign-in)
                row = s.execute(text(
                    "SELECT name FROM user_profiles WHERE user_id = :uid LIMIT 1"
                ), {"uid": user_id}).fetchone()
                if row and row[0]:
                    return row[0].split()[0]

                # Fall back to users.name (phone sign-up)
                row = s.execute(text(
                    "SELECT name FROM users WHERE id = :uid LIMIT 1"
                ), {"uid": user_id}).fetchone()
                if row and row[0]:
                    return row[0].split()[0]
        except Exception as e:
            print(f"[brief] user name DB lookup failed: {e}")

    return cfg.get("user", {}).get("name", "there")


# ── Interest pattern detection ───────────────────────────────────────────────

def _detect_interest_pattern(clicked: list, searched: list, chatbot_discussed: list) -> dict:
    """
    Cross-reference clicked stocks, search history, and chatbot-discussed stocks
    to detect a dominant sector/theme.

    Weighting: clicks = 3x (strongest purchase-intent signal),
               searches + chatbot = 2x each.
    Returns a pattern dict for the Claude prompt.
    """
    all_tickers = list(set(clicked + searched + chatbot_discussed))
    if not all_tickers:
        return {"has_pattern": False, "dominant_sector": None, "confidence": "low"}

    try:
        from db_connection import get_db
        db  = get_db()
        ph  = ",".join(["?" for _ in all_tickers])
        rows = db.execute(
            f"SELECT symbol, sector FROM companies WHERE symbol IN ({ph})",
            all_tickers,
        ).fetchall()
    except Exception as e:
        print(f"[brief] pattern-detect DB error: {e}")
        return {"has_pattern": False, "dominant_sector": None, "confidence": "low"}

    sym_to_sector = {r[0]: r[1] for r in rows if r[1]}

    sector_scores: dict = {}
    for t in clicked:
        s = sym_to_sector.get(t)
        if s:
            sector_scores[s] = sector_scores.get(s, 0) + 3
    for t in searched + chatbot_discussed:
        s = sym_to_sector.get(t)
        if s:
            sector_scores[s] = sector_scores.get(s, 0) + 2

    if not sector_scores:
        return {"has_pattern": False, "dominant_sector": None, "confidence": "low"}

    total    = sum(sector_scores.values())
    top      = sorted(sector_scores.items(), key=lambda x: x[1], reverse=True)[:3]
    top_sec, top_cnt = top[0]
    top_pct  = top_cnt / total

    has_pattern = top_pct >= 0.40   # 40 %+ in one sector = clear pattern
    return {
        "has_pattern":       has_pattern,
        "dominant_sector":   top_sec if has_pattern else None,
        "top_sector_pct":    round(top_pct * 100, 1),
        "confidence":        "high" if top_pct >= 0.60 else ("medium" if top_pct >= 0.40 else "low"),
        "top_sectors":       [{"sector": s, "score": c} for s, c in top],
        "all_interest_tickers": all_tickers,
    }


# ── Investor DNA derivation ───────────────────────────────────────────────────

def _get_investor_dna(user_id: str = "default") -> dict:
    """
    Read Postgres era_behavioral_traits (NEW) + user_stock_context for investor DNA.
    Extracts: investment themes, behavioral traits, sector preferences, time horizon.
    Returns a rich dict for use in narrative generation.
    """
    try:
        # ── NEW: Fetch from Postgres era_behavioral_traits ────────────────────
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker
        from db.engine import get_engine
        from db.models import EraBehavioralTraits, UserStockContext, EraStockView, UserSearchHistory

        engine = get_engine()
        Session = sessionmaker(bind=engine)
        session = Session()

        # Get behavioral traits (long-term memory from chat analysis)
        traits = session.query(EraBehavioralTraits).filter_by(user_id=user_id).first()

        # Get user's stock context (holdings, watchlist, thesis)
        contexts = session.query(UserStockContext).filter_by(user_id=user_id).all()

        # ── Recent engagement signals (last 30 days) ──────────────────────────
        import time as _t
        from datetime import datetime as _dtnow, timedelta as _td
        _thirty_ago  = _t.time() - 30 * 86400
        _cutoff_date = (_dtnow.now() - _td(days=30)).strftime("%Y-%m-%d")

        # Stocks the user actually clicked/viewed (era_stock_views)
        click_views = session.query(EraStockView).filter(
            EraStockView.user_id   == user_id,
            EraStockView.viewed_at >= _thirty_ago,
        ).order_by(EraStockView.viewed_at.desc()).all()

        # Search history (user_search_history)
        search_hist = session.query(UserSearchHistory).filter(
            UserSearchHistory.user_id      == user_id,
            UserSearchHistory.session_date >= _cutoff_date,
        ).all()

        session.close()

        if not traits and not contexts:
            return {"has_data": False}

        # ── Extract from behavioral traits ────────────────────────────────────
        theme = None
        related_sectors = []
        risk_tolerance = None
        investment_style_scores = {}
        sector_preferences = {}

        if traits:  # noqa — theme/related_sectors set inside the block below
            risk_tolerance = traits.risk_tolerance

            # Parse diversification_preference — may be JSON (new: contains theme)
            # or a plain string (old format: "low/medium/high")
            div_raw = traits.diversification_preference or ""
            try:
                import json as _json
                div_data = _json.loads(div_raw)
                theme           = div_data.get("primary_theme") or None
                related_raw     = div_data.get("related_sectors") or ""
                related_sectors = [s.strip() for s in related_raw.split(",") if s.strip()]
            except (ValueError, TypeError):
                theme           = None  # old plain-string value — no theme info yet
                related_sectors = []

            # Extract top investment styles
            investment_style_scores = {
                "value": traits.value_investor or 0,
                "growth": traits.growth_investor or 0,
                "quality": traits.quality_investor or 0,
                "dividend": traits.dividend_investor or 0,
                "momentum": traits.momentum_investor or 0,
                "turnaround": traits.turnaround_investor or 0,
            }

            # Extract sector preferences
            sector_preferences = {
                "banking": traits.sector_banking or 0,
                "it": traits.sector_it or 0,
                "pharma": traits.sector_pharma or 0,
                "defence": traits.sector_defence or 0,
                "psu": traits.sector_psu or 0,
            }

        # ── Extract from stock context (holdings, watchlist) ─────────────────
        holding = [c for c in contexts if c.holding_status == "holding"]
        watching = [c for c in contexts if c.holding_status == "watchlist"]

        # ── Click / search signal processing ─────────────────────────────────
        clicked_not_held = [v.ticker for v in click_views if not v.held][:15]
        held_from_clicks  = [v.ticker for v in click_views if v.held]
        searched_tickers  = list({h.ticker for h in search_hist if h.ticker})[:15]
        chatbot_tickers   = [c.ticker for c in contexts]

        interest_pattern = _detect_interest_pattern(
            clicked           = clicked_not_held,
            searched          = searched_tickers,
            chatbot_discussed = chatbot_tickers,
        )

        # Combined held list — these are EXCLUDED from WhatsApp recommendations
        all_held_tickers = list(set([c.ticker for c in holding] + held_from_clicks))

        # Top sectors from their holdings
        holding_tickers = [c.ticker for c in holding]
        top_sectors_from_holdings = []
        if holding_tickers:
            try:
                from db_connection import get_db
                db = get_db()
                ph = ",".join(["?" for _ in holding_tickers])
                rows = db.execute(
                    f"SELECT symbol, sector FROM companies WHERE symbol IN ({ph})",
                    holding_tickers
                ).fetchall()
                sectors = [r[1] for r in rows if r[1]]
                sector_counts = Counter(sectors)
                top_sectors_from_holdings = [s for s, _ in sector_counts.most_common(3)]
            except Exception:
                pass

        # Time horizon from holdings
        horizons = [c.time_horizon for c in holding if c.time_horizon]
        dominant_horizon = Counter(horizons).most_common(1)[0][0] if horizons else None

        # Thesis keywords from holdings
        all_thesis = " ".join(c.thesis or "" for c in contexts if c.thesis)
        kw_list = [
            "growth", "value", "turnaround", "dividend", "moat", "technology",
            "banking", "infrastructure", "consumption", "export", "AI", "automation",
            "debt-free", "promoter buying", "re-rating", "margin expansion", "scalable",
            "market leader", "cash-rich", "undervalued",
        ]
        thesis_keywords = [kw for kw in kw_list if kw.lower() in all_thesis.lower()][:6]

        # ── Sector lookup for view + chat signals ────────────────────────────
        all_interest_tickers = list(set(clicked_not_held + searched_tickers + chatbot_tickers))
        _ticker_to_sector: dict = {}
        if all_interest_tickers:
            try:
                from db_connection import get_db as _get_db2
                _db2 = _get_db2()
                _ph2 = ",".join(["?" for _ in all_interest_tickers])
                _rows2 = _db2.execute(
                    f"SELECT symbol, sector FROM companies WHERE symbol IN ({_ph2})",
                    all_interest_tickers,
                ).fetchall()
                _ticker_to_sector = {r[0]: r[1] for r in _rows2 if r[1]}
            except Exception as _e:
                print(f"[brief] sector lookup for bias: {_e}")

        _seen_vs: set = set()
        view_sectors: list = []
        for _t in (clicked_not_held + searched_tickers):
            _s = _ticker_to_sector.get(_t)
            if _s and _s not in _seen_vs:
                _seen_vs.add(_s)
                view_sectors.append(_s)

        _seen_cs: set = set()
        chat_sectors: list = []
        for _t in chatbot_tickers:
            _s = _ticker_to_sector.get(_t)
            if _s and _s not in _seen_cs:
                _seen_cs.add(_s)
                chat_sectors.append(_s)

        # ── Recency timestamps ────────────────────────────────────────────────
        last_view_at = max(
            (v.viewed_at for v in click_views if v.viewed_at is not None),
            default=None,
        )
        _chat_ts_raw = max(
            (c.updated_at for c in contexts if c.updated_at),
            default=None,
        )
        last_chat_at: float | None = None
        if _chat_ts_raw:
            try:
                from datetime import datetime as _dtc
                if isinstance(_chat_ts_raw, str):
                    for _fmt in ("%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
                        try:
                            last_chat_at = _dtc.strptime(_chat_ts_raw, _fmt).timestamp()
                            break
                        except ValueError:
                            continue
                else:
                    last_chat_at = float(_chat_ts_raw)
            except Exception:
                pass

        return {
            "has_data":                    True,
            "holding_count":               len(holding),
            "watching_count":              len(watching),
            "top_sectors":                 top_sectors_from_holdings,
            "dominant_horizon":            dominant_horizon,
            "thesis_keywords":             thesis_keywords,
            "held_stocks":                 [
                {
                    "ticker":       c.ticker,
                    "thesis":       c.thesis or "",
                    "time_horizon": c.time_horizon or "",
                    "buy_price":    c.buy_price,
                }
                for c in holding[:6]
            ],
            "watched_stocks":              [c.ticker for c in watching[:6]],
            # Investment theme & related sectors from behavioral traits
            "primary_investment_theme":    theme,
            "related_sector_interests":    related_sectors,
            "risk_tolerance":              risk_tolerance,
            "investment_style_scores":     investment_style_scores,
            "sector_preferences":          sector_preferences,
            # Click / search engagement signals (last 30 days)
            "recently_clicked_tickers":   clicked_not_held[:10],
            "recently_searched_tickers":  searched_tickers[:10],
            # Cross-signal pattern analysis
            "interest_pattern":           interest_pattern,
            # Held tickers to EXCLUDE from recommendations
            "all_held_tickers":           all_held_tickers,
            # Sector bias signals (new — used by _compute_sector_bias)
            "view_sectors":               view_sectors,
            "chat_sectors":               chat_sectors,
            "last_view_at":               last_view_at,
            "last_chat_at":               last_chat_at,
        }
    except Exception as e:
        print(f"[brief] investor DNA error: {e}", flush=True)
        return {"has_data": False}


# ── Claude narrative generation ───────────────────────────────────────────────

def _call_claude(prompt: str, max_tokens: int = 1200) -> str | None:
    """Single Claude API call. Returns response text or None on failure."""
    try:
        import anthropic
        api_key = os.getenv("ANTHROPIC_API_KEY", "")
        if not api_key:
            print("[brief] ANTHROPIC_API_KEY not set — skipping narrative")
            return None
        client = anthropic.Anthropic(api_key=api_key)
        msg = client.messages.create(
            model      = "claude-haiku-4-5-20251001",
            max_tokens = max_tokens,
            messages   = [{"role": "user", "content": prompt}],
        )
        return msg.content[0].text.strip()
    except Exception as e:
        print(f"[brief] Claude API error: {e}")
        return None


def _generate_personalised_content(
    user_name:  str,
    dna:        dict,
    macro:      list,
    qarp:       list,
    momentum:   list,
    dips:       list,
    radar:      dict,
) -> dict:
    """
    Ask Claude to write a fully personalised brief narrative.
    Returns a dict with keys: dna_label, dna_traits, intro,
    qarp_rationale, momentum_rationale, dips_rationale, whatsapp_bullets.
    Falls back to safe defaults if Claude is unavailable.
    """
    # ── Fallback defaults (used if Claude call fails) ─────────────────────────
    primary_theme_label = dna.get("primary_investment_theme", "Equity Researcher").title()
    fallback = {
        "dna_label":            primary_theme_label,
        "dna_traits":           [
            f"Focuses on {dna.get('primary_investment_theme', ', '.join(dna.get('top_sectors', ['equities'])[:2]))}",
            f"{dna.get('dominant_horizon', 'Medium-term').capitalize()} horizon investor" if dna.get("dominant_horizon") else "Fundamentals-driven approach",
            f"Interested in {', '.join(dna.get('related_sector_interests', [])[:2]) or 'multiple sectors'}" if dna.get("related_sector_interests") else "Diversified investor",
        ],
        "intro":                (
            f"Good morning, {user_name}! Your {primary_theme_label.lower()} brief for today. "
            f"Markets opened with tailwinds for {dna.get('primary_investment_theme', 'your portfolio')} — "
            f"we've flagged ideas aligned to your theme below."
        ),
        "qarp_rationale":       f"Quality businesses in your {dna.get('primary_investment_theme', 'target')} wheelhouse — solid fundamentals with room to grow.",
        "momentum_rationale":   f"Consistent growers riding {', '.join(dna.get('related_sector_interests', [])[:2]) or 'sector'} tailwinds — your style.",
        "dips_rationale":       f"Quality names matching your theme that slipped yesterday — entry opportunities if thesis still holds.",
        "whatsapp_bullets":     None,  # will be built separately
    }

    if not dna.get("has_data"):
        return fallback

    # ── Compose the prompt ────────────────────────────────────────────────────
    macro_summary = ", ".join(
        f"{m['label']} {('+' if m['chg'] >= 0 else '')}{m['chg']}%"
        for m in macro[:5]
    ) if macro else "macro data unavailable"

    held_summary = "; ".join(
        f"{s['ticker']}"
        + (f" (thesis: {s['thesis'][:80]})" if s.get("thesis") else "")
        + (f" [{s['time_horizon']}]" if s.get("time_horizon") else "")
        for s in dna.get("held_stocks", [])[:5]
    ) or "none"

    watched_summary = ", ".join(dna.get("watched_stocks", [])[:5]) or "none"

    # NEW: Extract investment theme and related sectors
    primary_theme = dna.get("primary_investment_theme") or "general equities"
    related_sectors_str = ", ".join(dna.get("related_sector_interests", [])) or "none"
    risk_tolerance = dna.get("risk_tolerance") or "moderate"

    # ── Click / search signals for pattern-aware personalisation ─────────────
    recently_clicked = dna.get("recently_clicked_tickers", [])
    recently_searched = dna.get("recently_searched_tickers", [])
    pattern          = dna.get("interest_pattern", {})
    all_held         = dna.get("all_held_tickers", [])

    click_str        = ", ".join(recently_clicked[:8]) or "none"
    search_str       = ", ".join(recently_searched[:8]) or "none"
    held_exclude_str = ", ".join(all_held[:15]) if all_held else "none"

    if pattern.get("has_pattern"):
        pattern_str = (
            f"STRONG PATTERN ({pattern.get('confidence','').upper()}): User shows concentrated "
            f"interest in {pattern['dominant_sector']} sector "
            f"({pattern.get('top_sector_pct', '?')}% of weighted interactions across clicks + "
            f"searches + chatbot). PRIORITIZE stocks from this sector and its ecosystem peers."
        )
    else:
        pattern_str = (
            f"NO DOMINANT SECTOR PATTERN yet — interests spread across sectors. "
            f"Give equal weight to: clicked stocks ({click_str[:80]}) and "
            f"chatbot-discussed stocks. Find a common investment angle (growth/value/dividend) "
            f"across the user's varied interests."
        )

    qarp_picks = ", ".join(
        f"{s['symbol']} ({s.get('sector','?')[:12]}, PE {s.get('pe','?')}x, ROE {s.get('roe','?')}%)"
        for s in qarp[:5]
    ) or "none"

    mom_picks = ", ".join(
        f"{s['symbol']} (EPS growth {s.get('eps_growth','?')}%, ROE {s.get('roe','?')}%)"
        for s in momentum[:3]
    ) or "none"

    dip_picks = ", ".join(
        f"{s['symbol']} (dipped {s.get('day_change_pct','?')}%, PE {s.get('pe','?')}x)"
        for s in dips[:3]
    ) or "none"

    radar_tickers = ", ".join(
        s["symbol"] for s in radar.get("stocks", [])[:5]
    ) if radar else "none"

    prompt = f"""You are writing a hyper-personalised morning investment brief for {user_name}.

INVESTOR PROFILE:
- Primary investment theme: {primary_theme}
- Related sectors they're interested in: {related_sectors_str}
- Risk tolerance: {risk_tolerance}
- Sectors of interest: {', '.join(dna.get('top_sectors', [])) or 'general'}
- Time horizon: {dna.get('dominant_horizon') or 'not specified'}
- Thesis themes they care about: {', '.join(dna.get('thesis_keywords', [])) or 'fundamentals'}
- Stocks currently held: {held_summary}
- Stocks on watchlist: {watched_summary}
- Recently CLICKED/VIEWED stocks (last 30 days): {click_str}
- Recently SEARCHED stocks (last 30 days): {search_str}
- Cross-signal interest pattern: {pattern_str}

TODAY'S DATA:
- Macro: {macro_summary}
- QARP picks: {qarp_picks}
- Momentum picks: {mom_picks}
- Dip opportunities: {dip_picks}
- On their radar: {radar_tickers}

Write a JSON response (no markdown, no backticks) with these exact keys:

{{
  "dna_label": "3-5 word personality label reflecting their primary investment theme, e.g. 'AI Infrastructure Specialist', 'Dividend Compounder', 'PSU Turnaround Hunter'",
  "dna_traits": ["trait 1 (7-12 words)", "trait 2 (7-12 words)", "trait 3 (7-12 words)"],
  "intro": "2-3 sentence warm opening for {user_name}. Mention their primary theme ('{primary_theme}'), reference their holdings, and highlight 1-2 macro signals relevant to their portfolio.",
  "qarp_rationale": "1-2 sentences explaining why today's QARP picks fit this investor's '{primary_theme}' angle and related sectors ({related_sectors_str or 'their interests'}).",
  "momentum_rationale": "1-2 sentences on why momentum picks align with their theme and offering related-sector opportunities.",
  "dips_rationale": "1-2 sentences on why dip candidates match their thesis, including any related-sector plays that are also dipping.",
  "whatsapp_bullets": [
    "exactly 5 bullet strings (no bullet symbols) — MUST cover: 1 macro or VIX signal, 1 their theme + holdings context, 1 QARP or momentum pick with symbol + key metric, 1 RELATED-SECTOR observation showing strength alongside user's sector of interest, 1 dip pick with symbol + drop% + PE",
    "each bullet max 14 words",
    "every bullet states a fact or observation — NEVER an action instruction (no buy/sell/skip/wait/entry)",
    "NO generic closing advice or emotional sign-off — every bullet must reference a ticker, metric, or specific market signal",
    "string1", "string2", "string3", "string4", "string5"
  ]
}}

CRITICAL RULES:
1. NEVER recommend these tickers — user already holds them: {held_exclude_str}
2. Pattern logic: {pattern_str}
3. If a STRONG PATTERN exists: at least 2 of the 7 WhatsApp bullets must be from that sector or its direct ecosystem.
4. If NO PATTERN: bullets should reflect a mix of clicked + chatbot-discussed stocks with equal weight.
5. ALWAYS explain the CONNECTION for related-sector picks — flag ecosystem peers that are showing strength alongside the user's sector of interest.
   Example: "User clicked realty stocks → flag construction materials / logistics peers that are also moving."
6. The 7th bullet must be a specific stock or sector callout — never a generic motivational or patience-based closing line.
7. NEVER use investment-advice language. Forbidden phrases and their allowed replacements:
   - "buy" / "entry point" / "accumulate" → "worth watching", "worth investigating"
   - "skip" / "avoid" / "pass on this" → just omit that stock; never tell the user to skip
   - "wait for X% dip before entry" / "wait for deeper dips" → "down X%, worth investigating"
   - "add to position" / "hold" / "sell" → not allowed
   - "dip to enter" / "good entry" / "cheap entry" → "at Xx earnings today"
   Bullets must state facts (price move, metric, sector link) — not actions.
8. Do NOT mention the exact interaction-score percentage (e.g. "65% of your pattern") in bullets — say "strong realty interest" or "your realty pattern" instead.

Tone: Smart, warm, direct — like a trusted analyst friend who knows {user_name}'s style.
Language: Plain simple English. No jargon. Say "fell 5%" not "dipped 4.97%". Say "trades at 10x earnings" not "PE 10.15x". Numbers are fine but explain them in one breath. Never call a stock overvalued/undervalued, cheap/expensive, or a buy/sell — state facts only.
No generic disclaimers. Every pick must tie to their detected pattern or related sectors. Make every word count."""

    raw = _call_claude(prompt, max_tokens=900)
    if not raw:
        return fallback

    try:
        # Strip any accidental markdown fences
        cleaned = raw.strip().lstrip("```json").lstrip("```").rstrip("```").strip()
        data    = json.loads(cleaned)

        # Validate required keys
        required = ["dna_label", "dna_traits", "intro", "qarp_rationale",
                    "momentum_rationale", "dips_rationale", "whatsapp_bullets"]
        for k in required:
            if k not in data:
                raise ValueError(f"Missing key: {k}")

        # Ensure whatsapp_bullets is a list of strings (trim to 6-7)
        bullets = [b for b in data["whatsapp_bullets"] if isinstance(b, str) and len(b) > 5]
        data["whatsapp_bullets"] = bullets[:7]

        print(f"[brief] Narrative generated — label: {data['dna_label']}")
        return data

    except Exception as e:
        print(f"[brief] Narrative JSON parse failed: {e}\nRaw: {raw[:300]}")
        return fallback


# ── Macro pulse via yfinance ──────────────────────────────────────────────────

def get_macro_pulse(indices: list[dict]) -> list[dict]:
    import yfinance as yf
    results = []
    for idx in indices:
        try:
            t = yf.Ticker(idx["symbol"])
            h = t.history(period="2d", interval="1d")
            if len(h) < 2:
                continue
            prev  = float(h["Close"].iloc[-2])
            last  = float(h["Close"].iloc[-1])
            chg   = round((last - prev) / prev * 100, 2)
            results.append({
                "label":  idx["label"],
                "symbol": idx["symbol"],
                "price":  round(last, 2),
                "chg":    chg,
                "arrow":  "▲" if chg >= 0 else "▼",
                "color":  "#16a34a" if chg >= 0 else "#dc2626",
            })
        except Exception as e:
            print(f"[macro] {idx['symbol']}: {e}")
    return results


# ── Personalised radar ────────────────────────────────────────────────────────

def _get_zerodha_portfolio() -> list:
    try:
        from data_sources.zerodha import get_holdings
        holdings = get_holdings()
        return [h for h in holdings if h.get("quantity", 0) > 0]
    except Exception as e:
        print(f"[radar] Zerodha unavailable: {e}")
        return []


def _get_top_searched_tickers(days: int = 7, limit: int = 8) -> list[str]:
    try:
        from user_context import get_user_context
        results = get_user_context().get_top_searched(days=days, limit=limit)
        return [r["ticker"] for r in results]
    except Exception as e:
        print(f"[radar] user_context unavailable: {e}")
        return []


def get_radar_snapshot(max_stocks: int = 8) -> dict:
    import yfinance as yf

    zerodha = _get_zerodha_portfolio()
    if zerodha:
        symbols    = [h["tradingsymbol"] for h in zerodha[:max_stocks]]
        source     = "portfolio"
        avg_prices = {h["tradingsymbol"]: h.get("average_price", 0) for h in zerodha}
    else:
        symbols    = _get_top_searched_tickers(days=7, limit=max_stocks)
        source     = "search_history" if symbols else "none"
        avg_prices = {}

    if not symbols:
        return {"source": "none", "stocks": []}

    try:
        from db_connection import get_db
        db  = get_db()
        ph  = ",".join(["?" for _ in symbols])
        fin_rows = db.execute(f"""
            SELECT f.symbol, c.company_name, c.sector,
                   f.eps, f.net_profit, f.revenue, f.equity
            FROM financials f
            JOIN companies c ON c.symbol = f.symbol
            WHERE f.symbol IN ({ph})
              AND f.period = 'annual'
              AND f.year = (
                  SELECT MAX(year) FROM financials
                  WHERE symbol = f.symbol AND period = 'annual'
              )
        """, symbols).fetchall()

        w52_rows = db.execute(f"""
            SELECT symbol, MAX(high), MIN(low)
            FROM prices
            WHERE symbol IN ({ph})
              AND date >= date_trunc('year', current_date - INTERVAL '1 year')
            GROUP BY symbol
        """, symbols).fetchall()
    except Exception as e:
        print(f"[radar] DB query failed: {e}")
        fin_rows, w52_rows = [], []

    fin_by_sym = {r[0]: r for r in fin_rows}
    w52_by_sym = {r[0]: (r[1], r[2]) for r in w52_rows}

    tickers_yf = [s + ".NS" for s in symbols]
    try:
        raw      = yf.download(tickers_yf, period="2d", interval="1d",
                               progress=False, auto_adjust=True)
        close_df = raw["Close"] if "Close" in raw.columns else raw
    except Exception as e:
        print(f"[radar] yfinance download failed: {e}")
        close_df = None

    stocks = []
    for sym in symbols:
        ticker_yf   = sym + ".NS"
        price, day_chg = None, None
        try:
            if close_df is not None:
                if ticker_yf in close_df.columns:
                    series = close_df[ticker_yf].dropna()
                else:
                    series = yf.download(ticker_yf, period="2d",
                                         progress=False, auto_adjust=True)["Close"].dropna()
                if len(series) >= 2:
                    price   = round(float(series.iloc[-1]), 2)
                    prev    = float(series.iloc[-2])
                    day_chg = round((price - prev) / prev * 100, 2) if prev else None
                elif len(series) == 1:
                    price = round(float(series.iloc[-1]), 2)
        except Exception:
            pass

        fin          = fin_by_sym.get(sym)
        company_name = fin[1] if fin else sym
        sector       = fin[2] if fin else "—"
        eps          = fin[3] if fin else None
        pat          = fin[4] if fin else None
        equity       = fin[6] if fin else None

        pe  = round(price / eps, 1)       if price and eps  and eps  > 0 else None
        roe = round(pat / equity * 100, 1) if pat   and equity and equity > 0 else None

        w52               = w52_by_sym.get(sym)
        pct_from_52w_high = None
        if price and w52 and w52[0]:
            pct_from_52w_high = round((price - w52[0]) / w52[0] * 100, 1)

        avg_px  = avg_prices.get(sym, 0)
        pnl_pct = round((price - avg_px) / avg_px * 100, 1) if avg_px and avg_px > 0 and price else None

        stocks.append({
            "symbol":            sym,
            "company_name":      company_name,
            "sector":            sector,
            "price":             price,
            "day_chg_pct":       day_chg,
            "pe":                pe,
            "roe":               roe,
            "pct_from_52w_high": pct_from_52w_high,
            "avg_price":         avg_px if avg_px else None,
            "pnl_pct":           pnl_pct,
        })

    print(f"[radar] source={source} | {len(stocks)} stocks built", flush=True)
    return {"source": source, "stocks": stocks}


# ── HTML helpers ──────────────────────────────────────────────────────────────

def _build_radar_html(radar: dict) -> str:
    source = radar.get("source", "none")
    stocks = radar.get("stocks", [])
    if source == "none" or not stocks:
        return ""

    if source == "portfolio":
        title    = "📊 Your Portfolio — Morning Snapshot"
        subtitle = "Live P&amp;L and key metrics for your Zerodha holdings"
    else:
        title    = "🔭 Your Radar — Most Searched This Week"
        subtitle = "Stocks you've been watching on ERA · Connect Zerodha to see live P&amp;L"

    rows = ""
    for s in stocks:
        sym      = s["symbol"]
        name     = (s.get("company_name") or sym)[:22]
        price    = f"₹{s['price']:,.2f}" if s.get("price") else "—"
        day_chg  = s.get("day_chg_pct")
        pe       = f"{s['pe']}x"  if s.get("pe")  else "—"
        roe      = f"{s['roe']}%" if s.get("roe") else "—"
        w52      = f"{s['pct_from_52w_high']:+.1f}%" if s.get("pct_from_52w_high") is not None else "—"
        pnl      = s.get("pnl_pct")

        def _clr(v):
            if v is None: return "#6b7280"
            return "#16a34a" if float(v) >= 0 else "#dc2626"
        def _sgn(v):
            if v is None: return ""
            return "+" if float(v) >= 0 else ""

        day_cell = (
            f'<span style="color:{_clr(day_chg)}">{_sgn(day_chg)}{day_chg}%</span>'
            if day_chg is not None else "—"
        )
        pnl_cell = (
            f'<span style="color:{_clr(pnl)}">{_sgn(pnl)}{pnl}%</span>'
            if pnl is not None else "—"
        )
        avg_cell = f"₹{s['avg_price']:,.2f}" if s.get("avg_price") else "—"

        rows += f"""<tr>
          <td style="padding:7px 10px;border-bottom:1px solid #f3f4f6;font-weight:600;color:#111827;white-space:nowrap">{sym}</td>
          <td style="padding:7px 10px;border-bottom:1px solid #f3f4f6;color:#6b7280;font-size:.78rem">{name}</td>
          <td style="padding:7px 10px;border-bottom:1px solid #f3f4f6;text-align:right">{price}</td>
          <td style="padding:7px 10px;border-bottom:1px solid #f3f4f6;text-align:right">{day_cell}</td>
          {"<td style='padding:7px 10px;border-bottom:1px solid #f3f4f6;text-align:right'>" + avg_cell + "</td>" if source == "portfolio" else ""}
          {"<td style='padding:7px 10px;border-bottom:1px solid #f3f4f6;text-align:right'>" + pnl_cell + "</td>" if source == "portfolio" else ""}
          <td style="padding:7px 10px;border-bottom:1px solid #f3f4f6;text-align:right;color:#374151">{pe}</td>
          <td style="padding:7px 10px;border-bottom:1px solid #f3f4f6;text-align:right;color:#374151">{roe}</td>
          <td style="padding:7px 10px;border-bottom:1px solid #f3f4f6;text-align:right;color:#6b7280;font-size:.78rem">{w52}</td>
        </tr>"""

    if source == "portfolio":
        header_extra = (
            "<th style='padding:6px 10px;background:#f9fafb;font-size:.7rem;text-transform:uppercase;letter-spacing:.5px;color:#6b7280;border-bottom:2px solid #e5e7eb'>Avg Cost</th>"
            "<th style='padding:6px 10px;background:#f9fafb;font-size:.7rem;text-transform:uppercase;letter-spacing:.5px;color:#6b7280;border-bottom:2px solid #e5e7eb'>P&amp;L</th>"
        )
    else:
        header_extra = ""

    table = f"""<table style="width:100%;border-collapse:collapse;font-size:.82rem">
      <thead><tr>
        <th style="padding:6px 10px;background:#f9fafb;font-size:.7rem;text-transform:uppercase;letter-spacing:.5px;color:#6b7280;border-bottom:2px solid #e5e7eb;text-align:left">Symbol</th>
        <th style="padding:6px 10px;background:#f9fafb;font-size:.7rem;text-transform:uppercase;letter-spacing:.5px;color:#6b7280;border-bottom:2px solid #e5e7eb;text-align:left">Company</th>
        <th style="padding:6px 10px;background:#f9fafb;font-size:.7rem;text-transform:uppercase;letter-spacing:.5px;color:#6b7280;border-bottom:2px solid #e5e7eb;text-align:right">Price</th>
        <th style="padding:6px 10px;background:#f9fafb;font-size:.7rem;text-transform:uppercase;letter-spacing:.5px;color:#6b7280;border-bottom:2px solid #e5e7eb;text-align:right">Today</th>
        {header_extra}
        <th style="padding:6px 10px;background:#f9fafb;font-size:.7rem;text-transform:uppercase;letter-spacing:.5px;color:#6b7280;border-bottom:2px solid #e5e7eb;text-align:right">P/E</th>
        <th style="padding:6px 10px;background:#f9fafb;font-size:.7rem;text-transform:uppercase;letter-spacing:.5px;color:#6b7280;border-bottom:2px solid #e5e7eb;text-align:right">ROE</th>
        <th style="padding:6px 10px;background:#f9fafb;font-size:.7rem;text-transform:uppercase;letter-spacing:.5px;color:#6b7280;border-bottom:2px solid #e5e7eb;text-align:right">vs 52W Hi</th>
      </tr></thead>
      <tbody>{rows}</tbody>
    </table>"""

    return (
        f'<div style="margin-bottom:28px">'
        f'<div style="font-size:.95rem;font-weight:700;color:#111827;margin-bottom:2px">{title}</div>'
        f'<div style="font-size:.72rem;color:#6b7280;margin-bottom:10px">{subtitle}</div>'
        f'{table}</div>'
    )


def _stock_table(stocks: list[dict], cols: list[tuple]) -> str:
    if not stocks:
        return "<p style='color:#6b7280;font-size:.82rem'>No candidates found today.</p>"
    keys   = [k for k, _ in cols]
    labels = [l for _, l in cols]

    header = "".join(
        f'<th style="padding:6px 10px;background:#f9fafb;font-size:.72rem;'
        f'text-transform:uppercase;letter-spacing:.5px;color:#6b7280;'
        f'border-bottom:2px solid #e5e7eb;white-space:nowrap">{l}</th>'
        for l in labels
    )
    rows = ""
    for s in stocks:
        cells = ""
        for k in keys:
            val = s.get(k)
            if val is None:
                disp = "—"
            elif k in ("pe", "de_ratio", "pb"):
                disp = f"{val}x"
            elif k in ("roe", "roce", "pat_margin", "ebitda_margin",
                       "eps_growth", "rev_growth", "pat_growth",
                       "pct_from_52w_high", "pct_from_52w_low", "day_change_pct"):
                color = "#16a34a" if float(val) >= 0 else "#dc2626"
                sign  = "+" if float(val) >= 0 else ""
                disp  = f'<span style="color:{color}">{sign}{val}%</span>'
            elif k in ("market_cap_cr", "revenue", "net_profit"):
                disp = f"₹{val:,.0f}Cr" if val else "—"
            elif k == "price":
                disp = f"₹{val}"
            else:
                disp = str(val)
            cells += (
                f'<td style="padding:6px 10px;border-bottom:1px solid #e5e7eb;'
                f'font-size:.82rem;color:#111827">{disp}</td>'
            )
        rows += f"<tr>{cells}</tr>"

    return (
        f'<table style="width:100%;border-collapse:collapse;font-size:.82rem">'
        f"<thead><tr>{header}</tr></thead>"
        f"<tbody>{rows}</tbody></table>"
    )


def _narrative_block(text: str) -> str:
    """Wrap a narrative paragraph in consistent styling."""
    return (
        f'<p style="font-size:.85rem;color:#374151;line-height:1.65;'
        f'margin:0 0 12px 0;border-left:3px solid #e0e7ff;padding-left:12px">'
        f'{text}</p>'
    )


# ── Main HTML builder ─────────────────────────────────────────────────────────

def build_html(
    user_name:  str,
    macro:      list,
    qarp:       list,
    momentum:   list,
    dips:       list,
    cfg:        dict,
    radar:      dict = None,
    narrative:  dict = None,
    dna:        dict = None,
) -> str:

    today_str = date.today().strftime("%A, %d %b %Y")
    n = narrative or {}

    # ── Macro strip ───────────────────────────────────────────────────────────
    macro_cells = ""
    for m in macro:
        sign = "+" if m["chg"] >= 0 else ""
        macro_cells += (
            f'<td style="padding:10px 18px;text-align:center">'
            f'<div style="font-size:.7rem;color:#6b7280;margin-bottom:3px">{m["label"]}</div>'
            f'<div style="font-size:1rem;font-weight:700;color:#111827">'
            f'{"₹" if "NSE" in m["symbol"] or "INDIA" in m["symbol"] else ""}{m["price"]:,}</div>'
            f'<div style="font-size:.78rem;color:{m["color"]}">'
            f'{m["arrow"]} {sign}{m["chg"]}%</div>'
            f'</td>'
        )
    macro_html = (
        f'<table style="width:100%;background:#f0fdf4;border-radius:10px;margin-bottom:24px">'
        f'<tr>{macro_cells}</tr></table>'
    ) if macro_cells else ""

    # ── Investor DNA card ─────────────────────────────────────────────────────
    dna_html = ""
    if dna and dna.get("has_data") and n.get("dna_label"):
        traits_li = "".join(
            f'<li style="margin-bottom:4px">{t}</li>'
            for t in (n.get("dna_traits") or [])[:3]
        )
        dna_html = f"""
        <div style="background:linear-gradient(135deg,#eff6ff,#f0fdf4);border:1px solid #bfdbfe;
                    border-radius:12px;padding:20px 24px;margin-bottom:24px">
          <div style="font-size:.68rem;font-weight:700;text-transform:uppercase;letter-spacing:.8px;
                      color:#1d4ed8;margin-bottom:6px">Your Investor DNA</div>
          <div style="font-size:1.1rem;font-weight:800;color:#1e3a8a;margin-bottom:10px">
            {n['dna_label']}
          </div>
          <ul style="font-size:.8rem;color:#374151;line-height:1.7;padding-left:18px;margin:0 0 14px 0">
            {traits_li}
          </ul>
          {_narrative_block(n.get('intro', ''))}
        </div>"""

    # ── Section builder ───────────────────────────────────────────────────────
    def section(title: str, subtitle: str, rationale: str, body: str) -> str:
        rationale_html = _narrative_block(rationale) if rationale else ""
        return (
            f'<div style="margin-bottom:32px">'
            f'<div style="font-size:.95rem;font-weight:700;color:#111827;margin-bottom:2px">{title}</div>'
            f'<div style="font-size:.72rem;color:#6b7280;margin-bottom:10px">{subtitle}</div>'
            f'{rationale_html}'
            f'{body}</div>'
        )

    # ── Stock tables ──────────────────────────────────────────────────────────
    qarp_html = _stock_table(
        qarp[:cfg["morning_brief"].get("sector_picks", {}).get("count", 6)],
        [
            ("symbol",            "Symbol"),
            ("company_name",      "Company"),
            ("sector",            "Sector"),
            ("price",             "Price"),
            ("pe",                "P/E"),
            ("roe",               "ROE"),
            ("pat_margin",        "PAT%"),
            ("de_ratio",          "D/E"),
            ("pct_from_52w_high", "vs 52W High"),
            ("market_cap_cr",     "Mkt Cap"),
        ],
    )
    mom_html = _stock_table(
        momentum[:cfg["morning_brief"].get("sector_picks", {}).get("count", 6)],
        [
            ("symbol",        "Symbol"),
            ("company_name",  "Company"),
            ("sector",        "Sector"),
            ("price",         "Price"),
            ("pe",            "P/E"),
            ("eps_growth",    "EPS Gr%"),
            ("rev_growth",    "Rev Gr%"),
            ("roe",           "ROE"),
            ("market_cap_cr", "Mkt Cap"),
        ],
    )
    dip_html = _stock_table(
        dips,
        [
            ("symbol",           "Symbol"),
            ("company_name",     "Company"),
            ("sector",           "Sector"),
            ("price",            "Price"),
            ("day_change_pct",   "Yesterday"),
            ("pe",               "P/E"),
            ("roe",              "ROE"),
            ("pct_from_52w_high","vs 52W Hi"),
        ],
    )

    html = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
</head>
<body style="margin:0;padding:0;background:#f3f4f6;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif">
<table width="100%" cellpadding="0" cellspacing="0" style="background:#f3f4f6;padding:32px 0">
<tr><td align="center">
<table width="660" cellpadding="0" cellspacing="0"
       style="background:#ffffff;border-radius:16px;overflow:hidden;box-shadow:0 4px 24px rgba(0,0,0,.09)">

  <!-- Header -->
  <tr><td style="background:linear-gradient(135deg,#1e3a8a,#4f46e5);padding:28px 32px">
    <table width="100%" cellpadding="0" cellspacing="0"><tr>
      <td>
        <div style="font-size:1.45rem;font-weight:800;color:#fff;letter-spacing:-.02em">ERA Morning Brief</div>
        <div style="font-size:.82rem;color:#bfdbfe;margin-top:5px">{today_str} &nbsp;·&nbsp; Good morning, {user_name}!</div>
      </td>
      <td align="right" style="vertical-align:middle">
        <svg width="38" height="38" viewBox="0 0 36 36" fill="none" xmlns="http://www.w3.org/2000/svg">
          <rect width="36" height="36" rx="8" fill="rgba(255,255,255,0.12)"/>
          <polyline points="4,26 10,18 16,22 24,10 32,14" stroke="#f0b429" stroke-width="2.2"
                    stroke-linecap="round" stroke-linejoin="round" fill="none"/>
          <circle cx="32" cy="14" r="2.5" fill="#f0b429"/>
          <line x1="4" y1="29" x2="32" y2="29" stroke="#f0b429" stroke-width="1" opacity="0.35"/>
        </svg>
      </td>
    </tr></table>
  </td></tr>

  <!-- Body -->
  <tr><td style="padding:28px 32px">

    {macro_html}

    {dna_html}

    {_build_radar_html(radar) if radar else ""}

    {section(
        "🎯 Quality at Reasonable Price",
        "Strong fundamentals · Trading in value zone · Sorted by composite quality score",
        n.get("qarp_rationale", ""),
        qarp_html
    )}

    {section(
        "🚀 Momentum Compounders",
        "Consistent EPS + revenue growth · Low leverage",
        n.get("momentum_rationale", ""),
        mom_html
    )}

    {section(
        "📉 Yesterday's Notable Dips",
        f"Quality stocks that fell ≥{cfg['morning_brief']['yesterday_dips']['min_drop_pct']}% yesterday — potential entry opportunities",
        n.get("dips_rationale", ""),
        dip_html
    )}

  </td></tr>

  <!-- Footer -->
  <tr><td style="background:#f9fafb;padding:18px 32px;border-top:1px solid #e5e7eb">
    <div style="font-size:.7rem;color:#9ca3af;line-height:1.6">
      ERA · Indian Equity Research Assistant · Powered by Anthropic Claude<br>
      Data sourced from NSE &amp; Screener.in. This is not investment advice.
      Always consult a SEBI-registered advisor before making investment decisions.
    </div>
  </td></tr>

</table>
</td></tr></table>
</body></html>"""

    return html


# ── WhatsApp builder ──────────────────────────────────────────────────────────

def build_whatsapp(
    user_name:  str,
    macro:      list,
    qarp:       list,
    dips:       list,
    radar:      dict = None,
    narrative:  dict = None,
) -> str:
    today_str = date.today().strftime("%d %b %Y")
    n         = narrative or {}
    bullets   = n.get("whatsapp_bullets")

    # ── Use Claude-generated bullets if available ─────────────────────────────
    if bullets and len(bullets) >= 4:
        bullet_lines = "\n".join(f"• {b}" for b in bullets[:5])
        return (
            f"🌅 Morning Brief — {today_str}\n"
            f"Good morning {user_name}!\n\n"
            f"Insights aligned with your interests:\n\n"
            f"{bullet_lines}\n\n"
            f"Explore more at intrynsic.ai\n\n"
            f"Not investment advice"
        )

    # ── Fallback: rule-based compact brief ───────────────────────────────────
    fallback_bullets = []

    if macro:
        m = macro[0]
        sign = "+" if m["chg"] >= 0 else ""
        fallback_bullets.append(f"{m['label']} {sign}{m['chg']}% today")

    if qarp:
        s = qarp[0]
        fallback_bullets.append(
            f"{s['symbol']} ({s.get('sector','?')[:12]}) — "
            f"PE {s.get('pe','?')}x, ROE {s.get('roe','?')}%"
        )

    if len(qarp) > 1:
        s = qarp[1]
        fallback_bullets.append(
            f"{s['symbol']} — EPS {s.get('eps_growth','?')}% growth, ROE {s.get('roe','?')}%"
        )

    if dips:
        s = dips[0]
        chg = s.get("day_change_pct", 0)
        fallback_bullets.append(
            f"{s['symbol']} down {abs(chg)}% yesterday — now at {s.get('pe','?')}x earnings"
        )

    if radar and radar.get("stocks"):
        r = radar["stocks"][0]
        chg = r.get("day_chg_pct")
        chgs = f"{'+' if chg and chg >= 0 else ''}{chg}%" if chg is not None else "—"
        fallback_bullets.append(f"{r['symbol']} {chgs} today — on your radar")

    bullet_lines = "\n".join(f"• {b}" for b in fallback_bullets[:5])
    return (
        f"🌅 Morning Brief — {today_str}\n"
        f"Good morning {user_name}!\n\n"
        f"Insights aligned with your interests:\n\n"
        f"{bullet_lines}\n\n"
        f"Explore more at intrynsic.ai\n\n"
        f"Not investment advice"
    )


# ── Activity gate ─────────────────────────────────────────────────────────────

def _working_days_since(d: date) -> int:
    """Count Mon-Fri days between d (exclusive) and today (inclusive)."""
    today = date.today()
    if d >= today:
        return 0
    count = 0
    current = d + timedelta(days=1)
    while current <= today:
        if current.weekday() < 5:
            count += 1
        current += timedelta(days=1)
    return count


def _last_activity_date(user_id: str) -> date | None:
    """
    Return the most recent date the user was active on the platform.

    Live signals (actually written by the app):
      - chat_sessions.last_active  — updated every chat turn
      - era_behavioral_traits.updated_at — updated when AI analyses the conversation

    The old tables (era_conversations, era_stock_views, user_search_history)
    are SQLite migration artifacts and are no longer written to, so we skip them.
    """
    try:
        from db.engine import SessionLocal
        from sqlalchemy import text
        from datetime import datetime as _dt

        candidates: list[date] = []
        with SessionLocal() as s:
            # Most recent chat session activity
            row = s.execute(text(
                "SELECT MAX(last_active) FROM chat_sessions WHERE user_id = :uid"
            ), {"uid": user_id}).scalar()
            if row:
                candidates.append(_dt.fromtimestamp(float(row)).date())

            # Long-term memory / behavioral traits update
            row = s.execute(text(
                "SELECT updated_at FROM era_behavioral_traits WHERE user_id = :uid"
            ), {"uid": user_id}).scalar()
            if row:
                candidates.append(_dt.fromtimestamp(float(row)).date())

        if candidates:
            result = max(candidates)
            print(f"[morning_brief] Last activity signals: {candidates} → {result}", flush=True)
            return result
        return None
    except Exception as e:
        print(f"[morning_brief] Activity check error: {e}", flush=True)
        return None


def _already_sent_today(user_id: str) -> bool:
    """True if a non-dry_run brief was already sent today for this user."""
    try:
        from db.engine import SessionLocal
        from sqlalchemy import text
        with SessionLocal() as s:
            row = s.execute(text("""
                SELECT id FROM morning_briefs
                WHERE user_id = :uid
                  AND DATE(sent_at AT TIME ZONE 'UTC') = CURRENT_DATE
                  AND status != 'dry_run'
                LIMIT 1
            """), {"uid": user_id}).fetchone()
        return row is not None
    except Exception as e:
        print(f"[morning_brief] Already-sent check error: {e}", flush=True)
        return False


def _last_reengagement_date(user_id: str) -> date | None:
    """Return the sent_at date of the most recent re-engagement brief for this user."""
    try:
        from db.engine import SessionLocal
        from sqlalchemy import text
        with SessionLocal() as s:
            row = s.execute(text("""
                SELECT sent_at FROM morning_briefs
                WHERE user_id = :uid
                  AND dna_label = 're-engagement'
                  AND status != 'dry_run'
                ORDER BY sent_at DESC LIMIT 1
            """), {"uid": user_id}).fetchone()
        if row:
            sent = row[0]
            return sent.date() if hasattr(sent, "date") else date.fromisoformat(str(sent)[:10])
        return None
    except Exception as e:
        print(f"[morning_brief] Last re-engagement check error: {e}", flush=True)
        return None


def _should_send_brief(user_id: str) -> str:
    """
    Returns one of:
      'send'     — user was active on the last working day; proceed with regular brief
      'reengage' — user has been away 5+ working days; send performance recap
      'skip'     — no activity ever, or already sent today, or inactive 2-4 days

    Re-engagement cadence: once every 5 working days while the user stays away.
    If the user returns between sends, their next brief is a normal 'send'.
    """
    if _already_sent_today(user_id):
        print("[morning_brief] Already sent today — skip", flush=True)
        return "skip"

    last_active = _last_activity_date(user_id)
    if last_active is None:
        print("[morning_brief] No activity on record — skip", flush=True)
        return "skip"

    days_away = _working_days_since(last_active)
    print(f"[morning_brief] Last activity: {last_active} ({days_away} working days ago)", flush=True)

    if days_away >= 5:
        # Throttle: only re-engage every 5 working days within the same absence streak.
        # last_reeng > last_active means it was sent after the user's last visit (still away).
        last_reeng = _last_reengagement_date(user_id)
        if last_reeng and last_reeng > last_active:
            days_since_reeng = _working_days_since(last_reeng)
            if days_since_reeng < 5:
                remaining = 5 - days_since_reeng
                print(
                    f"[morning_brief] Re-engagement sent {days_since_reeng} working days ago "
                    f"— skip ({remaining} more to go)", flush=True
                )
                return "skip"
        return "reengage"

    if days_away <= 1:   # active today or yesterday — user returned, send normal brief
        return "send"
    return "skip"        # 2-4 days away — wait for them to come back


# ── Re-engagement brief ────────────────────────────────────────────────────────

def _get_last_brief_picks(user_id: str) -> dict:
    """Fetch the most recent brief's picks and sent_at timestamp."""
    try:
        from db.engine import SessionLocal
        from sqlalchemy import text
        with SessionLocal() as s:
            row = s.execute(text("""
                SELECT picks, sent_at FROM morning_briefs
                WHERE user_id = :uid
                  AND status != 'dry_run'
                  AND dna_label != 're-engagement'
                  AND picks IS NOT NULL
                  AND picks::text != '{"qarp": [], "momentum": [], "dips": []}'
                ORDER BY sent_at DESC LIMIT 1
            """), {"uid": user_id}).fetchone()
        if row:
            return {"picks": row[0] or {}, "sent_at": row[1]}
    except Exception as e:
        print(f"[morning_brief] Last brief fetch error: {e}", flush=True)
    return {}


def _build_reengagement_bullets(user_id: str, since_date: date = None) -> list[str]:
    """
    Compare the stocks from the last brief against today's price.
    Returns up to 5 performance strings for the template.
    Pass since_date to override the sent_at date (e.g. for dry-run testing).
    """
    last = _get_last_brief_picks(user_id)
    if not last:
        return ["Markets kept moving — here's what's new today"]

    picks = last.get("picks", {})
    sent_at = last.get("sent_at")
    all_symbols = []
    for section in ("qarp", "momentum", "dips"):
        all_symbols += [s for s in (picks.get(section) or []) if s]
    all_symbols = list(dict.fromkeys(all_symbols))[:6]  # dedup, keep order

    if not all_symbols or (sent_at is None and since_date is None):
        return ["Markets kept moving — here's what's new today"]

    if since_date:
        sent_date = since_date
    else:
        try:
            sent_date = sent_at.date() if hasattr(sent_at, "date") else date.fromisoformat(str(sent_at)[:10])
        except Exception:
            return ["Markets kept moving — here's what's new today"]

    try:
        from db_connection import get_db
        db = get_db()
        ph = ",".join(["?" for _ in all_symbols])

        then_rows = db.execute(f"""
            SELECT symbol, close FROM prices
            WHERE symbol IN ({ph})
              AND date = (
                  SELECT MAX(date) FROM prices
                  WHERE symbol = prices.symbol AND date <= ?
              )
        """, all_symbols + [str(sent_date)]).fetchall()

        now_rows = db.execute(f"""
            SELECT symbol, close FROM prices
            WHERE symbol IN ({ph})
              AND date = (
                  SELECT MAX(date) FROM prices
                  WHERE symbol = prices.symbol
              )
        """, all_symbols).fetchall()
    except Exception as e:
        print(f"[morning_brief] Re-engagement price fetch error: {e}", flush=True)
        return ["Markets kept moving — here's what's new today"]

    then_price = {r[0]: float(r[1]) for r in then_rows if r[1]}
    now_price  = {r[0]: float(r[1]) for r in now_rows if r[1]}

    # fetch sectors for context
    try:
        ph2 = ",".join(["?" for _ in all_symbols])
        sector_rows = db.execute(
            f"SELECT symbol, sector FROM companies WHERE symbol IN ({ph2})",
            all_symbols
        ).fetchall()
        sectors = {r[0]: r[1] for r in sector_rows if r[1]}
    except Exception:
        sectors = {}

    def _move_label(chg: float) -> str:
        a = abs(chg)
        if a < 1:
            return "held steady"
        if chg > 0:
            if a >= 15: return f"up +{chg}% — strong rally"
            if a >= 5:  return f"up +{chg}% — solid gain"
            return f"up +{chg}% — modest gain"
        else:
            if a >= 15: return f"down {chg}% — sharp drop"
            if a >= 5:  return f"down {chg}% — notable pullback"
            return f"down {chg}% — minor dip"

    bullets: list[str] = []
    for sym in all_symbols:
        t = then_price.get(sym)
        n = now_price.get(sym)
        if t and n and t > 0:
            chg = round((n - t) / t * 100, 1)
            sector = sectors.get(sym, "")
            sector_tag = f" ({sector})" if sector else ""
            bullets.append(f"{sym}{sector_tag} {_move_label(chg)}")
        if len(bullets) >= 4:
            break

    if not bullets:
        bullets.append("Markets kept moving — here's what's new today")

    # pad to 5 if needed
    days_away = _working_days_since(sent_date)
    bullets.insert(0, f"You've been away {days_away} days — here's what changed")
    return bullets[:5]


def _send_reengagement(user_id: str, name: str, whatsapp_to: str | None, cfg: dict) -> None:
    """Build and send a re-engagement WhatsApp brief via template."""
    from alerts.notifier import send_whatsapp_template
    today_str = date.today().strftime("%d %b %Y")
    bullets   = _build_reengagement_bullets(user_id)
    # Pad to exactly 5
    while len(bullets) < 5:
        bullets.append("Explore more at intrynsic.ai")

    params = [today_str, name] + bullets[:5]   # {{1}}..{{7}}
    wa_to  = whatsapp_to or os.getenv("ALERT_WHATSAPP_TO", "")
    ok = send_whatsapp_template(params, to=wa_to)

    status = "sent" if ok else "failed"
    wa_text = (
        f"🌅 Morning Brief — {today_str}\n"
        f"Good morning {name}!\n\n"
        f"Insights aligned with your interests:\n\n"
        + "\n".join(f"• {b}" for b in bullets[:5])
        + "\n\nExplore more at intrynsic.ai\n\nNot investment advice"
    )
    _log_brief_to_db(user_id, {"dna_label": "re-engagement"}, wa_text, [], [], [], status)
    print(f"[morning_brief] Re-engagement brief {status}", flush=True)


# ── Main ──────────────────────────────────────────────────────────────────────

def run(user_id: str = None, whatsapp_to: str = None, force: bool = False):
    cfg  = load_cfg()
    mb   = cfg["morning_brief"]

    print(f"[morning_brief] Starting — {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")

    # ── User name + ID ────────────────────────────────────────────────────────
    if not user_id:
        user_cfg = cfg.get("user", {})
        user_id  = user_cfg.get("user_id") or user_cfg.get("email") or "default"
    name = _get_user_name(cfg, user_id)
    print(f"[morning_brief] User name: {name}  (id={user_id[:8]})")

    # ── Activity gate ─────────────────────────────────────────────────────────
    if not force:
        decision = _should_send_brief(user_id)
        if decision == "skip":
            print("[morning_brief] Activity gate: skip — no brief sent", flush=True)
            return
        if decision == "reengage":
            print("[morning_brief] Activity gate: re-engagement mode", flush=True)
            _send_reengagement(user_id, name, whatsapp_to, cfg)
            return
        print("[morning_brief] Activity gate: send — proceeding", flush=True)
    else:
        print("[morning_brief] Activity gate: bypassed (--force)", flush=True)

    # ── Macro ─────────────────────────────────────────────────────────────────
    macro = []
    if mb["macro"]["enabled"]:
        print("[morning_brief] Fetching macro pulse…")
        macro = get_macro_pulse(mb["macro"]["indices"])
        print(f"[morning_brief] Macro: {len(macro)} indices fetched")

    # ── Investor DNA (fetched early to inform stock picks) ───────────────────
    print("[morning_brief] Deriving investor DNA…")
    dna = _get_investor_dna(user_id)
    primary_sectors, secondary_sectors = _compute_sector_bias(dna)
    print(f"[morning_brief] DNA: has_data={dna.get('has_data')}, "
          f"holding={dna.get('holding_count', 0)}")
    print(f"[morning_brief] Sector bias: primary={primary_sectors[:4]}, "
          f"secondary={secondary_sectors[:4]} "
          f"(view_at={dna.get('last_view_at')}, chat_at={dna.get('last_chat_at')})")

    # ── Stock picks (sector-biased by view/chat overlap + recency) ────────────
    recently_seen = _get_recently_recommended(user_id, days=mb.get("exclude_recent_days", 7))
    sector_cfg = mb.get("sector_picks", {})

    qarp = []
    if sector_cfg.get("enabled", True):
        print("[morning_brief] Fetching QARP ideas…")
        qarp = quality_at_reasonable_price(sector_cfg, symbol_exclude=recently_seen or None)
        qarp = _bias_by_sectors(qarp, primary_sectors, secondary_sectors, sector_cfg.get("count", 6))
        print(f"[morning_brief] QARP: {len(qarp)} candidates")

    momentum = []
    if sector_cfg.get("enabled", True):
        print("[morning_brief] Fetching momentum compounders…")
        momentum = momentum_compounders(sector_cfg, symbol_exclude=recently_seen or None)
        momentum = _bias_by_sectors(momentum, primary_sectors, secondary_sectors, sector_cfg.get("count", 6))
        print(f"[morning_brief] Momentum: {len(momentum)} candidates")

    dips = []
    if mb.get("yesterday_dips", {}).get("enabled", True):
        print("[morning_brief] Fetching yesterday's dips…")
        dips = yesterday_dip_candidates(mb["yesterday_dips"], symbol_exclude=recently_seen or None)
        dips = _bias_by_sectors(dips, primary_sectors, secondary_sectors, mb["yesterday_dips"].get("count", 4))
        print(f"[morning_brief] Dips: {len(dips)} candidates")

    # ── Log picks to recommendations DB ──────────────────────────────────────
    print("[morning_brief] Logging picks to recommendations DB…")
    _log_picks_to_db(qarp, momentum, dips)

    # ── Radar ─────────────────────────────────────────────────────────────────
    print("[morning_brief] Building personalised radar…")
    radar = get_radar_snapshot(max_stocks=8)
    print(f"[morning_brief] Radar: source={radar['source']} | {len(radar['stocks'])} stocks")

    # ── Claude narrative ──────────────────────────────────────────────────────
    print("[morning_brief] Generating personalised narrative with Claude…")
    narrative = _generate_personalised_content(
        user_name = name,
        dna       = dna,
        macro     = macro,
        qarp      = qarp,
        momentum  = momentum,
        dips      = dips,
        radar     = radar,
    )
    print(f"[morning_brief] Narrative ready — '{narrative.get('dna_label', 'n/a')}'")

    # ── Build & send ──────────────────────────────────────────────────────────
    subject = f"ERA Morning Brief — {date.today().strftime('%d %b %Y')}"
    html    = build_html(
        user_name = name,
        macro     = macro,
        qarp      = qarp,
        momentum  = momentum,
        dips      = dips,
        cfg       = cfg,
        radar     = radar,
        narrative = narrative,
        dna       = dna,
    )
    wa_text = build_whatsapp(
        user_name = name,
        macro     = macro,
        qarp      = qarp,
        dips      = dips,
        radar     = radar,
        narrative = narrative,
    )

    if mb["delivery"]["email"]:
        print("[morning_brief] Sending email…")
        send_email(subject, html)

    wa_status = "skipped"
    if mb["delivery"]["whatsapp"]:
        print("[morning_brief] Sending WhatsApp via template…")
        from alerts.notifier import send_whatsapp_template
        today_str    = date.today().strftime("%d %b %Y")
        tpl_bullets  = (narrative.get("whatsapp_bullets") or [])[:5]
        while len(tpl_bullets) < 5:
            tpl_bullets.append("Explore more at intrynsic.ai")
        tpl_params = [today_str, name] + tpl_bullets   # {{1}}..{{7}}
        ok = send_whatsapp_template(tpl_params, to=whatsapp_to)
        wa_status = "sent" if ok else "failed"
        if not ok:
            print(
                "[morning_brief] ⚠️  WhatsApp template FAILED — common causes:\n"
                "  1. Template 'morning_brief' not approved in Plivo console\n"
                "  2. ALERT_WHATSAPP_TO must include country code, e.g. +919876543210\n"
                "  3. Verify PLIVO_AUTH_ID, PLIVO_AUTH_TOKEN, PLIVO_WHATSAPP_FROM in .env\n"
                "  4. PLIVO_MORNING_BRIEF_TEMPLATE_NAME must match the approved template name\n"
            )

    _log_brief_to_db(user_id, narrative, wa_text, qarp, momentum, dips, wa_status)
    print(f"[morning_brief] Done — {datetime.now().strftime('%H:%M:%S')}")


def _get_all_users_with_phone() -> list[dict]:
    """Return all users who have a VERIFIED phone number. Unverified numbers are
    never sent WhatsApp (the owner must prove control via the profile OTP flow)."""
    try:
        from db.engine import SessionLocal
        from sqlalchemy import text
        with SessionLocal() as s:
            rows = s.execute(text(
                "SELECT id, phone, name FROM users "
                "WHERE phone IS NOT NULL AND phone != '' AND phone_verified IS TRUE"
            )).fetchall()
        return [{"user_id": r[0], "phone": r[1], "name": r[2]} for r in rows]
    except Exception as e:
        print(f"[morning_brief] Failed to fetch users: {e}", flush=True)
        return []


def run_all(force: bool = False) -> None:
    """
    Production entry point — loops every user with a phone number,
    checks the activity gate for each, and sends to their own number.
    """
    users = _get_all_users_with_phone()
    print(f"[morning_brief] run_all: {len(users)} users with phone numbers", flush=True)
    for u in users:
        print(f"\n[morning_brief] -- Processing user {u['user_id'][:8]} ({u['name']}) --", flush=True)
        run(user_id=u["user_id"], whatsapp_to=u["phone"], force=force)


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--user-id", default=None, help="Single Postgres user UUID (omit for all users)")
    ap.add_argument("--phone",   default=None, help="Override WhatsApp recipient (single-user mode only)")
    ap.add_argument("--force",    action="store_true", help="Bypass activity gate and dedup check")
    ap.add_argument("--all",      action="store_true", help="Send to all users with a phone number")
    ap.add_argument("--reengage", action="store_true", help="Force-send re-engagement brief (skips dedup, bypasses gate)")
    ap.add_argument("--dry-run",  action="store_true", help="Print WhatsApp content without sending")
    ap.add_argument("--since",    default=None, help="Override sent_at date for dry-run (YYYY-MM-DD), e.g. 2026-06-17")
    a = ap.parse_args()

    if a.dry_run:
        uid = a.user_id
        if not uid:
            cfg      = load_cfg()
            user_cfg = cfg.get("user", {})
            uid      = user_cfg.get("user_id") or user_cfg.get("email") or "default"
        cfg  = load_cfg()
        name = _get_user_name(cfg, uid)
        since = date.fromisoformat(a.since) if a.since else None
        if a.reengage:
            bullets = _build_reengagement_bullets(uid, since_date=since)
        else:
            bullets = ["(run without --dry-run to generate Claude bullets)"] * 5
        today_str = date.today().strftime("%d %b %Y")
        print("\n--- DRY RUN: WhatsApp template params ---")
        print(f"  {{1}} date : {today_str}")
        print(f"  {{2}} name : {name}")
        for i, b in enumerate(bullets[:5], start=3):
            print(f"  {{{{{i}}}}} bullet: {b}")
        print("-----------------------------------------\n")
    elif a.reengage:
        uid  = a.user_id
        if not uid:
            cfg     = load_cfg()
            user_cfg = cfg.get("user", {})
            uid      = user_cfg.get("user_id") or user_cfg.get("email") or "default"
        cfg  = load_cfg()
        name = _get_user_name(cfg, uid)
        print(f"[morning_brief] --reengage mode: user={uid[:8]} ({name})")
        _send_reengagement(uid, name, a.phone, cfg)
    elif a.all:
        run_all(force=a.force)
    else:
        run(user_id=a.user_id, whatsapp_to=a.phone, force=a.force)
