"""
ERA Portfolio Management — Level 10

Analyses portfolio composition: concentration risk, sector diversification,
P&L attribution, and rebalancing suggestions.
Injects a health summary + actionable flags into the system prompt.

Tables in era_user.db:
  era_portfolio_snapshots — daily portfolio state per user (for drift tracking)

Public API:
  get_portfolio_health(portfolio)              -> dict
  get_portfolio_mgmt_context(user_id, portfolio) -> str  <- inject into system_prompt
  save_portfolio_snapshot(user_id, portfolio)
"""

import json
import sqlite3
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Optional

_USER_DB = Path(__file__).parent / "era_user.db"

# ── Thresholds ────────────────────────────────────────────────────────────────
_STOCK_HIGH   = 25.0   # single stock > 25% → high concentration
_STOCK_MEDIUM = 15.0   # single stock 15-25% → medium concentration
_SECTOR_HIGH  = 50.0   # single sector > 50% → high concentration
_SECTOR_MEDIUM= 35.0   # single sector 35-50% → medium concentration
_MIN_STOCKS   = 8      # fewer than this → under-diversified
_IDEAL_STOCKS = 12     # target holding count


# ── DB helpers ────────────────────────────────────────────────────────────────

def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(str(_USER_DB), check_same_thread=False, timeout=15)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    return c


def _init_tables():
    with _conn() as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS era_portfolio_snapshots (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id      TEXT NOT NULL,
                snapshot_date TEXT NOT NULL,
                portfolio_json TEXT NOT NULL,
                total_value  REAL,
                total_pnl_pct REAL,
                health_score  INTEGER,
                saved_at     TEXT NOT NULL,
                UNIQUE(user_id, snapshot_date)
            );
            CREATE INDEX IF NOT EXISTS idx_snap_user ON era_portfolio_snapshots(user_id);
        """)


# ── Core analysis ─────────────────────────────────────────────────────────────

def _sector_breakdown(portfolio: list) -> dict:
    """Returns {sector: {value, pct, stocks: [sym,...]}}"""
    total = sum(h.get("current_value", 0) for h in portfolio) or 1
    sectors: dict = defaultdict(lambda: {"value": 0.0, "stocks": []})
    for h in portfolio:
        sec = h.get("sector") or "Unknown"
        sectors[sec]["value"] += h.get("current_value", 0)
        sectors[sec]["stocks"].append(h["symbol"])
    return {
        sec: {
            "value":  v["value"],
            "pct":    round(v["value"] / total * 100, 1),
            "stocks": v["stocks"],
        }
        for sec, v in sorted(sectors.items(), key=lambda x: -x[1]["value"])
    }


def _stock_weights(portfolio: list) -> list:
    """Returns portfolio sorted by weight descending, each item has weight_pct added."""
    total = sum(h.get("current_value", 0) for h in portfolio) or 1
    result = []
    for h in portfolio:
        result.append({**h, "weight_pct": round(h.get("current_value", 0) / total * 100, 1)})
    return sorted(result, key=lambda x: -x["weight_pct"])


def get_portfolio_health(portfolio: list) -> dict:
    """
    Returns a dict with:
      score        : int 0-100
      grade        : str (A/B/C/D/F)
      flags        : list of {level, message} — concentration risks
      suggestions  : list of str — actionable rebalancing tips
      sector_breakdown : dict
      top_holdings     : list (top 5 by weight)
      winners / losers : top 3 each
    """
    if not portfolio:
        return {"score": 0, "grade": "N/A", "flags": [], "suggestions": [], "sector_breakdown": {}}

    total_value    = sum(h.get("current_value", 0) for h in portfolio) or 1
    total_invested = sum(h.get("invested_value", 0) for h in portfolio) or 1
    total_pnl_pct  = (total_value - total_invested) / total_invested * 100

    weighted       = _stock_weights(portfolio)
    sectors        = _sector_breakdown(portfolio)
    n              = len(portfolio)

    score = 100
    flags = []
    suggestions = []

    # ── Stock concentration ───────────────────────────────────────────────────
    for h in weighted:
        w = h["weight_pct"]
        if w >= _STOCK_HIGH:
            score -= 15
            flags.append({
                "level":   "HIGH",
                "message": f"{h['symbol']} is {w:.1f}% of portfolio — dangerously concentrated",
            })
            suggestions.append(
                f"Trim {h['symbol']} from {w:.1f}% to below {_STOCK_MEDIUM:.0f}% "
                f"(sell ~₹{(h['current_value'] - total_value * _STOCK_MEDIUM/100):,.0f})"
            )
        elif w >= _STOCK_MEDIUM:
            score -= 7
            flags.append({
                "level":   "MEDIUM",
                "message": f"{h['symbol']} at {w:.1f}% — consider trimming",
            })

    # ── Sector concentration ──────────────────────────────────────────────────
    for sec, data in sectors.items():
        p = data["pct"]
        if p >= _SECTOR_HIGH:
            score -= 20
            flags.append({
                "level":   "HIGH",
                "message": f"{sec} sector = {p:.1f}% of portfolio ({', '.join(data['stocks'])})",
            })
            suggestions.append(
                f"Reduce {sec} exposure from {p:.1f}% — add stocks from other sectors"
            )
        elif p >= _SECTOR_MEDIUM:
            score -= 8
            flags.append({
                "level":   "MEDIUM",
                "message": f"{sec} sector at {p:.1f}% — moderately concentrated",
            })

    # ── Diversification (count) ───────────────────────────────────────────────
    if n < 4:
        score -= 25
        flags.append({"level": "HIGH", "message": f"Only {n} holdings — very under-diversified"})
        suggestions.append(f"Add at least {_MIN_STOCKS - n} more stocks across different sectors")
    elif n < _MIN_STOCKS:
        score -= 10
        flags.append({"level": "MEDIUM", "message": f"{n} holdings — consider adding {_IDEAL_STOCKS - n} more"})

    # ── Correlated pairs (same sector, both large) ────────────────────────────
    for sec, data in sectors.items():
        large_in_sector = [
            h for h in weighted
            if (h.get("sector") or "Unknown") == sec and h["weight_pct"] >= 8
        ]
        if len(large_in_sector) >= 2:
            syms = [h["symbol"] for h in large_in_sector]
            flags.append({
                "level":   "MEDIUM",
                "message": (
                    f"Correlated pair in {sec}: {' + '.join(syms)} "
                    f"({sum(h['weight_pct'] for h in large_in_sector):.1f}% combined) — "
                    "they tend to move together"
                ),
            })

    score = max(0, min(100, score))
    grade = (
        "A" if score >= 80
        else "B" if score >= 65
        else "C" if score >= 50
        else "D" if score >= 35
        else "F"
    )

    # ── Winners / Losers ──────────────────────────────────────────────────────
    by_pnl    = sorted(portfolio, key=lambda x: x.get("pnl_pct", 0))
    losers    = [{"symbol": h["symbol"], "pnl_pct": h["pnl_pct"], "pnl": h["pnl"]}
                 for h in by_pnl[:3] if h.get("pnl_pct", 0) < 0]
    winners   = [{"symbol": h["symbol"], "pnl_pct": h["pnl_pct"], "pnl": h["pnl"]}
                 for h in reversed(by_pnl[-3:]) if h.get("pnl_pct", 0) > 0]

    return {
        "score":             score,
        "grade":             grade,
        "total_value":       round(total_value),
        "total_pnl_pct":     round(total_pnl_pct, 1),
        "num_holdings":      n,
        "flags":             flags,
        "suggestions":       suggestions,
        "sector_breakdown":  sectors,
        "top_holdings":      weighted[:5],
        "winners":           winners,
        "losers":            losers,
    }


# ── Snapshot persistence ──────────────────────────────────────────────────────

def save_portfolio_snapshot(user_id: str, portfolio: list):
    """Save today's portfolio state for drift tracking."""
    _init_tables()
    health = get_portfolio_health(portfolio)
    today  = datetime.utcnow().date().isoformat()
    now    = datetime.utcnow().isoformat()
    try:
        with _conn() as db:
            db.execute(
                "INSERT OR REPLACE INTO era_portfolio_snapshots "
                "(user_id, snapshot_date, portfolio_json, total_value, "
                " total_pnl_pct, health_score, saved_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (
                    user_id, today,
                    json.dumps(portfolio),
                    health["total_value"],
                    health["total_pnl_pct"],
                    health["score"],
                    now,
                ),
            )
    except Exception:
        pass


def get_last_snapshot(user_id: str) -> Optional[dict]:
    """Returns the most recent saved snapshot (excluding today)."""
    _init_tables()
    today = datetime.utcnow().date().isoformat()
    try:
        with _conn() as db:
            row = db.execute(
                "SELECT * FROM era_portfolio_snapshots "
                "WHERE user_id = ? AND snapshot_date < ? "
                "ORDER BY snapshot_date DESC LIMIT 1",
                (user_id, today),
            ).fetchone()
        return dict(row) if row else None
    except Exception:
        return None


# ── System prompt context ─────────────────────────────────────────────────────

def get_portfolio_mgmt_context(user_id: str, portfolio: list) -> str:
    """
    Builds the system_prompt block for portfolio management.
    Saves a daily snapshot and includes drift if prior snapshot exists.
    """
    if not portfolio:
        return ""

    h = get_portfolio_health(portfolio)
    save_portfolio_snapshot(user_id, portfolio)

    grade_label = {
        "A": "Well diversified",
        "B": "Reasonably balanced",
        "C": "Moderate risk",
        "D": "Poorly diversified",
        "F": "Dangerously concentrated",
    }.get(h["grade"], "")

    lines = [f"\n=== PORTFOLIO HEALTH (Level 10) ==="]
    lines.append(
        f"Diversification: {h['score']}% | "
        f"Holdings: {h['num_holdings']} stocks | "
        f"Total P&L: {h['total_pnl_pct']:+.1f}%"
    )

    # Sector breakdown
    lines.append("\nSector Allocation:")
    for sec, data in h["sector_breakdown"].items():
        bar = "█" * int(data["pct"] / 5)
        risk = " ⚠️" if data["pct"] >= _SECTOR_HIGH else (" ⚡" if data["pct"] >= _SECTOR_MEDIUM else "")
        lines.append(f"  {sec:25s} {data['pct']:5.1f}% {bar}{risk}")

    # Risk flags
    if h["flags"]:
        lines.append("\nRisk Flags:")
        for f in h["flags"]:
            icon = "🔴" if f["level"] == "HIGH" else "🟡"
            lines.append(f"  {icon} {f['message']}")

    # Rebalancing suggestions
    if h["suggestions"]:
        lines.append("\nRebalancing Suggestions:")
        for s in h["suggestions"]:
            lines.append(f"  → {s}")

    # Winners / Losers
    if h["winners"]:
        lines.append("\nTop Performers: " + " | ".join(
            f"{w['symbol']} {w['pnl_pct']:+.1f}%" for w in h["winners"]
        ))
    if h["losers"]:
        lines.append("Underperformers: " + " | ".join(
            f"{l['symbol']} {l['pnl_pct']:+.1f}%" for l in h["losers"]
        ))

    # Drift vs last snapshot
    prev = get_last_snapshot(user_id)
    if prev and prev.get("health_score") is not None:
        drift = h["score"] - prev["health_score"]
        if drift != 0:
            arrow = "▲" if drift > 0 else "▼"
            lines.append(
                f"\nHealth drift since {prev['snapshot_date']}: "
                f"{arrow}{abs(drift)} points ({prev['health_score']} → {h['score']})"
            )

    lines.append(
        "\nIMPORTANT: When the user asks about their portfolio, trades, or allocation, "
        "use the health data above to give specific, actionable advice. "
        "Express portfolio health as a percentage (e.g. '33% diversified') — NEVER use letter grades like F/D/C. "
        "Be constructive and encouraging, not alarming. Frame concentration risks as opportunities to improve, "
        "not failures. Never fabricate holdings or weights beyond what is listed."
    )
    lines.append("=== END PORTFOLIO HEALTH ===\n")
    return "\n".join(lines)
