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
    HIGH, MED, LOW,
    IMM, MED_TERM, STRUCT,
)
from knowledge.macro_sources import resolve_source as _resolve_source

# Weights used when computing net directional score
MAGNITUDE_WEIGHT = {"high": 1.0, "medium": 0.6, "low": 0.3}

# ── Ticker → NSE sector fallback ──────────────────────────────────────────────
# Used when the DB companies table returns an empty/unrecognised sector string.
# Keys are NSE ticker symbols; values are strings that resolve_sector() can map.
TICKER_TO_SECTOR: dict[str, str] = {
    # IT
    "INFY": "INFORMATION TECHNOLOGY", "TCS": "INFORMATION TECHNOLOGY",
    "WIPRO": "INFORMATION TECHNOLOGY", "HCLTECH": "INFORMATION TECHNOLOGY",
    "TECHM": "INFORMATION TECHNOLOGY", "LTIM": "INFORMATION TECHNOLOGY",
    "MPHASIS": "INFORMATION TECHNOLOGY", "COFORGE": "INFORMATION TECHNOLOGY",
    # Banks
    "HDFCBANK": "BANKS", "ICICIBANK": "BANKS", "SBIN": "BANKS",
    "KOTAKBANK": "BANKS", "AXISBANK": "BANKS", "INDUSINDBK": "BANKS",
    "BANDHANBNK": "BANKS", "FEDERALBNK": "BANKS", "IDFCFIRSTB": "BANKS",
    # NBFCs
    "BAJFINANCE": "FINANCIAL SERVICES-NBFC", "BAJAJFINSV": "FINANCIAL SERVICES",
    "MUTHOOTFIN": "FINANCIAL SERVICES-NBFC", "CHOLAFIN": "FINANCIAL SERVICES-NBFC",
    # Autos
    "TATAMOTORS": "AUTOMOBILES", "MARUTI": "AUTOMOBILES", "M&M": "AUTOMOBILES",
    "EICHERMOT": "AUTOMOBILES", "HEROMOTOCO": "AUTOMOBILES", "BAJAJ-AUTO": "AUTOMOBILES",
    "ASHOKLEY": "AUTOMOBILES", "TVSMOTOR": "AUTOMOBILES",
    # Paints
    "ASIANPAINT": "PAINTS", "BERGER": "PAINTS", "KANSAINER": "PAINTS",
    "INDIGO": "PAINTS",  # Indigo Paints
    # Aviation (override common confusion with Indigo paints)
    "INTERGLOBE": "AVIATION", "SPICEJET": "AVIATION",
    # Energy / OMC
    "RELIANCE": "OIL & GAS", "ONGC": "OIL EXPLORATION", "OIL": "OIL EXPLORATION",
    "BPCL": "REFINERIES", "HINDPETRO": "REFINERIES", "IOC": "REFINERIES",
    "GAIL": "GAS", "IGL": "GAS", "MGL": "GAS",
    # Pharma
    "SUNPHARMA": "PHARMACEUTICALS", "DRREDDY": "PHARMACEUTICALS",
    "CIPLA": "PHARMACEUTICALS", "DIVISLAB": "PHARMACEUTICALS",
    "AUROPHARMA": "PHARMACEUTICALS", "LUPIN": "PHARMACEUTICALS",
    # FMCG
    "HINDUNILVR": "FMCG", "ITC": "FMCG", "NESTLEIND": "FMCG",
    "DABUR": "FMCG", "MARICO": "FMCG", "COLPAL": "FMCG",
    "GODREJCP": "FMCG", "BRITANNIA": "FMCG",
    # Metals
    "TATASTEEL": "METALS & MINING", "JSWSTEEL": "METALS & MINING",
    "HINDALCO": "METALS & MINING", "VEDL": "METALS & MINING",
    "SAIL": "METALS & MINING", "NMDC": "MINING",
    # Cement
    "ULTRACEMCO": "CEMENT", "SHREECEM": "CEMENT", "AMBUJACEMENT": "CEMENT",
    "ACC": "CEMENT", "RAMCOCEM": "CEMENT",
    # Real Estate
    "DLF": "REAL ESTATE", "GODREJPROP": "REAL ESTATE", "PRESTIGE": "REAL ESTATE",
    "OBEROIRLTY": "REAL ESTATE", "BRIGADE": "REAL ESTATE",
    # Telecom
    "BHARTIARTL": "TELECOM", "IDEA": "TELECOM",
    # Power/Utilities
    "NTPC": "POWER", "POWERGRID": "ELECTRIC UTILITIES",
    "ADANIGREEN": "POWER", "TATAPOWER": "POWER",
    # Chemicals
    "PIDILITIND": "CHEMICALS", "AARTI": "CHEMICALS", "SRF": "CHEMICALS",
    "DEEPAKNITR": "CHEMICALS", "NAVINFLUOR": "CHEMICALS",
    # Logistics
    "DELHIVERY": "LOGISTICS", "BLUEDART": "COURIER", "MAHLOG": "LOGISTICS",
    # Capital Goods / Infra
    "LT": "CONSTRUCTION PROJECT", "SIEMENS": "CAPITAL GOODS",
    "ABB": "CAPITAL GOODS", "BHEL": "CAPITAL GOODS",
}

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

EXPLANATION_PROMPT = """You are a senior equity analyst writing brief macro factor commentary for an investment research platform.

For each macro event write EXACTLY 2 sentences. Hard limit: under 50 words total. No exceptions.

RULES:
- Sentence 1: why this macro factor hits this specific sector (cause → mechanism)
- Sentence 2: the financial consequence — margins, demand, costs, or earnings
- Finance terminology is fine — write for an informed investor
- Do NOT use section headers, bullets, or labels (no "WHY:", "Impact:", etc.)
- Do NOT start with the event name
- Be direct and sector-specific — never say "may be affected" or "could impact"
- Do NOT invent facts not supported by the base_reason or evidence provided
- Avoid filler phrases: "it is worth noting", "in the current environment", "it is important to"
- CRITICAL: If the evidence contradicts the event (e.g. evidence says "RBI held rates" but event_id is interest_rate_cut, or "no cut occurred"), return "" (empty string). Do NOT write rejection messages like "EVENT REJECTED".

GOOD EXAMPLE (Repo Rate Hike, Banks, positive — 42 words):
"Rising rates widen net interest margins as lending rates reprice faster than deposit costs. Near-term NIM expansion boosts net interest income, though loan demand in rate-sensitive retail and MSME segments may soften."

BAD EXAMPLE — TOO LONG (do NOT do this):
"Higher repo rates increase the cost of funds for banks, compressing net interest margins as lending rates reset slower than liability costs. Reduced affordability also dampens loan demand, particularly in retail and MSME segments, which can soften credit growth and fee income in the near term, creating a challenging environment for balance sheet expansion."

EVENTS TO EXPLAIN:
{events_json}

Return a JSON array only — no markdown fences:
[
  {{
    "event_id": "<same event_id as input>",
    "explanation": "..."
  }}
]
"""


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
- "Brent ROSE/CLIMBED/SURGED X%" / "Crude oil UP at $X" / "Oil prices ROSE/JUMPED" → crude_oil_rise
- "Brent FELL/DROPPED/SLID X%" / "Crude oil DOWN to $X" / "Oil prices FELL/TUMBLED" → crude_oil_fall
- ⚠ Use crude_oil_rise / crude_oil_fall for ALL crude / Brent / WTI / oil price moves — NOT commodity_price_rise/fall
- "Metal prices ROSE" / "Iron ore UP X%" / "Copper GAINED" / "Steel prices UP" → commodity_price_rise  (non-crude commodities only)
- "Metal prices FELL" / "Aluminium DOWN" / "Commodity selloff (non-oil)" → commodity_price_fall  (non-crude only)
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
    # ── Source / evidence fields ──────────────────────────────────────────────
    evidence:      Optional[str]  # the headline that triggered this event classification
    source_url:    Optional[str]  # authoritative reference URL
    source_label:  Optional[str]  # short display name for the source
    # ── Unified explanation (generated by Haiku per event + sector) ─────────────
    explanation:   Optional[str]  # 2-4 sentence explanation: why + how + consequence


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
def _fetch_macro_headlines(
    max_per_term: int = 4,
) -> tuple[list[str], dict[str, dict]]:
    """
    Fetches recent macro headlines via Google News RSS for each search term.

    Returns:
        titles         — deduplicated list of headline strings (fed to Haiku)
        headline_url_map — title → {"url": str, "source": str}
                           used by resolve_source() to link evidence articles
    """
    seen            = set()
    titles: list[str] = []
    headline_url_map: dict[str, dict] = {}

    for term in MACRO_SEARCH_TERMS:
        rss_url = (
            f"https://news.google.com/rss/search"
            f"?q={term.replace(' ', '+')}&hl=en-IN&gl=IN&ceid=IN:en"
        )
        try:
            feed = feedparser.parse(rss_url)
            for entry in feed.entries[:max_per_term]:
                t = entry.get("title", "").strip()
                if t and t not in seen:
                    seen.add(t)
                    titles.append(t)
                    # Capture the article URL alongside the title so we can
                    # later link back the evidence headline to its source page.
                    article_url = entry.get("link", "").strip()
                    # Extract outlet name from "Headline - Source" format
                    source_name = ""
                    if " - " in t:
                        candidate = t.rsplit(" - ", 1)[-1].strip()
                        if candidate and len(candidate.split()) <= 5:
                            source_name = candidate
                    headline_url_map[t] = {
                        "url":    article_url,
                        "source": source_name,
                    }
        except Exception:
            continue

    return titles[:80], headline_url_map  # cap at 80 headlines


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


# ── Explanation generator ─────────────────────────────────────────────────────
def _generate_explanations(
    impacts: list[MacroEventImpact],
    sector_label: str,
    api_key: str,
) -> dict[str, dict]:
    """
    Calls Claude Haiku once (batch) to generate 3-part explanations for all
    active macro events: reason (WHY), consequence (HOW), plain_english (WHAT).

    Returns dict: event_id → {"explanation": str}
    Falls back to empty dict on any error — caller keeps base impact_reason as display text.
    """
    if not impacts or not api_key:
        return {}

    events_data = [
        {
            "event_id":    imp.event_id,
            "event_label": imp.event_label,
            "sector":      sector_label,
            "direction":   imp.stock_impact,   # "positive" or "negative"
            "base_reason": imp.impact_reason,
            "evidence":    imp.evidence or "",
        }
        for imp in impacts
    ]

    prompt = EXPLANATION_PROMPT.format(
        events_json=json.dumps(events_data, indent=2)
    )

    client = anthropic.Anthropic(api_key=api_key)
    try:
        msg = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=1800,
            messages=[{"role": "user", "content": prompt}],
        )
        raw = msg.content[0].text.strip()
        print(f"[MacroAgent] Explanation raw: {raw[:200]}")
        if raw.startswith("```"):
            raw = "\n".join(raw.split("\n")[1:-1]).strip()
        parsed = json.loads(raw)
        result = {item["event_id"]: item for item in parsed if "event_id" in item}
        print(f"[MacroAgent] Generated explanations for: {list(result.keys())}")
        return result
    except Exception as e:
        print(f"[MacroAgent] Explanation generation error: {e}")
        return {}


# ── Structural impact layer ───────────────────────────────────────────────────
# Macro events that are structurally relevant to a sector at all times,
# independent of live news. Derived directly from the KB — no Haiku call needed.
# These are shown when live detection finds < MIN_LIVE_EVENTS events.

_STRUCTURAL_MACRO_EVENTS = {
    # Only pure macro events qualify for structural layer (not market microstructure)
    "interest_rate_hike", "interest_rate_cut",
    "inflation_rise", "inflation_fall",
    "currency_depreciation", "currency_appreciation",
    "crude_oil_rise", "crude_oil_fall",
    "commodity_price_rise", "commodity_price_fall",
    "gdp_growth_beat", "gdp_slowdown",
    "govt_spending_increase", "trade_restrictions",
    "geopolitical_conflict",
    "unemployment_fall", "unemployment_rise",
}

_STRUCTURAL_EVIDENCE: dict[str, str] = {
    "interest_rate_hike":    "RBI has been in a rate-tightening cycle",
    "interest_rate_cut":     "RBI has moved to an accommodative stance",
    "inflation_rise":        "India CPI has been elevated",
    "inflation_fall":        "India CPI has eased",
    "currency_depreciation": "INR has been under depreciation pressure vs USD",
    "currency_appreciation": "INR has strengthened vs USD",
    "crude_oil_rise":        "Crude oil prices elevated on global supply tightness",
    "crude_oil_fall":        "Crude oil prices softened",
    "commodity_price_rise":  "Industrial commodity prices in an uptrend",
    "commodity_price_fall":  "Industrial commodity prices declining",
    "gdp_growth_beat":       "India GDP growth running above consensus",
    "gdp_slowdown":          "India GDP growth has moderated",
    "govt_spending_increase":"Union Budget announced higher capex allocation",
    "trade_restrictions":    "US-India trade tariff tensions elevated",
    "geopolitical_conflict": "Geopolitical tensions affecting global markets",
    "unemployment_fall":     "India unemployment rate has been declining, tightening the labour market",
    "unemployment_rise":     "India unemployment rate has been rising, creating wage cost relief for exporters",
}


def _get_structural_impacts(sector_key: str, sector_label: str) -> list[MacroEventImpact]:
    """
    Returns the top macro factors that are structurally relevant to this sector,
    derived directly from the Causal KB — no live news required.

    IMPORTANT: Only uses EXACT sector matches from the KB — never the broad_market
    fallback. This prevents incorrect generic reasons (e.g. "commodity producer
    benefits from price rise") from appearing for unrelated sectors like banks.

    Only HIGH or MED magnitude direct impacts qualify. Sorted HIGH-first, capped at 6.
    Used as fallback when live Haiku detection finds < 2 confirmed events.
    """
    if sector_key == "broad_market":
        return []   # no meaningful structural factors for unknown sector

    results: list[MacroEventImpact] = []
    mag_order = {HIGH: 0, MED: 1, LOW: 2}

    for event_id in _STRUCTURAL_MACRO_EVENTS:
        event_meta = EVENTS.get(event_id)
        if not event_meta:
            continue

        # ── EXACT sector match only — skip broad_market fallback ─────────────
        event = event_meta
        direction = "neutral"
        matched_impact: dict = {}
        for imp in event.get("positive", []):
            if imp["sector"] == sector_key:
                direction = "positive"
                matched_impact = imp
                break
        if direction == "neutral":
            for imp in event.get("negative", []):
                if imp["sector"] == sector_key:
                    direction = "negative"
                    matched_impact = imp
                    break

        if direction == "neutral":
            continue   # this event doesn't directly affect this sector

        magnitude = matched_impact.get("magnitude", MED)
        reason    = matched_impact.get("reason", "")
        timeframe = matched_impact.get("timeframe", MED_TERM)

        if magnitude == LOW:
            continue
        if not reason:
            continue

        results.append(MacroEventImpact(
            event_id      = event_id,
            event_label   = event_meta["label"],
            category      = event_meta["category"],
            stock_impact  = direction,
            impact_reason = reason,
            magnitude     = magnitude,
            timeframe     = timeframe,
            confidence    = 0.55,
            cascade_note  = None,
            evidence      = _STRUCTURAL_EVIDENCE.get(event_id),
            source_url    = None,
            source_label  = "Macro KB",
            explanation   = None,
        ))

    # Sort: HIGH first, then MED; within same magnitude by event_id alphabetically.
    # Cap at 6 so sectors with many sensitivities (banks, autos) don't lose
    # key factors to the alphabetical cut-off at 4.
    results.sort(key=lambda x: (mag_order.get(x.magnitude, 1), x.event_id))
    return results[:8]


# ── Main entry point ──────────────────────────────────────────────────────────
def run(ticker: str, nse_sector: str = "") -> MacroContext:
    """
    Full macro agent pipeline.
    ticker:     NSE symbol (used for context only)
    nse_sector: raw sector string from DB companies table
    Returns MacroContext with events, net signal, and time-horizon guidance.
    """
    api_key = os.getenv("ANTHROPIC_API_KEY")

    # ── Sector resolution ─────────────────────────────────────────────────────
    sector_key = resolve_sector(nse_sector)
    if sector_key == "broad_market" and ticker:
        fallback_nse = TICKER_TO_SECTOR.get(ticker.upper().strip(), "")
        if fallback_nse:
            sector_key = resolve_sector(fallback_nse)
            print(f"[MacroAgent] Ticker fallback: {ticker} -> {fallback_nse!r} -> {sector_key!r}")
    print(f"[MacroAgent] Sector: {nse_sector!r} -> {sector_key!r}")

    sector_profile = SECTOR_PROFILES.get(sector_key, {})
    sector_label   = sector_profile.get("label", nse_sector or sector_key.replace("_", " ").title())

    # ── Structural baseline (no API key needed) ───────────────────────────────
    structural_impacts = _get_structural_impacts(sector_key, sector_label)
    print(f"[MacroAgent] Structural factors ({sector_key}): {[s.event_id for s in structural_impacts]}")

    if not api_key:
        net_score  = _compute_net_score(structural_impacts)
        net_signal = _score_to_signal(net_score, structural_impacts)
        imm_view, med_view = _build_views(structural_impacts, sector_label, net_signal)
        return MacroContext(
            sector_key        = sector_key,
            sector_label      = sector_label,
            active_events     = structural_impacts,
            net_signal        = net_signal,
            net_score         = round(net_score, 3),
            immediate_view    = imm_view,
            medium_term_view  = med_view,
            primary_risks     = [f"{i.event_label}: {i.impact_reason}" for i in structural_impacts
                                  if i.stock_impact == "negative"][:3],
            primary_tailwinds = [f"{i.event_label}: {i.impact_reason}" for i in structural_impacts
                                  if i.stock_impact == "positive"][:3],
            cascade_warnings  = [],
        )

    # 1. Fetch macro headlines
    headlines, headline_url_map = _fetch_macro_headlines()
    print(f"[MacroAgent] Fetched {len(headlines)} headlines for {ticker}")
    if headlines:
        print(f"[MacroAgent] Sample: {headlines[0][:80]}")

    # 2. Classify active events via Claude Haiku
    raw_events = _classify_events(headlines, api_key) if headlines else []

    # 3. Map confirmed live events to sector-specific impacts
    event_impacts: list[MacroEventImpact] = []
    live_event_ids: set[str] = set()

    for ev in raw_events:
        event_id = ev.get("event_id", "")
        if event_id not in EVENTS:
            continue

        event_meta  = EVENTS[event_id]
        confidence  = float(ev.get("confidence", 0.5))
        magnitude   = ev.get("magnitude", MED)
        timeframe   = ev.get("timeframe", MED_TERM)
        evidence_hl = ev.get("evidence", "")

        impact    = get_sector_impact(event_id, sector_key)
        direction = impact["direction"]
        reason    = impact["reason"] or f"see {event_meta['label']} transmission"

        if direction == "neutral":
            print(f"[MacroAgent] Skipping neutral: {event_id!r} for {sector_key!r}")
            continue

        source_ref = _resolve_source(
            event_id          = event_id,
            sector_key        = sector_key,
            evidence_headline = evidence_hl,
            headline_url_map  = headline_url_map,
        )

        chain        = EVENT_CHAINS.get(event_id)
        cascade_note = chain["cascade_label"] if chain else None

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
            evidence      = evidence_hl or None,
            source_url    = source_ref.get("url") or None,
            source_label  = source_ref.get("label") or None,
            explanation   = None,
        ))
        live_event_ids.add(event_id)

    # 3b. Always supplement with structural KB factors not already covered by live events.
    # Structural factors represent always-relevant macro backdrop for the sector.
    # Combined display cap: 6 events — live events fill first, structural fills remaining slots.
    if structural_impacts and sector_key != "broad_market":
        added = 0
        for si in structural_impacts:
            if si.event_id not in live_event_ids and len(event_impacts) < 6:
                event_impacts.append(si)
                added += 1
        if added:
            print(f"[MacroAgent] Added {added} structural KB factor(s) (total: {len(event_impacts)})")

    if not event_impacts:
        print(f"[MacroAgent] No macro factors mapped for sector={sector_key!r}")

    # 3c. Generate Haiku explanations for all active events (one batch call)
    if event_impacts:
        explanations = _generate_explanations(event_impacts, sector_label, api_key)
        if explanations:
            event_impacts = [
                imp.model_copy(update={
                    "explanation": explanations.get(imp.event_id, {}).get("explanation") or None,
                })
                for imp in event_impacts
            ]

            # Drop live events where Haiku returned empty explanation —
            # this means it self-detected the classification was wrong
            # (e.g. "RBI held rates" classified as interest_rate_cut).
            # Structural impacts (source_label="Macro KB") are always kept.
            before = len(event_impacts)
            event_impacts = [
                imp for imp in event_impacts
                if imp.source_label == "Macro KB"           # structural — always keep
                or imp.explanation is not None              # live — keep if explanation exists
                or imp.event_id not in live_event_ids       # shouldn't happen, safety net
            ]
            dropped = before - len(event_impacts)
            if dropped:
                print(f"[MacroAgent] Dropped {dropped} self-rejected live event(s)")

    # 4. Net score and signal
    net_score  = _compute_net_score(event_impacts)
    net_signal = _score_to_signal(net_score, event_impacts)
    imm_view, med_view = _build_views(event_impacts, sector_label, net_signal)

    return MacroContext(
        sector_key        = sector_key,
        sector_label      = sector_label,
        active_events     = event_impacts,
        net_signal        = net_signal,
        net_score         = round(net_score, 3),
        immediate_view    = imm_view,
        medium_term_view  = med_view,
        primary_risks     = [f"{i.event_label}: {i.impact_reason}" for i in event_impacts
                             if i.stock_impact == "negative" and i.magnitude in (HIGH, MED)],
        primary_tailwinds = [f"{i.event_label}: {i.impact_reason}" for i in event_impacts
                             if i.stock_impact == "positive" and i.magnitude in (HIGH, MED)],
        cascade_warnings  = [i.cascade_note for i in event_impacts if i.cascade_note],
    )
