"""
Macro Agent — ERA's causal chain engine.

Unlike the news_agent (which looks at company-specific headlines),
this agent scans the broad market for active macro events and
maps them through the Causal Knowledge Base to produce a
stock-specific forward outlook with time-horizon guidance.

Pipeline:
  1. Fetch macro news headlines (RBI, Fed, crude, FII, inflation, etc.)
  2. Claude Haiku classifies which KB event types are currently active
  3. For each active event, look up sector impacts from causal_kb
  4. Map the stock's NSE sector → sector key
  5. Compute net directional score + flag correlated cascades
  6. Return MacroContext Pydantic model
"""

import os
import json
import feedparser
import anthropic
from pydantic import BaseModel
from typing import Optional

from knowledge.causal_kb import (
    EVENTS,
    EVENT_CHAINS,
    SECTOR_PROFILES,
    resolve_sector,
    get_sector_impact,
    MAGNITUDE_WEIGHT,
    HIGH, MED, LOW,
    IMM, MED_TERM, STRUCT,
)

# ── Macro news search terms ────────────────────────────────────────────────────
MACRO_SEARCH_TERMS = [
    "RBI rate India",
    "Federal Reserve rate",
    "crude oil price",
    "India inflation CPI",
    "FII DII India flows",
    "Nifty market fall",
    "rupee dollar exchange",
    "India GDP growth",
    "tariff trade war India",
    "GST India",
    "geopolitical oil India",
    "India government budget spending",
]

MACRO_EVENT_PROMPT = """You are a macro event classifier for Indian stock markets.

Given the following recent macro news headlines, identify macro events that have DEFINITIVELY
OCCURRED or are ACTIVELY ONGOING in the last 7 days.

⚠ CRITICAL RULE — CONFIRMED EVENTS ONLY:
Only classify events that have ALREADY HAPPENED (past tense in headline).
DO NOT classify: forecasts, expectations, analyst predictions, "may", "could", "expected to",
"likely to", "markets anticipate", "RBI may cut". These are NOT active events.

EVENT TAXONOMY — use ONLY these exact IDs:
{event_list}

MAPPING GUIDE:

RATE ACTIONS — RBI and Fed have OPPOSITE effects on Indian stocks. Read carefully:
- "RBI CUT repo rate by X bps" / "MPC REDUCED rates" → interest_rate_cut  (past tense, confirmed)
- "RBI HIKED repo rate" / "MPC RAISED rates" → interest_rate_hike  (past tense, confirmed)
- "RBI HOLDS / MPC KEPT rates unchanged" → NO rate event. Do not emit anything.
- "RBI expected/may/could cut rates" → NO event. This is a forecast, not a confirmed action.
- "Fed RAISED rates" / "FOMC HIKED" → institutional_selling  (higher US rates pull FII money OUT of India)
- "Fed CUT rates" / "FOMC REDUCED" → institutional_buying  (lower US rates push FII money INTO India)
- NEVER use interest_rate_hike or interest_rate_cut for Fed actions

OTHER EVENTS (only if confirmed, not forecast):
- "Crude oil AT $X" / "Brent ROSE/FELL X%" → commodity_price_rise or commodity_price_fall
- "FII SOLD / net outflows of ₹X cr" → institutional_selling
- "FII BOUGHT / net inflows" → institutional_buying
- "Rupee WEAKENED/FELL to X per dollar" → currency_depreciation
- "Rupee STRENGTHENED/ROSE" → currency_appreciation
- "CPI at X% / inflation at X%" (actual data release) → inflation_rise or inflation_fall
- "GDP grew X%" / "PMI at X" (actual data) → gdp_growth_beat or gdp_slowdown
- "US tariffs IMPOSED on India" → trade_restrictions
- "Budget ANNOUNCED / capex spend" → govt_spending_increase
- "War BROKE OUT / attack ON" → geopolitical_conflict
- "Nifty FELL X% today / market selloff" → margin_tightening

Confidence scale: 0.7–0.9 for explicit past-tense headlines; 0.5–0.7 for clear ongoing trends.
magnitude: "high" for major policy decisions or >3% commodity moves; "medium" or "low" otherwise.
timeframe: "immediate" for this week's moves; "medium_term" for policy cycles.
Include up to 6 events. If no events meet the confirmed-only standard, return empty list.

Return JSON only — no markdown, no commentary:
{{
  "active_events": [
    {{
      "event_id": "<exact ID from taxonomy above>",
      "confidence": 0.75,
      "magnitude": "high",
      "timeframe": "immediate",
      "evidence": "specific headline that signals this"
    }}
  ]
}}

HEADLINES:
{headlines}
"""


# ── Pydantic models ────────────────────────────────────────────────────────────
class MacroEventImpact(BaseModel):
    event_id:      str
    event_label:   str
    category:      str            # macro | corporate | market
    stock_impact:  str            # "positive" | "negative" | "neutral"
    impact_reason: str
    magnitude:     str            # high | medium | low
    timeframe:     str            # immediate | medium_term | structural
    confidence:    float          # 0–1
    cascade_note:  Optional[str]  # correlated events that may follow


class MacroContext(BaseModel):
    sector_key:       str          # KB sector key for this stock
    sector_label:     str
    active_events:    list[MacroEventImpact]
    net_signal:       str          # "bullish" | "bearish" | "neutral" | "watch"
    net_score:        float        # –1.0 to +1.0
    immediate_view:   str          # 1-2 sentence outlook for 0-2 days
    medium_term_view: str          # 1-2 sentence outlook for 1-3 months
    primary_risks:    list[str]
    primary_tailwinds: list[str]
    cascade_warnings: list[str]    # secondary events likely to follow


# ── News fetcher ───────────────────────────────────────────────────────────────
def _fetch_macro_headlines(max_per_term: int = 4) -> list[str]:
    """
    Fetches recent macro headlines via Google News RSS for each search term.
    Returns a deduplicated flat list of headline strings.
    """
    seen   = set()
    titles = []

    for term in MACRO_SEARCH_TERMS:
        url = f"https://news.google.com/rss/search?q={term.replace(' ', '+')}&hl=en-IN&gl=IN&ceid=IN:en"
        try:
            feed = feedparser.parse(url)
            for entry in feed.entries[:max_per_term]:
                t = entry.get("title", "").strip()
                if t and t not in seen:
                    seen.add(t)
                    titles.append(t)
        except Exception:
            continue

    return titles[:80]  # cap at 80 headlines to stay within token budget


# ── Event classifier ───────────────────────────────────────────────────────────
def _classify_events(headlines: list[str], api_key: str) -> list[dict]:
    """
    Uses Claude Haiku to identify which KB events are currently active.
    Returns list of dicts with event_id, confidence, magnitude, timeframe, evidence.
    """
    if not headlines:
        return []

    # Build the event list for the prompt — only macro + market events
    # (corporate events are handled by the news_agent for the specific stock)
    event_list_str = "\n".join(
        f"  {eid}: {meta['label']}"
        for eid, meta in EVENTS.items()
        if meta["category"] in ("macro", "market")
    )

    prompt = MACRO_EVENT_PROMPT.format(
        event_list=event_list_str,
        headlines="\n".join(f"- {h}" for h in headlines),
    )

    client = anthropic.Anthropic(api_key=api_key)
    try:
        msg = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=1000,
            messages=[{"role": "user", "content": prompt}],
        )
        raw = msg.content[0].text.strip()
        print(f"[MacroAgent] Haiku raw response: {raw[:300]}")
        if raw.startswith("```"):
            raw = "\n".join(raw.split("\n")[1:-1]).strip()
        parsed = json.loads(raw)
        events = parsed.get("active_events", [])
        print(f"[MacroAgent] Classified {len(events)} active macro events")
        return events
    except Exception as e:
        print(f"[MacroAgent] Event classification error: {e}")
        return []


# ── Net score calculation ──────────────────────────────────────────────────────
def _compute_net_score(impacts: list[MacroEventImpact]) -> float:
    """
    Weighted sum over all active events.
    direction +1 (positive) or -1 (negative) × magnitude_weight × confidence
    Clamped to [–1.0, +1.0].
    """
    total = 0.0
    for imp in impacts:
        sign   = 1.0 if imp.stock_impact == "positive" else (-1.0 if imp.stock_impact == "negative" else 0.0)
        weight = MAGNITUDE_WEIGHT.get(imp.magnitude, 0.5)
        total += sign * weight * imp.confidence

    # Normalise if many events
    if len(impacts) > 3:
        total = total / (len(impacts) / 3)

    return max(-1.0, min(1.0, total))


def _score_to_signal(score: float, impacts: list[MacroEventImpact]) -> str:
    """Maps net score to bullish / bearish / neutral / watch."""
    has_pos = any(i.stock_impact == "positive" for i in impacts)
    has_neg = any(i.stock_impact == "negative" for i in impacts)

    if has_pos and has_neg and abs(score) < 0.3:
        return "watch"
    if score >  0.25:
        return "bullish"
    if score < -0.25:
        return "bearish"
    return "neutral"


# ── View generators ───────────────────────────────────────────────────────────
def _build_views(
    impacts: list[MacroEventImpact],
    sector_label: str,
    net_signal: str,
) -> tuple[str, str]:
    """
    Build plain-language immediate and medium-term view strings.
    Returns (immediate_view, medium_term_view).
    """
    imm_events  = [i for i in impacts if i.timeframe == IMM]
    med_events  = [i for i in impacts if i.timeframe == MED_TERM]
    struct_events = [i for i in impacts if i.timeframe == STRUCT]

    def _summarise(evts, direction_filter=None):
        filtered = [e for e in evts if direction_filter is None or e.stock_impact == direction_filter]
        if not filtered:
            return None
        labels = [e.event_label for e in filtered[:3]]
        direction = "tailwind" if direction_filter == "positive" else ("headwind" if direction_filter == "negative" else "signal")
        return f"{', '.join(labels)}"

    pos_imm = _summarise(imm_events, "positive")
    neg_imm = _summarise(imm_events, "negative")
    pos_med = _summarise(med_events, "positive")
    neg_med = _summarise(med_events, "negative")

    # Immediate view
    if imm_events:
        if net_signal == "bullish":
            imm_view = f"Near-term tailwind for {sector_label} from {pos_imm or 'macro conditions'}."
            if neg_imm:
                imm_view += f" Watch: {neg_imm} could limit upside."
        elif net_signal == "bearish":
            imm_view = f"Near-term pressure on {sector_label} from {neg_imm or 'macro conditions'}."
            if pos_imm:
                imm_view += f" Partial offset from {pos_imm}."
        elif net_signal == "watch":
            imm_view = f"Conflicting signals for {sector_label}: {pos_imm or ''} vs {neg_imm or ''}. Monitor closely."
        else:
            imm_view = f"No strong immediate macro catalyst for {sector_label} right now."
    else:
        imm_view = f"No immediate macro triggers detected for {sector_label}."

    # Medium-term view
    if med_events or struct_events:
        all_mt = med_events + struct_events
        pos_labels = [e.event_label for e in all_mt if e.stock_impact == "positive"][:2]
        neg_labels = [e.event_label for e in all_mt if e.stock_impact == "negative"][:2]
        if pos_labels and not neg_labels:
            med_view = f"Medium-term outlook for {sector_label} supported by {', '.join(pos_labels)}."
        elif neg_labels and not pos_labels:
            med_view = f"Medium-term risk for {sector_label} from {', '.join(neg_labels)}."
        elif pos_labels and neg_labels:
            med_view = (f"Medium-term view mixed: {', '.join(pos_labels)} as tailwinds "
                        f"offset by {', '.join(neg_labels)}.")
        else:
            med_view = f"Medium-term macro backdrop for {sector_label} is broadly neutral."
    else:
        med_view = "No medium-term macro signals identified yet."

    return imm_view, med_view


# ── Main entry point ──────────────────────────────────────────────────────────
def run(ticker: str, nse_sector: str = "") -> MacroContext:
    """
    Full macro agent pipeline.
    ticker:     NSE symbol (used for context only)
    nse_sector: raw sector string from NSE API (e.g. "FINANCIAL SERVICES")
    Returns MacroContext with events, net signal, and time-horizon guidance.
    """
    api_key = os.getenv("ANTHROPIC_API_KEY")

    sector_key   = resolve_sector(nse_sector)
    sector_profile = SECTOR_PROFILES.get(sector_key, {})
    sector_label = sector_profile.get("label", nse_sector or sector_key.replace("_", " ").title())

    # Default safe return
    empty_ctx = MacroContext(
        sector_key       = sector_key,
        sector_label     = sector_label,
        active_events    = [],
        net_signal       = "neutral",
        net_score        = 0.0,
        immediate_view   = "Macro data unavailable — start the ERA server with an Anthropic API key.",
        medium_term_view = "",
        primary_risks    = [],
        primary_tailwinds = [],
        cascade_warnings = [],
    )

    if not api_key:
        return empty_ctx

    # 1. Fetch macro headlines
    headlines = _fetch_macro_headlines()
    print(f"[MacroAgent] Fetched {len(headlines)} macro headlines for {ticker} ({nse_sector})")
    if headlines:
        print(f"[MacroAgent] Sample: {headlines[0][:80]}")
    if not headlines:
        return empty_ctx

    # 2. Classify active events via Claude Haiku
    raw_events = _classify_events(headlines, api_key)

    # 3. Map each event to sector-specific impact
    event_impacts: list[MacroEventImpact] = []
    cascade_warnings: list[str] = []

    for ev in raw_events:
        event_id = ev.get("event_id", "")
        if event_id not in EVENTS:
            continue

        event_meta = EVENTS[event_id]
        confidence = float(ev.get("confidence", 0.5))
        magnitude  = ev.get("magnitude", MED)
        timeframe  = ev.get("timeframe", MED_TERM)
        evidence   = ev.get("evidence", "")

        # Get sector-specific impact
        impact = get_sector_impact(event_id, sector_key)
        direction = impact["direction"]
        reason    = impact["reason"] or f"see {event_meta['label']} transmission"

        # Check for cascade warnings
        chain = EVENT_CHAINS.get(event_id)
        cascade_note = None
        if chain:
            cascade_note = chain["cascade_label"]
            if cascade_note not in cascade_warnings:
                cascade_warnings.append(cascade_note)

        event_impacts.append(MacroEventImpact(
            event_id      = event_id,
            event_label   = event_meta["label"],
            category      = event_meta["category"],
            stock_impact  = direction,
            impact_reason = reason,
            magnitude     = magnitude,
            timeframe     = timeframe,
            confidence    = confidence,
            cascade_note  = cascade_note,
        ))

    # 4. Compute net score and signal
    net_score  = _compute_net_score(event_impacts)
    net_signal = _score_to_signal(net_score, event_impacts)

    # 5. Build time-horizon views
    immediate_view, medium_term_view = _build_views(event_impacts, sector_label, net_signal)

    # 6. Extract risks and tailwinds
    primary_tailwinds = [
        f"{i.event_label}: {i.impact_reason}"
        for i in event_impacts
        if i.stock_impact == "positive" and i.magnitude in (HIGH, MED)
    ][:3]

    primary_risks = [
        f"{i.event_label}: {i.impact_reason}"
        for i in event_impacts
        if i.stock_impact == "negative" and i.magnitude in (HIGH, MED)
    ][:3]

    return MacroContext(
        sector_key        = sector_key,
        sector_label      = sector_label,
        active_events     = event_impacts,
        net_signal        = net_signal,
        net_score         = round(net_score, 3),
        immediate_view    = immediate_view,
        medium_term_view  = medium_term_view,
        primary_risks     = primary_risks,
        primary_tailwinds = primary_tailwinds,
        cascade_warnings  = cascade_warnings[:4],
    )
