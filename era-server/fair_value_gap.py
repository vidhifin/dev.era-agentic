"""
fair_value_gap.py — single-value CMP vs DCF decomposition
=========================================================
Reconciles a high market price against a low DCF intrinsic value with ONE clean
stack (no realisation band, deliberately simple for retail):

    core DCF                = the existing business's discounted cash-flow value
    + new-business leg      = a single per-share value for an alternate / new
                              business a backward-looking DCF cannot see, valued
                              on that business's own peers (see new_business_legs.json)
    = fair value
    sentiment premium       = CMP - fair value   (multiple / momentum; NOT a number we add)

Only returned when BOTH hold:
  • CMP >= TRIGGER_RATIO x core DCF   (a genuine, large gap worth explaining), and
  • a new-business leg exists for the symbol.

Otherwise None — the block simply doesn't render, so we never tell a user their
whole premium is "sentiment" for a company whose premium is something else
(sector quality, cyclical trough, etc.).

The new-business value is hand-seeded for CG Power and otherwise produced for the
universe by new_business_detector.py (RAG over ingested investor presentations +
peer sizing), which writes back into new_business_legs.json.
"""

import json
from pathlib import Path

_HERE = Path(__file__).parent
_LEGS_PATH = _HERE / "new_business_legs.json"

TRIGGER_RATIO = 1.3      # show the block only when CMP >= 1.3 x core DCF
_CORE_LABEL = "Core business (DCF)"


def _load_legs() -> dict:
    try:
        with open(_LEGS_PATH, "r") as f:
            data = json.load(f)
        return {k: v for k, v in data.items() if not k.startswith("_")}
    except Exception as e:
        print(f"[fair_value_gap] legs load error: {e}", flush=True)
        return {}


def get_new_business_leg(ticker: str) -> dict | None:
    """Return the seeded/detected new-business leg for a symbol, or None."""
    legs = _load_legs()
    leg = legs.get((ticker or "").upper())
    if not leg or not isinstance(leg.get("per_share"), (int, float)):
        return None
    return leg


def build_fair_value_gap(ticker: str, core_dcf: float, current_price: float) -> dict | None:
    """Decompose CMP into core DCF + new-business leg + sentiment.

    core_dcf must be the PURE DCF intrinsic value (₹/share) — not the blended IV,
    which already embeds relative-multiple (and therefore sentiment) value and would
    double-count. Returns None when the block should not render.
    """
    try:
        core = float(core_dcf or 0)
        cmp = float(current_price or 0)
    except (TypeError, ValueError):
        return None
    if core <= 0 or cmp <= 0:
        return None
    if cmp < TRIGGER_RATIO * core:
        return None                      # gap too small to bother explaining

    leg = get_new_business_leg(ticker)
    if not leg:
        return None                      # no alternate business → don't render

    nb_value = round(float(leg["per_share"]))
    fair_value = round(core) + nb_value
    sentiment = round(cmp) - fair_value
    sentiment_pct = round(sentiment / cmp * 100) if cmp else None

    return {
        "applies": True,
        "current_price": round(cmp),
        "core_dcf": round(core),
        "core_label": _CORE_LABEL,
        "new_business": {
            "label":    leg.get("label", "New business"),
            "value":    nb_value,
            "method":   leg.get("method", ""),
            "basis":    leg.get("basis", ""),
            "stage":    leg.get("stage", ""),
            "peers":    leg.get("peers", []),
            "evidence": leg.get("evidence", ""),
            "simple":   leg.get("simple", ""),
            "steps":    leg.get("steps", []),
        },
        "fair_value": fair_value,
        "sentiment_premium": sentiment,
        "sentiment_pct": sentiment_pct,
        "trigger_ratio": TRIGGER_RATIO,
    }
