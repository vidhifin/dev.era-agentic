"""
ERA Causal Knowledge Base
Converted from Product Requirements CSVs:
  - News Analysis (58 event types → sector impacts)
  - Correlation - Events (28 correlated event chains)
  - Correlation - Sectors (11 sector profiles)

Core mental model: every macro event either changes a sector's
Cash Flow (CF ↑/↓) or its Discount Rate (DR ↑/↓) — which is
why these are the units of reasoning throughout.
"""

# ── Sector key constants ──────────────────────────────────────────────────────
BANKS        = "banks"
IT           = "it_exports"
FMCG         = "fmcg"
METALS       = "metals"
AUTOS        = "autos"
REAL_ESTATE  = "real_estate"
PHARMA       = "pharma"
ENERGY       = "energy"
SMALL_CAPS   = "small_caps"
UTILITIES    = "utilities"
CAPITAL_GOODS = "capital_goods"
INFRA        = "infra"
DEFENSE      = "defense"
TELECOM      = "telecom"
CONSUMER     = "consumer"
NBFCS        = "nbfcs"
COMMODITIES  = "commodities"
AVIATION     = "aviation"
CEMENT       = "cement"
PAINTS       = "paints"
CHEMICALS    = "chemicals"
TECH         = "tech"          # domestic growth tech / fintech / SaaS

# ── Magnitude / timeframe shorthands ─────────────────────────────────────────
HIGH = "high"
MED  = "medium"
LOW  = "low"

IMM       = "immediate"        # 0–2 trading days
MED_TERM  = "medium_term"      # 1–3 months
STRUCT    = "structural"       # 6 months+


def _impacts(sectors, reason, magnitude=MED, timeframe=MED_TERM):
    """Helper: build a list of sector-impact dicts."""
    return [
        {
            "sector":    s,
            "reason":    reason,
            "magnitude": magnitude,
            "timeframe": timeframe,
        }
        for s in sectors
    ]


# ══════════════════════════════════════════════════════════════════════════════
# EVENTS KNOWLEDGE BASE
# Source: Product Requirements - News Analysis.csv
# 58 event types, each with:
#   positive → list of sector-impact dicts (beneficial to these sectors)
#   negative → list of sector-impact dicts (harmful to these sectors)
# ══════════════════════════════════════════════════════════════════════════════
EVENTS = {

    # ── Corporate: Earnings & Guidance ────────────────────────────────────────
    "earnings_beat": {
        "label":    "Earnings beat (above expectations)",
        "category": "corporate",
        "positive": _impacts(["same_sector_peers"], "demand strength signal → CF ↑", HIGH, IMM),
        "negative": _impacts(["competitors"],       "market share threat → CF ↓",    MED,  IMM),
    },
    "earnings_miss": {
        "label":    "Earnings miss (below expectations)",
        "category": "corporate",
        "positive": _impacts(["competitors"],       "relative positioning ↑",        MED,  IMM),
        "negative": _impacts(["same_sector_peers"], "demand concern → CF ↓",         HIGH, IMM),
    },
    "guidance_upgrade": {
        "label":    "Forward guidance upgrade",
        "category": "corporate",
        "positive": _impacts(["sector"], "future growth visibility ↑ → CF ↑", HIGH, MED_TERM),
        "negative": [],
    },
    "guidance_downgrade": {
        "label":    "Forward guidance downgrade",
        "category": "corporate",
        "positive": _impacts(["competitors"], "potential share gain",      LOW,  MED_TERM),
        "negative": _impacts(["sector"],      "future CF ↓",               HIGH, MED_TERM),
    },

    # ── Corporate: Business Events ────────────────────────────────────────────
    "contract_win": {
        "label":    "Major contract/order win",
        "category": "corporate",
        "positive": _impacts([CAPITAL_GOODS, INFRA, DEFENSE], "order book ↑ → CF ↑", HIGH, MED_TERM),
        "negative": _impacts(["competitors"],                 "lost opportunity → CF ↓", MED, MED_TERM),
    },
    "contract_loss": {
        "label":    "Major contract loss",
        "category": "corporate",
        "positive": _impacts(["competitors"], "business gain → CF ↑",         MED,  MED_TERM),
        "negative": _impacts(["company"],     "revenue CF ↓ visibility",       HIGH, IMM),
    },
    "product_launch_success": {
        "label":    "Product launch success",
        "category": "corporate",
        "positive": _impacts([CONSUMER, PHARMA, IT], "new revenue stream → CF ↑",  HIGH, MED_TERM),
        "negative": _impacts(["competitors"],         "share erosion → CF ↓",       MED,  MED_TERM),
    },
    "product_failure": {
        "label":    "Product failure/recall",
        "category": "corporate",
        "positive": _impacts(["competitors"], "demand shift → CF ↑",           MED,  IMM),
        "negative": _impacts(["company"],     "cost + revenue loss → CF ↓",    HIGH, IMM),
    },
    "ma_accretive": {
        "label":    "M&A (value accretive)",
        "category": "corporate",
        "positive": _impacts(["combined_entity"], "synergies → CF ↑",          HIGH, STRUCT),
        "negative": _impacts(["competitors"],     "stronger rival → CF ↓",     MED,  MED_TERM),
    },
    "ma_destructive": {
        "label":    "M&A (value destructive)",
        "category": "corporate",
        "positive": _impacts(["competitors"], "weaker rival",                  MED,  MED_TERM),
        "negative": _impacts(["acquirer"],    "overpay → CF ↓",                HIGH, IMM),
    },

    # ── Corporate: Management & Regulatory ────────────────────────────────────
    "management_change_positive": {
        "label":    "Management change (positive)",
        "category": "corporate",
        "positive": _impacts(["company"], "execution confidence → CF ↑, DR ↓", MED, MED_TERM),
        "negative": [],
    },
    "management_scandal": {
        "label":    "Management exit / scandal",
        "category": "corporate",
        "positive": [],
        "negative": _impacts(["company"], "uncertainty → DR ↑, CF risk",        HIGH, IMM),
    },
    "regulatory_approval": {
        "label":    "Regulatory approval",
        "category": "corporate",
        "positive": _impacts([PHARMA, TELECOM, ENERGY], "market expansion → CF ↑",   HIGH, MED_TERM),
        "negative": _impacts(["competitors"],            "supply ↑ → pricing ↓",     MED,  MED_TERM),
    },
    "regulatory_ban": {
        "label":    "Regulatory ban/restriction",
        "category": "corporate",
        "positive": _impacts(["substitute_sectors"], "demand shift → CF ↑",   MED,  MED_TERM),
        "negative": _impacts(["targeted_sector"],    "direct CF ↓",            HIGH, IMM),
    },

    # ── Macro: Fiscal & Tax ────────────────────────────────────────────────────
    "tax_cut_corporate": {
        "label":    "Tax cut (corporate)",
        "category": "macro",
        "positive": _impacts(["broad_market"],  "profits ↑ → CF ↑",                HIGH, MED_TERM),
        "negative": _impacts(["govt_linked"],   "fiscal balance risk → yields ↑ → DR ↑", LOW, STRUCT),
    },
    "tax_increase": {
        "label":    "Tax increase",
        "category": "macro",
        "positive": _impacts(["govt_linked"],  "fiscal room ↑",                    LOW,  STRUCT),
        "negative": _impacts(["broad_market"], "net profit ↓ → CF ↓",              HIGH, IMM),
    },

    # ── Macro: Economic Indicators ────────────────────────────────────────────
    "gdp_growth_beat": {
        "label":    "GDP growth (higher than expected)",
        "category": "macro",
        "positive": _impacts([BANKS, INFRA, AUTOS],   "demand ↑ → CF ↑",              HIGH, MED_TERM),
        "negative": _impacts([FMCG, UTILITIES],        "relative attractiveness ↓",    LOW,  MED_TERM),
    },
    "gdp_slowdown": {
        "label":    "GDP slowdown",
        "category": "macro",
        "positive": _impacts([FMCG, UTILITIES, PHARMA], "stable CF — defensive play", MED,  MED_TERM),
        "negative": _impacts([BANKS, AUTOS, METALS],    "demand ↓ → CF ↓",            HIGH, MED_TERM),
    },
    "inflation_rise": {
        "label":    "Inflation rise",
        "category": "macro",
        "positive": _impacts([COMMODITIES, ENERGY, METALS], "pricing power → CF ↑",   HIGH, IMM),
        "negative": _impacts([FMCG, CONSUMER, PAINTS],      "cost ↑ → margins ↓",     HIGH, IMM),
    },
    "inflation_fall": {
        "label":    "Inflation fall",
        "category": "macro",
        "positive": _impacts([FMCG, CONSUMER, PAINTS, AUTOS], "input cost ↓ → margins ↑", HIGH, MED_TERM),
        "negative": _impacts([COMMODITIES, ENERGY, METALS],    "pricing ↓ → CF ↓",         HIGH, MED_TERM),
    },
    "interest_rate_hike": {
        "label":    "Interest rate hike",
        "category": "macro",
        "positive": _impacts([BANKS],                         "NIM ↑ → CF ↑",              MED,  IMM),
        "negative": _impacts([REAL_ESTATE, TECH, NBFCS, AUTOS], "DR ↑ → valuations ↓, borrowing cost ↑", HIGH, IMM),
    },
    "interest_rate_cut": {
        "label":    "Interest rate cut",
        "category": "macro",
        "positive": _impacts([REAL_ESTATE, AUTOS, NBFCS], "credit ↑ → CF ↑",           HIGH, MED_TERM),
        "negative": _impacts([BANKS],                      "NIM pressure → CF ↓",        MED,  MED_TERM),
    },
    "monetary_easing": {
        "label":    "Monetary easing (QE / liquidity injection)",
        "category": "macro",
        "positive": _impacts(["broad_market", SMALL_CAPS, TECH], "DR ↓ → valuations ↑", HIGH, MED_TERM),
        "negative": [],
    },
    "monetary_tightening": {
        "label":    "Monetary tightening (liquidity withdrawal)",
        "category": "macro",
        "positive": [],
        "negative": _impacts([TECH, SMALL_CAPS, REAL_ESTATE], "DR ↑ → growth valuations ↓", HIGH, IMM),
    },
    "unemployment_fall": {
        "label":    "Unemployment fall",
        "category": "macro",
        "positive": _impacts([CONSUMER, AUTOS, BANKS], "income ↑ → demand ↑",       MED,  MED_TERM),
        "negative": _impacts([IT],                     "wage inflation → margins ↓", MED,  MED_TERM),
    },
    "unemployment_rise": {
        "label":    "Unemployment rise",
        "category": "macro",
        "positive": _impacts([IT],              "cost arbitrage ↑",          MED,  MED_TERM),
        "negative": _impacts([CONSUMER, AUTOS], "spending ↓",                HIGH, MED_TERM),
    },

    # ── Macro: Currency & Commodities ─────────────────────────────────────────
    "currency_depreciation": {
        "label":    "Currency depreciation (INR weakens)",
        "category": "macro",
        "positive": _impacts([IT, PHARMA],        "FX gain → CF ↑",          HIGH, IMM),
        "negative": _impacts([ENERGY, AVIATION],  "import cost ↑ → CF ↓",    HIGH, IMM),
    },
    "currency_appreciation": {
        "label":    "Currency appreciation (INR strengthens)",
        "category": "macro",
        "positive": _impacts([ENERGY, AVIATION],  "import cost ↓ → margins ↑", MED,  IMM),
        "negative": _impacts([IT, PHARMA],         "revenue ↓ → CF ↓",         HIGH, IMM),
    },
    "commodity_price_rise": {
        "label":    "Commodity price rise",
        "category": "macro",
        "positive": _impacts([METALS, ENERGY, COMMODITIES, CHEMICALS], "realizations ↑ → CF ↑", HIGH, IMM),
        "negative": _impacts([AUTOS, FMCG, PAINTS, AVIATION],          "input cost ↑ → margins ↓", HIGH, IMM),
    },
    "commodity_price_fall": {
        "label":    "Commodity price fall",
        "category": "macro",
        "positive": _impacts([AUTOS, FMCG, PAINTS, AVIATION],         "input cost ↓ → margins ↑",   HIGH, MED_TERM),
        "negative": _impacts([METALS, ENERGY, COMMODITIES, CHEMICALS], "realization ↓ → CF ↓",       HIGH, IMM),
    },

    # ── Macro: Government & Geopolitics ──────────────────────────────────────
    "govt_spending_increase": {
        "label":    "Government spending increase",
        "category": "macro",
        "positive": _impacts([INFRA, CEMENT, DEFENSE, CAPITAL_GOODS], "order flow ↑ → CF ↑",    HIGH, MED_TERM),
        "negative": _impacts(["fiscal_sensitive"],                     "bond yields ↑ → DR ↑",   LOW,  STRUCT),
    },
    "geopolitical_conflict": {
        "label":    "Geopolitical conflict",
        "category": "macro",
        "positive": _impacts([DEFENSE, ENERGY],          "demand ↑ → CF ↑",            HIGH, IMM),
        "negative": _impacts([AVIATION, CONSUMER, FMCG], "cost ↑ / disruption",        HIGH, IMM),
    },
    "trade_restrictions": {
        "label":    "Trade restrictions / tariffs",
        "category": "macro",
        "positive": _impacts([CAPITAL_GOODS, "domestic_manufacturers"], "less competition → CF ↑", MED,  MED_TERM),
        "negative": _impacts([IT, PHARMA],                               "market access ↓ → CF ↓", HIGH, MED_TERM),
    },
    "natural_disaster": {
        "label":    "Natural disasters",
        "category": "macro",
        "positive": _impacts([CEMENT, INFRA, CAPITAL_GOODS], "reconstruction demand ↑",  MED,  MED_TERM),
        "negative": _impacts(["affected_region"],             "asset loss → CF ↓",        HIGH, IMM),
    },
    "pandemic_crisis": {
        "label":    "Pandemic / global crisis",
        "category": "macro",
        "positive": _impacts([PHARMA, IT],                     "demand ↑",                HIGH, MED_TERM),
        "negative": _impacts([AVIATION, CONSUMER, AUTOS, FMCG], "demand collapse → CF ↓", HIGH, IMM),
    },

    # ── Corporate: Capital Allocation ─────────────────────────────────────────
    "dividend_increase": {
        "label":    "Dividend increase",
        "category": "corporate",
        "positive": _impacts(["income_sectors"], "attract flows → DR ↓",          LOW, IMM),
        "negative": [],
    },
    "dividend_cut": {
        "label":    "Dividend cut",
        "category": "corporate",
        "positive": [],
        "negative": _impacts(["company"], "financial stress signal → DR ↑",       MED, IMM),
    },
    "share_buyback": {
        "label":    "Share buyback",
        "category": "corporate",
        "positive": _impacts(["company"], "EPS ↑, supply ↓ → price ↑",           MED, IMM),
        "negative": [],
    },
    "equity_issuance": {
        "label":    "Equity issuance / dilution",
        "category": "corporate",
        "positive": [],
        "negative": _impacts(["company"], "EPS dilution → CF/share ↓",            MED, IMM),
    },
    "credit_upgrade": {
        "label":    "Credit rating upgrade",
        "category": "corporate",
        "positive": _impacts(["company"], "borrowing cost ↓ → CF ↑",             MED, MED_TERM),
        "negative": [],
    },
    "credit_downgrade": {
        "label":    "Credit rating downgrade",
        "category": "corporate",
        "positive": [],
        "negative": _impacts(["company"], "cost ↑ → CF ↓, DR ↑",                 HIGH, IMM),
    },

    # ── Market Structure Events ────────────────────────────────────────────────
    "analyst_upgrade": {
        "label":    "Analyst upgrade",
        "category": "market",
        "positive": _impacts(["target_sector"], "flows ↑ based on revised expectations", MED, IMM),
        "negative": [],
    },
    "analyst_downgrade": {
        "label":    "Analyst downgrade",
        "category": "market",
        "positive": [],
        "negative": _impacts(["target_sector"], "selling pressure → price ↓",     MED, IMM),
    },
    "industry_disruption": {
        "label":    "Industry disruption (new tech)",
        "category": "market",
        "positive": _impacts(["new_tech_players"], "growth ↑ → CF ↑",             HIGH, STRUCT),
        "negative": _impacts(["legacy_players"],   "obsolescence → CF ↓",         HIGH, STRUCT),
    },
    "competitor_entry": {
        "label":    "New competitor entry",
        "category": "market",
        "positive": _impacts(["consumers"],   "pricing ↓ benefit",               LOW,  MED_TERM),
        "negative": _impacts(["incumbents"],  "market share ↓ → CF ↓",           HIGH, MED_TERM),
    },
    "competitor_exit": {
        "label":    "Competitor exit",
        "category": "market",
        "positive": _impacts(["remaining_players"], "pricing power ↑ → CF ↑",    HIGH, MED_TERM),
        "negative": [],
    },
    "supply_chain_disruption": {
        "label":    "Supply chain disruption",
        "category": "macro",
        "positive": _impacts(["local_substitutes"],  "demand shift → CF ↑",       MED,  IMM),
        "negative": _impacts(["dependent_sectors"],  "production ↓ → CF ↓",       HIGH, IMM),
    },
    "demand_surge": {
        "label":    "Demand surge (sector-specific)",
        "category": "macro",
        "positive": _impacts(["sector"], "volume ↑ → CF ↑",                       HIGH, IMM),
        "negative": [],
    },
    "demand_collapse": {
        "label":    "Demand collapse",
        "category": "macro",
        "positive": _impacts([FMCG, UTILITIES, PHARMA], "relative stability",    MED,  MED_TERM),
        "negative": _impacts([AUTOS, METALS, CAPITAL_GOODS], "volume ↓ → CF ↓", HIGH, IMM),
    },
    "index_inclusion": {
        "label":    "Index inclusion",
        "category": "market",
        "positive": _impacts(["included_stock"], "passive inflows → price ↑",    HIGH, IMM),
        "negative": [],
    },
    "index_exclusion": {
        "label":    "Index exclusion",
        "category": "market",
        "positive": [],
        "negative": _impacts(["excluded_stock"], "forced selling → price ↓",     HIGH, IMM),
    },
    "institutional_buying": {
        "label":    "Large institutional buying (FII/DII net inflow)",
        "category": "market",
        "positive": _impacts(["target_sector"], "liquidity ↑ → price ↑",        HIGH, IMM),
        "negative": [],
    },
    "institutional_selling": {
        "label":    "Large institutional selling (FII/DII net outflow)",
        "category": "market",
        "positive": [],
        "negative": _impacts(["target_sector"], "price ↓ due to supply",         HIGH, IMM),
    },
    "margin_tightening": {
        "label":    "Margin tightening (leverage reduction / risk-off)",
        "category": "market",
        "positive": _impacts([FMCG, UTILITIES, PHARMA], "low-beta defensives outperform", MED, IMM),
        "negative": _impacts([SMALL_CAPS, AUTOS, METALS], "forced selling → price ↓",      HIGH, IMM),
    },
    "short_squeeze": {
        "label":    "Short squeeze",
        "category": "market",
        "positive": _impacts(["shorted_stocks"], "forced buying → price ↑",      HIGH, IMM),
        "negative": [],
    },
    "technical_breakout": {
        "label":    "Technical breakout / high volume move",
        "category": "market",
        "positive": _impacts(["momentum_sectors"], "self-reinforcing buying → price ↑", MED, IMM),
        "negative": [],
    },
    "liquidity_crunch": {
        "label":    "Liquidity crunch",
        "category": "macro",
        "positive": [],
        "negative": _impacts(["risk_assets", SMALL_CAPS, NBFCS], "forced selling → price ↓", HIGH, IMM),
    },
    "social_media_frenzy": {
        "label":    "Social media / retail frenzy",
        "category": "market",
        "positive": _impacts([SMALL_CAPS, "speculative"], "demand spike → price ↑", HIGH, IMM),
        "negative": [],
    },
}


# ══════════════════════════════════════════════════════════════════════════════
# EVENT CHAINS (correlated cascades)
# Source: Product Requirements - Correlation - Events.csv
# When a primary event is detected, these secondary events are
# likely to follow — we flag them even if not yet in headlines.
# ══════════════════════════════════════════════════════════════════════════════
EVENT_CHAINS = {
    "inflation_rise": {
        "triggers":      ["interest_rate_hike", "monetary_tightening"],
        "cascade_label": "Inflation → rate hike → liquidity withdrawal likely",
    },
    "inflation_fall": {
        "triggers":      ["interest_rate_cut", "monetary_easing"],
        "cascade_label": "Falling inflation → rate cuts → liquidity expansion likely",
    },
    "interest_rate_hike": {
        "triggers":      ["monetary_tightening"],
        "cascade_label": "Rate hike tightens system liquidity; bond yields rise",
    },
    "interest_rate_cut": {
        "triggers":      ["monetary_easing"],
        "cascade_label": "Rate cut expands credit and liquidity",
    },
    "gdp_growth_beat": {
        "triggers":      ["unemployment_fall", "inflation_rise"],
        "cascade_label": "Strong GDP → employment up → inflation risk rises",
    },
    "gdp_slowdown": {
        "triggers":      ["unemployment_rise", "inflation_fall"],
        "cascade_label": "GDP weakness → jobs at risk → inflation softens",
    },
    "currency_depreciation": {
        "triggers":      ["inflation_rise"],
        "cascade_label": "Weak INR raises import costs → inflation pressure",
    },
    "currency_appreciation": {
        "triggers":      ["inflation_fall"],
        "cascade_label": "Strong INR lowers import costs → inflation eases",
    },
    "commodity_price_rise": {
        "triggers":      ["inflation_rise", "currency_depreciation"],
        "cascade_label": "Higher commodities feed inflation; INR under pressure",
    },
    "commodity_price_fall": {
        "triggers":      ["inflation_fall"],
        "cascade_label": "Commodity deflation eases inflation; rate cuts possible",
    },
    "geopolitical_conflict": {
        "triggers":      ["commodity_price_rise", "liquidity_crunch", "institutional_selling"],
        "cascade_label": "Conflict → oil/commodity surge + risk-off → FII outflows",
    },
    "govt_spending_increase": {
        "triggers":      ["inflation_rise"],
        "cascade_label": "Fiscal expansion → bond yield pressure → possible inflation",
    },
    "trade_restrictions": {
        "triggers":      ["currency_depreciation"],
        "cascade_label": "Trade barriers can weaken INR via reduced export receipts",
    },
    "monetary_easing": {
        "triggers":      ["institutional_buying"],
        "cascade_label": "Liquidity injection drives institutional inflows into equities",
    },
    "monetary_tightening": {
        "triggers":      ["institutional_selling", "margin_tightening"],
        "cascade_label": "Tighter liquidity forces deleveraging and institutional selling",
    },
    "supply_chain_disruption": {
        "triggers":      ["inflation_rise", "commodity_price_rise"],
        "cascade_label": "Supply disruption → input cost spike → inflation pressure",
    },
    "pandemic_crisis": {
        "triggers":      ["gdp_slowdown", "institutional_selling", "monetary_easing"],
        "cascade_label": "Crisis → GDP shock → central bank easing to cushion blow",
    },
    "gdp_growth_beat": {
        "triggers":      ["unemployment_fall", "inflation_rise"],
        "cascade_label": "Strong growth → wage pressure → inflation rises",
    },
    "unemployment_falls": {
        "triggers":      ["inflation_rise"],
        "cascade_label": "Tight labour market → wage inflation → price pressure",
    },
    "credit_expansion": {
        "triggers":      ["institutional_buying", "inflation_rise"],
        "cascade_label": "Credit boom → asset price inflation + possible overheating",
    },
    "credit_contraction": {
        "triggers":      ["liquidity_crunch", "institutional_selling"],
        "cascade_label": "Credit squeeze → risk-off → forced selling",
    },
}


# ══════════════════════════════════════════════════════════════════════════════
# SECTOR PROFILES
# Source: Product Requirements - Correlation - Sectors.csv
# Describes each sector's macro sensitivities + defensive/cyclical nature.
# ══════════════════════════════════════════════════════════════════════════════
SECTOR_PROFILES = {
    BANKS: {
        "label":            "Banks",
        "positive_factors": ["gdp_growth_beat", "interest_rate_hike", "credit_expansion",
                             "unemployment_fall"],
        "negative_factors": ["gdp_slowdown", "interest_rate_cut", "credit_contraction",
                             "monetary_tightening"],
        "character":        "Benefit from economic expansion and lending cycles; NIM sensitive to rate cycle",
        "defensive":        False,
    },
    IT: {
        "label":            "IT (Exports)",
        "positive_factors": ["currency_depreciation", "unemployment_rise", "gdp_growth_beat"],
        "negative_factors": ["currency_appreciation", "trade_restrictions", "interest_rate_hike"],
        "character":        "Export-driven earnings; benefits from weak INR and global tech demand",
        "defensive":        False,
    },
    FMCG: {
        "label":            "FMCG",
        "positive_factors": ["gdp_slowdown", "inflation_fall", "commodity_price_fall",
                             "interest_rate_cut"],
        "negative_factors": ["inflation_rise", "commodity_price_rise", "gdp_growth_beat"],
        "character":        "Defensive demand stability; margin plays on input cost cycle",
        "defensive":        True,
    },
    METALS: {
        "label":            "Metals",
        "positive_factors": ["commodity_price_rise", "gdp_growth_beat", "govt_spending_increase",
                             "currency_depreciation"],
        "negative_factors": ["commodity_price_fall", "gdp_slowdown", "currency_appreciation"],
        "character":        "Pure pricing + global cyclical demand play",
        "defensive":        False,
    },
    AUTOS: {
        "label":            "Autos",
        "positive_factors": ["gdp_growth_beat", "interest_rate_cut", "unemployment_fall",
                             "commodity_price_fall", "inflation_fall"],
        "negative_factors": ["commodity_price_rise", "interest_rate_hike", "gdp_slowdown",
                             "inflation_rise"],
        "character":        "Highly demand + credit sensitive; input cost exposed to metals and rubber",
        "defensive":        False,
    },
    REAL_ESTATE: {
        "label":            "Real Estate",
        "positive_factors": ["interest_rate_cut", "monetary_easing", "gdp_growth_beat",
                             "unemployment_fall"],
        "negative_factors": ["interest_rate_hike", "monetary_tightening", "inflation_rise"],
        "character":        "Highly leveraged — most sensitive to rate cycle and liquidity",
        "defensive":        False,
    },
    PHARMA: {
        "label":            "Pharma",
        "positive_factors": ["gdp_slowdown", "currency_depreciation", "pandemic_crisis",
                             "margin_tightening"],
        "negative_factors": ["currency_appreciation", "trade_restrictions", "gdp_growth_beat"],
        "character":        "Defensive + export driven; benefits from weak INR; risk-off plays",
        "defensive":        True,
    },
    ENERGY: {
        "label":            "Energy (Oil & Gas)",
        "positive_factors": ["commodity_price_rise", "geopolitical_conflict",
                             "currency_depreciation", "inflation_rise"],
        "negative_factors": ["commodity_price_fall", "currency_appreciation", "inflation_fall"],
        "character":        "Direct pricing linkage to global crude; INR-sensitive on import costs",
        "defensive":        False,
    },
    SMALL_CAPS: {
        "label":            "Small Caps",
        "positive_factors": ["monetary_easing", "institutional_buying", "gdp_growth_beat",
                             "short_squeeze", "social_media_frenzy"],
        "negative_factors": ["monetary_tightening", "liquidity_crunch", "margin_tightening",
                             "institutional_selling"],
        "character":        "Most sensitive to liquidity flows; amplified beta in both directions",
        "defensive":        False,
    },
    UTILITIES: {
        "label":            "Utilities / Power",
        "positive_factors": ["gdp_slowdown", "interest_rate_cut", "margin_tightening",
                             "inflation_fall"],
        "negative_factors": ["gdp_growth_beat", "interest_rate_hike", "inflation_rise"],
        "character":        "Bond-like, stable cash flows; defensive play in risk-off periods",
        "defensive":        True,
    },
    CAPITAL_GOODS: {
        "label":            "Capital Goods",
        "positive_factors": ["govt_spending_increase", "gdp_growth_beat", "contract_win",
                             "inflation_fall"],
        "negative_factors": ["gdp_slowdown", "monetary_tightening", "trade_restrictions"],
        "character":        "Order-book driven; long capex cycles; government infra beneficiary",
        "defensive":        False,
    },
    NBFCS: {
        "label":            "NBFCs",
        "positive_factors": ["interest_rate_cut", "monetary_easing", "gdp_growth_beat",
                             "credit_expansion"],
        "negative_factors": ["interest_rate_hike", "liquidity_crunch", "monetary_tightening",
                             "credit_contraction"],
        "character":        "Highly sensitive to rate cycle and system liquidity; cost of funds driven",
        "defensive":        False,
    },
    AVIATION: {
        "label":            "Aviation",
        "positive_factors": ["commodity_price_fall", "currency_appreciation", "gdp_growth_beat",
                             "inflation_fall"],
        "negative_factors": ["commodity_price_rise", "geopolitical_conflict",
                             "currency_depreciation", "inflation_rise"],
        "character":        "Fuel cost is 35-40% of opex; INR depreciation compounds crude impact",
        "defensive":        False,
    },
    DEFENSE: {
        "label":            "Defense",
        "positive_factors": ["geopolitical_conflict", "govt_spending_increase",
                             "trade_restrictions"],
        "negative_factors": [],
        "character":        "Order-book driven; geopolitical risk beneficiary; defensive in market stress",
        "defensive":        True,
    },
    CEMENT: {
        "label":            "Cement",
        "positive_factors": ["govt_spending_increase", "gdp_growth_beat", "natural_disaster",
                             "inflation_fall"],
        "negative_factors": ["commodity_price_rise", "monetary_tightening", "gdp_slowdown"],
        "character":        "Infrastructure and housing cycle play; energy cost sensitive",
        "defensive":        False,
    },
    CHEMICALS: {
        "label":            "Chemicals",
        "positive_factors": ["commodity_price_fall", "currency_depreciation", "gdp_growth_beat"],
        "negative_factors": ["commodity_price_rise", "trade_restrictions", "currency_appreciation"],
        "character":        "Export + domestic industrial demand; input cost sensitive to crude",
        "defensive":        False,
    },
    INFRA: {
        "label":            "Infrastructure",
        "positive_factors": ["govt_spending_increase", "gdp_growth_beat", "interest_rate_cut",
                             "monetary_easing"],
        "negative_factors": ["gdp_slowdown", "monetary_tightening", "interest_rate_hike"],
        "character":        "Government capex driven; long gestation cycles; rate sensitive on funding",
        "defensive":        False,
    },
    TELECOM: {
        "label":            "Telecom",
        "positive_factors": ["regulatory_approval", "gdp_growth_beat", "interest_rate_cut"],
        "negative_factors": ["regulatory_ban", "competitor_entry", "interest_rate_hike"],
        "character":        "Regulated industry; capex heavy; subscriber growth + ARPU driven",
        "defensive":        True,
    },
    CONSUMER: {
        "label":            "Consumer Discretionary",
        "positive_factors": ["gdp_growth_beat", "unemployment_fall", "interest_rate_cut",
                             "inflation_fall"],
        "negative_factors": ["gdp_slowdown", "unemployment_rise", "inflation_rise",
                             "interest_rate_hike"],
        "character":        "Discretionary spend highly correlated with employment and real income",
        "defensive":        False,
    },
    PAINTS: {
        "label":            "Paints",
        "positive_factors": ["commodity_price_fall", "inflation_fall", "gdp_growth_beat"],
        "negative_factors": ["commodity_price_rise", "inflation_rise", "competitor_entry"],
        "character":        "Input cost (TiO2, crude derivatives) + housing demand driven",
        "defensive":        False,
    },
}


# ══════════════════════════════════════════════════════════════════════════════
# NSE SECTOR NAME → KB SECTOR KEY MAPPING
# Maps raw sector strings from NSE API / DuckDB to our KB keys above
# ══════════════════════════════════════════════════════════════════════════════
NSE_SECTOR_TO_KB = {
    # Banks
    "FINANCIAL SERVICES":         BANKS,
    "BANKS":                      BANKS,
    "BANK":                       BANKS,
    "BANKING":                    BANKS,
    "PRIVATE BANK":               BANKS,
    "PUBLIC SECTOR BANK":         BANKS,
    # IT
    "INFORMATION TECHNOLOGY":     IT,
    "IT":                         IT,
    "SOFTWARE":                   IT,
    "TECHNOLOGY":                 IT,
    "COMPUTER SOFTWARE":          IT,
    # FMCG
    "FAST MOVING CONSUMER GOODS": FMCG,
    "FMCG":                       FMCG,
    "CONSUMER GOODS":             FMCG,
    "FOOD & BEVERAGE":            FMCG,
    # Metals
    "METALS":                     METALS,
    "METAL":                      METALS,
    "METALS & MINING":            METALS,
    "STEEL":                      METALS,
    "MINING":                     METALS,
    "NON-FERROUS METALS":         METALS,
    # Autos
    "AUTOMOBILE":                 AUTOS,
    "AUTOMOBILES":                AUTOS,
    "AUTO":                       AUTOS,
    "AUTO COMPONENTS":            AUTOS,
    # Real Estate
    "REALTY":                     REAL_ESTATE,
    "REAL ESTATE":                REAL_ESTATE,
    "CONSTRUCTION":               REAL_ESTATE,
    # Pharma
    "PHARMACEUTICALS":            PHARMA,
    "PHARMA":                     PHARMA,
    "HEALTHCARE":                 PHARMA,
    "HEALTH CARE":                PHARMA,
    "HOSPITAL & HEALTHCARE":      PHARMA,
    # Energy / Oil
    "ENERGY":                     ENERGY,
    "OIL AND GAS":                ENERGY,
    "OIL GAS":                    ENERGY,
    "OIL & GAS":                  ENERGY,
    "PETROLEUM PRODUCTS":         ENERGY,
    "REFINERIES":                 ENERGY,
    "REFINERIES & MARKETING":     ENERGY,
    "REFINERIES AND MARKETING":   ENERGY,
    "OIL EXPLORATION":            ENERGY,
    "OIL EXPLORATION & PRODUCTION": ENERGY,
    "GAS":                        ENERGY,
    "LNG":                        ENERGY,
    # Utilities
    "POWER":                      UTILITIES,
    "UTILITIES":                  UTILITIES,
    "ELECTRIC UTILITIES":         UTILITIES,
    # Capital Goods
    "CAPITAL GOODS":              CAPITAL_GOODS,
    "INDUSTRIAL MANUFACTURING":   CAPITAL_GOODS,
    "ENGINEERING":                CAPITAL_GOODS,
    "MACHINERY":                  CAPITAL_GOODS,
    # Infra
    "INFRASTRUCTURE":             INFRA,
    "CONSTRUCTION PROJECT":       INFRA,
    # Cement
    "CEMENT AND CEMENT PRODUCTS": CEMENT,
    "CEMENT":                     CEMENT,
    # Telecom
    "TELECOMMUNICATION":          TELECOM,
    "TELECOM":                    TELECOM,
    "TELECOM-EQUIPMENT":          TELECOM,
    # NBFCs / Finance
    "FINANCE":                    NBFCS,
    "FINANCIAL SERVICES-NBFC":    NBFCS,
    "HOUSING FINANCE":            NBFCS,
    "INSURANCE":                  NBFCS,
    # Aviation
    "AIRLINE":                    AVIATION,
    "AVIATION":                   AVIATION,
    "TRANSPORT":                  AVIATION,
    # Defense
    "DEFENSE":                    DEFENSE,
    "DEFENCE":                    DEFENSE,
    # Consumer
    "CONSUMER DURABLES":          CONSUMER,
    "CONSUMER SERVICES":          CONSUMER,
    "CONSUMER DISCRETIONARY":     CONSUMER,
    "RETAILING":                  CONSUMER,
    "TEXTILE":                    CONSUMER,
    "TEXTILES":                   CONSUMER,
    # Chemicals
    "CHEMICALS":                  CHEMICALS,
    "CHEMICALS AND PETROCHEMICALS": CHEMICALS,
    "SPECIALTY CHEMICALS":        CHEMICALS,
    # Paints
    "PAINTS":                     PAINTS,
    # Small caps (fallback)
    "SMALL CAP":                  SMALL_CAPS,
}


# ══════════════════════════════════════════════════════════════════════════════
# UTILITY: map NSE sector string → KB sector key
# ══════════════════════════════════════════════════════════════════════════════
def resolve_sector(nse_sector: str) -> str:
    """
    Returns the KB sector key for a given NSE sector string.
    Falls back to 'broad_market' if no match found.
    """
    if not nse_sector:
        return "broad_market"
    key = nse_sector.strip().upper()
    return NSE_SECTOR_TO_KB.get(key, "broad_market")


def get_sector_impact(event_id: str, sector_key: str) -> dict:
    """
    Returns the impact dict for (event, sector):
      { "direction": "positive"|"negative"|"neutral", "reason": str, "magnitude": str, "timeframe": str }
    Returns neutral with no reason if sector not found in event.
    """
    event = EVENTS.get(event_id)
    if not event:
        return {"direction": "neutral", "reason": "", "magnitude": LOW, "timeframe": MED_TERM}

    for impact in event.get("positive", []):
        if sector_key in (impact["sector"], "broad_market", "sector"):
            return {"direction": "positive", **{k: v for k, v in impact.items() if k != "sector"}}

    for impact in event.get("negative", []):
        if sector_key in (impact["sector"], "broad_market", "sector"):
            return {"direction": "negative", **{k: v for k, v in impact.items() if k != "sector"}}

    # Broad market events affect everything
    if sector_key != "broad_market":
        for impact in event.get("positive", []):
            if impact["sector"] == "broad_market":
                return {"direction": "positive", **{k: v for k, v in impact.items() if k != "sector"}}
        for impact in event.get("negative", []):
            if impact["sector"] == "broad_market":
                return {"direction": "negative", **{k: v for k, v in impact.items() if k != "sector"}}

    return {"direction": "neutral", "reason": "sector not directly impacted", "magnitude": LOW, "timeframe": MED_TERM}


MAGNITUDE_WEIGHT = {HIGH: 1.0, MED: 0.6, LOW: 0.3}
