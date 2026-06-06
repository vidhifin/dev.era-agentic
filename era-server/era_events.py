"""
ERA Event Alerts — Level 7: Upcoming Corporate Events + Portfolio Impact

Reads upcoming events from Postgres (nse_events) — populated by nse_calendar_scraper.py
Stores per-user impact alerts in Postgres (era_event_alerts). Schema owned by Alembic.

Public API:
  compute_event_alerts(user_id, portfolio)                -> list[dict]
  get_event_alerts_context(user_id, portfolio, ticker="") -> str
  get_active_alerts(user_id)                              -> list[dict]
"""

from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from db.engine import SessionLocal, CacheSessionLocal
from db.models import EraEventAlert, NseEvent

_HERE        = Path(__file__).parent

DAYS_AHEAD   = 14     # look-ahead window for alert computation
HIGH_PCT     = 15.0   # portfolio weight (%) threshold for HIGH severity
MEDIUM_PCT   = 5.0    # portfolio weight (%) threshold for MEDIUM severity

# Events that carry direct price risk around the date
_RISK_EVENTS     = {"results", "board_meeting"}
# Positive/structural catalysts
_CATALYST_EVENTS = {"dividend", "split", "bonus", "rights"}


# ── Core helpers ──────────────────────────────────────────────────────────────

def _upcoming_events(symbols: list, days: int = DAYS_AHEAD) -> list:
    if not symbols:
        return []
    today = datetime.utcnow().date()
    end   = today + timedelta(days=days)
    try:
        # NseEvent lives in the shared store (universal data); per-user alerts
        # (EraEventAlert) below stay on the per-env app DB.
        with CacheSessionLocal() as db:
            rows = db.execute(
                select(
                    NseEvent.symbol, NseEvent.event_type,
                    NseEvent.event_date, NseEvent.purpose,
                )
                .where(
                    NseEvent.symbol.in_(symbols),
                    NseEvent.event_date.between(today.isoformat(), end.isoformat()),
                )
                .order_by(NseEvent.event_date.asc())
            ).all()
        return [dict(r._mapping) for r in rows]
    except Exception:
        return []


def _severity(event_type: str, exposure_pct: float, days_away: int) -> str:
    if event_type in _RISK_EVENTS:
        if exposure_pct >= HIGH_PCT or (exposure_pct >= MEDIUM_PCT and days_away <= 3):
            return "HIGH"
        if exposure_pct >= MEDIUM_PCT:
            return "MEDIUM"
        return "LOW"
    if event_type in _CATALYST_EVENTS:
        if exposure_pct >= HIGH_PCT:
            return "MEDIUM"
        return "LOW"
    return "LOW"


# ── Public API ────────────────────────────────────────────────────────────────

def compute_event_alerts(user_id: str, portfolio: list) -> list:
    """
    Check all portfolio holdings for upcoming events, compute per-user impact,
    persist results to era_event_alerts, return HIGH+MEDIUM alerts.
    """
    if not portfolio:
        return []

    total_value   = sum(h.get("current_value", 0) for h in portfolio) or 1
    symbol_to_pct = {
        h["symbol"]: (h.get("current_value", 0) / total_value * 100)
        for h in portfolio
    }

    events   = _upcoming_events(list(symbol_to_pct.keys()))
    today    = datetime.utcnow().date()
    now_iso  = datetime.utcnow().isoformat()
    results  = []

    with SessionLocal() as db:
        for ev in events:
            sym      = ev.get("symbol", "")
            exposure = symbol_to_pct.get(sym, 0.0)
            if exposure <= 0:
                continue

            ev_date = ev.get("event_date", "")
            try:
                days_away = (datetime.strptime(ev_date, "%Y-%m-%d").date() - today).days
            except ValueError:
                continue
            if days_away < 0:
                continue

            ev_type  = ev.get("event_type", "other")
            sev      = _severity(ev_type, exposure, days_away)

            stmt = pg_insert(EraEventAlert).values(
                user_id=user_id, symbol=sym, event_type=ev_type, event_date=ev_date,
                purpose=ev.get("purpose", ""), severity=sev,
                exposure_pct=round(exposure, 1), days_away=days_away,
                computed_at=now_iso,
            ).on_conflict_do_update(
                index_elements=["user_id", "symbol", "event_date", "event_type"],
                set_={
                    "purpose":      ev.get("purpose", ""),
                    "severity":     sev,
                    "exposure_pct": round(exposure, 1),
                    "days_away":    days_away,
                    "computed_at":  now_iso,
                },
            )
            db.execute(stmt)

            if sev in ("HIGH", "MEDIUM"):
                results.append({
                    "symbol":       sym,
                    "event_type":   ev_type,
                    "event_date":   ev_date,
                    "purpose":      ev.get("purpose", ""),
                    "severity":     sev,
                    "exposure_pct": round(exposure, 1),
                    "days_away":    days_away,
                })

        db.commit()

    results.sort(key=lambda x: (x["days_away"], -x["exposure_pct"]))
    return results


def get_active_alerts(user_id: str) -> list:
    """Return cached HIGH/MEDIUM alerts from DB without recomputing."""
    today = datetime.utcnow().date().isoformat()
    end   = (datetime.utcnow().date() + timedelta(days=DAYS_AHEAD)).isoformat()
    try:
        with SessionLocal() as db:
            rows = db.execute(
                select(
                    EraEventAlert.symbol, EraEventAlert.event_type,
                    EraEventAlert.event_date, EraEventAlert.purpose,
                    EraEventAlert.severity, EraEventAlert.exposure_pct,
                    EraEventAlert.days_away,
                )
                .where(
                    EraEventAlert.user_id == user_id,
                    EraEventAlert.severity.in_(("HIGH", "MEDIUM")),
                    EraEventAlert.event_date.between(today, end),
                )
                .order_by(EraEventAlert.days_away.asc(), EraEventAlert.exposure_pct.desc())
            ).all()
        return [dict(r._mapping) for r in rows]
    except Exception:
        return []


def get_event_alerts_context(
    user_id: str,
    portfolio: list,
    ticker: str = "",
) -> str:
    """
    Build system_prompt block for upcoming events that affect the user's portfolio.
    Also surfaces events for the currently-viewed ticker even if not held.
    """
    alerts = (
        compute_event_alerts(user_id, portfolio)
        if portfolio
        else get_active_alerts(user_id)
    )

    # For the viewed ticker (if not held), fetch its events separately as INFO
    ticker_alerts: list = []
    if ticker and not any(a["symbol"] == ticker for a in alerts):
        held_syms = {h["symbol"] for h in portfolio}
        if ticker not in held_syms:
            today = datetime.utcnow().date()
            for ev in _upcoming_events([ticker], days=7):
                try:
                    days_away = (
                        datetime.strptime(ev["event_date"], "%Y-%m-%d").date() - today
                    ).days
                except ValueError:
                    continue
                if days_away < 0:
                    continue
                ticker_alerts.append({
                    "symbol":     ticker,
                    "event_type": ev.get("event_type", "other"),
                    "event_date": ev.get("event_date", ""),
                    "purpose":    ev.get("purpose", ""),
                    "severity":   "INFO",
                    "days_away":  days_away,
                })

    if not alerts and not ticker_alerts:
        return ""

    lines = ["\n=== UPCOMING EVENTS — PORTFOLIO IMPACT ==="]

    for a in alerts:
        days = a["days_away"]
        when = (
            "TODAY" if days == 0
            else "TOMORROW" if days == 1
            else f"in {days}d ({a['event_date']})"
        )
        icon    = "🔴" if a["severity"] == "HIGH" else "🟡"
        purpose = f" — {a['purpose']}" if a.get("purpose") else ""
        lines.append(
            f"{icon} {a['severity']} | {a['symbol']} | "
            f"{a['event_type'].upper()}{purpose} | {when} | "
            f"{a['exposure_pct']:.1f}% of portfolio"
        )

    for a in ticker_alerts:
        days = a["days_away"]
        when = (
            "TODAY" if days == 0
            else "TOMORROW" if days == 1
            else f"in {days}d ({a['event_date']})"
        )
        purpose = f" — {a['purpose']}" if a.get("purpose") else ""
        lines.append(
            f"ℹ️  INFO | {a['symbol']} | "
            f"{a['event_type'].upper()}{purpose} | {when} | not in portfolio"
        )

    lines.append(
        "\nWhen relevant to the user's question, proactively mention these upcoming events. "
        "🔴 HIGH = large position at risk or major catalyst. "
        "🟡 MEDIUM = notable event for a held stock. "
        "ℹ️ INFO = event for the stock being discussed. "
        "Do NOT invent events beyond this list."
    )
    lines.append("=== END UPCOMING EVENTS ===\n")
    return "\n".join(lines)
