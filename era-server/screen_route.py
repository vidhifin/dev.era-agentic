"""
ERA Natural Language Screener  —  /api/screen
Translates a plain-English query into DuckDB SQL via Claude Haiku 4.5,
executes it against india_market.duckdb, and returns JSON results.

Token budget: system ~700 tok · user ~30 tok · output ≤400 tok.
"""

import json
import os
import re
import time

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from db_connection import get_db

router = APIRouter()


# ── Category → NSE symbol lists (pre-baked, no web search needed) ────────────
# These are used to resolve sub-categories that can't be expressed by sector alone
# (e.g. PSU banks vs private banks both have sector='Banks').
_PSU_BANKS = [
    "SBIN", "BANKBARODA", "BANKINDIA", "CANBK", "PNB", "UNIONBANK",
    "IOB", "MAHABANK", "CENTRALBK", "UCO", "INDIANB", "J&KBANK",
]
_PRIVATE_BANKS = [
    "HDFCBANK", "ICICIBANK", "KOTAKBANK", "AXISBANK", "INDUSINDBK",
    "BANDHANBNK", "FEDERALBNK", "IDFCFIRSTB", "YESBANK", "RBLBANK",
    "CUB", "DCBBANK", "KARNATAKA", "AUBANK", "CAPITALSFB", "CSBBANK",
]
_SMALL_FINANCE_BANKS = [
    "AUBANK", "CAPITALSFB", "UJJIVANSFB", "SURYODAY", "EQUITASBNK",
    "FINOPB", "JANA",
]
_MICROFINANCE = [
    "CREDITACC", "SPANDANA", "MUTHOOTMF", "ARMAN", "FUSION", "ASIRVAD",
]
_NIFTY_50 = [
    "RELIANCE", "TCS", "HDFCBANK", "BHARTIARTL", "ICICIBANK", "INFY",
    "SBIN", "LT", "HINDUNILVR", "ITC", "KOTAKBANK", "BAJFINANCE",
    "HCLTECH", "AXISBANK", "WIPRO", "MARUTI", "SUNPHARMA", "NTPC",
    "ONGC", "BAJAJFINSV", "POWERGRID", "TATAMOTORS", "ULTRACEMCO",
    "ADANIENT", "TITAN", "M&M", "ASIANPAINT", "JSWSTEEL", "TATASTEEL",
    "TECHM", "NESTLEIND", "GRASIM", "COALINDIA", "DRREDDY", "SHRIRAMFIN",
    "INDUSINDBK", "TATACONSUM", "BRITANNIA", "EICHERMOT", "CIPLA",
    "BPCL", "APOLLOHOSP", "HINDALCO", "DIVISLAB", "ADANIPORTS",
    "SBILIFE", "HEROMOTOCO", "HDFCLIFE", "BAJAJ-AUTO", "BEL",
]
_NIFTY_IT = [
    "TCS", "INFY", "HCLTECH", "WIPRO", "TECHM", "LTIMINDTREE",
    "MPHASIS", "PERSISTENT", "COFORGE", "OFSS",
]
_NIFTY_PHARMA = [
    "SUNPHARMA", "CIPLA", "DRREDDY", "DIVISLAB", "AUROPHARMA",
    "ALKEM", "TORNTPHARM", "ZYDUSLIFE", "ABBOTINDIA", "GLAXO",
]
_NIFTY_BANK = [
    "HDFCBANK", "ICICIBANK", "KOTAKBANK", "AXISBANK", "SBIN",
    "INDUSINDBK", "BANDHANBNK", "PNB", "BANKBARODA", "FEDERALBNK", "AUBANK",
]
_NIFTY_FMCG = [
    "HINDUNILVR", "ITC", "NESTLEIND", "BRITANNIA", "TATACONSUM",
    "DABUR", "MARICO", "GODREJCP", "EMAMILTD", "COLPAL",
]
_NIFTY_AUTO = [
    "MARUTI", "M&M", "TATAMOTORS", "BAJAJ-AUTO", "HEROMOTOCO",
    "EICHERMOT", "TVSMOTO", "ASHOKLEY", "BALKRISIND", "TIINDIA",
]

# ── Thematic / cross-sector baskets ───────────────────────────────────────────
# These themes (solar, data centre, EV, defence …) are NOT expressible by the
# coarse `sector`/`industry` columns in india_market.duckdb — the companies are
# spread across many sectors and no theme keyword exists in the classification.
# Each basket below is a hand-curated, sector-sanity-checked list of NSE symbols
# verified to exist in the companies universe. The category pre-step injects the
# matching list as `symbol IN (...)`, which Haiku then layers metric filters on.
_SOLAR = [
    "WAAREEENER", "PREMIERENE", "WEBELSOLAR", "SWSOLAR", "GENSOL",
    "KPIGREEN", "ACMESOLAR", "WAAREERTL", "SOLEX", "UTLSOLAR",
]
_WIND = ["SUZLON", "INOXWIND", "GREENPOWER", "INOXGREEN"]
_RENEWABLES = [
    "ADANIGREEN", "TATAPOWER", "JSWENERGY", "NTPCGREEN", "SUZLON",
    "INOXWIND", "KPIGREEN", "GREENPOWER", "WAAREEENER", "PREMIERENE",
    "ACMESOLAR", "SJVN", "NHPC", "NLCINDIA",
]
_GREEN_HYDROGEN = ["NTPC", "ADANIENT", "RELIANCE", "JSWENERGY", "LINDEINDIA", "OIL"]
_DATA_CENTER = ["ANANTRAJ", "NETWEB", "RAILTEL", "TATACOMM", "BHARTIARTL", "LT"]
_SEMICONDUCTORS = ["KAYNES", "CGPOWER", "DIXON", "MOSCHIP", "TATAELXSI"]
_EV = [
    "OLAELEC", "OLECTRA", "TATAMOTORS", "M&M", "TVSMOTOR", "EXIDEIND",
    "ARE&M", "GREAVESCOT", "JBMA", "SERVOTECH", "HBLENGINE",
]
_DEFENCE = [
    "HAL", "BEL", "BDL", "MAZDOCK", "COCHINSHIP", "GRSE", "BEML",
    "MIDHANI", "DATAPATTNS", "PARAS", "ZENTEC", "SOLARINDS", "MTARTECH",
    "ASTRAMICRO", "IDEAFORGE", "DCXINDIA", "UNIMECH", "AZAD",
]
_DRONES = ["IDEAFORGE", "ZENTEC", "PARAS", "DCXINDIA"]
_RAILWAYS = [
    "IRCTC", "IRFC", "RVNL", "IRCON", "RAILTEL", "TITAGARH", "TEXRAIL",
    "JWL", "CONCOR", "RITES", "BEML", "KERNEX", "HBLENGINE",
]
_SHIPBUILDING = ["MAZDOCK", "COCHINSHIP", "GRSE", "GESHIP", "SCI"]
_FINTECH = [
    "PAYTM", "POLICYBZR", "ANGELONE", "BSE", "CDSL", "CAMS",
    "KFINTECH", "MOTILALOFS", "NUVAMA", "360ONE",
]
_CAPITAL_MARKETS = [
    "ANGELONE", "BSE", "MCX", "CDSL", "CAMS", "KFINTECH", "IEX",
    "NUVAMA", "MOTILALOFS", "360ONE", "ANANDRATHI", "GEOJITFSL",
]
_HOSPITALS = [
    "APOLLOHOSP", "FORTIS", "MAXHEALTH", "NH", "MEDANTA", "KIMS",
    "ASTERDM", "RAINBOW", "JLHL", "YATHARTH", "KRSNAA",
]
_DIAGNOSTICS = ["LALPATHLAB", "METROPOLIS", "THYROCARE", "VIJAYA", "KRSNAA"]
_HOTELS = [
    "INDHOTEL", "EIHOTEL", "CHALET", "LEMONTREE", "MHRIL", "ORIENTHOT",
    "ITCHOTELS", "JUNIPER", "TAJGVK", "ROHLTD", "SAMHI",
]
_SUGAR = [
    "BALRAMCHIN", "TRIVENI", "DALMIASUG", "DHAMPURSUG", "BAJAJHIND",
    "RENUKA", "DCMSHRIRAM", "EIDPARRY", "AVADHSUGAR", "DWARKESH",
]
_PAINTS = ["ASIANPAINT", "BERGEPAINT", "KANSAINER", "INDIGOPNTS", "SHALPAINTS"]
_TYRES = ["MRF", "APOLLOTYRE", "CEATLTD", "JKTYRE", "BALKRISIND", "TVSSRICHAK", "GOODYEAR"]
_QUICK_COMMERCE = ["ETERNAL", "SWIGGY", "DMART"]

# Keyword patterns → (label, symbol list) for category pre-step
_CATEGORY_MAP = [
    (r"\bpsu\s+bank|public\s+sector\s+bank|government\s+bank|nationalis",       "PSU Banks",          _PSU_BANKS),
    (r"\bprivate\s+bank|private\s+sector\s+bank",                               "Private Banks",      _PRIVATE_BANKS),
    (r"\bsmall\s+finance\s+bank|\bsfb\b",                                       "Small Finance Banks", _SMALL_FINANCE_BANKS),
    (r"\bmicrofinance|\bmicro\s+finance|\bmfi\b",                               "Microfinance",       _MICROFINANCE),
    (r"\bnifty\s*50\b|\bnifty\s+index\b|\bnifty\s+fifty\b",                    "Nifty 50",           _NIFTY_50),
    (r"\bnifty\s*it\b|\bnifty\s+information\s+tech|\bit\s+index\b",            "Nifty IT",           _NIFTY_IT),
    (r"\bnifty\s*pharma\b|\bpharma\s+index\b",                                 "Nifty Pharma",       _NIFTY_PHARMA),
    (r"\bnifty\s*bank\b|\bbank\s*nifty\b|\bbanknifty\b",                       "Nifty Bank",         _NIFTY_BANK),
    (r"\bnifty\s*fmcg\b|\bfmcg\s+index\b",                                     "Nifty FMCG",         _NIFTY_FMCG),
    (r"\bnifty\s*auto\b|\bauto\s+index\b",                                      "Nifty Auto",         _NIFTY_AUTO),

    # ── Thematic baskets (checked after the bank/index patterns above) ───────
    # Order: more specific themes first so they win over broader ones.
    (r"\bgreen\s+hydrogen|\bhydrogen\b",                                        "Green Hydrogen",     _GREEN_HYDROGEN),
    (r"\bsolar\b|\bphotovolta|\brooftop\s+solar",                               "Solar",              _SOLAR),
    (r"\bwind\s+energy|\bwind\s+power|\bwind\s+turbine|\bwindmill|\bwind\s+farm","Wind",               _WIND),
    (r"\brenewable|\bclean\s+energy|\bgreen\s+energy",                          "Renewables",         _RENEWABLES),
    (r"\bdata\s*cent(?:er|re)|\bdatacenter|\bhyperscal",                        "Data Center",        _DATA_CENTER),
    (r"\bsemiconductor|\bsemi-?conductor|\bsemicon\b|\bfab\s+plant|\bchip\s+(?:maker|fab|manufactur)", "Semiconductors", _SEMICONDUCTORS),
    (r"\belectric\s+vehicle|\belectric\s+two.?wheeler|\be-?mobility|\bev\b(?!\s*(?:[/-]\s*|to\s+)?(?:ebitda|sales|revenue|ebit))", "EV", _EV),
    (r"\bdrone|\buav\b|\bunmanned\s+aerial",                                    "Drones",             _DRONES),
    (r"\bdefen[cs]e|\bmilitary\b|\bwarship|\bammunition|\bmissile",             "Defence",            _DEFENCE),
    (r"\brailway|\brailroad|\bvande\s+bharat|\brail\s+(?:stock|compan|sector|space|player|coach|wagon)|\brailways\b", "Railways", _RAILWAYS),
    (r"\bship\s*build|\bshipyard|\bnaval\s+ship",                               "Shipbuilding",       _SHIPBUILDING),
    (r"\bfintech|\bfin-?tech|\bdigital\s+payment|\bpayment\s+(?:compan|gateway|app)", "Fintech",      _FINTECH),
    (r"\bcapital\s+market|\bbroker(?:age)?\b|\bstock\s+exchange|\bdepositor(?:y|ies)|\basset\s+manage|\bamc\b|\bwealth\s+manage", "Capital Markets", _CAPITAL_MARKETS),
    (r"\bhospital|\bhealthcare\s+provider",                                     "Hospitals",          _HOSPITALS),
    (r"\bdiagnostic|\bpathology|\bpath\s?lab",                                  "Diagnostics",        _DIAGNOSTICS),
    (r"\bhotel|\bhospitality\b|\bresort\b",                                     "Hotels",             _HOTELS),
    (r"\bsugar\b|\bethanol\b",                                                  "Sugar & Ethanol",    _SUGAR),
    (r"\bpaint\b|\bpaints\b|\bcoatings\b",                                      "Paints",             _PAINTS),
    (r"\btyre|\btire\b",                                                        "Tyres",              _TYRES),
    (r"\bquick\s+commerce|\bq-?commerce|\binstant\s+(?:delivery|grocer)",       "Quick Commerce",     _QUICK_COMMERCE),
]


def _detect_category(query: str) -> tuple[str, list[str]] | tuple[None, None]:
    """Return (label, symbols) if query mentions a known sub-category, else (None, None)."""
    q = query.lower()
    for pattern, label, symbols in _CATEGORY_MAP:
        if re.search(pattern, q):
            return label, symbols
    return None, None


def _syms_clause(symbols: list[str]) -> str:
    return "symbol IN ('" + "','".join(symbols) + "')"


# ── Screener CTE ──────────────────────────────────────────────────────────────
# Pre-joins all tables and pre-computes every ratio Haiku might filter on.
# Historical return columns (return_1y/3y/5y/10y_pct) enable multibagger queries.
# Haiku only needs to emit a WHERE clause — no subqueries needed.
_CTE = """
WITH prices_latest AS (
    SELECT p.symbol, p.close AS current_price
    FROM prices p
    INNER JOIN (
        SELECT symbol, MAX(date) AS max_date FROM prices GROUP BY symbol
    ) lp ON p.symbol = lp.symbol AND p.date = lp.max_date
),
prices_1y AS (
    SELECT p.symbol, p.close AS price_1y_ago
    FROM prices p
    INNER JOIN (
        SELECT symbol, MAX(date) AS d FROM prices
        WHERE date <= CURRENT_DATE - INTERVAL '365' DAY GROUP BY symbol
    ) t ON p.symbol = t.symbol AND p.date = t.d
),
prices_3y AS (
    SELECT p.symbol, p.close AS price_3y_ago
    FROM prices p
    INNER JOIN (
        SELECT symbol, MAX(date) AS d FROM prices
        WHERE date <= CURRENT_DATE - INTERVAL '1095' DAY GROUP BY symbol
    ) t ON p.symbol = t.symbol AND p.date = t.d
),
prices_5y AS (
    SELECT p.symbol, p.close AS price_5y_ago
    FROM prices p
    INNER JOIN (
        SELECT symbol, MAX(date) AS d FROM prices
        WHERE date <= CURRENT_DATE - INTERVAL '1825' DAY GROUP BY symbol
    ) t ON p.symbol = t.symbol AND p.date = t.d
),
prices_10y AS (
    SELECT p.symbol, p.close AS price_10y_ago
    FROM prices p
    INNER JOIN (
        SELECT symbol, MAX(date) AS d FROM prices
        WHERE date <= CURRENT_DATE - INTERVAL '3650' DAY GROUP BY symbol
    ) t ON p.symbol = t.symbol AND p.date = t.d
),
fin_latest AS (
    SELECT f.*
    FROM financials f
    INNER JOIN (
        SELECT symbol, MAX(year) AS max_year
        FROM financials WHERE quarter = 0 GROUP BY symbol
    ) ly ON f.symbol = ly.symbol AND f.year = ly.max_year
    WHERE f.quarter = 0
),
fin_prev AS (
    SELECT f.*
    FROM financials f
    INNER JOIN (
        SELECT symbol, MAX(year) - 1 AS prev_year
        FROM financials WHERE quarter = 0 GROUP BY symbol
    ) py ON f.symbol = py.symbol AND f.year = py.prev_year
    WHERE f.quarter = 0
),
-- Market-cap rank over the whole financial universe → AMFI-style cap tiers.
-- The `companies` table has NO cap_category column in this DB, so we derive it
-- here: top 100 by market cap = Large Cap, 101–250 = Mid Cap, the rest = Small Cap.
mcap_rank AS (
    SELECT fl.symbol,
           ROW_NUMBER() OVER (
               ORDER BY pl.current_price * fl.shares_outstanding DESC
           ) AS mc_rank
    FROM fin_latest    fl
    JOIN prices_latest pl ON fl.symbol = pl.symbol
    WHERE fl.shares_outstanding > 0 AND pl.current_price > 0
),
eps_hist AS (
    SELECT symbol,
        AVG(eps)     FILTER (WHERE eps > 0 AND year >= 2022) AS eps_3yr_avg,
        AVG(eps)     FILTER (WHERE eps > 0 AND year >= 2020) AS eps_5yr_avg,
        AVG(eps)     FILTER (WHERE eps > 0 AND year >= 2018) AS eps_7yr_avg,
        AVG(revenue) FILTER (WHERE revenue > 0 AND year >= 2020) AS revenue_5yr_avg
    FROM financials WHERE quarter = 0 GROUP BY symbol
),
prices_52w AS (
    SELECT symbol, MAX(high) AS high_52w, MIN(low) AS low_52w
    FROM prices
    WHERE date >= CURRENT_DATE - INTERVAL '365' DAY
    GROUP BY symbol
),
screener AS (
    SELECT
        c.symbol,
        c.company_name,
        COALESCE(c.sector,   'N/A')  AS sector,
        COALESCE(c.industry, 'N/A')  AS industry,
        CASE
            WHEN mr.mc_rank IS NULL THEN NULL
            WHEN mr.mc_rank <= 100  THEN 'Large Cap'
            WHEN mr.mc_rank <= 250  THEN 'Mid Cap'
            ELSE 'Small Cap'
        END                          AS cap_category,
        ROUND(pl.current_price, 2)   AS price,
        fl.eps,
        eh.eps_3yr_avg, eh.eps_5yr_avg, eh.eps_7yr_avg,
        eh.revenue_5yr_avg,
        ROUND(fl.revenue, 0)              AS revenue,
        ROUND(fl.net_profit, 0)           AS net_profit,
        ROUND(fl.ebitda, 0)               AS ebitda,
        ROUND(fl.debt, 0)                 AS debt,
        ROUND(fl.equity, 0)               AS equity,
        ROUND(fl.assets, 0)               AS assets,
        ROUND(fl.cash_equivalents, 0)     AS cash,
        ROUND(fl.operating_cash_flow, 0)  AS ocf,
        ROUND(fl.free_cash_flow, 0)       AS fcf,
        ROUND(fl.capital_expenditure, 0)  AS capex,
        ROUND(fl.book_value_per_share, 2) AS bvps,
        ROUND(fl.shares_outstanding / 1e7, 2)                      AS shares_cr,
        ROUND(pl.current_price * fl.shares_outstanding / 1e7, 0)   AS market_cap_cr,
        ROUND(pl.current_price / NULLIF(fl.eps, 0), 2)             AS pe,
        ROUND(fl.debt / NULLIF(fl.equity, 0), 2)                   AS de_ratio,
        ROUND(pl.current_price / NULLIF(fl.book_value_per_share, 0), 2) AS pb,
        -- Dividend yield % ≈ DPS / price = (payout% × EPS) / price
        ROUND(fl.dividend_payout_pct * fl.eps / NULLIF(pl.current_price, 0), 2) AS dividend_yield,
        ROUND(fl.net_profit  / NULLIF(fl.revenue, 0) * 100, 2)    AS pat_margin,
        ROUND(fl.ebitda      / NULLIF(fl.revenue, 0) * 100, 2)    AS ebitda_margin,
        ROUND(fl.net_profit  / NULLIF(fl.equity, 0)  * 100, 2)    AS roe,
        ROUND((fl.net_profit + COALESCE(fl.depreciation_amortisation, 0))
              / NULLIF(fl.equity + fl.debt, 0) * 100, 2)           AS roce,
        ROUND((fl.operating_cash_flow - COALESCE(fl.capital_expenditure, 0))
              / NULLIF(fl.net_profit, 0) * 100, 2)                 AS fcf_to_pat,
        ROUND((fl.eps        - fp.eps)        / NULLIF(ABS(fp.eps),        0.001) * 100, 1) AS eps_growth,
        ROUND((fl.revenue    - fp.revenue)    / NULLIF(fp.revenue,         0.001) * 100, 1) AS rev_growth,
        ROUND((fl.net_profit - fp.net_profit) / NULLIF(ABS(fp.net_profit), 0.001) * 100, 1) AS pat_growth,
        -- PEG ratio: PE ÷ EPS_growth (NULL when growth <= 0 or PE invalid)
        ROUND(
            (pl.current_price / NULLIF(fl.eps, 0))
            / NULLIF((fl.eps - fp.eps) / NULLIF(ABS(fp.eps), 0.001) * 100, 0),
        2) AS peg_ratio,
        ROUND(p52.high_52w, 2) AS high_52w,
        ROUND(p52.low_52w,  2) AS low_52w,
        ROUND((pl.current_price - p52.high_52w) / NULLIF(p52.high_52w, 0) * 100, 1) AS pct_from_52w_high,
        -- Historical price returns (NULL if stock didn't exist that long ago)
        ROUND((pl.current_price / NULLIF(ph1.price_1y_ago,  0) - 1) * 100, 1) AS return_1y_pct,
        ROUND((pl.current_price / NULLIF(ph3.price_3y_ago,  0) - 1) * 100, 1) AS return_3y_pct,
        ROUND((pl.current_price / NULLIF(ph5.price_5y_ago,  0) - 1) * 100, 1) AS return_5y_pct,
        ROUND((pl.current_price / NULLIF(ph10.price_10y_ago, 0) - 1) * 100, 1) AS return_10y_pct
    FROM companies c
    JOIN  fin_latest   fl   ON c.symbol = fl.symbol
    JOIN  prices_latest pl  ON c.symbol = pl.symbol
    LEFT JOIN mcap_rank   mr   ON c.symbol = mr.symbol
    LEFT JOIN fin_prev    fp   ON c.symbol = fp.symbol
    LEFT JOIN eps_hist    eh   ON c.symbol = eh.symbol
    LEFT JOIN prices_52w  p52  ON c.symbol = p52.symbol
    LEFT JOIN prices_1y   ph1  ON c.symbol = ph1.symbol
    LEFT JOIN prices_3y   ph3  ON c.symbol = ph3.symbol
    LEFT JOIN prices_5y   ph5  ON c.symbol = ph5.symbol
    LEFT JOIN prices_10y  ph10 ON c.symbol = ph10.symbol
    WHERE fl.eps > 0 AND pl.current_price > 0
)
"""

# Valid screener output columns — probed once from the CTE (LIMIT 0) and cached.
_VALID_COLS_CACHE: set = set()


def _valid_cols(conn) -> set:
    global _VALID_COLS_CACHE
    if _VALID_COLS_CACHE:
        return _VALID_COLS_CACHE
    try:
        cur = conn.execute(f"{_CTE}\nSELECT * FROM screener LIMIT 0")
        _VALID_COLS_CACHE = {d[0] for d in cur.description}
    except Exception as e:
        print(f"[screen] valid-cols probe failed: {e}", flush=True)
    return _VALID_COLS_CACHE


# ── Claude Haiku system prompt ────────────────────────────────────────────────
_SYSTEM = """DuckDB SQL generator for an Indian NSE stock screener (~2,000 companies).
Given a NL query return ONLY valid JSON — no markdown:
{"where_clause":"...","order_by":"...","limit":50,"display_cols":["symbol","company_name","sector","price",...],"explanation":"1-2 sentences","theme_query":false}

Rules:
- where_clause: valid SQL using only screener columns. Empty string = no filter.
- order_by: e.g. "roe DESC NULLS LAST". Use NULLS LAST on any nullable column.
- limit: int 1-200, default 50.
- display_cols: always include symbol, company_name, sector, price; add relevant metrics.
- Never use subqueries. Reference only columns listed below.

═══ ABSTRACT THEME → DO NOT GUESS (set theme_query=true) ═══
You can express SECTOR queries (e.g. 'IT', 'pharma', 'banks') and METRIC queries
(PE, ROE, growth, returns, cap size) — run those normally.
But some queries are ABSTRACT THEMES that the database columns CANNOT express —
e.g. "quantum computing companies", "space technology", "3D printing", "AI chip
makers", "drone delivery". The DB has no such tag, so the only way to "answer" is
to hand-pick specific tickers (symbol IN (...)) or guess on company_name ILIKE '%..%'.
DO NOT DO THAT. For an abstract theme that is NOT a plain sector/metric screen:
  → return "where_clause":"", "theme_query":true   (leave display_cols/order_by default).
The server will then ask the user to narrow by sector / market-cap / benchmark, or
fall back to web search. Only set theme_query=true when you would otherwise have to
guess a symbol list or name-keyword match. Normal sector/metric screens: theme_query=false.

═══ CRITICAL RULE: APPLY EVERY FILTER THE USER SPECIFIES ═══
Never drop a user-specified condition. If the user says "ROE above 15%", the where_clause MUST contain roe > 15.
If the user says "PE below 30", the where_clause MUST contain pe < 30. Do not omit any stated threshold.

═══ SANITY GUARDS (always ADD these alongside the user's own filter — never replace it) ═══
pe filter      → keep user's pe threshold AND add: pe > 0 AND pe < 1000
                 Example: "PE below 30" → pe < 30 AND pe > 0 AND pe < 1000
pb filter      → keep user's pb threshold AND add: pb > 0 AND bvps > 0
roe filter     → keep user's roe threshold AND add: roe < 500 AND equity > 0
                 Example: "ROE above 15%" → roe > 15 AND roe < 500 AND equity > 0
                 WRONG: roe > 0 AND roe < 500 (this drops the user's 15% threshold!)
roce filter    → keep user's roce threshold AND add: roce < 500 AND equity + debt > 0
de_ratio       → "low debt" → de_ratio BETWEEN 0 AND X | "debt-free" → de_ratio BETWEEN 0 AND 0.1
eps_growth     → keep user's eps_growth threshold AND add: eps_3yr_avg > 0 (avoids distorted growth from a loss base)
pat_margin     → keep user's pat_margin threshold AND add: revenue > 0
peg_ratio      → use peg_ratio column directly. Add: peg_ratio IS NOT NULL AND eps_growth > 0
                 Example: "PEG below 2" → peg_ratio < 2 AND peg_ratio IS NOT NULL AND eps_growth > 0
return_Xy_pct  → keep user's return threshold AND add: return_Xy_pct IS NOT NULL

═══ RETURN / MULTIBAGGER COLUMNS ═══
return_1y_pct   % price return over last 1 year   (NULL if listed <1 yr ago)
return_3y_pct   % price return over last 3 years  (NULL if listed <3 yrs ago)
return_5y_pct   % price return over last 5 years
return_10y_pct  % price return over last 10 years
Examples:
  "doubled in 5 years"    → return_5y_pct  >= 100  AND return_5y_pct  IS NOT NULL
  "quadrupled in 10 yrs"  → return_10y_pct >= 300  AND return_10y_pct IS NOT NULL
  "10x in 10 years"       → return_10y_pct >= 900  AND return_10y_pct IS NOT NULL
  "best 3-year performers"→ ORDER BY return_3y_pct DESC NULLS LAST

═══ EXACT SECTOR VALUES (case-sensitive, use verbatim) ═══
'Banks'                          ← banks (PSU + private). NOT 'Financial Services'.
'Finance'                        ← NBFCs, housing finance, gold loans, microfinance, fintech
'Insurance'                      ← life & general insurance companies
'Information Technology'         ← IT services, software products, tech outsourcing
'Healthcare'                     ← pharma, hospitals, diagnostics, biotech, CROs
'Fast Moving Consumer Goods'     ← FMCG, consumer staples, packaged food
'Capital Goods'                  ← engineering, industrial machinery, defense equipment
'Automobile and Auto Components' ← cars, 2W, EVs, tyres, auto ancillaries
'Chemicals'                      ← specialty chemicals, agrochemicals, dyes
'Metals & Mining'                ← steel, aluminium, copper, iron ore, mining
'Construction Materials'         ← cement, tiles, pipes, building products
'Realty'                         ← real estate developers, REITs
'Oil, Gas & Consumable Fuels'    ← oil, gas, petroleum, refinery, CGD
'Power'                          ← power generation, transmission, renewables
'Consumer Durables'              ← electronics, appliances, paints, lighting
'Telecommunication'              ← telecom operators, tower companies
'Media, Entertainment & Publication' ← media, OTT, broadcasting, publishing
'Consumer Services'              ← hotels, restaurants, airlines, travel
'Construction'                   ← infra contractors, road builders
'Textiles'                       ← yarn, fabric, garments
'Services'                       ← logistics, business process services
'Forest Materials'               ← paper, packaging, wood products
'Diversified'                    ← conglomerates

═══ KEYWORD → SECTOR MAPPING ═══
pharma / pharmaceutical / drug / biotech / hospital → sector = 'Healthcare'
IT / software / tech company / outsourcing → sector = 'Information Technology'
bank (generic) → sector = 'Banks'
NBFC / housing finance / microfinance / fintech / gold loan → sector = 'Finance'
insurance → sector = 'Insurance'
FMCG / consumer staple / food company → sector = 'Fast Moving Consumer Goods'
auto / automobile / EV / tyre / auto ancillary → sector = 'Automobile and Auto Components'
cement / building material → sector = 'Construction Materials'
oil / gas / refinery / petroleum → sector = 'Oil, Gas & Consumable Fuels'
steel / aluminium / metal / mining → sector = 'Metals & Mining'
media / OTT / broadcasting → sector = 'Media, Entertainment & Publication'
power / electricity / power generation / transmission / utility → sector = 'Power'
  (NOTE: solar / wind / renewable / EV / defence / data-center and other THEMES are
   handled by an injected CATEGORY CONTEXT symbol list — do NOT map a theme to a single
   sector, those companies span many sectors. If a CATEGORY CONTEXT clause is provided,
   use it verbatim and add only the user's metric filters on top.)
real estate / developer / realty → sector = 'Realty'
chemical / agrochem / specialty chem → sector = 'Chemicals'
telecom → sector = 'Telecommunication'
hotel / airline / restaurant / travel → sector = 'Consumer Services'
defence / defense / engineering machinery → sector = 'Capital Goods'

═══ MARKET-CAP SIZE (use the official AMFI cap_category column — NOT market_cap_cr ranges) ═══
cap_category holds the AMFI classification, exactly one of: 'Large Cap', 'Mid Cap', 'Small Cap' (may be NULL if unclassified).
large cap / largecap / large-cap → cap_category = 'Large Cap'
mid cap   / midcap   / mid-cap    → cap_category = 'Mid Cap'
small cap / smallcap / small-cap  → cap_category = 'Small Cap'
ALWAYS use cap_category for cap-size queries. NEVER translate cap size into a market_cap_cr BETWEEN range.
Example: "mid cap FMCG" → sector = 'Fast Moving Consumer Goods' AND cap_category = 'Mid Cap'

═══ PSU vs PRIVATE BANKS (sector='Banks' for both — use symbol IN list) ═══
PSU banks:     symbol IN ('SBIN','BANKBARODA','BANKINDIA','CANBK','PNB','UNIONBANK','IOB','MAHABANK','CENTRALBK','UCO','INDIANB')
Private banks: symbol IN ('HDFCBANK','ICICIBANK','KOTAKBANK','AXISBANK','INDUSINDBK','BANDHANBNK','FEDERALBNK','IDFCFIRSTB','YESBANK','RBLBANK','CUB','DCBBANK','KARNATAKA','AUBANK','CAPITALSFB','CSBBANK')

═══ NIFTY 50 BENCHMARKS ═══
pe≈22  roe≈14  eps_growth≈12  pat_margin≈15  de_ratio≈0.4

═══ COLUMNS REFERENCE (₹ Crores unless noted) ═══
Identity:   symbol, company_name, sector, industry, cap_category ('Large Cap'/'Mid Cap'/'Small Cap', AMFI official)
Price:      price, high_52w, low_52w, pct_from_52w_high
Returns:    return_1y_pct(%), return_3y_pct(%), return_5y_pct(%), return_10y_pct(%)
EPS:        eps, eps_3yr_avg, eps_5yr_avg, eps_7yr_avg
Financials: revenue, net_profit, ebitda, debt, equity, assets, cash, ocf, fcf, capex, bvps, shares_cr, market_cap_cr
Ratios:     pe, de_ratio, pb, dividend_yield(%), pat_margin(%), ebitda_margin(%), roe(%), roce(%), fcf_to_pat(%), peg_ratio
Growth YoY: eps_growth(%), rev_growth(%), pat_growth(%)

═══ EXAMPLE WHERE CLAUSES ═══
"EPS growth >15%, PE <30, ROE >15%, PEG <2":
  eps_growth > 15 AND eps_3yr_avg > 0 AND pe < 30 AND pe > 0 AND roe > 15 AND roe < 500 AND equity > 0 AND peg_ratio < 2 AND peg_ratio IS NOT NULL

"FMCG with ROE >20% and low debt":
  sector = 'Fast Moving Consumer Goods' AND roe > 20 AND roe < 500 AND equity > 0 AND de_ratio BETWEEN 0 AND 1

"IT companies with revenue growth >20% and margin >20%":
  sector = 'Information Technology' AND rev_growth > 20 AND pat_margin > 20 AND revenue > 0"""


# ── Dropdown-filter fallback maps (path 3: no category match + UI filters) ─────
# benchmark dropdown value → pre-baked NSE symbol list (reuse the lists above).
_BENCHMARK_LISTS = {
    "nifty50":      _NIFTY_50,
    "nifty_bank":   _NIFTY_BANK,
    "nifty_it":     _NIFTY_IT,
    "nifty_pharma": _NIFTY_PHARMA,
    "nifty_fmcg":   _NIFTY_FMCG,
    "nifty_auto":   _NIFTY_AUTO,
}
# benchmark dropdown value → AMFI cap_category to query from companies.
_BENCHMARK_CAP = {
    "large_cap": "Large Cap",
    "mid_cap":   "Mid Cap",
    "small_cap": "Small Cap",
}
# style dropdown value → an extra WHERE fragment appended after Haiku's clause.
# Uses ONLY columns present in the screener CTE (pe, pb, roe, roce, eps_growth,
# eps_3yr_avg, dividend_yield, return_1y_pct, equity) and mirrors the same sanity
# guards the Haiku system prompt enforces. An unrecognised style adds nothing.
_STYLE_SQL = {
    "value":    "pe > 0 AND pe < 20 AND pb > 0 AND pb < 3",
    "growth":   "eps_growth > 15 AND eps_3yr_avg > 0",
    "quality":  "roe > 15 AND roe < 500 AND roce > 15 AND equity > 0",
    "dividend": "dividend_yield > 2",
    "momentum": "return_1y_pct > 20 AND return_1y_pct IS NOT NULL",
}


# ── DuckDuckGo web fallback (path 3, after era_docs finds nothing) ────────────
def _resolve_name_to_symbol(name: str, conn) -> str | None:
    """
    Given a company name string, return the matching NSE symbol from the
    companies table using phrase matching. Returns None if no match found.
    Uses the exact same logic as chat_route.py's name resolution.
    """
    try:
        if not name:
            return None
        # Same normalisation + distinctive-2-word-phrase match as chat_route.py.
        msg_norm = re.sub(r"\s+", " ", " " + re.sub(r"[^a-z0-9 ]", " ", name.lower()) + " ")
        _GEN = {"the", "limited", "ltd", "india", "indian", "co", "company",
                "corporation", "corp", "and", "of"}
        name_rows = conn.execute(
            "SELECT symbol, LOWER(company_name) FROM companies LIMIT 6000"
        ).fetchall()
        best_sym, best_len = "", 0
        if name_rows:
            for sym, cname in name_rows:
                toks = [t for t in re.sub(r"[^a-z0-9 ]", " ", cname or "").split()
                        if t and t not in _GEN]
                if not toks:
                    continue
                phrase = " ".join(toks[:2])          # distinctive 2-word brand phrase
                if len(phrase) < 5:                  # too short/ambiguous → skip
                    continue
                if f" {phrase} " in msg_norm and len(phrase) > best_len:
                    best_sym, best_len = sym, len(phrase)
        return best_sym or None
    except Exception as e:
        print(f"[screen] name→symbol resolve error ({name}): {e}", flush=True)
        return None


def _duckduckgo_search(query: str) -> str:
    """Web-search the query and return concatenated title+snippet text.

    Runs two passes — one to surface the listed companies in the theme, and one
    aimed at what those companies are actually DOING in it — so the extractor has
    enough company-specific material to write a concrete per-ticker line (not just
    a generic summary). Deduped. Returns "" on any error — never raises."""
    try:
        # `duckduckgo_search` was renamed to `ddgs` and the old package now returns
        # nothing — prefer the new one, fall back to the old name if it's all that's
        # installed. Same DDGS API on both.
        try:
            from ddgs import DDGS
        except ImportError:
            from duckduckgo_search import DDGS
        searches = [
            f"{query} India NSE BSE listed companies stocks",
            f"Indian listed companies working on {query} projects products",
        ]
        parts: list[str] = []
        seen: set = set()
        with DDGS() as ddgs:
            for search in searches:
                try:
                    for r in ddgs.text(search, max_results=12):
                        title = r.get("title") or ""
                        body  = r.get("body") or ""
                        line  = f"{title} {body}".strip()
                        if line and line not in seen:
                            seen.add(line)
                            parts.append(line)
                except Exception:
                    continue   # one pass failing shouldn't sink the other
        return "\n".join(parts)
    except Exception as e:
        print(f"[screen] duckduckgo search error: {e}", flush=True)
        return ""


def _extract_companies_from_web(raw_text: str, query: str) -> list[dict]:
    """Use Claude Haiku to extract Indian listed companies relevant to `query`
    from raw web-search text. Returns a list of {"name", "description"} dicts
    (capped at 15). Returns [] on any error — never raises."""
    try:
        if not raw_text or not raw_text.strip():
            return []
        api_key = os.environ.get("ANTHROPIC_API_KEY", "")
        if not api_key:
            return []
        import anthropic
        system = (
            "You extract Indian, NSE/BSE-listed companies from raw web search text, and "
            "for each one write a SPECIFIC line about what it is doing in the user's theme. "
            "Return ONLY valid JSON — no markdown, no prose — as a JSON array of objects:\n"
            '[{"name": "Full Company Name", "description": "one concrete sentence (<=28 words) '
            f'on what THIS company is actually doing in {query}"}}]\n\n'
            "DESCRIPTION RULES (this is the line shown to the user under the ticker):\n"
            f"- Say the SPECIFIC thing the company does in {query}: name the actual product, "
            "platform, lab, research group, project, partnership, service line, order book, or "
            "capacity (e.g. 'Runs Infosys Quantum Living Labs, building quantum-computing "
            "solutions and client pilots').\n"
            "- Prefer details from the WEB TEXT; you MAY add widely-known, well-established "
            f"public facts about the company's role in {query} to make the line concrete.\n"
            "- Start with the concrete activity, not the company name.\n"
            "- BANNED: ranking/listicle filler ('listed among India's top quantum stocks', "
            "'recognized as a best ... stock'), generic business summaries ('a leading IT "
            "services company'), hype, and buy/sell language.\n"
            "- Do NOT invent specific figures, client names, contract values, or dates.\n"
            f"- If you genuinely know nothing specific about the company in {query}, drop it.\n\n"
            "Include only real, identifiable Indian listed companies actually mentioned in the "
            f"text that have a genuine, evidenced presence in {query}. If none, return []."
        )
        client = anthropic.Anthropic(api_key=api_key)
        resp = client.messages.create(
            model      = "claude-haiku-4-5-20251001",
            max_tokens = 1200,
            system     = system,
            messages   = [{"role": "user",
                           "content": f"QUERY: {query}\n\nWEB TEXT:\n{raw_text[:9000]}"}],
        )
        raw = (resp.content[0].text or "").strip()
        if raw.startswith("```"):
            raw = raw.split("```")[1]
            if raw.startswith("json"):
                raw = raw[4:]
        data = json.loads(raw.strip())
        if not isinstance(data, list):
            return []
        out: list[dict] = []
        for d in data:
            if isinstance(d, dict) and (d.get("name") or "").strip():
                out.append({"name": str(d["name"]).strip(),
                            "description": str(d.get("description") or "").strip()})
            if len(out) >= 15:                       # cap at 15 companies
                break
        return out
    except Exception as e:
        print(f"[screen] web company extract error: {e}", flush=True)
        return []


def _sort_rows_by_iv(out_rows, result_cols, iv_map, iv_val_map):
    """SORT screen rows by intrinsic-value upside (IV/price-1), most-undervalued
    first — a sort, NEVER a filter. Every matched company is shown (nothing is
    sliced or limited); one whose valuation is far off just sinks to the bottom.
    Symbols with no computed IV get -inf upside → bottom. Attaches `iv` (intrinsic
    value per share) as a column.

    Returns the ranked rows. Operates on COPIES so the caller's originals stay pristine.
    """
    sym_i = result_cols.index("symbol") if "symbol" in result_cols else -1

    def _upside(r):
        return iv_map.get(r[sym_i], float("-inf")) if 0 <= sym_i < len(r) else float("-inf")

    ranked = sorted([list(r) for r in out_rows], key=_upside, reverse=True)
    for r in ranked:
        v = iv_val_map.get(r[sym_i]) if 0 <= sym_i < len(r) else None
        r.append(f"{v:.2f}" if isinstance(v, (int, float)) else "")
    if "iv" not in result_cols:
        result_cols.append("iv")
    return ranked


# ── Clarify panel — options the UI offers when a query is an abstract theme ────
_BENCHMARK_LABELS = {
    "nifty50": "Nifty 50", "nifty_bank": "Nifty Bank", "nifty_it": "Nifty IT",
    "nifty_pharma": "Nifty Pharma", "nifty_fmcg": "Nifty FMCG", "nifty_auto": "Nifty Auto",
}
_CAP_LABELS = {"large_cap": "Large Cap", "mid_cap": "Mid Cap", "small_cap": "Small Cap"}
_STYLE_LABELS = {"value": "Value", "growth": "Growth", "quality": "Quality",
                 "dividend": "Dividend", "momentum": "Momentum"}


def _filter_options(conn) -> dict:
    """The narrow-down choices the UI shows when we ask the user to refine an
    abstract theme: sectors (from the DB), market-cap tiers, index benchmarks, styles."""
    try:
        sectors = sorted({r[0] for r in conn.execute(
            "SELECT DISTINCT sector FROM companies WHERE sector IS NOT NULL AND sector <> ''"
        ).fetchall() if r[0]})
    except Exception as e:
        print(f"[screen] filter-options sectors error: {e}", flush=True)
        sectors = []
    return {
        "sectors":    sectors,
        "market_cap": [{"value": k, "label": v} for k, v in _CAP_LABELS.items()],
        "benchmarks": [{"value": k, "label": v} for k, v in _BENCHMARK_LABELS.items()],
        "styles":     [{"value": k, "label": v} for k, v in _STYLE_LABELS.items()],
    }


def _looks_like_guess(where: str) -> bool:
    """True when Haiku resolved an OPEN query by hand-picking tickers (symbol IN (...))
    or by name/industry keyword matching (ILIKE) — i.e. it guessed specific companies
    from training data rather than filtering by sector/metric. Such a query is an
    abstract theme we should clarify, not answer from a guess."""
    w = (where or "").lower()
    return ("symbol in (" in w) or ("ilike" in w)


class ScreenRequest(BaseModel):
    query: str
    benchmark: str | None = None   # index basket (nifty50, nifty_bank, …)
    cap: str | None = None         # market-cap tier (large_cap | mid_cap | small_cap)
    sector: str | None = None
    style: str | None = None


@router.post("/api/screen")
async def nl_screen(body: ScreenRequest):
    query = body.query.strip()
    if not query:
        return JSONResponse({"error": "No query provided"}, status_code=400)

    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not api_key:
        return JSONResponse({"error": "ANTHROPIC_API_KEY not set"}, status_code=500)

    # ── 1. Category pre-step: detect PSU/private banks, index constituents etc ─
    cat_label, cat_symbols = _detect_category(query)
    category_context = ""
    if cat_symbols:
        syms_clause = _syms_clause(cat_symbols)
        category_context = (
            f"\n\nCATEGORY CONTEXT: The user is asking about '{cat_label}'. "
            f"Use this exact WHERE clause fragment to restrict to that category: "
            f"{syms_clause}"
        )

    # ── 1b. Dropdown-filter fallback (path 3) — _detect_category found nothing ──
    # Only reached when NO category matched. Category-match queries (cat_symbols
    # set) and the downstream Haiku→SQL flow are untouched. doc_context/style_cond
    # are initialised here so every path returns a consistent response shape.
    doc_context: dict = {}
    style_cond: str | None = None
    # open_screen: a no-category, no-filter query. We let Haiku attempt a direct
    # sector/metric translation and only surface the dropdown panel afterwards if
    # it extracts nothing (checked post-Haiku) — so ordinary screens aren't blocked.
    open_screen = False
    if not cat_symbols and not (body.benchmark or body.cap or body.sector or body.style):
        # Case A — no category AND no dropdown filters. Don't block here: most such
        # queries are ordinary sector/metric screens (e.g. "IT companies with ROE
        # above 25%") that Haiku translates directly via its sector map + metric
        # rules. We fall back to the filter panel only if Haiku returns an empty
        # WHERE clause (the genuinely-vague case), which is checked after step 2.
        open_screen = True
    elif not cat_symbols:
        # Case B — at least one filter → build a candidate pool, search era_docs
        # within it, and inject the matched symbols exactly like _detect_category.
        try:
            conn = get_db()

            # Step 3 — candidate symbol pool: intersect each provided filter
            # (benchmark index, market-cap tier, sector). Each is an independent set;
            # the pool is whatever satisfies ALL of them.
            bsyms = None
            if body.benchmark and body.benchmark in _BENCHMARK_LISTS:
                bsyms = set(_BENCHMARK_LISTS[body.benchmark])
            csyms = None
            if body.cap and body.cap in _BENCHMARK_CAP:
                # cap_category is derived in the screener CTE (no such column on
                # `companies`), so resolve the cap tier through it, not the table.
                csyms = {r[0] for r in conn.execute(
                    f"{_CTE}\nSELECT symbol FROM screener WHERE cap_category = ?",
                    [_BENCHMARK_CAP[body.cap]]).fetchall()}
            ssyms = None
            if body.sector:
                ssyms = {r[0] for r in conn.execute(
                    "SELECT symbol FROM companies WHERE sector = ?",
                    [body.sector]).fetchall()}

            provided = [s for s in (bsyms, csyms, ssyms) if s is not None]
            if provided:
                pool = sorted(set.intersection(*provided))   # satisfy ALL filters
            elif body.style:                                 # style only → whole universe
                pool = sorted({r[0] for r in conn.execute(
                    "SELECT symbol FROM companies").fetchall()})
            else:
                pool = []

            if not pool:
                return JSONResponse({"needs_filters": True, "query": query,
                                     "options": _filter_options(conn)})

            # Step 4 — search era_docs within the pool using the raw query as the
            # theme. _theme_symbols restricts the cosine scan to the pool;
            # _classify_symbol returns a grounded one-line description + tier per
            # genuinely-involved company (project/adoption), dropping 'none'.
            from screen_theme_context import (
                _theme_symbols, _classify_symbol, MAX_SYMBOLS,
            )
            scored = _theme_symbols(query, candidate_symbols=pool)
            # Classify candidates in PARALLEL. Each _classify_symbol is a Haiku HTTP
            # call plus a read-only read of the LOCAL era_docs file (its own per-call
            # connection) — both thread-safe (unlike the MotherDuck analytics DB). The
            # old serial loop ran one Haiku call per candidate (~3s × up to 50 = minutes);
            # fanning out collapses that to roughly one batch. ex.map preserves input
            # (score) order, so found_symbols stays ranked most-relevant-first.
            from concurrent.futures import ThreadPoolExecutor as _TPE
            cands = [p for p in scored[:MAX_SYMBOLS] if p.get("symbol")]

            def _classify_one(p):
                sym = p.get("symbol")
                c = _classify_symbol(sym, query, score=p.get("score"))
                if c and c.get("tier") in ("project", "adoption"):
                    return sym, c.get("line")
                return None

            # Safe to fan out 8-way regardless of MotherDuck mode: _classify_symbol
            # only reads the LOCAL era_docs.duckdb (its own read-only handle) + makes a
            # Haiku HTTP call — it never touches the remote analytics DB, so the
            # MotherDuck concurrent-crash hazard (which the IV fan-out guards against)
            # does not apply here. Keeping this parallel is what stops path 3 from
            # crawling through ~50 serial classify calls and timing out.
            found_symbols: list[str] = []
            if cands:
                with _TPE(max_workers=8) as _ex:
                    for res in _ex.map(_classify_one, cands):
                        if res:
                            sym, line = res
                            found_symbols.append(sym)
                            doc_context[sym] = line

            # ── Step 5: DuckDuckGo fallback ───────────────────────────────────────────
            # era_docs found nothing → search the web for the query, have Haiku
            # extract company names, phrase-match each back to an NSE symbol, and
            # screen on those. Companies that don't map to our DB are dropped. If
            # nothing maps, surface the filter prompt again. (Never reached when
            # era_docs returned results — DuckDuckGo is strictly a last resort.)
            if not found_symbols:
                raw_web      = _duckduckgo_search(query)
                web_cos      = _extract_companies_from_web(raw_web, query)
                doc_context  = {}
                for co in web_cos:
                    nm  = (co.get("name") or "").strip()
                    if not nm:
                        continue
                    sym = _resolve_name_to_symbol(nm, conn)
                    if sym and sym not in doc_context:
                        found_symbols.append(sym)
                        doc_context[sym] = (co.get("description") or "").strip()
                # Nothing mapped to a real symbol → ask the user for filters again.
                if not found_symbols:
                    return JSONResponse({"needs_filters": True, "query": query,
                                         "options": _filter_options(conn)})

            # Step 6 — inject exactly like the _detect_category match path does.
            cat_label   = "custom_filter"
            cat_symbols = found_symbols
            syms_clause = _syms_clause(cat_symbols)
            category_context = (
                f"\n\nCATEGORY CONTEXT: The user is asking about '{cat_label}'. "
                f"Use this exact WHERE clause fragment to restrict to that category: "
                f"{syms_clause}"
            )
            # Style filter is applied to the WHERE clause after Haiku returns.
            if body.style and body.style in _STYLE_SQL:
                style_cond = _STYLE_SQL[body.style]
        except Exception as e:
            print(f"[screen] dropdown-filter fallback failed: {e}", flush=True)
            try:
                opts = _filter_options(get_db())
            except Exception:
                opts = {}
            return JSONResponse({"needs_filters": True, "query": query, "options": opts})

    # ── 2. Claude Haiku: NL → SQL plan ───────────────────────────────────────
    # Resilient: a transient Haiku/network blip must NOT fail the whole screen with
    # a 500. Retry once, and on total failure fall back to the filter panel for an
    # open query (so an abstract theme like "companies with ai products" degrades to
    # "narrow it down" instead of "Screen failed").
    user_content = query + category_context
    plan = None
    _last_err = None
    for _attempt in range(2):
        try:
            import anthropic
            client = anthropic.Anthropic(api_key=api_key, timeout=20.0, max_retries=0)
            resp = client.messages.create(
                model      = "claude-haiku-4-5-20251001",
                max_tokens = 400,
                system     = _SYSTEM,
                messages   = [{"role": "user", "content": user_content}],
            )
            raw = resp.content[0].text.strip()
            if raw.startswith("```"):
                raw = raw.split("```")[1]
                if raw.startswith("json"):
                    raw = raw[4:]
            plan = json.loads(raw.strip())
            break
        except Exception as e:
            _last_err = e
            print(f"[screen] Haiku translation attempt {_attempt + 1} failed: {e}", flush=True)
    if plan is None:
        # For an open (no category / no filter) query, degrade to the narrow-down
        # panel rather than erroring; otherwise surface the failure.
        if open_screen:
            try:    opts = _filter_options(get_db())
            except Exception: opts = {}
            return JSONResponse({"needs_filters": True, "query": query, "options": opts})
        return JSONResponse({"error": f"Claude translation failed: {_last_err}"}, status_code=500)

    where   = (plan.get("where_clause") or "").strip()
    # Append the dropdown style filter (fallback path only; style_cond is None
    # otherwise, so the normal + category-match paths are unaffected).
    if style_cond:
        where = f"({where}) AND {style_cond}" if where else style_cond
    # No category, no dropdown filters, and the query is an ABSTRACT THEME — Haiku
    # flagged it (theme_query), produced no filter at all, or fell back to guessing a
    # ticker list / name-keyword match. Per the screener spec we do NOT answer from a
    # guess: ask the user to narrow (sector / market-cap / benchmark), then re-query
    # (+ web fallback). Concrete sector/metric screens produce a clean WHERE and flow
    # straight through.
    if open_screen and (not where or plan.get("theme_query") or _looks_like_guess(where)):
        # get_db() drives a remote MotherDuck connection that can blip transiently;
        # never let that turn a graceful "narrow it down" into an unhandled 500.
        try:    opts = _filter_options(get_db())
        except Exception: opts = {}
        return JSONResponse({
            "needs_filters": True,
            "query":         query,
            "options":       opts,
        })
    orderby = (plan.get("order_by") or "market_cap_cr DESC NULLS LAST").strip()
    limit   = min(int(plan.get("limit") or 50), 200)
    cols    = plan.get("display_cols") or ["symbol", "company_name", "sector", "price", "pe", "roe", "de_ratio", "pat_margin", "market_cap_cr"]
    expl    = plan.get("explanation", "")

    # Always include identity columns
    for must in ("symbol", "company_name", "sector", "price"):
        if must not in cols:
            cols.insert(0, must)

    # Drop any display column the model invented that isn't a real screener column
    # (prevents Binder errors like the old dividend_yield crash). Best-effort: a
    # remote MotherDuck blip on the probe must not 500 the whole screen.
    try:    valid = _valid_cols(get_db())
    except Exception: valid = set()
    if valid:
        cols = [c for c in cols if c in valid] or ["symbol", "company_name", "sector", "price"]

    cols_sql = ", ".join(cols)
    sql  = f"{_CTE}\nSELECT {cols_sql}\nFROM screener"
    if where:
        sql += f"\nWHERE {where}"
    sql += f"\nORDER BY {orderby}"
    sql += f"\nLIMIT {limit}"

    # ── 3. Execute against DuckDB ─────────────────────────────────────────────
    try:
        t0   = time.time()
        conn = get_db()
        cur  = conn.execute(sql)
        result_cols = [d[0] for d in cur.description]
        rows = cur.fetchall()
        ms   = int((time.time() - t0) * 1000)
    except Exception as e:
        return JSONResponse({"error": f"SQL error: {e}", "generated_sql": sql}, status_code=400)

    out_rows = [[str(v) if v is not None else "" for v in r] for r in rows]

    # ── 4. Thematic basket (optional, best-effort) ────────────────────────────
    # If the query carries a qualitative THEME (e.g. "AI", "solar", "defence"),
    # the visible result set is REPLACED by an evidence-driven, tiered, capped list:
    # only companies whose ingested filings ACTUALLY discuss the theme survive, with
    # tier=="project" (builds/sells/has projects) ranked above tier=="adoption"
    # (uses it internally). Each surviving symbol keeps its original financial row.
    # Pure numeric/sector screens are unchanged. Never let this break the screen.
    theme = None
    theme_outlook = None
    theme_context: dict = {}
    try:
        from screen_theme_context import screen_theme_basket
        sym_i = result_cols.index("symbol") if "symbol" in result_cols else -1
        sec_i = result_cols.index("sector") if "sector" in result_cols else -1
        if sym_i >= 0:
            syms = [r[sym_i] for r in out_rows if r[sym_i]]
            primary_sector = None
            if sec_i >= 0:
                from collections import Counter
                secs = [r[sec_i] for r in out_rows if r[sec_i] and r[sec_i] != "N/A"]
                if secs:
                    primary_sector = Counter(secs).most_common(1)[0][0]

            # Always bound the semantic pool to the screen's own returned symbols —
            # never scan the entire chunk corpus. The whole-universe path computed a
            # double cosine + window-sort over every ingested chunk and could blow past
            # the request timeout → "Screen failed". Restricting to the candidate rows
            # keeps the cosine query fast and the screen robust.
            cand_syms = syms or None

            basket = screen_theme_basket(query, cat_label, cand_syms, primary_sector)
            if basket is not None:
                theme         = basket.get("theme")
                theme_outlook = basket.get("theme_outlook")
                evidenced     = basket.get("results") or []

                if evidenced:
                    # Reorder/replace rows: keep only evidenced symbols, in tier
                    # order, reusing each one's original financial row by symbol.
                    row_by_sym = {r[sym_i]: r for r in out_rows if r[sym_i]}
                    new_rows = []
                    for ev in evidenced:
                        sym = ev.get("symbol")
                        orig = row_by_sym.get(sym)
                        if orig is None:
                            # Symbol surfaced from cross-symbol search but isn't in
                            # the structured rows — synthesize an identity-only row.
                            orig = ["" for _ in result_cols]
                            orig[sym_i] = sym
                        new_rows.append(orig)
                        theme_context[str(sym).upper()] = {
                            "symbol": sym,
                            "line":   ev.get("line"),
                            "source": ev.get("source"),
                            "tier":   ev.get("tier"),
                        }
                    out_rows = new_rows
    except Exception as e:
        print(f"[screen] theme basket skipped: {e}", flush=True)

    # ── 5. IV ranking — SORT by intrinsic-value upside, never a filter ───────────
    # Compute intrinsic value for every returned symbol via the valuation engine
    # (cache-first), surface the per-share IV as an `iv` column, and SORT the whole
    # set most-undervalued-first (upside = IV/price-1, desc). Nothing is dropped — a
    # company whose valuation is far off just sinks to the bottom. The sort is silent
    # (no badges/labels). Best-effort and time-boxed: any failure → original rows, unchanged.
    try:
        from concurrent.futures import (ThreadPoolExecutor, as_completed,
                                         TimeoutError as _FuturesTimeout)
        from valuation_route import _compute_iv_for_symbol

        sym_i = result_cols.index("symbol")
        syms  = list({r[sym_i] for r in out_rows if len(r) > sym_i and r[sym_i]})

        # Concurrency guard: a cache-miss valuation drives the DuckDB analytics DB.
        # MotherDuck (remote `md:`) CRASHES the process — a native segfault, not a
        # catchable Python error — when queried from several threads at once, so in
        # that mode we MUST serialize (max_workers=1). A local DuckDB file safely
        # serves many concurrent read-only connections, so keep the 8-way fan-out
        # there. Cache hits (Postgres) are thread-safe either way; only misses matter.
        import db_connection as _dbc
        _is_md = str(getattr(_dbc, "DB_PATH", "")).startswith("md:")
        _iv_workers = 1 if _is_md else 8

        iv_map: dict = {}       # symbol → upside  (sort key, internal only)
        iv_val_map: dict = {}   # symbol → iv_avg  (the `iv` column value)
        if syms:
            executor = ThreadPoolExecutor(max_workers=_iv_workers)
            try:
                futures = {executor.submit(_compute_iv_for_symbol, s): s for s in syms}
                # Time-box the fan-out and use whatever finished. IV is a best-effort
                # SORT key + display column (uncomputed symbols just sink to the bottom),
                # so a tight budget is correct: on remote MotherDuck a single cache-miss
                # valuation can exceed 25s, and with the serialized (max_workers=1) guard
                # that alone pushes the whole screen past the proxy/fetch timeout → a 500.
                # 8s keeps the screen responsive; cached IVs (the common case) still land.
                _iv_budget = 8 if _is_md else 20
                for fut in as_completed(futures, timeout=_iv_budget):
                    s = futures[fut]
                    try:
                        res = fut.result()
                    except Exception:
                        res = None
                    if res:
                        if res.get("upside") is not None:
                            iv_map[s] = res["upside"]
                        if res.get("iv_avg") is not None:
                            iv_val_map[s] = res["iv_avg"]
            except _FuturesTimeout:
                pass   # 25s budget hit — proceed with the symbols computed so far
            finally:
                # Don't block the response on still-running valuations.
                executor.shutdown(wait=False, cancel_futures=True)

        out_rows = _sort_rows_by_iv(out_rows, result_cols, iv_map, iv_val_map)
    except Exception as e:
        print(f"[screen] IV ranking skipped: {e}", flush=True)
        # Fall back to the original SQL order, unchanged — all rows returned.

    return {
        "columns":        result_cols,
        "rows":           out_rows,
        "total":          len(out_rows),
        "ms":             ms,
        "explanation":    expl,
        "generated_sql":  sql,
        "where_clause":   where,
        "category_match": cat_label,
        "theme":          theme,
        "theme_outlook":  theme_outlook,
        "theme_context":  theme_context,
        "doc_context":    doc_context,
    }
