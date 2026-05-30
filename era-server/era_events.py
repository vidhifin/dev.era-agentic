"""
ERA Event Alerts — Level 7: Upcoming Corporate Events + Portfolio Impact

Reads from era_nse_calendar.db (nse_events) — populated by nse_calendar_scraper.py
Stores per-user impact alerts in era_user.db (era_event_alerts)

Public API:
  compute_event_alerts(user_id, portfolio)                -> list[dict]
  get_event_alerts_context(user_id, portfolio, ticker="") -> str
  get_active_alerts(user_id)                              -> list[dict]
"""

import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

_HERE        = Path(__file__).parent
_NSE_CAL_DB  = _HERE / "era_nse_calendar.db"
_USER_DB     = _HERE / "era_user.db"

DAYS_AHEAD   = 14     # look-ahead window for alert computation
HIGH_PCT     = 15.0   # portfolio weight (%) threshold for HIGH severity
MEDIUM_PCT   = 5.0    # portfolio weight (%) threshold for MEDIUM severity

# Events that carry direct price risk around the date
_RISK_EVENTS     = {"results", "board_meeting"}
# Positive/structural catalysts
_CATALYST_EVENTS = {"dividend", "split", "bonus", "rights"}


# ── DB helpers ────────────────────────────────────────────────────────────────

def _user_conn() -> sqlite3.Connection:
    c = sqlite3.connect(str(_USER_DB), check_same_thread=False, timeout=15)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    return c


def _nse_conn() -> Optional[sqlite3.Connection]:
    if not _NSE_CAL_DB.exists():
        return None
    c = sqlite3.connect(str(_NSE_CAL_DB), check_same_thread=False, timeout=10)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA query_only=ON")
    return c


def _init_tables():
    with _user_conn() as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS era_event_alerts (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id      TEXT NOT NULL,
                symbol       TEXT NOT NULL,
                event_type   TEXT NOT NULL,
                event_date   TEXT NOT NULL,
                purpose      TEXT,
                severity     TEXT NOT NULL,
                exposure_pct REAL NOT NULL,
                days_away    INTEGER NOT NULL,
                computed_at  TEXT NOT NULL,
                UNIQUE(user_id, symbol, event_date, event_type)
            );
            CREATE INDEX IF NOT EXISTS idx_era_alerts_user ON era_event_alerts(user_id);
            CREATE INDEX IF NOT EXISTS idx_era_alerts_date ON era_event_alerts(event_date);
        """)


# ── Core helpers ──────────────────────────────────────────────────────────────

def _upcoming_events(symbols: list, days: int = DAYS_AHEAD) -> list:
    db = _nse_conn()
    if not db or not symbols:
        return []
    today = datetime.utcnow().date()
    end   = today + timedelta(days=days)
    ph    = ",".join("?" * len(symbols))
    try:
        rows = db.execute(
            f"SELECT symbol, event_type, event_date, purpose "
            f"FROM nse_events "
            f"WHERE symbol IN ({ph}) AND event_date BETWEEN ? AND ? "
            f"ORDER BY event_date ASC",
            symbols + [today.isoformat(), end.isoformat()],
        ).fetchall()
        return [dict(r) for r in rows]
    except Exception:
        return []
    finally:
        db.close()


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
    _init_tables()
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

    with _user_conn() as db:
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

            db.execute(
                "INSERT OR REPLACE INTO era_event_alerts "
                "(user_id, symbol, event_type, event_date, purpose, "
                " severity, exposure_pct, days_away, computed_at) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (user_id, sym, ev_type, ev_date, ev.get("purpose", ""),
                 sev, round(exposure, 1), days_away, now_iso),
            )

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
    _init_tables()
    today = datetime.utcnow().date().isoformat()
    end   = (datetime.utcnow().date() + timedelta(days=DAYS_AHEAD)).isoformat()
    try:
        with _user_conn() as db:
            rows = db.execute(
                "SELECT symbol, event_type, event_date, purpose, "
                "       severity, exposure_pct, days_away "
                "FROM era_event_alerts "
                "WHERE user_id = ? "
                "  AND severity IN ('HIGH','MEDIUM') "
                "  AND event_date BETWEEN ? AND ? "
                "ORDER BY days_away ASC, exposure_pct DESC",
                (user_id, today, end),
            ).fetchall()
        return [dict(r) for r in rows]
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
