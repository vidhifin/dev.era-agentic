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
OMC          = "omc"           # oil marketing companies (refiners / retail fuel)
LOGISTICS    = "logistics"     # freight, courier, fleet operators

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
        "positive": _impacts([BANKS, INFRA, AUTOS],   "stronger economy drives loan and consumer demand",   HIGH, MED_TERM),
        "negative": _impacts([FMCG, UTILITIES],        "investors rotate to cyclicals when growth is strong", LOW,  MED_TERM),
    },
    "gdp_slowdown": {
        "label":    "GDP slowdown",
        "category": "macro",
        "positive": _impacts([FMCG, UTILITIES, PHARMA], "recession-proof demand makes these safer havens",  MED,  MED_TERM),
        "negative": _impacts([BANKS, AUTOS, METALS],    "slower economy weakens loan and consumer demand",  HIGH, MED_TERM),
    },
    "inflation_rise": {
        "label":    "Inflation rise",
        "category": "macro",
        "positive": _impacts([COMMODITIES, ENERGY, METALS, BANKS],
                             "rising prices boost producer revenues; RBI typically hikes repo rate "
                             "in response → widens bank NIMs (lending rates reprice faster than deposits)",
                             HIGH, IMM),
        "negative": (
            _impacts([FMCG, CONSUMER, PAINTS, CHEMICALS, AUTOS],
                     "rising commodity and raw material costs inflate input expenses, compressing gross margins",
                     HIGH, IMM) +
            _impacts([REAL_ESTATE, NBFCS],
                     "RBI typically responds to inflation with rate hikes, raising borrowing costs and slowing loan demand",
                     HIGH, MED_TERM) +
            _impacts([AVIATION],
                     "ATF and fuel costs are closely linked to inflation; rising prices inflate operating costs",
                     HIGH, IMM)
        ),
    },
    "inflation_fall": {
        "label":    "Inflation fall",
        "category": "macro",
        "positive": (
            _impacts([FMCG, CONSUMER, PAINTS, CHEMICALS, AUTOS],
                     "falling input and raw material costs directly expand gross margins",
                     HIGH, MED_TERM) +
            _impacts([AVIATION],
                     "lower fuel and input costs reduce operating expenses, providing a direct margin tailwind",
                     HIGH, MED_TERM)
        ),
        "negative": _impacts([COMMODITIES, ENERGY, METALS, BANKS],
                             "lower commodity prices reduce revenue for producers; for banks, "
                             "falling inflation signals upcoming RBI rate cuts which compress net interest margins",
                             HIGH, MED_TERM),
    },
    "interest_rate_hike": {
        "label":    "RBI Rate Hike",
        "category": "macro",
        "positive": _impacts([BANKS],                            "RBI hiking rates widens bank lending margins (NIM improvement)",  MED,  IMM),
        "negative": _impacts([REAL_ESTATE, TECH, NBFCS, AUTOS, CONSUMER],
                             "higher borrowing costs slow loan growth, compress growth valuations, and reduce discretionary spending",
                             HIGH, IMM),
    },
    "interest_rate_cut": {
        "label":    "RBI Rate Cut",
        "category": "macro",
        "positive": _impacts([REAL_ESTATE, AUTOS, NBFCS, CONSUMER, CEMENT],
                             "cheaper credit stimulates borrowing, housing construction, and consumer spending",
                             HIGH, MED_TERM),
        "negative": _impacts([BANKS],                      "lower rates compress net interest margins for banks",       MED,  MED_TERM),
    },
    "monetary_easing": {
        "label":    "Monetary easing (more liquidity in system)",
        "category": "macro",
        "positive": _impacts(["broad_market", SMALL_CAPS, TECH], "more money in the system lifts asset valuations broadly", HIGH, MED_TERM),
        "negative": [],
    },
    "monetary_tightening": {
        "label":    "Monetary tightening (liquidity withdrawal)",
        "category": "macro",
        "positive": [],
        "negative": _impacts([TECH, SMALL_CAPS, REAL_ESTATE], "withdrawing liquidity compresses high-growth valuations most", HIGH, IMM),
    },
    "unemployment_fall": {
        "label":    "Unemployment fall",
        "category": "macro",
        "positive": _impacts([CONSUMER, FMCG, AUTOS, BANKS], "rising employment and wages drive consumer spending across discretionary and staple sectors", MED,  MED_TERM),
        "negative": _impacts([IT],                              "tight labour market pushes up wages for tech talent, squeezing IT services margins",              MED,  MED_TERM),
    },
    "unemployment_rise": {
        "label":    "Unemployment rise",
        "category": "macro",
        "positive": _impacts([IT],              "lower wage inflation improves outsourcing cost advantage", MED,  MED_TERM),
        "negative": _impacts([CONSUMER, FMCG, AUTOS], "rising joblessness reduces household income and discretionary spending",                     HIGH, MED_TERM),
    },

    # ── Macro: Currency & Commodities ─────────────────────────────────────────
    "currency_depreciation": {
        "label":    "Currency depreciation (rupee weakens)",
        "category": "macro",
        "positive": _impacts([IT, PHARMA],
                             "a weaker rupee means exports earn more in rupee terms",
                             HIGH, IMM),
        "negative": (
            _impacts([ENERGY, AVIATION, BANKS],
                     "rupee weakness triggers FII outflows and raises forex-linked costs for banks",
                     MED, IMM) +
            _impacts([PAINTS, CHEMICALS, CONSUMER],
                     "paint and specialty chemical companies source key raw materials (TiO2, solvents, "
                     "pigments) priced in USD; a weaker rupee directly inflates import costs and "
                     "compresses gross margins without a corresponding pricing offset in the near term",
                     HIGH, IMM)
        ),
    },
    "currency_appreciation": {
        "label":    "Currency appreciation (rupee strengthens)",
        "category": "macro",
        "positive": (
            _impacts([ENERGY, AVIATION],
                     "a stronger rupee makes imports cheaper, reducing fuel and input costs",
                     MED, IMM) +
            _impacts([PAINTS, CHEMICALS, CONSUMER],
                     "rupee appreciation lowers the landed cost of USD-priced raw material imports, "
                     "directly improving gross margins for import-dependent manufacturers",
                     MED, IMM)
        ),
        "negative": _impacts([IT, PHARMA],
                             "a stronger rupee reduces rupee value of export earnings",
                             HIGH, IMM),
    },
    "commodity_price_rise": {
        "label":    "Commodity price rise (metals / industrial)",
        "category": "macro",
        "positive": _impacts([METALS, ENERGY, COMMODITIES],
                             "higher commodity prices directly boost producer revenues and realisations",
                             HIGH, IMM),
        "negative": (
            _impacts([AUTOS, CEMENT, CAPITAL_GOODS],
                     "steel, aluminium and copper are key manufacturing inputs; higher prices compress operating margins",
                     HIGH, IMM) +
            _impacts([FMCG, PAINTS, CONSUMER],
                     "commodity-linked packaging and raw material costs rise, squeezing gross margins",
                     MED, IMM)
        ),
    },
    "commodity_price_fall": {
        "label":    "Commodity price fall (metals / industrial)",
        "category": "macro",
        "positive": (
            _impacts([AUTOS, CEMENT, CAPITAL_GOODS],
                     "lower steel, aluminium and copper costs reduce input expenses and expand margins",
                     HIGH, MED_TERM) +
            _impacts([FMCG, PAINTS, CONSUMER],
                     "commodity-linked packaging and raw material costs fall, improving gross profitability",
                     MED, MED_TERM) +
            _impacts([BANKS],
                     "lower commodity prices ease cash-flow stress for industrial borrowers, reducing NPA risk",
                     LOW, MED_TERM)
        ),
        "negative": _impacts([METALS, ENERGY, COMMODITIES, CHEMICALS],
                             "lower prices reduce revenue and realisations for commodity producers",
                             HIGH, IMM),
    },

    # ── Macro: Crude Oil (specific — separate from industrial commodity moves) ──
    "crude_oil_rise": {
        "label":    "Crude oil / oil price rise",
        "category": "macro",
        "positive": _impacts([ENERGY, METALS, COMMODITIES],
                             "upstream oil producers see higher per-barrel realisations; energy sector revenues rise directly with crude",
                             HIGH, IMM),
        "negative": (
            _impacts([AVIATION],
                     "aviation turbine fuel (ATF) is a crude derivative and constitutes 30-40% of airline operating costs; "
                     "each $10/bbl crude rise materially inflates fuel bills",
                     HIGH, IMM) +
            _impacts([PAINTS, CONSUMER],
                     "crude is the primary feedstock for TiO2, solvents, pigments and polymers; "
                     "oil price rises directly inflate raw material costs and compress gross margins",
                     HIGH, IMM) +
            _impacts([CHEMICALS],
                     "specialty chemical manufacturers use crude-derived feedstocks (benzene, toluene, ethylene); "
                     "higher crude directly raises input costs and compresses margins",
                     HIGH, IMM) +
            _impacts([FMCG],
                     "packaging materials (plastics, polymers) are crude-linked; "
                     "oil price rises increase input costs and pressure FMCG margins",
                     MED, IMM) +
            _impacts([OMC],
                     "when crude rises faster than regulated retail fuel prices, OMC refining margins compress "
                     "and inventory losses hit near-term earnings",
                     MED, IMM) +
            _impacts([LOGISTICS],
                     "diesel constitutes 25-35% of logistics operating costs; crude price rises inflate fuel expense "
                     "without immediate freight rate pass-through",
                     HIGH, IMM) +
            _impacts([AUTOS],
                     "higher crude raises polymer and rubber input costs; also dampens fuel-cost-sensitive vehicle demand",
                     MED, MED_TERM)
        ),
    },
    "crude_oil_fall": {
        "label":    "Crude oil / oil price fall",
        "category": "macro",
        "positive": (
            _impacts([AVIATION],
                     "ATF cost reduction is the single largest margin lever for airlines; "
                     "lower crude directly and immediately improves operating profitability",
                     HIGH, IMM) +
            _impacts([PAINTS, CONSUMER],
                     "lower crude reduces the cost of TiO2, solvents, pigments and polymer inputs, "
                     "expanding gross margins for paint manufacturers",
                     HIGH, MED_TERM) +
            _impacts([CHEMICALS],
                     "lower crude feedstock costs improve margins across specialty chemical manufacturers",
                     HIGH, MED_TERM) +
            _impacts([FMCG],
                     "lower packaging and polymer raw material costs improve FMCG profitability",
                     MED, MED_TERM) +
            _impacts([OMC],
                     "lower crude improves refining margins; inventory gains and potential volume growth support earnings",
                     MED, IMM) +
            _impacts([LOGISTICS],
                     "lower diesel costs reduce the largest operating expense, improving fleet operator profitability",
                     HIGH, MED_TERM) +
            _impacts([BANKS],
                     "lower crude eases inflation and NPA risk from oil-exposed borrowers, supporting credit quality",
                     LOW, MED_TERM)
        ),
        "negative": _impacts([ENERGY, METALS, COMMODITIES],
                             "upstream producers see lower per-barrel realisations; energy sector revenues decline directly",
                             HIGH, IMM),
    },

    # ── Macro: Government & Geopolitics ──────────────────────────────────────
    "govt_spending_increase": {
        "label":    "Government spending increase",
        "category": "macro",
        "positive": _impacts([INFRA, CEMENT, DEFENSE, CAPITAL_GOODS], "government orders create direct revenue",        HIGH, MED_TERM),
        "negative": _impacts(["fiscal_sensitive"],                     "heavy spending can push up bond yields",         LOW,  STRUCT),
    },
    "geopolitical_conflict": {
        "label":    "Geopolitical conflict",
        "category": "macro",
        "positive": _impacts([DEFENSE, ENERGY],          "conflict raises demand for defense and energy",              HIGH, IMM),
        "negative": _impacts([AVIATION, CONSUMER, FMCG], "supply chain disruption and higher fuel costs hurt margins", HIGH, IMM),
    },
    "trade_restrictions": {
        "label":    "Trade restrictions / tariffs",
        "category": "macro",
        "positive": _impacts([CAPITAL_GOODS, "domestic_manufacturers"], "import barriers protect domestic players",   MED,  MED_TERM),
        "negative": _impacts([IT, PHARMA],                               "reduced access to export markets hurts revenues", HIGH, MED_TERM),
    },
    "natural_disaster": {
        "label":    "Natural disasters",
        "category": "macro",
        "positive": _impacts([CEMENT, INFRA, CAPITAL_GOODS], "rebuilding drives demand for construction materials", MED,  MED_TERM),
        "negative": _impacts(["affected_region"],             "asset damage and business disruption reduce revenues",  HIGH, IMM),
    },
    "pandemic_crisis": {
        "label":    "Pandemic / global crisis",
        "category": "macro",
        "positive": _impacts([PHARMA, IT],                     "crisis accelerates demand for healthcare and digital services", HIGH, MED_TERM),
        "negative": _impacts([AVIATION, CONSUMER, AUTOS, FMCG], "crisis collapses travel, retail, and discretionary spending",  HIGH, IMM),
    },

    # ── Corporate: Capital Allocation ─────────────────────────────────────────
    "dividend_increase": {
        "label":    "Dividend increase",
        "category": "corporate",
        "positive": _impacts(["income_sectors"], "higher dividends attract income-focused investors",  LOW, IMM),
        "negative": [],
    },
    "dividend_cut": {
        "label":    "Dividend cut",
        "category": "corporate",
        "positive": [],
        "negative": _impacts(["company"], "dividend cut signals financial stress to the market",       MED, IMM),
    },
    "share_buyback": {
        "label":    "Share buyback",
        "category": "corporate",
        "positive": _impacts(["company"], "fewer shares outstanding means more earnings per share",    MED, IMM),
        "negative": [],
    },
    "equity_issuance": {
        "label":    "Equity issuance / dilution",
        "category": "corporate",
        "positive": [],
        "negative": _impacts(["company"], "new shares dilute each existing shareholder's stake",       MED, IMM),
    },
    "credit_upgrade": {
        "label":    "Credit rating upgrade",
        "category": "corporate",
        "positive": _impacts(["company"], "better rating means cheaper borrowing costs",               MED, MED_TERM),
        "negative": [],
    },
    "credit_downgrade": {
        "label":    "Credit rating downgrade",
        "category": "corporate",
        "positive": [],
        "negative": _impacts(["company"], "downgrade raises borrowing costs and investor risk perception", HIGH, IMM),
    },

    # ── Market Structure Events ────────────────────────────────────────────────
    "analyst_upgrade": {
        "label":    "Analyst upgrade",
        "category": "market",
        "positive": _impacts(["target_sector"], "revised target prices attract institutional buying",  MED, IMM),
        "negative": [],
    },
    "analyst_downgrade": {
        "label":    "Analyst downgrade",
        "category": "market",
        "positive": [],
        "negative": _impacts(["target_sector"], "lower target prices trigger institutional selling",   MED, IMM),
    },
    "industry_disruption": {
        "label":    "Industry disruption (new tech)",
        "category": "market",
        "positive": _impacts(["new_tech_players"], "new technology creates superior growth opportunities", HIGH, STRUCT),
        "negative": _impacts(["legacy_players"],   "existing players face obsolescence of their business model", HIGH, STRUCT),
    },
    "competitor_entry": {
        "label":    "New competitor entry",
        "category": "market",
        "positive": _impacts(["consumers"],   "more competition drives prices down for buyers",         LOW,  MED_TERM),
        "negative": _impacts(["incumbents"],  "new rival takes market share and pressures pricing",     HIGH, MED_TERM),
    },
    "competitor_exit": {
        "label":    "Competitor exit",
        "category": "market",
        "positive": _impacts(["remaining_players"], "fewer rivals allow remaining players to raise prices", HIGH, MED_TERM),
        "negative": [],
    },
    "supply_chain_disruption": {
        "label":    "Supply chain disruption",
        "category": "macro",
        "positive": _impacts(["local_substitutes"],  "disruption redirects orders to local alternatives", MED,  IMM),
        "negative": _impacts(["dependent_sectors"],  "supply breaks halt production and hurt revenues",   HIGH, IMM),
    },
    "demand_surge": {
        "label":    "Demand surge (sector-specific)",
        "category": "macro",
        "positive": _impacts(["sector"], "sudden demand spike drives volumes and revenues higher",      HIGH, IMM),
        "negative": [],
    },
    "demand_collapse": {
        "label":    "Demand collapse",
        "category": "macro",
        "positive": _impacts([FMCG, UTILITIES, PHARMA], "stable, everyday demand holds up even in downturns", MED,  MED_TERM),
        "negative": _impacts([AUTOS, METALS, CAPITAL_GOODS], "discretionary and industrial demand falls sharply", HIGH, IMM),
    },
    "index_inclusion": {
        "label":    "Index inclusion",
        "category": "market",
        "positive": _impacts(["included_stock"], "passive index funds are forced to buy the stock",     HIGH, IMM),
        "negative": [],
    },
    "index_exclusion": {
        "label":    "Index exclusion",
        "category": "market",
        "positive": [],
        "negative": _impacts(["excluded_stock"], "passive funds are forced to sell the stock",          HIGH, IMM),
    },
    "institutional_buying": {
        "label":    "Large institutional buying (FII / DII net inflow)",
        "category": "market",
        "positive": _impacts(["broad_market"], "heavy institutional inflows lift valuations across all sectors", HIGH, IMM),
        "negative": [],
    },
    "institutional_selling": {
        "label":    "Large institutional selling (FII / DII net outflow)",
        "category": "market",
        "positive": [],
        "negative": _impacts(["broad_market"], "sustained FII/DII outflows create broad selling pressure on all stocks", HIGH, IMM),
    },
    "margin_tightening": {
        "label":    "Margin tightening (risk-off / deleveraging)",
        "category": "market",
        "positive": _impacts([FMCG, UTILITIES, PHARMA], "investors move to stable, low-risk businesses",         MED, IMM),
        "negative": _impacts([SMALL_CAPS, AUTOS, METALS, BANKS, NBFCS],
                             "leveraged positions are force-sold; banks and NBFCs face pressure as "
                             "leveraged borrowers unwind positions and FII risk-off selling hits financials",
                             HIGH, IMM),
    },
    "short_squeeze": {
        "label":    "Short squeeze",
        "category": "market",
        "positive": _impacts(["shorted_stocks"], "short sellers forced to buy back, amplifying price rise", HIGH, IMM),
        "negative": [],
    },
    "technical_breakout": {
        "label":    "Technical breakout / high volume move",
        "category": "market",
        "positive": _impacts(["momentum_sectors"], "price momentum attracts more buyers, reinforcing the move", MED, IMM),
        "negative": [],
    },
    "liquidity_crunch": {
        "label":    "Liquidity crunch",
        "category": "macro",
        "positive": [],
        "negative": _impacts(["risk_assets", SMALL_CAPS, NBFCS], "cash shortage forces investors to sell holdings", HIGH, IMM),
    },
    "social_media_frenzy": {
        "label":    "Social media / retail frenzy",
        "category": "market",
        "positive": _impacts([SMALL_CAPS, "speculative"], "retail buying frenzy drives a speculative price spike", HIGH, IMM),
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
        "cascade_label": "High inflation usually forces the central bank to raise rates, which tightens liquidity.",
    },
    "inflation_fall": {
        "triggers":      ["interest_rate_cut", "monetary_easing"],
        "cascade_label": "Falling inflation gives the central bank room to cut rates and add liquidity.",
    },
    "interest_rate_hike": {
        "triggers":      ["monetary_tightening"],
        "cascade_label": "Rate hikes reduce money supply and push government bond yields higher.",
    },
    "interest_rate_cut": {
        "triggers":      ["monetary_easing"],
        "cascade_label": "Rate cuts expand available credit and improve liquidity across the system.",
    },
    "gdp_growth_beat": {
        "triggers":      ["unemployment_fall", "inflation_rise"],
        "cascade_label": "Strong growth typically creates more jobs, which can push wages and inflation higher.",
    },
    "gdp_slowdown": {
        "triggers":      ["unemployment_rise", "inflation_fall"],
        "cascade_label": "A slowing economy tends to raise unemployment and ease price pressures.",
    },
    "currency_depreciation": {
        "triggers":      ["inflation_rise"],
        "cascade_label": "A weaker rupee makes imports pricier, which feeds into higher domestic inflation.",
    },
    "currency_appreciation": {
        "triggers":      ["inflation_fall"],
        "cascade_label": "A stronger rupee lowers the cost of imports, easing inflation.",
    },
    "commodity_price_rise": {
        "triggers":      ["inflation_rise", "currency_depreciation"],
        "cascade_label": "Rising commodity prices push consumer prices higher and put pressure on the rupee.",
    },
    "commodity_price_fall": {
        "triggers":      ["inflation_fall"],
        "cascade_label": "Cheaper commodities ease inflation and may create room for interest rate cuts.",
    },
    "geopolitical_conflict": {
        "triggers":      ["commodity_price_rise", "liquidity_crunch", "institutional_selling"],
        "cascade_label": "Conflicts typically drive oil prices up and trigger foreign investor selling from emerging markets.",
    },
    "govt_spending_increase": {
        "triggers":      ["inflation_rise"],
        "cascade_label": "Heavy government spending can push up bond yields and add to inflation over time.",
    },
    "trade_restrictions": {
        "triggers":      ["currency_depreciation"],
        "cascade_label": "Trade barriers can reduce export receipts and put downward pressure on the rupee.",
    },
    "monetary_easing": {
        "triggers":      ["institutional_buying"],
        "cascade_label": "When liquidity improves, institutional investors tend to increase their equity positions.",
    },
    "monetary_tightening": {
        "triggers":      ["institutional_selling", "margin_tightening"],
        "cascade_label": "Tighter liquidity forces investors to reduce leveraged positions, often leading to broad selling.",
    },
    "supply_chain_disruption": {
        "triggers":      ["inflation_rise", "commodity_price_rise"],
        "cascade_label": "Supply chain breaks raise input costs for manufacturers and add to overall price inflation.",
    },
    "pandemic_crisis": {
        "triggers":      ["gdp_slowdown", "institutional_selling", "monetary_easing"],
        "cascade_label": "A major crisis typically triggers a GDP shock followed by central bank stimulus to soften the blow.",
    },
    "unemployment_falls": {
        "triggers":      ["inflation_rise"],
        "cascade_label": "A tight job market pushes up wages, which feeds into higher prices across the economy.",
    },
    "credit_expansion": {
        "triggers":      ["institutional_buying", "inflation_rise"],
        "cascade_label": "A credit boom inflates asset prices and may eventually lead to overheating.",
    },
    "credit_contraction": {
        "triggers":      ["liquidity_crunch", "institutional_selling"],
        "cascade_label": "A credit squeeze reduces market liquidity and often triggers selling as investors cut risk.",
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
        "positive_factors": ["crude_oil_fall", "commodity_price_fall", "currency_appreciation",
                             "inflation_fall", "gdp_growth_beat"],
        "negative_factors": ["crude_oil_rise", "commodity_price_rise", "currency_depreciation",
                             "inflation_rise", "competitor_entry"],
        "character":        "Input cost (TiO2, crude derivatives, solvents) + housing demand driven; "
                            "highly sensitive to crude oil and currency",
        "defensive":        False,
    },
    OMC: {
        "label":            "Oil Marketing Companies",
        "positive_factors": ["crude_oil_fall", "commodity_price_fall", "currency_appreciation",
                             "gdp_growth_beat"],
        "negative_factors": ["crude_oil_rise", "commodity_price_rise", "currency_depreciation",
                             "geopolitical_conflict"],
        "character":        "Refining margin and crude-to-product spread driven; "
                            "regulated retail pricing creates policy risk on crude rises",
        "defensive":        False,
    },
    LOGISTICS: {
        "label":            "Logistics",
        "positive_factors": ["gdp_growth_beat", "crude_oil_fall", "commodity_price_fall",
                             "govt_spending_increase"],
        "negative_factors": ["crude_oil_rise", "commodity_price_rise", "currency_depreciation",
                             "interest_rate_hike"],
        "character":        "Fuel cost (diesel ~25-35% of opex) and freight volume driven; "
                            "GDP growth and infrastructure spend sensitive",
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
    "PRIVATE SECTOR BANK":        BANKS,
    "PUBLIC SECTOR BANK":         BANKS,
    "PUBLIC BANK":                BANKS,
    "BANK - PRIVATE":             BANKS,
    "BANK - PUBLIC":              BANKS,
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
    "PETROLEUM PRODUCTS":           OMC,
    "REFINERIES":                   OMC,
    "REFINERIES & MARKETING":       OMC,
    "REFINERIES AND MARKETING":     OMC,
    "OIL MARKETING":                OMC,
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
    # Logistics
    "LOGISTICS":                  LOGISTICS,
    "COURIER":                    LOGISTICS,
    "FREIGHT":                    LOGISTICS,
    "CARGO":                      LOGISTICS,
    "TRANSPORTATION":             LOGISTICS,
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

    Lookup order:
      1. Exact sector match
      2. "broad_market" entry in the event (affects all sectors)
      3. Neutral — this sector is not directly affected by this event

    When sector_key is "broad_market" (unrecognised stock), only exact
    "broad_market" entries in the event fire — we never spill bank/energy
    reasoning onto an unrelated stock.
    """
    event = EVENTS.get(event_id)
    if not event:
        return {"direction": "neutral", "reason": "", "magnitude": LOW, "timeframe": MED_TERM}

    # 1. Exact sector key match
    for impact in event.get("positive", []):
        if impact["sector"] == sector_key:
            return {"direction": "positive", **{k: v for k, v in impact.items() if k != "sector"}}
    for impact in event.get("negative", []):
        if impact["sector"] == sector_key:
            return {"direction": "negative", **{k: v for k, v in impact.items() if k != "sector"}}

    # 2. "broad_market" entry — applies to all sectors, but NOT when the caller
    #    itself is broad_market (we never spill bank/energy reasoning onto an
    #    unrelated stock).
    if sector_key != "broad_market":
        for impact in event.get("positive", []):
            if impact["sector"] == "broad_market":
                return {"direction": "positive", **{k: v for k, v in impact.items() if k != "sector"}}
        for impact in event.get("negative", []):
            if impact["sector"] == "broad_market":
                return {"direction": "negative", **{k: v for k, v in impact.items() if k != "sector"}}

    # 3. Not affected — return neutral
    return {"direction": "neutral", "reason": "", "magnitude": LOW, "timeframe": MED_TERM}
