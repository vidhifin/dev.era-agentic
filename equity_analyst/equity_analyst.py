#!/usr/bin/env python3
"""
Indian Equity Research Analyst
================================
Fetches financial data from Screener.in and generates professional
valuation reports in Excel with lay-person explanations.

Usage:
    python equity_analyst.py RELIANCE
    python equity_analyst.py HDFCBANK --consolidated
    python equity_analyst.py TCS --output my_report.xlsx

Company types & methods supported:
    Manufacturing        → DCF + EV/EBITDA + P/E
    Banks/NBFC           → P/B + Excess Return + DDM
    SaaS/IT              → EV/Revenue + EV/EBITDA + P/E
    Real Estate          → NAV
    Commodities          → EV/EBITDA + P/E
    Infrastructure       → DCF + EV/EBITDA
    Startups             → VC Method
    Holding Companies    → SOTP
"""

import sys
import os
import re
import time
import argparse
import warnings
from datetime import datetime
from typing import Dict, List, Optional, Tuple, Any
import statistics as _stats

warnings.filterwarnings('ignore')

# ── Dependency check ────────────────────────────────────────────────────────
try:
    import requests
    from bs4 import BeautifulSoup
    import openpyxl
    from openpyxl.styles import (Font, PatternFill, Alignment, Border, Side)
    from openpyxl.utils import get_column_letter
    from openpyxl.chart import BarChart, LineChart, Reference
    import numpy as np
except ImportError as e:
    print(f"\n❌ Missing dependency: {e}")
    print("   Run:  pip install -r requirements.txt\n")
    sys.exit(1)


# ════════════════════════════════════════════════════════════════════════════
# MONEYCONTROL — LIVE BETA LOOKUP
# ════════════════════════════════════════════════════════════════════════════

_MC_BETA_CACHE: Dict[str, float] = {}   # in-process cache; one lookup per symbol per run

_MC_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept":          "application/json, text/html, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer":         "https://www.moneycontrol.com/",
}


def fetch_beta_moneycontrol(symbol: str) -> Optional[float]:
    """
    Fetch 1-year equity beta for an NSE symbol from MoneyControl.

    Pipeline:
      1. Resolve NSE symbol → MoneyControl sc_id via autocomplete API
      2. Hit MC's basic-financial-data widget (returns JSON including beta)
      3. Fallback: parse beta from the stock quote HTML page
      4. Return None on any failure — caller should fall back to hardcoded table

    Results are cached in _MC_BETA_CACHE for the lifetime of the process
    so repeat calls (e.g. multiple valuation methods for the same stock)
    don't hammer the site.
    """
    sym = symbol.upper().strip()
    if sym in _MC_BETA_CACHE:
        return _MC_BETA_CACHE[sym]

    try:
        sess = requests.Session()
        sess.headers.update(_MC_HEADERS)

        # ── Step 1: resolve symbol → sc_id ───────────────────────────────
        search_url = (
            "https://www.moneycontrol.com/mccode/common/autosuggestion_v2.php"
            f"?classic=true&query={sym}&type=1&format=json"
        )
        r = sess.get(search_url, timeout=10)
        if r.status_code != 200:
            return None

        results = r.json() if isinstance(r.json(), list) else []
        sc_id, url_path = None, ""
        for item in results:
            if item.get("exchange", "").upper() == "NSE":
                sc_id    = item.get("sc_id") or item.get("symbol")
                url_path = item.get("url", "")
                break
        if not sc_id:
            return None

        time.sleep(0.4)

        # ── Step 2: widget API (fast, returns JSON) ───────────────────────
        widget_url = (
            "https://www.moneycontrol.com/mc/widget/basicfinancialdata/"
            f"get_basic_data?classic=true&device=W&sc_id={sc_id}"
        )
        r2 = sess.get(widget_url, timeout=10)
        if r2.status_code == 200:
            try:
                d = r2.json().get("data", {}) or {}
                raw = d.get("beta") or d.get("Beta")
                if raw is not None:
                    beta = float(raw)
                    if 0.05 <= beta <= 4.0:
                        print(f"[Beta] MoneyControl API → {sym}: β={beta:.2f}")
                        _MC_BETA_CACHE[sym] = beta
                        return beta
            except Exception:
                pass

        time.sleep(0.4)

        # ── Step 3: parse stock quote HTML page ───────────────────────────
        if url_path:
            page_url = f"https://www.moneycontrol.com{url_path}"
            r3 = sess.get(page_url, timeout=15)
            if r3.status_code == 200:
                # MC renders beta in a span like:
                #   <li id="betatext"><span>Beta</span><span>0.88</span></li>
                # Also sometimes: data-beta="0.88" or plain text near "Beta"
                patterns = [
                    r'id=["\']betatext["\'][^>]*>.*?<span[^>]*>([\d.]+)</span>',
                    r'[Bb]eta["\s:]+(\d+\.\d+)',
                    r'data-beta=["\'](\d+\.\d+)["\']',
                ]
                for pat in patterns:
                    m = re.search(pat, r3.text, re.DOTALL)
                    if m:
                        beta = float(m.group(1))
                        if 0.05 <= beta <= 4.0:
                            print(f"[Beta] MoneyControl HTML → {sym}: β={beta:.2f}")
                            _MC_BETA_CACHE[sym] = beta
                            return beta

    except Exception as exc:
        print(f"[Beta] MoneyControl lookup failed for {sym}: {exc}")

    return None


# ════════════════════════════════════════════════════════════════════════════
# CONSTANTS & DEFAULTS
# ════════════════════════════════════════════════════════════════════════════

INDIA_RISK_FREE_RATE   = 0.070   # 10-yr G-Sec yield (update as needed)
INDIA_MARKET_PREMIUM   = 0.050   # Equity Risk Premium for India (2026 calibrated)
INDIA_TERMINAL_GROWTH  = 0.060   # Long-run sustainable nominal growth for India (developing
                                 # economy → above US ~4%; kept below the ~7% risk-free ceiling,
                                 # NOT the current ~8.9% nominal GDP which won't persist forever)
INDIA_CORPORATE_TAX    = 0.250   # Effective corporate tax rate

# C8: a rolled-over cyclical (margins already declining from a peak) must NOT be treated
# as a turnaround. When True, the turnaround path also requires the latest margin to still
# sit near the historical peak (sustained). Set False to restore pre-C8 behaviour (A/B).
TURNAROUND_REQUIRE_SUSTAINED = True

# ════════════════════════════════════════════════════════════════════════════
# DAMODARAN EMERGING MARKETS BETA DATASET  (January 2026)
# Source: Aswath Damodaran, pages.stern.nyu.edu/~adamodar/pc/datasets/betaemerg.xls
# Columns: levered beta, D/E ratio, effective tax rate, unlevered beta, cash-adjusted unlevered beta
# We use the plain 'unlevered' column (not cash-adjusted) as the base for relevering.
# ════════════════════════════════════════════════════════════════════════════
DAMODARAN_BETAS: Dict[str, Dict[str, float]] = {
    # industry_name: {levered, de, eff_tax, unlevered, cash_adj}
    'Advertising':                              {'levered':1.440,'de':0.316,'eff_tax':0.103,'unlevered':1.163,'cash_adj':1.281},
    'Aerospace/Defense':                        {'levered':1.283,'de':0.120,'eff_tax':0.107,'unlevered':1.176,'cash_adj':1.256},
    'Air Transport':                            {'levered':0.873,'de':0.800,'eff_tax':0.137,'unlevered':0.544,'cash_adj':0.592},
    'Apparel':                                  {'levered':0.732,'de':0.260,'eff_tax':0.145,'unlevered':0.613,'cash_adj':0.666},
    'Auto & Truck':                             {'levered':1.351,'de':0.402,'eff_tax':0.139,'unlevered':1.037,'cash_adj':1.217},
    'Auto Parts':                               {'levered':1.525,'de':0.184,'eff_tax':0.162,'unlevered':1.339,'cash_adj':1.467},
    'Bank (Money Center)':                      {'levered':0.586,'de':1.790,'eff_tax':0.215,'unlevered':0.249,'cash_adj':0.304},
    'Banks (Regional)':                         {'levered':0.604,'de':5.401,'eff_tax':0.153,'unlevered':0.119,'cash_adj':0.137},
    'Beverage (Alcoholic)':                     {'levered':0.906,'de':0.026,'eff_tax':0.192,'unlevered':0.888,'cash_adj':0.953},
    'Beverage (Soft)':                          {'levered':0.571,'de':0.050,'eff_tax':0.166,'unlevered':0.550,'cash_adj':0.580},
    'Broadcasting':                             {'levered':0.903,'de':0.330,'eff_tax':0.124,'unlevered':0.723,'cash_adj':0.856},
    'Brokerage & Investment Banking':           {'levered':0.967,'de':2.064,'eff_tax':0.143,'unlevered':0.379,'cash_adj':0.424},
    'Building Materials':                       {'levered':1.005,'de':0.288,'eff_tax':0.148,'unlevered':0.826,'cash_adj':0.891},
    'Business & Consumer Services':            {'levered':1.097,'de':0.153,'eff_tax':0.122,'unlevered':0.984,'cash_adj':1.111},
    'Cable TV':                                 {'levered':1.104,'de':0.234,'eff_tax':0.092,'unlevered':0.939,'cash_adj':1.028},
    'Chemical (Basic)':                         {'levered':1.306,'de':0.462,'eff_tax':0.146,'unlevered':0.969,'cash_adj':1.061},
    'Chemical (Diversified)':                   {'levered':0.983,'de':0.319,'eff_tax':0.214,'unlevered':0.793,'cash_adj':0.859},
    'Chemical (Specialty)':                     {'levered':1.182,'de':0.201,'eff_tax':0.160,'unlevered':1.027,'cash_adj':1.106},
    'Coal & Related Energy':                    {'levered':0.988,'de':0.230,'eff_tax':0.202,'unlevered':0.842,'cash_adj':0.967},
    'Computer Services':                        {'levered':1.101,'de':0.102,'eff_tax':0.138,'unlevered':1.023,'cash_adj':1.082},
    'Computers/Peripherals':                    {'levered':1.590,'de':0.105,'eff_tax':0.134,'unlevered':1.474,'cash_adj':1.618},
    'Construction Supplies':                    {'levered':0.997,'de':0.326,'eff_tax':0.153,'unlevered':0.801,'cash_adj':0.906},
    'Diversified':                              {'levered':0.698,'de':1.223,'eff_tax':0.150,'unlevered':0.363,'cash_adj':0.430},
    'Drugs (Biotechnology)':                    {'levered':1.424,'de':0.084,'eff_tax':0.033,'unlevered':1.339,'cash_adj':1.413},
    'Drugs (Pharmaceutical)':                   {'levered':1.051,'de':0.106,'eff_tax':0.139,'unlevered':0.973,'cash_adj':1.050},
    'Education':                                {'levered':0.847,'de':0.339,'eff_tax':0.119,'unlevered':0.675,'cash_adj':0.770},
    'Electrical Equipment':                     {'levered':1.475,'de':0.161,'eff_tax':0.130,'unlevered':1.316,'cash_adj':1.450},
    'Electronics (Consumer & Office)':         {'levered':1.213,'de':0.282,'eff_tax':0.136,'unlevered':1.001,'cash_adj':1.206},
    'Electronics (General)':                   {'levered':1.765,'de':0.160,'eff_tax':0.112,'unlevered':1.575,'cash_adj':1.724},
    'Engineering/Construction':                 {'levered':1.020,'de':1.445,'eff_tax':0.159,'unlevered':0.489,'cash_adj':0.613},
    'Entertainment':                            {'levered':1.187,'de':0.082,'eff_tax':0.080,'unlevered':1.119,'cash_adj':1.216},
    'Environmental & Waste Services':          {'levered':1.243,'de':0.676,'eff_tax':0.126,'unlevered':0.824,'cash_adj':0.890},
    'Farming/Agriculture':                      {'levered':0.661,'de':0.578,'eff_tax':0.162,'unlevered':0.461,'cash_adj':0.498},
    'Financial Svcs. (Non-bank & Insurance)':  {'levered':0.699,'de':1.166,'eff_tax':0.171,'unlevered':0.372,'cash_adj':0.404},
    'Food Processing':                          {'levered':0.720,'de':0.380,'eff_tax':0.164,'unlevered':0.560,'cash_adj':0.608},
    'Food Wholesalers':                         {'levered':0.642,'de':0.801,'eff_tax':0.152,'unlevered':0.400,'cash_adj':0.433},
    'Furn/Home Furnishings':                    {'levered':1.059,'de':0.172,'eff_tax':0.145,'unlevered':0.937,'cash_adj':1.106},
    'Green & Renewable Energy':                 {'levered':0.855,'de':0.662,'eff_tax':0.132,'unlevered':0.571,'cash_adj':0.591},
    'Healthcare Products':                      {'levered':1.381,'de':0.092,'eff_tax':0.087,'unlevered':1.292,'cash_adj':1.434},
    'Healthcare Support Services':             {'levered':0.968,'de':0.616,'eff_tax':0.143,'unlevered':0.662,'cash_adj':0.778},
    'Heathcare Information and Technology':    {'levered':1.559,'de':0.066,'eff_tax':0.082,'unlevered':1.485,'cash_adj':1.562},
    'Homebuilding':                             {'levered':0.712,'de':0.704,'eff_tax':0.109,'unlevered':0.465,'cash_adj':0.506},
    'Hospitals/Healthcare Facilities':         {'levered':0.717,'de':0.208,'eff_tax':0.185,'unlevered':0.620,'cash_adj':0.646},
    'Hotel/Gaming':                             {'levered':0.704,'de':0.454,'eff_tax':0.156,'unlevered':0.525,'cash_adj':0.580},
    'Household Products':                       {'levered':0.847,'de':0.134,'eff_tax':0.140,'unlevered':0.769,'cash_adj':0.821},
    'Information Services':                     {'levered':1.066,'de':0.141,'eff_tax':0.180,'unlevered':0.963,'cash_adj':1.029},
    'Insurance (General)':                      {'levered':0.374,'de':0.309,'eff_tax':0.144,'unlevered':0.304,'cash_adj':0.364},
    'Insurance (Life)':                         {'levered':0.823,'de':0.591,'eff_tax':0.162,'unlevered':0.570,'cash_adj':0.704},
    'Insurance (Prop/Cas.)':                    {'levered':0.359,'de':0.210,'eff_tax':0.190,'unlevered':0.310,'cash_adj':0.332},
    'Investments & Asset Management':          {'levered':0.669,'de':0.894,'eff_tax':0.089,'unlevered':0.400,'cash_adj':0.415},
    'Machinery':                                {'levered':1.511,'de':0.122,'eff_tax':0.141,'unlevered':1.384,'cash_adj':1.496},
    'Metals & Mining':                          {'levered':1.547,'de':0.251,'eff_tax':0.151,'unlevered':1.301,'cash_adj':1.402},
    'Office Equipment & Services':             {'levered':0.749,'de':0.177,'eff_tax':0.142,'unlevered':0.661,'cash_adj':0.779},
    'Oil/Gas (Integrated)':                    {'levered':0.789,'de':0.159,'eff_tax':0.235,'unlevered':0.704,'cash_adj':0.743},
    'Oil/Gas (Production and Exploration)':    {'levered':0.875,'de':0.315,'eff_tax':0.141,'unlevered':0.707,'cash_adj':0.813},
    'Oil/Gas Distribution':                    {'levered':0.627,'de':0.539,'eff_tax':0.129,'unlevered':0.446,'cash_adj':0.490},
    'Oilfield Svcs/Equip.':                    {'levered':0.923,'de':0.377,'eff_tax':0.156,'unlevered':0.719,'cash_adj':0.788},
    'Packaging & Container':                   {'levered':0.740,'de':0.421,'eff_tax':0.161,'unlevered':0.562,'cash_adj':0.612},
    'Paper/Forest Products':                   {'levered':0.902,'de':1.011,'eff_tax':0.124,'unlevered':0.512,'cash_adj':0.563},
    'Power':                                    {'levered':0.774,'de':1.044,'eff_tax':0.174,'unlevered':0.433,'cash_adj':0.461},
    'Precious Metals':                          {'levered':1.577,'de':0.149,'eff_tax':0.159,'unlevered':1.418,'cash_adj':1.499},
    'Publishing & Newspapers':                 {'levered':0.898,'de':0.107,'eff_tax':0.116,'unlevered':0.831,'cash_adj':1.008},
    'R.E.I.T.':                                {'levered':0.448,'de':0.573,'eff_tax':0.025,'unlevered':0.313,'cash_adj':0.322},
    'Real Estate (Development)':               {'levered':0.959,'de':1.967,'eff_tax':0.142,'unlevered':0.386,'cash_adj':0.452},
    'Real Estate (General/Diversified)':       {'levered':1.013,'de':0.714,'eff_tax':0.119,'unlevered':0.659,'cash_adj':0.719},
    'Real Estate (Operations & Services)':     {'levered':0.792,'de':0.613,'eff_tax':0.141,'unlevered':0.542,'cash_adj':0.590},
    'Recreation':                               {'levered':1.039,'de':0.236,'eff_tax':0.118,'unlevered':0.883,'cash_adj':0.995},
    'Reinsurance':                              {'levered':0.977,'de':0.321,'eff_tax':0.164,'unlevered':0.786,'cash_adj':0.904},
    'Restaurant/Dining':                        {'levered':0.819,'de':0.134,'eff_tax':0.123,'unlevered':0.744,'cash_adj':0.818},
    'Retail (Automotive)':                      {'levered':0.818,'de':0.745,'eff_tax':0.166,'unlevered':0.524,'cash_adj':0.583},
    'Retail (Building Supply)':                {'levered':0.785,'de':0.346,'eff_tax':0.145,'unlevered':0.622,'cash_adj':0.664},
    'Retail (Distributors)':                   {'levered':0.758,'de':0.879,'eff_tax':0.154,'unlevered':0.456,'cash_adj':0.533},
    'Retail (General)':                        {'levered':1.034,'de':0.366,'eff_tax':0.160,'unlevered':0.811,'cash_adj':0.890},
    'Retail (Grocery and Food)':               {'levered':1.014,'de':0.378,'eff_tax':0.175,'unlevered':0.789,'cash_adj':0.856},
    'Retail (REITs)':                          {'levered':0.608,'de':0.607,'eff_tax':0.057,'unlevered':0.417,'cash_adj':0.428},
    'Retail (Special Lines)':                  {'levered':0.896,'de':0.195,'eff_tax':0.161,'unlevered':0.782,'cash_adj':0.853},
    'Rubber& Tires':                           {'levered':0.924,'de':0.380,'eff_tax':0.178,'unlevered':0.718,'cash_adj':0.790},
    'Semiconductor':                            {'levered':1.944,'de':0.066,'eff_tax':0.086,'unlevered':1.852,'cash_adj':1.976},
    'Semiconductor Equip':                      {'levered':2.180,'de':0.142,'eff_tax':0.107,'unlevered':1.969,'cash_adj':2.087},
    'Shipbuilding & Marine':                   {'levered':0.880,'de':0.369,'eff_tax':0.158,'unlevered':0.689,'cash_adj':0.843},
    'Shoe':                                     {'levered':0.814,'de':0.206,'eff_tax':0.166,'unlevered':0.705,'cash_adj':0.789},
    'Software (Entertainment)':                {'levered':1.539,'de':0.085,'eff_tax':0.106,'unlevered':1.446,'cash_adj':1.507},
    'Software (Internet)':                     {'levered':1.418,'de':0.158,'eff_tax':0.123,'unlevered':1.267,'cash_adj':1.329},
    'Software (System & Application)':        {'levered':1.585,'de':0.053,'eff_tax':0.082,'unlevered':1.524,'cash_adj':1.640},
    'Steel':                                    {'levered':1.158,'de':0.509,'eff_tax':0.143,'unlevered':0.837,'cash_adj':0.930},
    'Telecom (Wireless)':                      {'levered':0.784,'de':0.300,'eff_tax':0.196,'unlevered':0.640,'cash_adj':0.668},
    'Telecom. Equipment':                      {'levered':1.526,'de':0.094,'eff_tax':0.084,'unlevered':1.425,'cash_adj':1.515},
    'Telecom. Services':                       {'levered':0.714,'de':0.326,'eff_tax':0.158,'unlevered':0.573,'cash_adj':0.614},
    'Tobacco':                                  {'levered':0.233,'de':0.046,'eff_tax':0.229,'unlevered':0.226,'cash_adj':0.231},
    'Transportation':                           {'levered':1.027,'de':0.588,'eff_tax':0.172,'unlevered':0.712,'cash_adj':0.794},
    'Transportation (Railroads)':              {'levered':0.959,'de':0.376,'eff_tax':0.257,'unlevered':0.747,'cash_adj':0.887},
    'Trucking':                                 {'levered':0.808,'de':1.752,'eff_tax':0.192,'unlevered':0.348,'cash_adj':0.367},
    'Utility (General)':                       {'levered':0.699,'de':0.366,'eff_tax':0.166,'unlevered':0.548,'cash_adj':0.572},
    'Utility (Water)':                          {'levered':0.744,'de':0.932,'eff_tax':0.171,'unlevered':0.437,'cash_adj':0.473},
}

# ── Maps our internal sector + sub-type → (Damodaran row, use_levered_directly) ──
# use_levered_directly=True  → deposit-taking banks & insurance: use sector levered β as-is.
#   Reason: D/E for these includes deposits/policyholder reserves as "debt", making
#   relevering produce nonsensically high betas. The levered beta already reflects reality.
# use_levered_directly=False → relever with THIS company's actual D/E (non-financials, NBFCs).
DAMODARAN_SECTOR_MAP: Dict[str, tuple] = {
    # Financial sub-types
    'deposit_bank':  ('Bank (Money Center)',                    True),
    'nbfc':          ('Financial Svcs. (Non-bank & Insurance)', False),  # relever with co. D/E
    'ins_life':      ('Insurance (Life)',                       True),
    'ins_general':   ('Insurance (General)',                    True),
    'brokerage':     ('Brokerage & Investment Banking',         True),
    'asset_mgmt':    ('Investments & Asset Management',         True),
    # Non-financial (all relevered with company D/E)
    'auto':          ('Auto & Truck',                           False),
    'auto_parts':    ('Auto Parts',                             False),
    'pharma':        ('Drugs (Pharmaceutical)',                  False),
    'chemical':      ('Chemical (Specialty)',                    False),
    'fmcg':          ('Household Products',                     False),
    'tobacco':       ('Tobacco',                                False),
    'cement':        ('Construction Supplies',                  False),
    'steel':         ('Steel',                                  False),
    'metals':        ('Metals & Mining',                        False),
    'coal':          ('Coal & Related Energy',                  False),
    'oil_gas':       ('Oil/Gas (Integrated)',                   False),
    'it_software':   ('Software (System & Application)',        False),
    'it_services':   ('Computer Services',                      False),
    'telecom':       ('Telecom. Services',                      False),
    'power':         ('Power',                                  False),
    'elec_equip':    ('Electrical Equipment',                   False),
    'real_estate':   ('Real Estate (Development)',               False),
    'infra':         ('Engineering/Construction',                False),
    'healthcare':    ('Hospitals/Healthcare Facilities',         False),
    'textile':       ('Apparel',                                False),
    'retail':        ('Retail (General)',                        False),
    'food':          ('Food Processing',                        False),
    'defence':         ('Aerospace/Defense',                      False),
    # Additional sub-types for NSE sector direct mapping
    'consumer_dur':    ('Electronics (Consumer & Office)',        False),
    'fmcg_food':       ('Food Processing',                        False),
    'media_ent':       ('Entertainment',                          False),
    'forest_mat':      ('Paper/Forest Products',                  False),
    'build_mat':       ('Building Materials',                     False),
    'utility':         ('Utility (General)',                      False),
    'diversified_fin': ('Diversified',                            False),
    'general':         ('Business & Consumer Services',           False),  # catch-all
}

# ── Legacy keyword table — NO LONGER used by _resolve_damodaran_sub_type() ──
# Primary resolution is now companies.sector → NSE_SECTOR_TO_SUBTYPE.
# Within-sector overrides (hospital/gas_utility) are inlined directly in
# _resolve_damodaran_sub_type(). Kept here as documentation only.
_SUB_TYPE_KEYWORDS: List[tuple] = [
    # Deposit-taking banks — must come BEFORE the generic 'finance' catch below
    (' bank ',              'deposit_bank'), ('banking corporation', 'deposit_bank'),
    ('commercial bank',     'deposit_bank'), ('co-operative bank',   'deposit_bank'),
    # Financial sub-types (checked when ctype == 'Banks')
    ('gold loan',           'nbfc'), ('microfinance',     'nbfc'),
    ('housing finance',     'nbfc'), ('non banking',      'nbfc'),
    ('nbfc',                'nbfc'), ('consumer finance',  'nbfc'),
    ('asset finance',       'nbfc'), ('lending',          'nbfc'),
    ('finance',             'nbfc'),   # catch "Bajaj Finance", "Shriram Finance" etc.
    ('life insurance',      'ins_life'), ('life assurance', 'ins_life'),
    ('general insurance',   'ins_general'), ('health insurance', 'ins_general'),
    ('property insurance',  'ins_general'), ('reinsurance',  'ins_general'),
    ('asset management',    'asset_mgmt'), ('mutual fund',  'asset_mgmt'),
    ('wealth management',   'asset_mgmt'), ('amc',         'asset_mgmt'),
    ('brokerage',           'brokerage'), ('stock broker',  'brokerage'),
    ('investment banking',  'brokerage'),
    # Manufacturing sub-types
    ('tobacco',             'tobacco'), ('cigarette',      'tobacco'),
    ('fmcg',                'fmcg'),    ('consumer goods', 'fmcg'),
    ('household',           'fmcg'),    ('personal care',  'fmcg'),
    ('paint',               'fmcg'),
    ('pharma',              'pharma'),  ('pharmaceutical', 'pharma'),
    ('drug',                'pharma'),  ('biotech',        'pharma'),
    ('automobile',          'auto'),    ('auto & truck',   'auto'),
    ('two wheeler',         'auto'),    ('four wheeler',   'auto'),
    ('auto component',      'auto_parts'), ('auto parts',  'auto_parts'),
    ('chemical',            'chemical'),
    ('cement',              'cement'),  ('concrete',       'cement'),
    ('steel',               'steel'),   ('iron',           'steel'),
    ('metal',               'metals'),  ('mining',         'metals'),
    ('aluminium',           'metals'),  ('copper',         'metals'),
    ('coal',                'coal'),
    ('oil',                 'oil_gas'), ('petroleum',      'oil_gas'),
    ('refinery',            'oil_gas'), ('gas',            'oil_gas'),
    ('software',            'it_software'), ('saas',       'it_software'),
    ('it services',         'it_services'), ('information technology', 'it_services'),
    ('telecom',             'telecom'), ('wireless',       'telecom'),
    # Electrical equipment — must come BEFORE generic 'power' to avoid false matches
    # (e.g. "CG Power and Industrial Solutions" is an equipment maker, not a utility)
    ('electrical equipment','elec_equip'), ('switchgear',    'elec_equip'),
    ('transformer',         'elec_equip'), ('industrial solutions', 'elec_equip'),
    ('cables',              'elec_equip'), ('wires and cables',     'elec_equip'),
    # Power utilities / generators — require context words to avoid matching equipment cos
    ('power generation',    'power'),   ('power plant',    'power'),
    ('power transmission',  'power'),   ('power distribution', 'power'),
    ('electricity generation','power'), ('electricity distribution','power'),
    ('thermal power',       'power'),   ('hydro power',    'power'),
    ('solar power',         'power'),   ('wind power',     'power'),
    ('power utility',       'power'),   ('utility',        'power'),
    ('renewable',           'power'),   ('electricity',    'power'),
    ('real estate',         'real_estate'), ('realty',     'real_estate'),
    ('construction',        'infra'),   ('infrastructure', 'infra'),
    ('road',                'infra'),   ('port',           'infra'),
    ('hospital',            'healthcare'), ('healthcare',  'healthcare'),
    ('textile',             'textile'), ('apparel',        'textile'),
    ('retail',              'retail'),  ('e-commerce',     'retail'),
    ('food',                'food'),    ('beverage',       'food'),
    ('defence',             'defence'), ('aerospace',      'defence'),
]

# ── NSE sector → Damodaran sub-type — PRIMARY lookup in _resolve_damodaran_sub_type ─
# Keyed on companies.sector (24 values, aligned with sector_benchmarks).
# Exceptions: Healthcare adds hospital override, Oil & Gas adds gas_utility override
# (both inlined in _resolve_damodaran_sub_type, not via keyword scan).
NSE_SECTOR_TO_SUBTYPE: Dict[str, str] = {
    'Banks':                             'deposit_bank',   # Bank (Money Center), levered direct
    'Finance':                           'nbfc',           # Financial Svcs. (Non-bank & Insurance)
    'Insurance':                         'ins_life',       # Insurance (Life)
    'Information Technology':            'it_software',    # Software (System & Application)
    'Healthcare':                        'pharma',         # Drugs (Pharmaceutical)
    'Automobile and Auto Components':    'auto',           # Auto & Truck
    'Chemicals':                         'chemical',       # Chemical (Specialty)
    'Capital Goods':                     'elec_equip',     # Electrical Equipment
    'Metals & Mining':                   'metals',         # Metals & Mining
    'Oil, Gas & Consumable Fuels':       'oil_gas',        # Oil/Gas (Integrated)
    'Realty':                            'real_estate',    # Real Estate (Development)
    'Construction':                      'infra',          # Engineering/Construction
    'Construction Materials':            'build_mat',      # Building Materials
    'Consumer Durables':                 'consumer_dur',   # Electronics (Consumer & Office)
    'Fast Moving Consumer Goods':        'fmcg_food',      # Food Processing
    'Consumer Services':                 'general',        # Business & Consumer Services
    'Telecommunication':                 'telecom',        # Telecom. Services
    'Power':                             'power',          # Power
    'Textiles':                          'textile',        # Apparel
    'Media, Entertainment & Publication':'media_ent',      # Entertainment
    'Forest Materials':                  'forest_mat',     # Paper/Forest Products
    'Diversified':                       'diversified_fin',# Diversified
    'Services':                          'general',        # Business & Consumer Services
    'Utilities':                         'utility',        # Utility (General)
}

# Keep for import compatibility only — no longer used in logic
_CTYPE_DEFAULT_SUBTYPE: Dict[str, str] = {}

# ── Keep SECTOR_BETAS as absolute last-resort fallback only ─────────────────
SECTOR_BETAS: Dict[str, float] = {
    'Manufacturing': 1.00, 'Banks': 0.70, 'SaaS': 1.10,
    'Real Estate': 0.85,   'Commodities': 1.20, 'Infrastructure': 0.70,
    'Startups': 1.40,      'Holding Companies': 0.75,
    'Insurance': 0.57,     'AssetMgmt': 0.90,
}

# Remove old SUBSECTOR_BETA_KEYWORDS — replaced by Damodaran lookup
SUBSECTOR_BETA_KEYWORDS: List[tuple] = []   # kept for import compatibility

SECTOR_BENCHMARKS = {
    'Manufacturing':     {'pe': 22.0, 'ev_ebitda': 12.0, 'pb': 3.0, 'ev_rev': 2.5},
    'Banks':             {'pe': 15.0, 'ev_ebitda': 10.0, 'pb': 2.0, 'ev_rev': 4.0},
    'SaaS':              {'pe': 30.0, 'ev_ebitda': 20.0, 'pb': 5.0, 'ev_rev': 5.0},
    'Real Estate':       {'pe': 20.0, 'ev_ebitda': 15.0, 'pb': 2.5, 'ev_rev': 3.0},
    'Commodities':       {'pe': 10.0, 'ev_ebitda':  7.0, 'pb': 1.5, 'ev_rev': 1.5},
    'Infrastructure':    {'pe': 18.0, 'ev_ebitda': 10.0, 'pb': 2.5, 'ev_rev': 3.0},
    'Startups':          {'pe': 50.0, 'ev_ebitda': 30.0, 'pb': 8.0, 'ev_rev': 8.0},
    'Holding Companies': {'pe': 18.0, 'ev_ebitda': 12.0, 'pb': 1.5, 'ev_rev': 2.0},
    # Separate types per Damodaran — not bundled with Banks
    'Insurance':         {'pe': 22.0, 'ev_ebitda': 15.0, 'pb': 3.0, 'ev_rev': 3.0},
    'AssetMgmt':         {'pe': 25.0, 'ev_ebitda': 18.0, 'pb': 5.0, 'ev_rev': 6.0},
}

# Populated at import time by _load_sector_benchmarks_from_db; holds raw
# sector_benchmarks rows for granular per-sector P/E lookups at analysis time.
_SECTOR_BENCHMARKS_RAW: Dict = {}

# Populated at import time: maps NSE ticker → companies.sector.
# companies.sector is the direct key into sector_benchmarks.
_COMPANIES_SECTOR_MAP: Dict[str, str] = {}

# ── Keyword rules for granular Screener.in sector inference ───────────────────
# These must stay in sync with india_market._SCREENER_SECTOR_RULES.
# Used when companies.sector is NULL (most of the DB) to infer the sector
# from the company name so per-sector P/E benchmarks are used correctly.
_INFER_SECTOR_RULES = [
    ('Insurance',             ['life insurance', 'general insurance', 'health insurance', 'reinsurance']),
    ('Asset Management',      ['asset management', 'mutual fund', ' amc ']),
    ('Investment Banking & Brokerage', ['brokerage', 'stock broker', 'angel one', 'motilal oswal', 'iifl securities']),
    ('Private Banks',         ['hdfc bank', 'icici bank', 'axis bank', 'kotak mahindra bank',
                                'indusind bank', 'yes bank', 'rbl bank', 'federal bank',
                                'idfc first bank', 'au small finance bank',
                                'ujjivan small finance', 'equitas small finance',
                                'suryoday small finance', 'esaf small finance']),
    ('Public Banks',          ['state bank of india', 'bank of baroda', 'canara bank',
                                'punjab national bank', 'union bank of india',
                                'bank of india', 'central bank', 'indian bank',
                                'uco bank', 'bank of maharashtra', 'indian overseas bank']),
    ('Home Financing',        ['housing finance', 'home finance', 'pnb housing',
                                'can fin homes', 'aavas financiers', 'home first finance', 'aptus value']),
    ('Consumer Finance',      ['bajaj finance', 'shriram finance', 'muthoot finance',
                                'manappuram', 'chola', 'mahindra finance',
                                'mahindra & mahindra financial', 'm&m financial',
                                'gold loan', 'microfinance']),
    ('Specialized Finance',   ['power finance', 'rec limited', 'irfc', 'hudco']),
    ('IT Services & Consulting', ['infosys', 'tata consultancy', 'wipro', 'hcl tech',
                                   'tech mahindra', 'mphasis', 'persistent systems',
                                   'coforge', 'ltimindtree', 'l&t technology', 'cyient',
                                   'kpit tech', 'zensar', 'mastek', 'birlasoft',
                                   'information technology', 'it services', 'software services']),
    ('Pharmaceuticals',       ['sun pharma', 'dr reddy', 'cipla', 'lupin', 'torrent pharma',
                                'aurobindo', 'glenmark', 'ipca', 'alkem', 'abbott india',
                                'pfizer', 'sanofi', 'zydus', 'mankind pharma', 'ajanta pharma',
                                'pharmaceuticals', 'pharma ltd', 'pharma limited']),
    ('Hospitals & Diagnostic Centres', ['apollo hospitals', 'fortis healthcare', 'max healthcare',
                                         'narayana hrudayalaya', 'rainbow children', 'kims hospital',
                                         'metropolis health', 'dr lal pathlabs', 'thyrocare',
                                         'hospital', 'diagnostic']),
    ('Automobiles',           ['maruti suzuki', 'tata motors', 'mahindra & mahindra',
                                'hero motocorp', 'bajaj auto', 'eicher motors',
                                'tvs motor', 'force motors', 'ashok leyland',
                                'escorts kubota', 'sml isuzu', 'atul auto',
                                'automobile', 'motor company']),
    ('Auto Parts',            ['bosch ltd', 'motherson', 'minda industries', 'endurance tech',
                                'schaeffler', 'skf india', 'exide', 'amara raja', 'suprajit',
                                'craftsman automation', 'auto parts', 'auto component']),
    ('Tires & Rubber',        ['mrf ltd', 'apollo tyres', 'ceat ltd', 'balkrishna',
                                'jk tyre', 'goodyear india', 'tyres', 'tires']),
    ('Specialty Chemicals',   ['pidilite', 'srf limited', 'navin fluorine', 'aarti industries',
                                'clean science', 'deepak nitrite', 'fine organics',
                                'galaxy surfactants', 'vinati organics', 'specialty chemicals']),
    ('Paints',                ['asian paints', 'berger paints', 'kansai nerolac',
                                'akzo nobel', 'indigo paints', 'paints']),
    ('Fertilizers & Agro Chemicals', ['coromandel', 'chambal fertilizers', 'deepak fertilizers',
                                       'fertilizer', 'fertilisers', 'agro chemicals']),
    ('FMCG - Personal Products', ['hindustan unilever', 'colgate', 'marico', 'dabur',
                                    'emami', 'godrej consumer', 'jyothy labs']),
    ('FMCG - Foods',          ['nestle india', 'britannia', 'tata consumer', 'varun beverages',
                                'jubilant foodworks', 'bectors', 'prataap snacks']),
    ('Fast Moving Consumer Goods', ['itc limited']),
    ('Cement',                ['ultratech cement', 'shree cement', 'acc limited',
                                'ambuja cements', 'jk cement', 'ramco cements', 'birla corp',
                                'cement limited', 'cement company']),
    ('Iron & Steel',          ['tata steel', 'jsw steel', 'jindal steel', 'sail',
                                'steel authority', 'steel limited']),
    ('Metals - Aluminium',    ['hindalco', 'nalco', 'vedanta', 'aluminium']),
    ('Mining - Coal',         ['coal india', 'singareni']),
    ('Oil & Gas - Exploration & Production', ['ongc', 'oil india', 'oil & natural gas']),
    ('Oil & Gas - Refining & Marketing',     ['reliance industries', 'bpcl', 'hpcl', 'ioc',
                                               'mangalore refinery']),
    ('Oil Gas & Consumable Fuels',           ['petronet lng', 'gail india', 'igl', 'mgl',
                                               'adani total gas']),
    ('Power Generation',      ['ntpc', 'adani power', 'tata power', 'torrent power',
                                'cesc', 'nhpc', 'sjvn']),
    ('Renewable Energy',      ['adani green', 'renewable energy', 'solar energy']),
    ('Capital Goods',         ['larsen & toubro', 'bhel', 'thermax',
                                'cummins india', 'bharat forge',
                                'capital goods', 'heavy engineering']),
    ('Electrical Components & Equipments', ['polycab', 'havells', 'finolex cables',
                                              'v-guard', 'orient electric', 'crompton',
                                              'cg power', 'abb india', 'siemens',
                                              'schneider electric', 'voltamp',
                                              'transformers and rectifiers',
                                              'electrical equipment', 'switchgear',
                                              'power electronics']),
    ('Realty',                ['dlf', 'godrej properties', 'oberoi realty', 'prestige',
                                'brigade enterprises', 'sobha', 'macrotech', 'lodha',
                                'mahindra lifespace', 'realty', 'real estate']),
    ('Telecom Services',      ['bharti airtel', 'vodafone idea', 'indus towers']),
    ('Logistics',             ['container corporation', 'blue dart', 'delhivery', 'logistics']),
    ('Airlines',              ['interglobe aviation', 'spicejet', 'air india', 'airline', 'airways']),
    ('Consumer Durables',     ['dixon technologies', 'amber enterprises', 'voltas', 'blue star',
                                'whirlpool', 'consumer durables']),
    ('Retail - Department Stores', ['avenue supermarts', 'dmart', 'trent', 'shoppers stop']),
    ('Hotels, Resorts & Cruise Lines', ['indian hotels', 'ihcl', 'lemon tree', 'hotel', 'hospitality']),
]


def _infer_screener_sector(company_name: str, sector: str = '', industry: str = '') -> str:
    """
    Infer the granular Screener.in sector name from company name / sector / industry text.
    Returns the sector string (e.g. 'Automobiles', 'Pharmaceuticals', 'Private Banks').
    Returns empty string when no confident match found (caller should fall back to ctype).
    """
    text = ' '.join(filter(None, [company_name, sector, industry])).lower()
    for screener_sector, keywords in _INFER_SECTOR_RULES:
        if any(kw in text for kw in keywords):
            return screener_sector
    return ''




def get_sector_pe_benchmark(screener_sector: str, ctype: str,
                             company_name: str = '', ticker: str = '') -> float:
    """
    Return the data-driven median P/E for a company.

    Lookup order (stops at first hit):
      1. companies.sector from DB  → sector_benchmarks pe_median  (primary, data-driven)
      2. _MARKET sentinel          → market-wide median fallback
      3. Hardcoded SECTOR_BENCHMARKS default                       (last resort)

    The companies.sector values (e.g. 'Financial Services', 'Information Technology')
    match sector_benchmarks.sector exactly — no name inference or ctype mapping needed.
    """
    # Step 1 — look up this ticker's sector from the companies table
    nse_sector = _COMPANIES_SECTOR_MAP.get((ticker or '').upper())
    if nse_sector:
        v = _SECTOR_BENCHMARKS_RAW.get(nse_sector, {}).get('pe_median')
        if v and 5 <= v <= 100:
            return round(v, 1)

    # Step 2 — market-wide sentinel
    v = _SECTOR_BENCHMARKS_RAW.get('_MARKET', {}).get('pe_median')
    if v and 5 <= v <= 100:
        return round(v, 1)

    # Step 3 — absolute last resort: hardcoded ctype default
    return SECTOR_BENCHMARKS.get(ctype, {}).get('pe', 22.0)


def get_sector_ev_ebitda_benchmark(screener_sector: str, ctype: str,
                                    company_name: str = '', ticker: str = '') -> float:
    """
    Return the data-driven median EV/EBITDA for a company.
    Same 3-level lookup as get_sector_pe_benchmark.
    """
    nse_sector = _COMPANIES_SECTOR_MAP.get((ticker or '').upper())
    if nse_sector:
        v = _SECTOR_BENCHMARKS_RAW.get(nse_sector, {}).get('ev_ebitda_median')
        if v and 2 <= v <= 50:
            return round(v, 1)

    # Fallback to hardcoded ctype default (no _MARKET sentinel for EV/EBITDA)
    return SECTOR_BENCHMARKS.get(ctype, {}).get('ev_ebitda', 12.0)


# ── Auto-load data-driven P/E / EV/EBITDA benchmarks from local DB ─────────────
# Runs once at import time. Silently skips if the DB is absent (e.g. cloud deploy).
# Updates SECTOR_BENCHMARKS in-place with actual NSE median multiples.
def _try_bootstrap_sector_benchmarks() -> None:
    import os
    _here = os.path.dirname(os.path.abspath(__file__))   # …/era-agentic/equity_analyst
    candidates = [
        os.environ.get("LOCAL_DB_PATH", ""),
        os.path.join(_here, "..", "..", "india_market.duckdb"),   # Intrynsic/india_market.duckdb
        os.path.join(_here, "..", "india_market.duckdb"),         # era-agentic/india_market.duckdb
        os.path.join(_here, "india_market.duckdb"),               # equity_analyst/india_market.duckdb
    ]
    # Also try db_config.py if available (it knows the authoritative DB path)
    try:
        import sys, os as _os
        sys.path.insert(0, _os.path.join(_here, ".."))
        import db_config as _dbc
        candidates.insert(1, _dbc.LOCAL_DB_PATH)
    except Exception:
        pass
    for p in candidates:
        if not p:
            continue
        p = p.strip()
        if p and os.path.exists(p) and os.path.getsize(p) > 1_000_000:
            _load_sector_benchmarks_from_db(os.path.abspath(p))
            return

# Forward reference — _load_sector_benchmarks_from_db is defined later in this file.
# We register the bootstrap call and invoke it at the end of module init (see below).
_SECTOR_BENCHMARK_BOOTSTRAP_PENDING = True

SECTOR_KEYWORDS = {
    # Checked in order — first match wins.
    # Two tiers of keywords:
    #   1. Sector-description phrases (match NSE/Screener sector field when present)
    #   2. Company-name words (match when sector is NULL — covers ~2,300 companies
    #      in the DB whose NSE EQUITY_L.csv entry has no sector data)
    # NSE sector labels vary: "Banks", "Finance", "Financial Services", "Insurance".
    'Insurance':         ['life insurance', 'general insurance', 'health insurance',
                          'reinsurance', 'insurance broker'],
    'AssetMgmt':         ['asset management', 'mutual fund', 'wealth management',
                          'brokerage', 'capital market', 'stock broker',
                          'investment banking'],
    'Banks':             ['bank', 'banking', 'nbfc', 'financial services',
                          'microfinance', 'housing finance',
                          'lending', 'credit',
                          'non banking', 'gold loan',
                          ],
    'Real Estate':       ['realty', 'real estate', 'construction developer',
                          'housing developer', 'property developer'],
    'Commodities':       ['steel', 'metals & mining', 'mining', 'aluminium', 'aluminum',
                          'copper', 'zinc', 'coal', 'crude oil', 'petroleum refinery',
                          'cement', 'fertiliser', 'fertilizer',
                          # Name-level words: catches JSW Steel, Hindalco, Coal India etc.
                          'hindalco', 'hindustan zinc', 'hindustan copper',
                          ],
    'Infrastructure':    ['power generation', 'electricity utility', 'energy utility',
                          'road developer', 'port operator', 'airport operator',
                          'telecom', 'transmission',
                          # Name-level words: catch companies whose names describe
                          # their business but whose sector is NULL in the DB.
                          'renewable energy', 'green energy', 'wind energy',
                          'solar energy', 'clean energy',
                          'airports infrastructure', 'airport infrastructure',
                          'infrastructure developers', 'infrastructure limited',
                          'aviation limited',          # e.g. InterGlobe Aviation
                          'wireless', 'broadband',
                          ],
    'Holding Companies': ['holding company', 'investment holding', 'diversified',
                          'conglomerate',
                          # Name-level: "Holdings & Investment", "Investment Corporation"
                          'holdings & investment', 'investment corporation',
                          ],
    'SaaS':              ['information technology', 'it services', 'software services',
                          'computer software', 'saas', 'edtech', 'fintech', 'e-commerce'],
    'Pharma':            ['pharmaceutical', 'pharma', 'biotech', 'biotechnology',
                          'life sciences', 'drug', 'medicine', 'formulation',
                          'hospital', 'diagnostic', 'healthcare', 'medical devices',
                          # Name-level: catches Divi's Laboratories, Cipla, etc.
                          'laboratories', 'lifesciences'],
    'Manufacturing':     ['automobile', 'auto component', 'chemical',
                          'fmcg', 'consumer goods', 'textile', 'food processing',
                          'paint', 'plastic', 'rubber', 'glass', 'ceramics',
                          'engineering', 'capital goods', 'machinery', 'defence',
                          'tobacco'],
}

# ── Hardcoded overrides for companies whose sector label is ambiguous ─────────
# NSE tags many NBFCs simply as "Finance" — one word — which is too short
# to reliably substring-match without also catching unrelated things.
# Add the NSE ticker symbol (upper-case) and the correct company type here.
TICKER_TYPE_OVERRIDES: Dict[str, str] = {
    # NBFCs
    'BAJFINANCE':   'Banks',
    'BAJAJFINSV':   'Holding Companies',   # holding co for Bajaj Finserv group
    'CHOLAFIN':     'Banks',
    'M&MFIN':       'Banks',
    'MUTHOOTFIN':   'Banks',
    'MANAPPURAM':   'Banks',
    'SHRIRAMFIN':   'Banks',
    'LICHSGFIN':    'Banks',
    'PNBHOUSING':   'Banks',
    'CANFINHOME':   'Banks',
    'AAVAS':        'Banks',
    'HOMEFIRST':    'Banks',
    'APTUS':        'Banks',
    'CREDITACC':    'Banks',
    'SPANDANA':     'Banks',
    'UGROCAP':      'Banks',
    'FIVESTAR':     'Banks',
    # Insurance — separate ctype; Damodaran recommends Embedded Value (EV) model;
    # we proxy with P/B + Excess Return + DDM pending EV implementation
    'SBILIFE':      'Insurance',
    'HDFCLIFE':     'Insurance',
    'ICICIPRULI':   'Insurance',
    'LICI':         'Insurance',
    'STARHEALTH':   'Insurance',
    'NIACL':        'Insurance',
    'GICRE':        'Insurance',
    # AMCs & Brokers — capital-light; P/E + EV/EBITDA are the right multiples
    'HDFCAMC':      'AssetMgmt',
    'NIPPONLIFE':   'AssetMgmt',
    'UTIAMC':       'AssetMgmt',
    'ANGELONE':     'AssetMgmt',
    'ICICISGP':     'AssetMgmt',
    # Infrastructure Finance — these borrow and lend (NBFC-like); use Banks models
    # (P/B + Excess Return, DDM, Bank FCFE DCF) — NOT FCFF/WACC which assumes
    # debt is financing, not raw material
    'PFC':          'Banks',
    'RECLTD':       'Banks',
    'IRFC':         'Banks',
    'HUDCO':        'Banks',
    # IT / SaaS — NSE sector is NULL for these in the DB; override explicitly
    'INFY':         'SaaS',
    'TCS':          'SaaS',
    'WIPRO':        'SaaS',
    'HCLTECH':      'SaaS',
    'TECHM':        'SaaS',
    'LTIM':         'SaaS',    # LTIMindtree
    'LTTS':         'SaaS',    # L&T Technology Services
    'PERSISTENT':   'SaaS',
    'COFORGE':      'SaaS',
    'MPHASIS':      'SaaS',
    'KPITTECH':     'SaaS',
    'TATAELXSI':    'SaaS',
    'HEXAWARE':     'SaaS',
    'OFSS':         'SaaS',    # Oracle Financial Services Software
    'MASTECH':      'SaaS',
    'NIITTECH':     'SaaS',
    'ZENSAR':       'SaaS',
    'BIRLASOFT':    'SaaS',
    'CYIENT':       'SaaS',
    'SONATSOFTW':   'SaaS',
    'RATEGAIN':     'SaaS',
    'ZOMATO':       'SaaS',
    'NAUKRI':       'SaaS',    # Info Edge
    'INFOEDGE':     'SaaS',
    'POLICYBZR':    'SaaS',
    'PAYTM':        'SaaS',
    # Telecom — 'telecom' keyword only matches sector field; names like "Bharti Airtel"
    # and "Vodafone Idea" contain no SECTOR_KEYWORDS match
    'BHARTIARTL':   'Infrastructure',
    'IDEA':         'Infrastructure',
    'MTNL':         'Infrastructure',
    'TATACOMM':     'Infrastructure',   # Tata Communications
    'TEJASNET':     'Infrastructure',   # Tejas Networks
    # Renewable energy & power infrastructure
    'SUZLON':       'Infrastructure',
    'ADANIGREEN':   'Infrastructure',
    'INDIGRID':     'Infrastructure',   # IndiGrid InvIT — power transmission
    'POWERNHDC':    'Infrastructure',
    'KPIGREEN':     'Infrastructure',
    'WAAREEENR':    'Infrastructure',   # Waaree Energies
    'PREMIERE':     'Infrastructure',
    'GREENKO':      'Infrastructure',
    # Ports, airports, roads
    'ADANIPORTS':   'Infrastructure',
    'GMRINFRA':     'Infrastructure',   # GMR Airports Infrastructure
    'GMRAIRPORT':   'Infrastructure',
    'IRB':          'Infrastructure',
    'ASHOKA':       'Infrastructure',   # Ashoka Buildcon
    'KNRCON':       'Infrastructure',   # KNR Constructions
    'PNCINFRA':     'Infrastructure',   # PNC Infratech
    'HGINFRA':      'Infrastructure',   # H.G. Infra Engineering
    'GPPL':         'Infrastructure',   # Gujarat Pipavav Port
    # Renewable energy finance (NBFC — same bucket as PFC/REC)
    'IREDA':        'Banks',
    # Holding companies — SOTP is the right valuation method
    'ADANIENT':     'Holding Companies',   # Adani Enterprises: holding + operating
    'TATAINVEST':   'Holding Companies',   # Tata Investment Corporation
    'MAHINDCIE':    'Holding Companies',   # Mahindra CIE Automotive holding
    'KARURVYSYA':   'Banks',              # Karur Vysya Bank (name has no 'bank')
    # Oil & Gas — NSE sector is NULL in DB; these would otherwise fall to Manufacturing
    'RELIANCE':     'Commodities',   # O2C + petrochemicals dominant; also Jio/Retail
    'ONGC':         'Commodities',
    'BPCL':         'Commodities',
    'HPCL':         'Commodities',
    'IOC':          'Commodities',
    'IOCL':         'Commodities',
    'MGL':          'Commodities',
    'IGL':          'Commodities',
    'GAIL':         'Commodities',
    'PETRONET':     'Commodities',
    'CASTROLIND':   'Commodities',
    # Pharmaceuticals — NSE sector may be NULL or 'Pharmaceuticals'; override to Pharma
    'SUNPHARMA':    'Pharma',
    'CIPLA':        'Pharma',
    'DRREDDY':      'Pharma',
    'LUPIN':        'Pharma',
    'TORNTPHARM':   'Pharma',
    'DIVISLAB':     'Pharma',
    'AUROPHARMA':   'Pharma',
    'BIOCON':       'Pharma',
    'ABBOTINDIA':   'Pharma',
    'IPCALAB':      'Pharma',
    'ALKEM':        'Pharma',
    'GLENMARK':     'Pharma',
    'NATCOPHARM':   'Pharma',
    'AJANTPHARM':   'Pharma',
    'GRANULES':     'Pharma',
    'ZYDUSLIFE':    'Pharma',
    'PFIZER':       'Pharma',
    'SANOFI':       'Pharma',
    'LAURUSLABS':   'Pharma',
    'JUBLPHARMA':   'Pharma',
    'SUNPHARMA':    'Pharma',
    'CONCRD':       'Pharma',
    # Hospitals & healthcare services
    'APOLLOHOSP':   'Pharma',
    'MAXHEALTH':    'Pharma',
    'FORTIS':       'Pharma',
    'METROPOLIS':   'Pharma',
    'DRLAPATH':     'Pharma',
    'THYROCARE':    'Pharma',
    'HCG':          'Pharma',
    'KIMS':         'Pharma',
    'RAINBOW':      'Pharma',
    'MEDANTA':      'Pharma',
}


# ── Shares outstanding overrides ──────────────────────────────────────────────
# Used when the DB shares_outstanding is known to be wrong.
# Values are in CRORES (1 Cr = 10 million shares).
# Update via: NSE/BSE official shareholding disclosures.
#
# NOTE on CGPOWER: DB has ~152.75 Cr shares; NSE filing (Apr 2026) confirms
# 157.49 Cr shares of ₹2 face value. DB is within ~3% — no override needed.
TICKER_SHARES_OVERRIDE: Dict[str, float] = {
    # CG Power: 1,57,49,36,749 shares of Rs.2 FV each.
    # Source: NSE shareholding pattern filing, Apr 17 2026.
    # Pinned here because the DB value (derived from PAT/Screener EPS) drifts
    # slightly each year as small ESOP dilutions occur.
    'CGPOWER': 157.49,
}


VALUATION_METHODS = {
    'Pharma':            ['DCF', 'EV/EBITDA', 'P/E Multiple'],
    'Manufacturing':     ['DCF', 'EV/EBITDA', 'P/E Multiple'],
    'Banks':             ['P/B + Excess Return', 'DDM', 'Bank FCFE DCF'],
    'SaaS':              ['DCF', 'EV/Revenue', 'EV/EBITDA'],
    'Real Estate':       ['NAV', 'EV/EBITDA'],
    'Commodities':       ['DCF', 'EV/EBITDA', 'EV/EBIT', 'P/E Multiple'],
    'Infrastructure':    ['DCF', 'EV/EBITDA'],
    'Startups':          ['VC Method', 'EV/Revenue'],
    'Holding Companies': ['SOTP', 'P/B + Excess Return'],
    # Damodaran: insurance requires EV (Embedded Value) model; P/B proxy with explicit caveat
    'Insurance':         ['P/B + Excess Return', 'DDM'],
    # Asset managers are capital-light; P/E and EV/EBITDA are standard
    'AssetMgmt':         ['P/E Multiple', 'EV/EBITDA'],
}

# ── NSE index → equity analyst sector mapping ─────────────────────────────────
# Used to fetch live sector P/E from NSE's allIndices API.
SECTOR_TO_NSE_INDEX: Dict[str, str] = {
    'Banks':             'NIFTY BANK',
    'SaaS':              'NIFTY IT',
    'Real Estate':       'NIFTY REALTY',
    'Commodities':       'NIFTY METAL',
    'Infrastructure':    'NIFTY INFRA',
    # Manufacturing is sub-sector aware — resolved at runtime below
}

# Sub-sector keyword → NSE index (checked in order; first match wins)
MANUFACTURING_SUBSECTOR_INDEX: List[tuple] = [
    ('capital goods',   'NIFTY CAPITAL GOODS'),
    ('engineering',     'NIFTY CAPITAL GOODS'),
    ('machinery',       'NIFTY CAPITAL GOODS'),
    ('defence',         'NIFTY INDIA DEFENCE'),
    ('pharma',          'NIFTY PHARMA'),
    ('healthcare',      'NIFTY HEALTHCARE INDEX'),
    ('automobile',      'NIFTY AUTO'),
    ('auto component',  'NIFTY AUTO'),
    ('fmcg',            'NIFTY FMCG'),
    ('consumer goods',  'NIFTY FMCG'),
    ('tobacco',         'NIFTY FMCG'),
    ('paint',           'NIFTY FMCG'),
    ('food processing', 'NIFTY FMCG'),
    ('chemical',        'NIFTY INDIA MANUFACTURING'),
    ('textile',         'NIFTY INDIA MANUFACTURING'),
]


def fetch_nse_sector_pe(sector_type: str, company_info: dict) -> Tuple[Optional[float], str]:
    """
    Fetch live sector P/E from NSE India's allIndices API.

    Strategy:
      1. Resolve which NSE index matches this sector/sub-sector.
      2. GET https://www.nseindia.com/ first to acquire session cookies.
      3. GET https://www.nseindia.com/api/allIndices and parse the 'pe' field.

    Returns:
        (pe_float, index_name)  — pe_float is None if the fetch failed.
    """
    import time as _time

    # ── 1. Resolve index name ─────────────────────────────────────────────────
    nse_index = SECTOR_TO_NSE_INDEX.get(sector_type)

    if sector_type == 'Manufacturing':
        industry_text = (
            company_info.get('industry', '') + ' ' +
            company_info.get('sector',   '') + ' ' +
            company_info.get('name',     '')
        ).lower()
        for keyword, idx in MANUFACTURING_SUBSECTOR_INDEX:
            if keyword in industry_text:
                nse_index = idx
                break
        if not nse_index:
            nse_index = 'NIFTY INDIA MANUFACTURING'

    if not nse_index:
        return None, ''

    # ── 2. Fetch from NSE ─────────────────────────────────────────────────────
    _headers = {
        'User-Agent': ('Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) '
                       'AppleWebKit/537.36 (KHTML, like Gecko) '
                       'Chrome/124.0.0.0 Safari/537.36'),
        'Accept':          'application/json, text/plain, */*',
        'Accept-Language': 'en-US,en;q=0.9',
        'Referer':         'https://www.nseindia.com/',
    }
    try:
        session = requests.Session()
        # Seed cookies — NSE blocks direct API calls without a prior page visit
        session.get('https://www.nseindia.com/', headers=_headers, timeout=12)
        _time.sleep(1.0)
        resp = session.get(
            'https://www.nseindia.com/api/allIndices',
            headers=_headers, timeout=15
        )
        if resp.status_code != 200:
            return None, nse_index
        for item in resp.json().get('data', []):
            if item.get('index', '').upper() == nse_index.upper():
                pe_val = item.get('pe')
                if pe_val and float(pe_val) > 0:
                    return round(float(pe_val), 1), nse_index
        return None, nse_index
    except Exception:
        return None, nse_index


# ════════════════════════════════════════════════════════════════════════════
# SCREENER.IN DATA FETCHER
# ════════════════════════════════════════════════════════════════════════════

class ScreenerFetcher:
    """Fetches and parses financial data from Screener.in"""

    BASE_URL = "https://www.screener.in/company"
    HEADERS = {
        'User-Agent': ('Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) '
                       'AppleWebKit/537.36 (KHTML, like Gecko) '
                       'Chrome/124.0.0.0 Safari/537.36'),
        'Accept-Language': 'en-US,en;q=0.9',
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
    }

    def __init__(self, ticker: str, consolidated: bool = True):
        self.ticker = ticker.upper().strip()
        self.consolidated = consolidated
        self.soup = None

    def fetch(self) -> Dict:
        url_cons = f"{self.BASE_URL}/{self.ticker}/consolidated/"
        url_stand = f"{self.BASE_URL}/{self.ticker}/"

        for url in ([url_cons, url_stand] if self.consolidated else [url_stand, url_cons]):
            print(f"   Trying: {url}")
            try:
                session = requests.Session()
                resp = session.get(url, headers=self.HEADERS, timeout=30)
                if resp.status_code == 200:
                    self.soup = BeautifulSoup(resp.text, 'lxml')
                    print(f"   ✅ Connected to Screener.in")
                    return self._parse_all(url)
            except Exception as e:
                print(f"   ⚠  {e}")

        print("   ℹ  Using demo data (screener.in not reachable from this environment)")
        return self._demo_data()

    def _num(self, text: str) -> Optional[float]:
        if not text:
            return None
        s = re.sub(r'[₹,\s%]', '', str(text).strip())
        if s.startswith('(') and s.endswith(')'):
            s = '-' + s[1:-1]
        try:
            return float(s)
        except ValueError:
            return None

    def _parse_all(self, url: str) -> Dict:
        return {
            'ticker': self.ticker,
            'url': url,
            'fetch_date': datetime.now().strftime('%Y-%m-%d'),
            'company_info': self._parse_info(),
            'key_metrics': self._parse_top_ratios(),
            'profit_loss': self._parse_section('profit-loss'),
            'balance_sheet': self._parse_section('balance-sheet'),
            'cash_flow': self._parse_section('cash-flow'),
            'ratios': self._parse_section('ratios'),
            'shareholding': self._parse_shareholding(),
        }

    def _parse_info(self) -> Dict:
        info = {}
        h1 = self.soup.find('h1')
        if h1:
            info['name'] = h1.get_text(strip=True)
        # Sector from breadcrumb links
        for a in self.soup.find_all('a', href=True):
            if '/screen/' in a['href']:
                text = a.get_text(strip=True)
                if text and len(text) > 2:
                    info['sector'] = text
                    break
        # About blurb
        about = self.soup.find('div', class_=lambda c: c and 'about' in c.lower())
        if about:
            info['about'] = about.get_text(' ', strip=True)[:600]
        return info

    def _parse_top_ratios(self) -> Dict:
        metrics = {}
        ul = self.soup.find('ul', id='top-ratios')
        if not ul:
            return metrics
        for li in ul.find_all('li'):
            spans = li.find_all('span')
            if len(spans) < 2:
                continue
            name = spans[0].get_text(strip=True).lower()
            val  = self._num(spans[-1].get_text(strip=True))
            if val is None:
                continue
            if 'market cap' in name or 'mkt cap' in name:
                metrics['market_cap_cr'] = val
            elif 'current price' in name:
                metrics['current_price'] = val
            elif '52w high' in name or ('high' in name and '52' in name):
                metrics['high_52w'] = val
            elif '52w low' in name or ('low' in name and '52' in name):
                metrics['low_52w'] = val
            elif name.strip() == 'p/e' or name.strip() == 'stock p/e':
                metrics['pe_ratio'] = val
            elif 'book value' in name:
                metrics['book_value'] = val
            elif 'dividend yield' in name:
                metrics['dividend_yield'] = val
            elif 'roce' in name:
                metrics['roce'] = val
            elif name.strip() == 'roe':
                metrics['roe'] = val
            elif 'face value' in name:
                metrics['face_value'] = val
            elif name.strip() == 'debt':
                metrics['debt_cr'] = val
            elif 'eps' in name:
                metrics['eps'] = val
        return metrics

    def _parse_section(self, section_id: str) -> Dict:
        sec = self.soup.find('section', id=section_id)
        if not sec:
            return {'headers': [], 'rows': {}}
        tbl = sec.find('table', class_='data-table') or sec.find('table')
        if not tbl:
            return {'headers': [], 'rows': {}}

        # Headers
        headers = []
        thead = tbl.find('thead')
        if thead:
            hrow = thead.find('tr')
            if hrow:
                headers = [th.get_text(strip=True) for th in hrow.find_all(['th', 'td'])]

        # Rows
        rows = {}
        tbody = tbl.find('tbody')
        if tbody:
            for tr in tbody.find_all('tr'):
                cells = tr.find_all(['td', 'th'])
                if not cells:
                    continue
                rname = re.sub(r'[+\-]$', '', cells[0].get_text(separator=' ', strip=True)).strip()
                vals  = [self._num(c.get_text(strip=True)) for c in cells[1:]]
                if rname:
                    rows[rname] = vals

        return {'headers': headers[1:], 'rows': rows}

    def _parse_shareholding(self) -> Dict:
        sec = self.soup.find('section', id='shareholding')
        if not sec:
            return {}
        data = {}
        tbl = sec.find('table')
        if not tbl:
            return data
        for tr in (tbl.find('tbody') or tbl).find_all('tr'):
            cells = tr.find_all(['td', 'th'])
            if len(cells) >= 2:
                name = cells[0].get_text(strip=True)
                vals = [self._num(c.get_text(strip=True)) for c in cells[1:]]
                valid = [v for v in vals if v is not None]
                if name and valid:
                    data[name] = valid[-1]
        return data

    def _demo_data(self) -> Dict:
        """Demo data for RELIANCE-like Manufacturing company"""
        return {
            'ticker': self.ticker,
            'url': f"{self.BASE_URL}/{self.ticker}/",
            'fetch_date': datetime.now().strftime('%Y-%m-%d'),
            'company_info': {
                'name': f'{self.ticker} Limited (Demo)',
                'sector': 'diversified',
                'about': 'A large Indian conglomerate with interests across petrochemicals, refining, retail and telecom.'
            },
            'key_metrics': {
                'market_cap_cr': 1950000,
                'current_price': 2890,
                'pe_ratio': 25.3,
                'book_value': 1080,
                'dividend_yield': 0.35,
                'roce': 12.4,
                'roe': 9.8,
                'high_52w': 3217,
                'low_52w': 2220,
                'eps': 114.2,
                'face_value': 10,
                'debt_cr': 295000,
            },
            'profit_loss': {
                'headers': ['Mar 2019', 'Mar 2020', 'Mar 2021', 'Mar 2022', 'Mar 2023', 'Mar 2024'],
                'rows': {
                    'Sales':                [622809, 611645, 486326, 721634, 876215, 918354],
                    'Expenses':             [554236, 543451, 432987, 641423, 777432, 812543],
                    'Operating Profit':     [ 68573,  68194,  53339,  80211,  98783, 105811],
                    'OPM %':               [  11.0,   11.1,   11.0,   11.1,   11.3,   11.5],
                    'Other Income':         [ 10234,  11567,  13456,  15678,  18234,  21456],
                    'Interest':             [ 22456,  24567,  21345,  19876,  17654,  15432],
                    'Depreciation':         [ 28765,  31234,  33456,  35678,  37890,  40123],
                    'Profit before tax':    [ 27586,  23960,  11994,  40335,  61473,  71712],
                    'Tax %':               [  26.1,   25.8,   24.5,   25.2,   25.0,   24.8],
                    'Net Profit':           [ 20388,  17771,   9050,  30150,  46103,  53937],
                    'EPS in Rs':           [  32.1,   28.0,   14.3,   44.8,   68.4,   79.8],
                    'Dividend Payout %':   [  15.0,   14.0,    8.0,   16.0,   18.0,   19.0],
                }
            },
            'balance_sheet': {
                'headers': ['Mar 2019', 'Mar 2020', 'Mar 2021', 'Mar 2022', 'Mar 2023', 'Mar 2024'],
                'rows': {
                    'Share Capital':            [  6339,   6762,   6762,   6762,   6766,   6766],
                    'Reserves':                 [348021, 498234, 568432, 652341, 721456, 798432],
                    'Borrowings':               [282435, 312567, 271234, 240123, 218765, 195432],
                    'Other Liabilities':        [ 98765, 112345, 108432, 125678, 143210, 158432],
                    'Total Liabilities':        [735560, 929908, 954860,1024904,1090197,1159062],
                    'Fixed Assets':             [467234, 554321, 591234, 624321, 658432, 692345],
                    'Capital Work in Progress': [ 98765, 102345,  87654,  72345,  61234,  52345],
                    'Investments':              [ 89012, 102345, 123456, 143210, 165432, 185432],
                    'Other Assets':             [ 80549, 170897, 152516, 185028, 205099, 228940],
                    'Total Assets':             [735560, 929908, 954860,1024904,1090197,1159062],
                }
            },
            'cash_flow': {
                'headers': ['Mar 2019', 'Mar 2020', 'Mar 2021', 'Mar 2022', 'Mar 2023', 'Mar 2024'],
                'rows': {
                    'Cash from Operations': [ 65432,  71234,  58765,  82345,  98765, 110234],
                    'Cash from Investing':  [-89012, -72345, -45678, -52345, -61234, -65432],
                    'Cash from Financing':  [ 35678,  12345,  -8765, -18765, -28765, -32456],
                    'Net Cash Flow':        [ 12098,  11234,   4322,  11235,   8766,  12346],
                }
            },
            'ratios': {
                'headers': ['Mar 2019', 'Mar 2020', 'Mar 2021', 'Mar 2022', 'Mar 2023', 'Mar 2024'],
                'rows': {
                    'Debtor Days':          [42, 40, 36, 38, 37, 36],
                    'Inventory Days':       [28, 30, 25, 27, 26, 25],
                    'Days Payable':         [48, 50, 45, 47, 46, 45],
                    'Working Capital Days': [18, 16, 14, 15, 14, 13],
                    'ROCE %':              [9.2, 8.8, 6.5, 9.8, 11.2, 12.4],
                }
            },
            'shareholding': {
                'Promoters': 50.3,
                'FIIs': 22.4,
                'DIIs': 15.2,
                'Public': 12.1,
            }
        }


# ════════════════════════════════════════════════════════════════════════════
# COMPANY CLASSIFIER
# ════════════════════════════════════════════════════════════════════════════

def classify_company(company_info: Dict) -> str:
    """
    Classify a company into one of the valuation buckets.

    Priority order:
      1. Hardcoded TICKER_TYPE_OVERRIDES — handles ambiguous NSE sector labels
         (e.g. NBFCs tagged as "Finance", infra-NBFCs tagged as "Infrastructure")
      2. Exact sector-field keyword match (most reliable signal)
      3. Bare "finance" / "financial" word in sector — catches NSE sector = "Finance"
         without matching things like "Infrastructure Finance" in the name field
      4. Name + about combined keyword match
      5. Default: Manufacturing
    """
    ticker = company_info.get('ticker', '').upper().strip()
    sector = company_info.get('sector', '').lower().strip()
    name   = company_info.get('name',   '').lower()
    about  = company_info.get('about',  '').lower()[:300]

    # ── 1. Hardcoded ticker override (highest priority) ───────────────────────
    if ticker and ticker in TICKER_TYPE_OVERRIDES:
        return TICKER_TYPE_OVERRIDES[ticker]

    # -- 1b. Direct NSE-sector -> ctype map (clean 24-sector taxonomy) ---------
    _NSE_SECTOR_TO_CTYPE = {
        'banks': 'Banks', 'finance': 'Banks', 'insurance': 'Insurance',
        'information technology': 'SaaS', 'healthcare': 'Pharma',
        'power': 'Infrastructure', 'utilities': 'Infrastructure',
        'telecommunication': 'Infrastructure', 'construction': 'Infrastructure',
        'oil, gas & consumable fuels': 'Commodities', 'metals & mining': 'Commodities',
        'realty': 'Real Estate', 'diversified': 'Holding Companies',
        'capital goods': 'Manufacturing', 'automobile and auto components': 'Manufacturing',
        'chemicals': 'Manufacturing', 'fast moving consumer goods': 'Manufacturing',
        'textiles': 'Manufacturing', 'forest materials': 'Manufacturing',
        'construction materials': 'Manufacturing', 'consumer durables': 'Manufacturing',
        'consumer services': 'Manufacturing',
        'media, entertainment & publication': 'Manufacturing', 'services': 'Manufacturing',
    }
    if sector in _NSE_SECTOR_TO_CTYPE:
        return _NSE_SECTOR_TO_CTYPE[sector]

    # ── 2. Sector-field keyword match ─────────────────────────────────────────
    for company_type, keywords in SECTOR_KEYWORDS.items():
        for kw in keywords:
            if kw in sector:
                return company_type

    # ── 3. Bare financial/insurance keywords in sector OR name ───────────────
    # Route 'insurance' to Insurance ctype (not Banks).
    # Route 'asset management'/'brokerage' to AssetMgmt (not Banks).
    # Route 'finance'/'financial'/'nbfc' to Banks.
    _ins_re  = r'\binsurance\b|\blife insurance\b|\bgeneral insurance\b'
    _amgmt_re= r'\basset management\b|\bwealth management\b|\bbrokerage\b'
    _fin_re  = r'\bfinance\b|\bfinancial\b|\bnbfc\b|\blending\b'
    if re.search(_ins_re,  sector) or (not sector and re.search(_ins_re,  name)):
        return 'Insurance'
    if re.search(_amgmt_re, sector) or (not sector and re.search(_amgmt_re, name)):
        return 'AssetMgmt'
    if re.search(_fin_re,  sector) or (not sector and re.search(_fin_re,  name)):
        return 'Banks'

    # ── 4. Name + about combined keyword match ────────────────────────────────
    text = f"{name} {about}"
    for company_type, keywords in SECTOR_KEYWORDS.items():
        for kw in keywords:
            if kw in text:
                return company_type

    # ── 5. Company-name structural patterns (catches IT cos with NULL sector) ─
    # Many IT companies have NULL sector in the DB but their name is unambiguous.
    _it_name_re = (
        r'\btechnolog(?:y|ies)\b'   # "Technologies", "Technology"
        r'|\bsoftware\b'
        r'|\binfotech\b'
        r'|\binfosys\b'
        r'|\bconsultancy services\b'
        r'|\bdigital\b.*\bservices\b'
        r'|\bdata\b.*\bservices\b'
        r'|\bit\s+services\b'
        r'|\bsystems\b.*\blimited\b'  # e.g. "Mastech Systems Limited"
    )
    if not sector and re.search(_it_name_re, name):
        return 'SaaS'

    return 'Manufacturing'  # Default


# ════════════════════════════════════════════════════════════════════════════
# FINANCIAL DATA EXTRACTOR
# ════════════════════════════════════════════════════════════════════════════

class FinancialDataExtractor:
    """Wraps raw screener data with helper methods for valuation inputs"""

    def __init__(self, raw: Dict):
        self.raw = raw
        self.km  = raw.get('key_metrics', {})

    def _rows(self, section: str) -> Dict:
        return self.raw.get(section, {}).get('rows', {})

    def _headers(self, section: str) -> List[str]:
        return self.raw.get(section, {}).get('headers', [])

    def get_series(self, section: str, row: str) -> List[Optional[float]]:
        rows = self._rows(section)
        if row in rows:
            return rows[row]
        # Fuzzy
        rl = row.lower()
        for k, v in rows.items():
            if rl in k.lower():
                return v
        return []

    def latest(self, section: str, row: str) -> Optional[float]:
        s = self.get_series(section, row)
        for v in reversed(s):
            if v is not None:
                return v
        return None

    def last_n(self, section: str, row: str, n: int = 5) -> List[float]:
        s = [v for v in self.get_series(section, row) if v is not None]
        return s[-n:] if s else []

    def cagr(self, vals: List[float]) -> Optional[float]:
        if len(vals) < 2 or vals[0] <= 0 or vals[-1] <= 0:
            return None
        return (vals[-1] / vals[0]) ** (1 / (len(vals) - 1)) - 1

    # ── Key financial items ────────────────────────────────────────────────

    def revenue(self) -> float:
        return self.latest('profit_loss', 'Sales') or 0

    def ebitda(self) -> float:
        # Use the migrated EBITDA (operating_profit + other income, Yahoo-matched),
        # the same figure shown on the Financials tab. Fall back to Operating Profit
        # for any unmigrated row, then to revenue × OPM%.
        e = self.latest('profit_loss', 'EBITDA (₹ Cr)')
        if e:
            return e
        op = self.latest('profit_loss', 'Operating Profit')
        if op:
            return op
        rev = self.revenue()
        opm = self.latest('profit_loss', 'OPM %') or 0
        return rev * opm / 100

    def ebit(self) -> float:
        return self.ebitda() - (self.latest('profit_loss', 'Depreciation') or 0)

    def net_profit(self) -> float:
        return self.latest('profit_loss', 'Net Profit') or 0

    def eps(self) -> float:
        return self.km.get('eps') or self.latest('profit_loss', 'EPS in Rs') or 0

    def eps_for_pe(self) -> float:
        """
        Return EPS suitable for P/E valuation — normalized to exclude exceptional items.

        Logic (in priority order):
        1. Try 'EPS in Rs' series from Screener P&L (annual historical data).
        2. If that row is absent, compute EPS from Net Profit / Shares Outstanding.
        3. Last resort: use raw Screener TTM EPS key metric.

        Outlier detection (two layers):

        Layer A — YoY jump check:
          If the latest year's EPS jumped > 50% vs prior year, it is treated as
          an exceptional item year (e.g. ITC FY2025 Hotels demerger gain:
          ₹16.34 → ₹27.86 = +70% jump). In that case, T-1 EPS is used.

        Layer B — Market-implied sanity check (catch-all):
          If the selected EPS is still > 60% above what the market P/E implies
          (CMP ÷ Market P/E), the stock is pricing in recurring — not exceptional
          — earnings. Use market-implied EPS = CMP ÷ Market P/E as the fallback.
          This handles edge cases where only a single year of data is available
          (TTM-only Screener view) and Layer A cannot fire.

        Both the normalized and raw Screener EPS are shown in the P/E trace sheet
        so the analyst can audit and override manually if needed.
        """
        def _normalize(series: List[float]) -> float:
            """Apply Layer-A outlier detection to an EPS series."""
            if not series:
                return 0.0
            if len(series) == 1:
                return series[-1]
            latest, prev = series[-1], series[-2]
            if prev > 0 and (latest - prev) / prev > 0.50:
                return round(prev, 2)   # exceptional year → use T-1
            return round(latest, 2)

        # ── Step 1: EPS in Rs series from Screener P&L ──────────────────────
        eps_series = [v for v in self.get_series('profit_loss', 'EPS in Rs')
                      if v is not None and v > 0]

        # ── Step 2: Fallback — derive from Net Profit / Shares ───────────────
        if not eps_series:
            np_series = [v for v in self.get_series('profit_loss', 'Net Profit')
                         if v is not None and v > 0]
            sh = self.shares_cr() or 1
            if np_series:
                eps_series = [round(np_val / sh, 2) for np_val in np_series]

        # ── Step 3: Absolute fallback — raw Screener TTM EPS ────────────────
        if not eps_series:
            raw_eps = self.km.get('eps') or 0
            eps_series = [raw_eps] if raw_eps > 0 else []

        if not eps_series:
            return 0.0

        eps_norm = _normalize(eps_series)

        # ── Layer B: Market-implied EPS sanity check ─────────────────────────
        # If our eps_norm is still >60% above market-implied EPS (= CMP ÷ P/E),
        # it has not been cleaned of exceptional items. Use market-implied instead.
        px     = self.km.get('current_price', 0)
        mkt_pe = self.km.get('pe_ratio',      0)
        if px and mkt_pe and mkt_pe > 0 and eps_norm > 0:
            mkt_implied = px / mkt_pe
            if mkt_implied > 0 and eps_norm > mkt_implied * 1.6:
                return round(mkt_implied, 2)

        return eps_norm

    def debt(self) -> float:
        return (self.latest('balance_sheet', 'Borrowings') or
                self.km.get('debt_cr') or 0)

    def cash(self) -> float:
        c = self.latest('balance_sheet', 'Cash')
        return c if c else (self.km.get('market_cap_cr', 0) * 0.015)

    def roe(self) -> float:
        """
        Return on Equity — NP / Average(equity_t, equity_t-1).

        Standard DuPont definition uses AVERAGE equity (beginning + ending / 2),
        not year-end equity.  Using year-end equity understates ROE for fast-growing
        companies (Bajaj Finance FY2025: 16.4% year-end vs 18.7% average).

        Priority:
          1. Compute from DB series: NP_latest / avg(equity_t, equity_t-1)
          2. Fall back to Screener.in top-ratios km['roe'] (year-end equity — less accurate)
          3. Last resort: 0.0
        """
        rows = self._rows('balance_sheet')
        # Get equity series (combined or separate Share Capital + Reserves)
        if 'Share Capital + Reserves' in rows:
            eq_series = [v for v in rows['Share Capital + Reserves'] if v is not None]
        else:
            sc = rows.get('Share Capital', [])
            rs = rows.get('Reserves', [])
            pairs = [(a, b) for a, b in zip(sc, rs) if a is not None and b is not None]
            eq_series = [a + b for a, b in pairs]

        np_series = [v for v in self.get_series('profit_loss', 'Net Profit') if v is not None]

        if len(eq_series) >= 2 and len(np_series) >= 1:
            eq_latest = eq_series[-1]
            eq_prior  = eq_series[-2]
            np_latest = np_series[-1]
            avg_eq    = (eq_latest + eq_prior) / 2
            if avg_eq > 0:
                computed = np_latest / avg_eq * 100
                # Sanity check: ROE outside 0–60% range likely indicates data error
                if 0 < computed < 60:
                    return computed

        # Fallback: Screener top-ratios (uses year-end equity — acceptable if DB data missing)
        return self.km.get('roe', 0) or 0

    def book_value_total_cr(self) -> float:
        # local_db_fetcher stores equity as 'Share Capital + Reserves' (combined).
        # Screener-scraped data has separate 'Share Capital' and 'Reserves' rows.
        # Must check combined row via EXACT key first — the fuzzy get_series() would
        # match 'Share Capital' and 'Reserves' as substrings of the combined key,
        # causing double-counting if we sum them without checking the exact key first.
        rows = self._rows('balance_sheet')
        if 'Share Capital + Reserves' in rows:
            # Exact key found (local_db_fetcher data) — return directly, no summing
            series = rows['Share Capital + Reserves']
            for v in reversed(series):
                if v is not None:
                    return v
        # Screener-scraped data: 'Share Capital' and 'Reserves' are separate exact rows
        sc = rows.get('Share Capital', [])
        rs = rows.get('Reserves', [])
        sc_val = next((v for v in reversed(sc) if v is not None), 0) or 0
        rs_val = next((v for v in reversed(rs) if v is not None), 0) or 0
        return sc_val + rs_val

    def shares_cr(self) -> float:
        # ── 0. Explicit ticker-level override (known DB data errors) ─────────
        ticker = (self.raw.get('ticker')
                  or self.raw.get('company_info', {}).get('ticker', '')).upper()
        if ticker in TICKER_SHARES_OVERRIDE:
            ov = TICKER_SHARES_OVERRIDE[ticker]
            print(f"[shares_cr] Using manual override for {ticker}: {ov:.2f} Cr shares")
            return ov

        # ── 1. DB shares_outstanding column (most reliable — populated from PAT/EPS) ──
        # This is in the raw financials series as 'shares_outstanding' (absolute count).
        # Priority over Share Capital / face_value because face_value from Screener km
        # is frequently wrong (e.g. Asian Paints km has fv=₹0.05 instead of ₹1,
        # giving 20× inflated share count).
        db_shares = self.raw.get('shares_outstanding')   # LocalDBFetcher injects this
        if db_shares and db_shares > 0:
            val = db_shares / 1e7  # absolute count → Crores
            if 0.1 <= val <= 5000:
                print(f"[shares_cr] Using DB shares_outstanding for {ticker}: {val:.2f} Cr shares")
                return val

        # ── 2. Share Capital ÷ face_value (Screener balance sheet) ───────────
        sc = self.latest('balance_sheet', 'Share Capital')
        fv = self.km.get('face_value', 10) or 10
        if sc and fv:
            computed = sc / fv
            # Cross-validate against market cap to catch face_value errors.
            # If market cap is available, derived shares should be within 40% of
            # market-cap-implied shares — otherwise face_value is likely wrong.
            mkt = self.km.get('market_cap_cr')
            px  = self.km.get('current_price')
            mkt_shares = (mkt / px) if (mkt and px) else None
            fv_ok = (mkt_shares is None or
                     0.60 <= computed / mkt_shares <= 1.40)
            if 0.1 <= computed <= 5000 and fv_ok:
                print(f"[shares_cr] Share Capital/FV for {ticker}: {computed:.2f} Cr "
                      f"(sc=₹{sc:.1f} Cr, fv=₹{fv})")
                return computed
            print(f"[shares_cr] Share Capital/FV rejected for {ticker}: "
                  f"computed={computed:.1f} Cr vs mkt-cap-implied={mkt_shares:.1f} Cr "
                  f"(face_value ₹{fv} likely wrong). Falling back to market cap method.")

        # ── 3. Market cap ÷ price ─────────────────────────────────────────────
        mkt = self.km.get('market_cap_cr')
        px  = self.km.get('current_price')
        if mkt and px:
            val = mkt / px
            print(f"[shares_cr] Market cap method for {ticker}: {val:.2f} Cr shares")
            return val

        return 100.0

    def fcf_series(self, n: int = 5) -> List[float]:
        """Return last-n FCF values.

        Priority:
        1. Screener's own 'Free Cash Flow' row — already uses OCF minus ACTUAL
           capital spending.  This is critical for companies that have had
           demergers / asset sales (e.g. ITC Hotels): the total Investing CF
           for such years is POSITIVE (cash inflows from asset sales), so
           ABS(Investing CF) would be treated as negative CapEx — completely wrong.
        2. Try a dedicated 'Capital Expenditure' row if available.
        3. Fall back: OCF minus the NEGATIVE portion of Investing CF only
           (MAX(0, -investing_cf)), i.e. we ignore years where investing CF is
           positive (asset-sale inflows), treating them as zero net CapEx in
           those years.
        """
        # 1. Screener's own FCF row (most reliable)
        fcf_direct = self.last_n('cash_flow', 'Free Cash Flow', n)
        if fcf_direct:
            return fcf_direct

        ocf = self.last_n('cash_flow', 'Cash from Oper', n)

        # 2. Dedicated CapEx row
        cap = self.get_series('cash_flow', 'Capital Expenditure')
        if cap:
            capex = [abs(v) for v in cap if v is not None][-n:]
        else:
            # 3. Negative portion of Investing CF only (excludes asset-sale proceeds)
            raw_inv = self.get_series('cash_flow', 'Cash from Invest')
            # Only treat OUTFLOWS (negative values) as CapEx; ignore inflows (>0)
            capex = [abs(min(v, 0)) for v in raw_inv if v is not None][-n:]

        ml = min(len(ocf), len(capex))
        if ml == 0:
            return ocf
        return [ocf[i] - capex[i] for i in range(ml)]

    def _resolve_damodaran_sub_type(self, ctype: str) -> str:
        """
        Map a company to one of the DAMODARAN_SECTOR_MAP keys.

        Priority:
          1. NSE_SECTOR_TO_SUBTYPE   — direct lookup on companies.sector (primary, data-driven)
          2. Within-sector keyword refinement — only for broad sectors where one sector
             covers meaningfully different Damodaran rows:
               • Healthcare  → hospital vs pharma
               • Oil & Gas   → gas distribution vs integrated oil
             All other sectors are fully determined by step 1.
          3. 'general' — catch-all fallback (ticker not in companies table)
        """
        ticker = self.raw.get('company_info', {}).get('ticker', '').upper()

        # 1. NSE sector direct lookup (companies.sector → Damodaran sub-type)
        nse_sector = _COMPANIES_SECTOR_MAP.get(ticker)
        if nse_sector and nse_sector in NSE_SECTOR_TO_SUBTYPE:
            base_sub = NSE_SECTOR_TO_SUBTYPE[nse_sector]

            # 3. Within-sector keyword refinement (only for ambiguous sectors)
            if nse_sector == 'Healthcare':
                # Sector default → pharma; override to hospital if company runs hospitals
                text = (
                    self.km.get('industry', '') + ' ' +
                    self.raw.get('company_info', {}).get('name', '') + ' ' +
                    self.raw.get('company_info', {}).get('about', '')[:200]
                ).lower()
                hospital_kws = ('hospital', 'healthcare services', 'diagnostic',
                                'clinic', 'medical centre', 'nursing home')
                if any(kw in text for kw in hospital_kws):
                    return 'hospital'

            elif nse_sector == 'Oil, Gas & Consumable Fuels':
                # Sector default → oil_gas; override to gas_utility for distributors
                text = (
                    self.km.get('industry', '') + ' ' +
                    self.raw.get('company_info', {}).get('name', '') + ' ' +
                    self.raw.get('company_info', {}).get('about', '')[:200]
                ).lower()
                gas_kws = ('gas distribution', 'city gas', 'natural gas distribution',
                           'pipeline', 'gas transmission')
                if any(kw in text for kw in gas_kws):
                    return 'gas_utility'

            return base_sub

        return 'general'

    def infer_beta(self, ctype: str = None) -> float:
        """
        Compute equity beta using Damodaran Emerging Markets dataset (Jan 2026).

        Methodology:
        1. Resolve the company to a Damodaran industry using sector/industry/name text
        2. Take the unlevered beta from Damodaran's table
        3a. For deposit-taking banks & insurance: use the sector LEVERED beta directly.
            Their D/E includes deposits/policyholder reserves which are operating items,
            not financial leverage — relevering would produce nonsensical results.
        3b. For NBFCs and all non-financial companies: relever with THIS company's D/E.
            Formula: Levered β = Unlevered β × [1 + (1 − tax) × D/E]
        4. Fallback: MoneyControl live beta (market-observed, used if Damodaran
           lookup fails for any reason)
        5. Last resort: SECTOR_BETAS hardcoded defaults

        Returns levered equity beta as a float.
        Source: Aswath Damodaran, betaemerg.xls, January 2026.
        """
        sub_type = self._resolve_damodaran_sub_type(ctype or 'Manufacturing')
        dam_row, use_levered = DAMODARAN_SECTOR_MAP.get(sub_type, ('Business & Consumer Services', False))
        dam_data = DAMODARAN_BETAS.get(dam_row)

        if dam_data:
            if use_levered:
                # ── Deposit-taking banks / insurance: use sector levered β as-is ──
                beta = dam_data['levered']
                print(f"[Beta] Damodaran '{dam_row}' → sector levered β={beta:.3f} "
                      f"(no relevering: deposits/reserves are not financial leverage)")
                return round(beta, 3)
            else:
                # ── Non-financials & NBFCs: relever with company D/E ──────────────
                u_beta = dam_data['unlevered']
                debt   = self.debt()
                equity = self.book_value_total_cr()
                tax    = INDIA_CORPORATE_TAX

                if equity > 0 and debt >= 0:
                    de_ratio = debt / equity
                    lev_beta = u_beta * (1 + (1 - tax) * de_ratio)
                    print(f"[Beta] Damodaran '{dam_row}' unlevered β={u_beta:.3f} | "
                          f"D/E={de_ratio:.2f}x | tax={tax*100:.0f}% → "
                          f"relevered β={lev_beta:.3f}")
                    return round(lev_beta, 3)
                else:
                    # No D/E data — use Damodaran's own levered beta as fallback
                    beta = dam_data['levered']
                    print(f"[Beta] Damodaran '{dam_row}' unlevered β={u_beta:.3f} | "
                          f"no D/E data → using sector levered β={beta:.3f}")
                    return round(beta, 3)

        # ── Fallback 1: MoneyControl live beta ────────────────────────────
        symbol = self.km.get('symbol') or self.km.get('ticker', '')
        if symbol:
            mc_beta = fetch_beta_moneycontrol(symbol)
            if mc_beta is not None:
                print(f"[Beta] MoneyControl live → β={mc_beta:.3f}")
                return mc_beta

        # ── Fallback 2: broad sector default ─────────────────────────────
        if ctype and ctype in SECTOR_BETAS:
            b = SECTOR_BETAS[ctype]
            print(f"[Beta] Last-resort sector default '{ctype}' → β={b:.2f}")
            return b

        print(f"[Beta] No data — using market average β=1.0")
        return 1.0

    def roic(self) -> Optional[float]:
        """
        Return on Invested Capital = NOPAT / Invested Capital.

        NOPAT           = EBIT × (1 − effective tax rate)
        Invested Capital = Book Equity + Total Debt − Cash

        Used by DCFModel to compute the Damodaran-consistent terminal value:
            Reinvestment Rate (stable) = g_stable / ROIC
            FCFF_terminal = NOPAT × (1 − Reinvestment Rate)
        Returns None if any component is unavailable or produces invalid result.
        """
        ebit = self.ebit()
        if ebit <= 0:
            return None
        nopat = ebit * (1 - INDIA_CORPORATE_TAX)
        debt   = self.debt()
        equity = self.book_value_total_cr()
        cash   = self.cash()
        inv_cap = debt + equity - cash
        if inv_cap <= 0:
            return None
        return nopat / inv_cap

    def wacc(self, beta: float = None, ctype: str = None) -> float:
        """
        Compute WACC using CAPM for equity cost.

        beta : override; if None, inferred from sector/industry keywords.
        ctype: company type string used as fallback for beta lookup.
        """
        if beta is None:
            beta = self.infer_beta(ctype)
        ke = INDIA_RISK_FREE_RATE + beta * INDIA_MARKET_PREMIUM
        interest = self.latest('profit_loss', 'Interest') or 0
        d = self.debt()
        # Guard: implied kd = Interest/Debt can be nonsensical for near-zero-debt
        # companies (e.g. Maruti) where finance costs include Ind AS 116 lease
        # interest that doesn't sit under "Borrowings". Cap at 20% pre-tax.
        kd_pre = min((interest / d) if d > 0 else 0.08, 0.20)
        kd = kd_pre * (1 - INDIA_CORPORATE_TAX)
        mkt = self.km.get('market_cap_cr', 0)
        total = mkt + d
        ew = mkt / total if total else 0.7
        dw = d / total if total else 0.3
        return max(ke * ew + kd * dw, 0.08)

    def _actual_dps_history(self) -> dict:
        """
        Return { fiscal_year: declared_dps } from corporate_actions (yfinance source).
        Empty dict if --dividends has not been run yet.
        """
        return self.raw.get('dividends', {})

    def dividend_per_share(self) -> float:
        """
        Return the most recent annual DPS (₹/share).

        Priority:
          1. Actual declared dividends from corporate_actions  ← most accurate
          2. Dividend yield × current price from key metrics   ← reasonable proxy
          3. EPS × payout%                                     ← last resort (distorted
             by post-merger share-count restatements for banks like HDFCBANK)
        """
        # Source 1: actual declared DPS from corporate_actions (populated by --dividends)
        hist = self._actual_dps_history()
        if hist:
            latest_fy  = max(hist.keys())
            latest_dps = hist[latest_fy]
            print(f"[DDM] DPS from corporate_actions FY{latest_fy}: ₹{latest_dps:.2f}/share")
            return latest_dps

        # Source 2: dividend yield × current price (Screener key-metrics)
        div_yield = self.km.get('dividend_yield', 0) or 0
        px        = self.km.get('current_price', 0) or 0
        if div_yield and px:
            dps_est = div_yield * px / 100
            print(f"[DDM] DPS from div yield: {div_yield:.2f}% × ₹{px:.0f} = ₹{dps_est:.2f}/share")
            return dps_est

        # Source 3: EPS × payout% (fallback — distorted for merger-restated EPS)
        ep = self.eps()
        py = self.latest('profit_loss', 'Dividend Payout %') or 0
        if not py:
            py = self.latest('ratios', 'Dividend Payout %') or 0
        if ep and py:
            dps_est = ep * py / 100
            print(f"[DDM] DPS from EPS×payout (fallback): ₹{ep:.2f} × {py:.1f}% = ₹{dps_est:.2f}/share")
            return dps_est

        return 0.0

    def _is_bank_or_nbfc(self) -> bool:
        """True if the company is a bank, NBFC, or financial services firm."""
        sector_text = (
            self.km.get('sector',   '') + ' ' +
            self.km.get('industry', '')
        ).lower()
        fin_keywords = ('bank', 'nbfc', 'financial services', 'housing finance',
                        'insurance', 'microfinance', 'lending')
        return any(kw in sector_text for kw in fin_keywords)

    def dividend_growth(self) -> float:
        """
        Compute dividend growth rate for DDM (Gordon Growth Model).

        Approach (applies to ALL company types including banks/NBFCs):
          1. Fetch last 5 years of actual declared DPS from corporate_actions
             (populated by --dividends run). Use 5-year CAGR.
          2. Fallback: derive DPS series from EPS × payout%, use 5-year CAGR.
          3. Fallback: floor at 3% (India long-run nominal growth).

        Cap: 12% — high-quality growth company ceiling.
             Even the fastest-growing NBFCs should not be assumed to grow
             dividends above 12% in perpetuity for a GGM.
        Floor: 3% — India long-run nominal GDP growth.

        Note: Historical DPS CAGR for high-growth companies (e.g. Bajaj Finance)
        may be 40–50%+ — this is a growth-phase figure, not a perpetual rate.
        Cap = min(Rf, INDIA_TERMINAL_GROWTH) = 5% — no perpetual dividend growth
        can rationally exceed long-run nominal GDP growth (and must stay below Ke).
        """
        FLOOR = 0.03
        # Perpetual g must never exceed long-run GDP growth (terminal growth).
        # min(Rf, INDIA_TERMINAL_GROWTH) anchors to the more conservative of the two,
        # consistent with Gordon Growth Model stability requirements.
        CAP   = min(INDIA_RISK_FREE_RATE, INDIA_TERMINAL_GROWTH)   # = 5%

        # ── Priority 1: actual declared DPS history (last 5 years) ──────
        hist = self._actual_dps_history()
        if len(hist) >= 2:
            sorted_fys = sorted(hist.keys())
            # Take last 5 years (or however many we have)
            dps_vals = [hist[fy] for fy in sorted_fys[-5:]]
            g_hist = self.cagr(dps_vals)
            if g_hist is not None and g_hist > -0.5:
                raw_g = g_hist
                g = max(FLOOR, min(raw_g, CAP))
                if raw_g > CAP:
                    print(f"[DDM] Actual DPS 5yr CAGR = {raw_g*100:.1f}% → capped at {CAP*100:.0f}%")
                else:
                    print(f"[DDM] Actual DPS 5yr CAGR = {raw_g*100:.1f}% → g = {g*100:.1f}%")
                return round(g, 4)

        # ── Priority 2: EPS × payout% derived DPS series ────────────────
        eps_s = self.last_n('profit_loss', 'EPS in Rs', 6)
        pay_s = self.last_n('profit_loss', 'Dividend Payout %', 6)
        if not pay_s:
            pay_s = self.last_n('ratios', 'Dividend Payout %', 6)
        ml  = min(len(eps_s), len(pay_s))
        dps = [eps_s[i] * pay_s[i] / 100
               for i in range(ml) if eps_s[i] and pay_s[i]]
        g_hist = self.cagr(dps)
        if g_hist is not None:
            g = max(FLOOR, min(g_hist, CAP))
            print(f"[DDM] g from EPS×payout% CAGR (fallback): raw={g_hist*100:.1f}% → {g*100:.1f}%")
            return round(g, 4)

        print(f"[DDM] g defaulting to floor {FLOOR*100:.1f}%")
        return FLOOR


# ════════════════════════════════════════════════════════════════════════════
# VALUATION RESULT
# ════════════════════════════════════════════════════════════════════════════

def verdict(iv: float, px: float) -> str:
    if not px or not iv:
        return 'Insufficient Data'
    u = (iv - px) / px
    if u > 0.20:
        return 'UNDERVALUED'
    if u < -0.20:
        return 'OVERVALUED'
    return 'FAIRLY PRICED'


def neutral_verdict(v: str = "") -> str:
    """Neutral, factual label for anything shown to a user (Excel/PDF exports).
    Intrynsic is not a SEBI-registered RA/RIA, so we never print overvalued /
    undervalued — only the price's factual relationship to the model estimate.
    The internal `verdict` strings are kept for colours/logic; this maps them
    for display only."""
    u = (v or "").upper()
    if 'UNDER' in u:        return 'Below fair-value est.'
    if 'OVER' in u:         return 'Above fair-value est.'
    if 'FAIR' in u:         return 'Near fair-value est.'
    if 'INSUFFICIENT' in u: return 'Insufficient data'
    return v


class ValuationResult:
    def __init__(self, method: str, iv: float, px: float, details: Dict):
        self.method  = method
        self.iv      = iv
        self.px      = px
        self.upside  = ((iv - px) / px * 100) if px else 0
        self.verdict = verdict(iv, px)
        self.details = details


# ════════════════════════════════════════════════════════════════════════════
# GUIDANCE LOOKUP — reads from DuckDB guidance table
# ════════════════════════════════════════════════════════════════════════════

def _lookup_revenue_guidance(symbol: str) -> Optional[float]:
    """
    Query the DuckDB guidance table for the most recent explicit revenue
    growth guidance for this symbol.

    Looks for metrics: 'revenue_growth', 'loan_book_growth', 'volume_growth',
    'sales_growth' — in that priority order.  Returns the value as a decimal
    (e.g. 0.15 for 15% growth) or None if no guidance is found.

    The guidance table is populated by the concall extraction pipeline
    (nse_ingest_route.py → FinRptAnalyser → guidance table).
    Falls back gracefully to None when the table is empty or doesn't exist.
    """
    import os
    db_path = os.environ.get(
        "LOCAL_DB_PATH",
        os.path.join(os.path.dirname(__file__), "..", "india_market.duckdb")
    )
    db_path = os.path.abspath(db_path)
    if not os.path.exists(db_path):
        return None

    try:
        import duckdb
        con = duckdb.connect(db_path, read_only=True)
        # Priority: most recent fiscal year, explicit confidence preferred
        rows = con.execute("""
            SELECT metric, value, fiscal_year, confidence, source_quarter, verbatim_quote
            FROM   guidance
            WHERE  symbol = ?
              AND  metric IN ('revenue_growth', 'loan_book_growth',
                              'volume_growth',  'sales_growth',
                              'deposit_growth', 'aum_growth')
              AND  value IS NOT NULL
            ORDER  BY fiscal_year DESC,
                      CASE confidence WHEN 'explicit' THEN 0 ELSE 1 END,
                      extracted_at DESC
            LIMIT  1
        """, [symbol.upper()]).fetchall()
        con.close()

        if rows:
            metric, value, fy, conf, quarter, quote = rows[0]
            print(f"[Guidance] {symbol} {metric}={value*100:.1f}% "
                  f"(FY{fy}, {conf}, {quarter}) — \"{(quote or '')[:80]}\"")
            return float(value)

    except Exception as exc:
        print(f"[Guidance] DB lookup failed for {symbol}: {exc}")

    return None


# ════════════════════════════════════════════════════════════════════════════
# VALUATION MODELS
# ════════════════════════════════════════════════════════════════════════════

def _company_is_cyclical(margin_pct_series) -> bool:
    """
    Data-driven cyclicality — measured on the company's own earnings, NOT a blanket
    sector label. A company is cyclical if its operating margin shows high volatility,
    a loss year, or a deep peak-to-trough compression over its available history.
    """
    m = [x for x in (margin_pct_series or []) if x is not None]
    if len(m) < 4:
        return False
    if any(x < 0 for x in m):                 # any outright loss year → cyclical
        return True
    mean = sum(m) / len(m)
    if mean:
        var = sum((x - mean) ** 2 for x in m) / len(m)
        if (var ** 0.5) / abs(mean) > 0.35:   # coefficient of variation > 0.35
            return True
    hi, lo = max(m), min(m)
    if hi > 0 and lo < 0.5 * hi:              # >50% peak-to-trough margin compression
        return True
    return False


def _normalized_base_fcf(ext, ctype):
    """
    Normalized FCFF base (Damodaran):  EBIT(1−tax) + D&A − total Capex − ΔWC.
    EBIT is taken on a MID-CYCLE (median) operating margin for cyclical companies and
    a RECENT 3-yr-average margin otherwise — so peak years don't inflate (IndiGo) and
    a single weak year doesn't deflate the base.

    Returns (base_fcf, note) or None. Returns None — so the caller falls back to the
    existing median/latest/mean FCF logic — when any required input is missing OR when
    the normalized base is non-positive (heavy-capex names where FCFF DCF isn't valid).
    """
    try:
        rev = ext.revenue()
        opm = [x for x in (ext.last_n('profit_loss', 'OPM %', 6) or []) if x is not None]

        cap_series = ext.get_series('cash_flow', 'Capital Expenditure') or []
        capex_vals = [abs(v) for v in cap_series if v is not None]
        if not capex_vals:
            inv = ext.get_series('cash_flow', 'Cash from Invest') or []
            capex_vals = [abs(min(v, 0)) for v in inv if v is not None]

        # ── Required inputs — without these we fall back to the legacy method ──
        if not rev or rev <= 0 or len(opm) < 3 or not capex_vals:
            return None
        capex = _stats.median(capex_vals)   # smooth investment spikes across the cycle

        # ── Margin basis: recent vs mid-cycle, with a TURNAROUND GUARD ──
        # A volatile-margin company whose margins are structurally RISING (turnaround /
        # scaling) must not be dragged down by its own low early-year margins — use the
        # recent average, not the median. Only true down-cyclicals get the median.
        recent3  = opm[-3:]
        recent_m = sum(recent3) / len(recent3)
        older    = opm[:-3] if len(opm) > 3 else []
        older_m  = (sum(older) / len(older)) if older else recent_m
        trending_up = recent_m > older_m * 1.15          # margins structurally improving

        # ── C8: distinguish a genuine TURNAROUND from a POST-PEAK CYCLICAL ──────
        # Both show "recent > older". The difference is shape: a real turnaround is
        # still AT/NEAR its margin high (sustained), whereas a cyclical that has rolled
        # over from a peak (e.g. IndiGo 23.7→22.4→14.1) has already turned down. Only the
        # sustained case keeps the recent margin; a rolled-over cyclical is normalized to
        # the mid-cycle median so we don't value it off a passed peak.
        _peak = max(opm) if opm else 0.0
        sustained = (opm[-1] >= 0.80 * _peak) if _peak > 0 else True
        is_turnaround = trending_up and (sustained or not TURNAROUND_REQUIRE_SUSTAINED)

        if _company_is_cyclical(opm) and not is_turnaround:
            s = sorted(opm); n = len(s)
            _median_opm = s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2
            # C8 refinement: the rolled-over check normalizes a PASSED PEAK *down* to
            # mid-cycle. If the company was rising-but-not-sustained yet its recent margin
            # is already at/below mid-cycle, it's in a trough — not at a peak — so the median
            # would *raise* it. Don't inflate; keep the conservative recent margin.
            if trending_up and _median_opm >= recent_m:
                mid_opm = recent_m
                tag = "recent 3-yr-avg margin — cyclical (recent ≤ mid-cycle, not inflated)"
            else:
                mid_opm = _median_opm
                tag = "mid-cycle (median) margin — cyclical"
        elif _company_is_cyclical(opm):
            mid_opm = recent_m
            tag = "recent 3-yr-avg margin — turnaround (rising, sustained margins)"
        else:
            mid_opm = recent_m
            tag = "recent 3-yr-avg margin"

        norm_op = rev * mid_opm / 100.0                  # normalized operating profit (~EBITDA)
        dep     = ext.latest('profit_loss', 'Depreciation') or 0

        # ── MAINTENANCE-CAPEX FLOOR for heavy reinvestors ──
        # Smoothed capex far above depreciation is GROWTH capex, whose payoff is already
        # embedded in the growth rate. Deducting it in full double-penalizes FCFF and
        # guts capital-intensive names (RELIANCE/Jio). Cap the deduction at 2× D&A.
        if dep and dep > 0 and capex > 2.0 * dep:
            capex = 2.0 * dep
            tag  += " · capex→2× D&A (heavy reinvestor)"

        ebit    = norm_op - dep
        nopat   = ebit * (1 - INDIA_CORPORATE_TAX)

        # ΔWC (optional) — working-capital days × revenue change; 0 when unavailable.
        dwc = 0.0
        try:
            wcd = ext.last_n('profit_loss', 'Working Capital Days', 2) or []
            rev_s = ext.last_n('profit_loss', 'Sales', 2) or ext.last_n('profit_loss', 'Revenue', 2) or []
            if wcd and len(rev_s) >= 2 and rev_s[-2]:
                dwc = (wcd[-1] / 365.0) * (rev - rev_s[-2])
        except Exception:
            dwc = 0.0

        base = nopat + dep - capex - dwc
        if base <= 0:
            return None   # non-positive steady-state FCFF → let the legacy logic handle it

        note = (f"Normalized FCFF = EBIT(1−tax)+D&A−Capex−ΔWC · {tag} "
                f"(OPM {mid_opm:.1f}%, Capex ₹{capex:,.0f} Cr)")
        print(f"[DCF] {tag}: normalized base FCF ₹{base:,.0f} Cr (OPM {mid_opm:.1f}%)", flush=True)
        return (base, note)
    except Exception as e:
        print(f"[DCF] normalized base FCF failed → fallback: {e}", flush=True)
        return None


class DCFModel:
    """Discounted Cash Flow — for Manufacturing & Infrastructure"""

    def __init__(self, ext: FinancialDataExtractor, overrides: Dict = None,
                 ctype: str = None):
        self.ext   = ext
        self.o     = overrides or {}
        self.ctype = ctype   # used for beta lookup

    def run(self) -> ValuationResult:
        ext  = self.ext
        # Beta: use override → else infer from sector/industry keywords
        beta = self.o.get('beta', ext.infer_beta(self.ctype))
        wacc = self.o.get('wacc', ext.wacc(beta=beta, ctype=self.ctype))
        tg     = self.o.get('terminal_growth', INDIA_TERMINAL_GROWTH)
        yrs    = self.o.get('projection_years', 10)

        fcf_h  = ext.fcf_series(5)
        _base_override = self.o.get('base_fcf')
        # Normalized FCFF base (mid-cycle margin) — only when all inputs are present and
        # the base is positive; otherwise _norm_base is None and we fall through to the
        # legacy median/latest/mean logic exactly as before.
        _norm_base = None if _base_override is not None else _normalized_base_fcf(ext, self.ctype)
        if _base_override is not None:
            # Explicit user/scenario starting free cash flow (₹ crore).
            base       = float(_base_override)
            fcf_method = "Base FCF from explicit scenario override"
        elif _norm_base is not None:
            base, fcf_method = _norm_base
        elif len(fcf_h) >= 3:
            # Base FCF selection (Damodaran):
            #   - Pure median suits cyclical commodity companies (normalises price cycles)
            #   - For structurally growing businesses, median understates current run-rate
            #     because older (lower) years drag it down
            #
            # Logic:
            #   latest  = most recent year FCF (best proxy for current business scale)
            #   median  = mid-point of last 5yr (robust to one-off outliers)
            #   mean    = 5yr average (smooths growth trajectory)
            #
            #   If latest ≤ 1.5× median → latest is representative; use it as base
            #   If latest > 1.5× median → spike may be one-off; use mean to smooth
            #   In both cases floor to median (never go below it for growing companies)
            #
            #   Exception: cyclical ctype (pure metals/mining) → always use median
            #   to normalise across the commodity price cycle.
            latest = fcf_h[-1]   # fcf_series returns oldest→newest; [-1] is most recent
            median = _stats.median(fcf_h)
            mean   = sum(fcf_h) / len(fcf_h)

            _fcf_ticker = (ext.raw.get('ticker') or
                           ext.raw.get('company_info', {}).get('ticker', '')).upper()
            if self.ctype == 'Commodities' and \
               _COMPANIES_SECTOR_MAP.get(_fcf_ticker) != 'Oil, Gas & Consumable Fuels':
                # Pure cyclical (metals, mining, cement) — normalise across price cycle
                base       = median
                fcf_method = f"Median of {len(fcf_h)} yrs (cyclical normalisation)"
            elif latest > 0 and latest <= median * 1.5:
                # Latest is in range — use it; it reflects current scale best
                base       = latest
                fcf_method = f"Latest year FCF (within 1.5× median — representative)"
            elif latest > 0:
                # Latest is a spike (>1.5× median) — use mean to smooth but not discard growth
                base       = max(mean, median)
                fcf_method = (f"Mean of {len(fcf_h)} yrs (latest ₹{latest:,.0f} Cr "
                               f"is >{latest/median:.1f}× median — smoothed)")
            else:
                # Latest FCF is negative — fall back to median of positive years
                pos = [f for f in fcf_h if f > 0]
                base       = _stats.median(pos) if pos else median
                fcf_method = "Median of positive FCF years (latest year negative)"
        elif fcf_h:
            base = fcf_h[-1]
            fcf_method = "Latest year FCF"
        else:
            # Fallback: derive from normalized (3-year average) net profit
            np_series = [v for v in ext.last_n('profit_loss', 'Net Profit', 5) if v and v > 0]
            avg_np = (sum(np_series) / len(np_series)) if np_series else ext.net_profit()
            base = avg_np * 0.65  # conservative FCF-to-profit conversion
            fcf_method = "Est. from avg Net Profit × 65%"

        # Diagnostic output for verification
        print(f"[DCF Diagnostic] FCF series (₹Cr): {[round(f,0) for f in fcf_h]}")
        print(f"[DCF Diagnostic] Base FCF method: {fcf_method} → ₹{base:,.0f} Cr")
        print(f"[DCF Diagnostic] WACC: {wacc*100:.2f}% | Terminal Growth: {tg*100:.1f}% | "
              f"High-Growth: {(self.o.get('high_growth', (ext.cagr(ext.last_n('profit_loss','Sales',5)) or 0.10)*0.80))*100:.1f}%")

        rev_h  = ext.last_n('profit_loss', 'Sales', 5)

        # ── Revenue growth: guidance-first, historical CAGR fallback ─────
        # Check the guidance table in DuckDB for explicit revenue/loan-book
        # growth guidance extracted from concalls or annual reports.
        # If found, use it directly. Otherwise derive from historical CAGR
        # capped at 20% (upside) and floored at 3%.
        guided_growth = None
        symbol = ext.km.get('symbol') or ext.km.get('ticker', '')
        if symbol:
            guided_growth = _lookup_revenue_guidance(symbol)

        _forced = self.o.get('force_high_growth')
        if _forced is not None:
            # Explicit user/scenario growth (e.g. from the chat "what-if" tool) is
            # authoritative — bypass the guidance lookup AND the 3–20% clamp so the
            # requested rate is used exactly as given.
            h_grow = float(_forced)
            print(f"[DCF] Revenue growth from explicit scenario override: {h_grow*100:.1f}%")
        elif guided_growth is not None:
            h_grow = guided_growth
            print(f"[DCF] Revenue growth from guidance: {h_grow*100:.1f}% (overrides historical CAGR)")
        else:
            hist_cagr = ext.cagr(rev_h) or 0.10
            h_grow    = self.o.get('high_growth', hist_cagr * 0.80)
            # GROWTH FLOOR: cyclicals caught at a trough show a depressed (even negative)
            # trailing CAGR — a deep cyclical mean-reverts UP, so it should not be modeled
            # growing slower than the long-run economy. Floor cyclicals at the terminal
            # rate; structural growers keep the standard 3% floor.
            _cyc_opm = [x for x in (ext.last_n('profit_loss', 'OPM %', 6) or []) if x is not None]
            _floor   = tg if _company_is_cyclical(_cyc_opm) else 0.03
            h_grow    = max(min(h_grow, 0.20), _floor)   # cap 20%, floor 3% (tg if cyclical)
            print(f"[DCF] Revenue growth from historical CAGR: {h_grow*100:.1f}%"
                  f" (no guidance found for {symbol or 'unknown'}, floor {_floor*100:.0f}%)")

        # Growth schedule
        gr = []
        for i in range(yrs):
            if i < 5:
                gr.append(h_grow)
            else:
                fade = (i - 4) / (yrs - 4)
                gr.append(h_grow + (tg - h_grow) * fade)

        proj_fcf, fcf = [], base
        for g in gr:
            fcf *= (1 + g)
            proj_fcf.append(fcf)

        if wacc <= tg:
            wacc = tg + 0.02

        # ── Terminal Value — Damodaran reinvestment-consistent formula ────────
        # Damodaran: at stable growth, the reinvestment rate = g / ROIC.
        # So FCFF_terminal = FCF_n × (1+g) × (1 − g/ROIC).
        # This prevents the classic error of growing FCF into perpetuity without
        # requiring any new capital investment (which implies infinite ROIC).
        roic_val = ext.roic()
        if roic_val and roic_val > tg:
            reinv_stable = tg / roic_val
            tv = proj_fcf[-1] * (1 + tg) * (1 - reinv_stable) / (wacc - tg)
            print(f"[DCF TV] ROIC={roic_val*100:.1f}% | "
                  f"Reinvestment Rate (stable)={reinv_stable*100:.1f}% | "
                  f"TV (reinv-adjusted)=₹{tv:,.0f} Cr")
        else:
            # Fallback: standard Gordon Growth — used when ROIC data unavailable
            # or when ROIC ≤ g (firm destroying value at terminal; use simpler model)
            tv = proj_fcf[-1] * (1 + tg) / (wacc - tg)
            if roic_val:
                print(f"[DCF TV] ROIC={roic_val*100:.1f}% ≤ g={tg*100:.1f}% — "
                      f"using Gordon Growth TV (value-destruction scenario)")
            else:
                print(f"[DCF TV] ROIC unavailable — using Gordon Growth TV (standard)")

        pv_f = [f / (1 + wacc) ** (i + 1) for i, f in enumerate(proj_fcf)]
        pv_t = tv / (1 + wacc) ** yrs

        # ── WACC decomposition (for dashboard full-trace view) ──────────────
        _ke       = INDIA_RISK_FREE_RATE + beta * INDIA_MARKET_PREMIUM
        _interest = ext.latest('profit_loss', 'Interest') or 0
        _d_cr     = ext.debt()
        _cash_cr  = ext.cash()
        _kd_pre   = min((_interest / _d_cr) if _d_cr > 0 else 0.08, 0.20)  # cap at 20% — Ind AS 116 lease interest distorts ratio for near-zero-debt cos
        _kd_aft   = _kd_pre * (1 - INDIA_CORPORATE_TAX)
        _mkt_cap  = ext.km.get('market_cap_cr', 0) or 0
        _total_c  = _mkt_cap + _d_cr
        _ew       = _mkt_cap / _total_c if _total_c else 0.7
        _dw       = _d_cr   / _total_c if _total_c else 0.3
        _rev_cagr = ext.cagr(rev_h) or 0.0
        _pv_fcf_sum = sum(pv_f)

        ev         = _pv_fcf_sum + pv_t
        eq_cr      = ev - _d_cr + _cash_cr
        sh         = ext.shares_cr()
        iv_ps      = eq_cr / sh if sh else 0
        px         = ext.km.get('current_price', 0)

        # ── C6 base-FCF plausibility gate ──────────────────────────────────────
        # We FLAG (never silently alter) an implausible base so the blend can drop /
        # down-weight the DCF. Trips when base FCF is an implausible share of revenue,
        # or the company is a penny / micro-revenue name where the cash-flow base is
        # not trustworthy. Fairly-valued names have a sane base and pass through.
        _rev_latest   = rev_h[-1] if rev_h else None
        _base_pct_rev = (100.0 * base / _rev_latest) if (_rev_latest and _rev_latest > 0) else None
        _base_reliable, _base_flag = True, ""
        if _base_pct_rev is not None and _base_pct_rev > 50.0:
            _base_reliable = False
            _base_flag = (f"DCF set aside: the cash-flow base works out to {_base_pct_rev:.0f}% of "
                          f"revenue — implausibly high, so the input looks like a one-off or data "
                          f"artifact rather than sustainable cash flow.")
        elif px and 0 < px < 5:
            _base_reliable = False
            _base_flag = ("DCF set aside: this is a penny stock (price below ₹5), where the "
                          "cash-flow base isn't reliable enough to value on a DCF.")
        elif _rev_latest is not None and 0 <= _rev_latest < 50:
            _base_reliable = False
            _base_flag = ("DCF set aside: revenue is under ₹50 Cr — too small for a dependable "
                          "cash-flow valuation, so we lean on the other methods instead.")

        details = {
            'Beta (equity sensitivity)': f"{beta:.2f}",
            'WACC (%)':               f"{wacc*100:.2f}%",
            'Terminal Growth (%)':    f"{tg*100:.1f}%",
            'Projection Years':       yrs,
            'FCF History (₹ Cr)':     f"{[round(f,0) for f in fcf_h]}",
            'Base FCF Method':        fcf_method,
            'Base FCF (₹ Cr)':        f"₹{base:,.0f}",
            'High-Growth Rate (%)':   f"{h_grow*100:.1f}%",
            'PV of FCFs (₹ Cr)':      f"₹{_pv_fcf_sum:,.0f}",
            'Terminal Value (₹ Cr)':  f"₹{tv:,.0f}",
            'PV of Terminal (₹ Cr)':  f"₹{pv_t:,.0f}",
            'Enterprise Value (₹ Cr)':f"₹{ev:,.0f}",
            'Less: Debt (₹ Cr)':      f"₹{_d_cr:,.0f}",
            'Add: Cash (₹ Cr)':       f"₹{_cash_cr:,.0f}",
            'Equity Value (₹ Cr)':    f"₹{eq_cr:,.0f}",
            'Shares (Cr)':            f"{sh:.2f}",
            'Intrinsic Value/Share':  f"₹{iv_ps:,.0f}",
            # ── raw scalars for full-trace dashboard (stripped from display) ─
            '_proj_fcf':    proj_fcf,
            '_gr':          gr,
            '_pv_f':        pv_f,
            '_yrs':         yrs,
            '_wacc':        wacc,
            '_beta':        beta,
            '_rf':          INDIA_RISK_FREE_RATE,
            '_erp':         INDIA_MARKET_PREMIUM,
            '_tax':         INDIA_CORPORATE_TAX,
            '_tg':          tg,
            '_ke':          _ke,
            '_interest':    _interest,
            '_d_cr':        _d_cr,
            '_cash_cr':     _cash_cr,
            '_kd_pre':      _kd_pre,
            '_kd_aft':      _kd_aft,
            '_mkt_cap':     _mkt_cap,
            '_ew':          _ew,
            '_dw':          _dw,
            '_fcf_h':       list(fcf_h),
            '_rev_h':       list(rev_h),
            '_base':        base,
            '_base_reliable': _base_reliable,
            '_base_flag':     _base_flag,
            '_base_pct_rev':  _base_pct_rev,
            '_h_grow':      h_grow,
            '_rev_cagr':    _rev_cagr,
            '_pv_fcf_sum':  _pv_fcf_sum,
            '_tv':          tv,
            '_pv_t':        pv_t,
            '_ev':          ev,
            '_eq_cr':       eq_cr,
            '_sh':          sh,
            '_roic':        roic_val,
            '_reinv_stable': (tg / roic_val) if (roic_val and roic_val > tg) else None,
        }
        return ValuationResult('DCF', iv_ps, px, details)


# ── Reverse DCF ───────────────────────────────────────────────────────────────

def reverse_dcf_growth(ext: 'FinancialDataExtractor',
                       wacc: float,
                       tg: float = None,
                       yrs: int = 10) -> Optional[dict]:
    """
    Reverse DCF: solve for the FCF growth rate h_grow that makes DCF IV = current price.

    Returns a dict:
        implied_growth    float  — annual FCF growth rate market is pricing in
        base_fcf          float  — same base used by forward DCF
        historical_cagr   float  — actual 5-yr revenue CAGR from DB
        forward_dcf_growth float — growth rate used in the forward DCF
        wacc              float
        tg                float
        current_price     float
        implied_equity_cr float  — mkt cap implied by current price
    Returns None if current price or shares are unavailable.
    """
    if tg is None:
        tg = INDIA_TERMINAL_GROWTH

    px     = ext.km.get('current_price', 0)
    shares = ext.shares_cr()
    debt   = ext.debt()
    cash   = ext.cash()
    if not px or not shares:
        return None

    # Base FCF — same logic as DCFModel (keep in sync)
    fcf_h = ext.fcf_series(5)
    if len(fcf_h) >= 3:
        latest = fcf_h[-1]
        median = _stats.median(fcf_h)
        mean   = sum(fcf_h) / len(fcf_h)
        if latest > 0 and latest <= median * 1.5:
            base = latest
        elif latest > 0:
            base = max(mean, median)
        else:
            pos  = [f for f in fcf_h if f > 0]
            base = _stats.median(pos) if pos else median
    elif fcf_h:
        base = fcf_h[-1]
    else:
        np_series = [v for v in ext.last_n('profit_loss', 'Net Profit', 5) if v and v > 0]
        base = (sum(np_series) / len(np_series) * 0.60) if np_series else 0
    if not base or base <= 0:
        return None

    target_equity = px * shares   # ₹ Cr
    roic_val = ext.roic()

    def _dcf_equity(h_grow: float) -> float:
        gr = []
        for i in range(yrs):
            if i < 5:
                gr.append(h_grow)
            else:
                fade = (i - 4) / (yrs - 4)
                gr.append(h_grow + (tg - h_grow) * fade)
        fcf_list, fcf = [], base
        for g in gr:
            fcf *= (1 + g)
            fcf_list.append(fcf)
        if roic_val and roic_val > tg:
            reinv = tg / roic_val
            tv = fcf_list[-1] * (1 + tg) * (1 - reinv) / (wacc - tg)
        else:
            tv = fcf_list[-1] * (1 + tg) / (wacc - tg)
        pv_fcf = sum(f / (1 + wacc) ** (i + 1) for i, f in enumerate(fcf_list))
        pv_tv  = tv / (1 + wacc) ** yrs
        return pv_fcf + pv_tv - debt + cash

    # Binary search: implied growth in [0%, 60%]
    lo, hi = 0.0, 0.60
    if _dcf_equity(hi) < target_equity:
        # Even at 60% growth, model can't reach current price — cap
        implied = hi
    elif _dcf_equity(lo) > target_equity:
        implied = lo
    else:
        for _ in range(64):
            mid = (lo + hi) / 2
            if _dcf_equity(mid) < target_equity:
                lo = mid
            else:
                hi = mid
        implied = (lo + hi) / 2

    # Historical revenue CAGR (same as used for forward DCF growth seed)
    rev_h = [v for v in ext.last_n('profit_loss', 'Sales', 5) if v and v > 0]
    hist_cagr = ext.cagr(rev_h) if rev_h else None
    fwd_growth = min(max((hist_cagr or 0.10) * 0.80, 0.03), 0.20)

    return {
        'implied_growth':      round(implied, 4),
        'base_fcf':            round(base, 0),
        'historical_rev_cagr': round(hist_cagr, 4) if hist_cagr else None,
        'forward_dcf_growth':  round(fwd_growth, 4),
        'wacc':                round(wacc, 4),
        'tg':                  round(tg, 4),
        'current_price':       round(px, 2),
        'implied_equity_cr':   round(target_equity, 0),
    }


# ── IV vs CMP Gap Analysis ─────────────────────────────────────────────────────

def generate_gap_analysis(ext: 'FinancialDataExtractor', iv: float) -> list:
    """
    Produce data-grounded reasons why Intrynsic's IV differs from the current market price.
    Every reason is derived from actual computed values — no hallucination.

    Returns a list of dicts:
        title    str   — short headline (layperson language)
        detail   str   — one-sentence explanation with actual numbers
        data     str   — the specific data point that supports the reason
        direction str  — 'premium' (market above IV) | 'discount' (market below IV)
        severity str   — 'high' | 'medium' | 'low'
    """
    reasons = []
    px = ext.km.get('current_price', 0) or 0
    if not px or not iv:
        return reasons

    gap_pct = (px - iv) / iv   # positive = market trades above IV
    _co_name = (ext.raw.get('company_info', {}).get('name', '')
                or ext.raw.get('company_info', {}).get('ticker', 'This company'))

    # Banks / NBFCs have no meaningful capex or Free Cash Flow, so the capex- and
    # FCF-based reasons below are nonsensical for them and are suppressed.
    try:
        is_bank = ext._is_bank_or_nbfc()
    except Exception:
        is_bank = False

    # ── 1. Capex investment cycle ──────────────────────────────────────────────
    # Capex = reconstructed true PP&E additions (ΔFixedAssets + Depreciation), NOT
    # Cash-from-Investing (which is polluted by purchases of financial investments /
    # treasury and overstates capex by several multiples). Series are oldest→newest.
    try:
        ocf_all   = ext.get_series('cash_flow', 'Cash from Operations')
        capex_all = ext.get_series('cash_flow', 'Capital Expenditure')
        pairs = [(c, o) for c, o in zip(capex_all, ocf_all)
                 if c is not None and o and o > 0][-3:]   # last 3 yrs, oldest→newest
        if len(pairs) >= 2 and not is_bank:
            ratios = [c / o for c, o in pairs]
            avg_ratio = sum(ratios) / len(ratios)
            if avg_ratio > 0.55:
                latest_ratio = ratios[-1]   # newest year (series is oldest-first)
                reasons.append({
                    'title':     'Heavy investment cycle suppressing Free Cash Flow',
                    'detail':    (f"{_co_name} is reinvesting {latest_ratio*100:.0f}% of its operating "
                                  f"cash flow into property, plant and equipment. "
                                  f"This compresses reported FCF today but should generate "
                                  f"higher cash flows once new capacity comes online."),
                    'data':      f"Capex / Operating CF = {latest_ratio*100:.0f}% (latest year); "
                                 f"avg last 3 years = {avg_ratio*100:.0f}%",
                    'direction': 'premium' if gap_pct > 0 else 'discount',
                    'severity':  'high' if avg_ratio > 0.70 else 'medium',
                })
    except Exception:
        pass

    # ── 2. Revenue growth momentum ────────────────────────────────────────────
    try:
        rev_h = [v for v in ext.last_n('profit_loss', 'Sales', 6) if v and v > 0]
        if len(rev_h) >= 4:
            cagr = ext.cagr(rev_h)
            if cagr and cagr > 0.12:
                reasons.append({
                    'title':     f'Strong revenue growth ({cagr*100:.0f}% CAGR over 5 years)',
                    'detail':    (f"Revenue has grown at {cagr*100:.0f}% per year over the last 5 years "
                                  f"(from ₹{rev_h[0]:,.0f} Cr to ₹{rev_h[-1]:,.0f} Cr). "
                                  f"The market is pricing in continued high growth."),
                    'data':      f"5-yr revenue CAGR = {cagr*100:.1f}%  |  "
                                 f"FY{2026-len(rev_h)+1}: ₹{rev_h[0]:,.0f} Cr → FY2026: ₹{rev_h[-1]:,.0f} Cr",
                    'direction': 'premium' if gap_pct > 0 else 'discount',
                    'severity':  'high' if cagr > 0.18 else 'medium',
                })
    except Exception:
        pass

    # ── 3. Earnings growth vs FCF divergence ──────────────────────────────────
    try:
        eps_series = [v for v in ext.last_n('profit_loss', 'EPS in Rs', 5) if v and v > 0]
        fcf_series = ext.fcf_series(5)
        if len(eps_series) >= 4 and len(fcf_series) >= 4 and not is_bank:
            eps_cagr = ext.cagr(eps_series[::-1])  # oldest to newest
            fcf_vals = [v for v in fcf_series if v and v > 0]
            if eps_cagr and eps_cagr > 0.15 and eps_series:
                reasons.append({
                    'title':     f'Earnings per share growing fast ({eps_cagr*100:.0f}% CAGR) while FCF appears lower',
                    'detail':    (f"EPS has grown at {eps_cagr*100:.0f}% annually. "
                                  f"The market values a company on its earnings power. "
                                  f"DCF uses Free Cash Flow which is currently lower than earnings "
                                  f"because of heavy capital expenditure — not a sign of poor business quality."),
                    'data':      f"EPS 5-yr CAGR = {eps_cagr*100:.1f}%  |  "
                                 f"Latest EPS = ₹{eps_series[0]:,.1f}  |  "
                                 f"Median FCF (last 5yr) = ₹{_stats.median(fcf_series):,.0f} Cr",
                    'direction': 'premium' if gap_pct > 0 else 'discount',
                    'severity':  'medium',
                })
    except Exception:
        pass

    # ── 4. Forward DCF uses backward-looking base (model limitation) ──────────
    try:
        fcf_series = ext.fcf_series(5)
        if fcf_series:
            base_fcf = _stats.median(fcf_series)
            latest_fcf = fcf_series[0] if fcf_series else base_fcf
            # If latest FCF is significantly higher than median, model uses a stale base
            if latest_fcf > base_fcf * 1.3 and not is_bank:
                reasons.append({
                    'title':     'Intrynsic uses a conservative median FCF, not the most recent (higher) FCF',
                    'detail':    (f"Intrynsic's DCF uses the median Free Cash Flow of the last 5 years "
                                  f"(₹{base_fcf:,.0f} Cr) to avoid distortion from one exceptional year. "
                                  f"The most recent year's FCF (₹{latest_fcf:,.0f} Cr) is "
                                  f"{(latest_fcf/base_fcf - 1)*100:.0f}% higher. "
                                  f"If FCF continues at this level, the intrinsic value would be higher."),
                    'data':      f"Median FCF = ₹{base_fcf:,.0f} Cr  |  "
                                 f"Latest FCF = ₹{latest_fcf:,.0f} Cr  |  "
                                 f"Difference = {(latest_fcf/base_fcf - 1)*100:.0f}%",
                    'direction': 'premium' if gap_pct > 0 else 'discount',
                    'severity':  'medium',
                })
    except Exception:
        pass

    # ── 5. P/E multiple expansion (market paying more per rupee of earnings) ──
    try:
        pe = ext.km.get('pe_ratio') or 0
        eps_vals = [v for v in ext.last_n('profit_loss', 'EPS in Rs', 5) if v and v > 0]
        if pe > 0 and len(eps_vals) >= 2:
            # Estimate historical P/E is unavailable directly, but we can note
            # if current P/E is high relative to EPS growth (PEG > 2)
            eps_cagr = ext.cagr(eps_vals[::-1])
            peg = (pe / (eps_cagr * 100)) if eps_cagr and eps_cagr > 0 else None
            if peg and peg > 1.5:
                reasons.append({
                    'title':     f'Market is paying a premium P/E multiple (P/E = {pe:.1f}x, PEG = {peg:.1f}x)',
                    'detail':    (f"Investors are currently paying ₹{pe:.0f} for every ₹1 of earnings. "
                                  f"At {eps_cagr*100:.0f}% EPS growth, the PEG ratio is {peg:.1f}x — "
                                  f"above 1x suggests the market expects growth to accelerate "
                                  f"or is willing to pay a quality premium."),
                    'data':      f"Current P/E = {pe:.1f}x  |  EPS CAGR = {eps_cagr*100:.1f}%  |  PEG = {peg:.1f}x",
                    'direction': 'premium' if gap_pct > 0 else 'discount',
                    'severity':  'high' if peg > 2.5 else 'medium',
                })
    except Exception:
        pass

    # ── 6. DCF model limitation flag (always shown if large gap) ──────────────
    try:
        if abs(gap_pct) > 0.30:
            reasons.append({
                'title':     'DCF is sensitive to growth and discount rate assumptions',
                'detail':    (f"Intrynsic's Intrinsic Value is ₹{iv:,.0f} vs market price ₹{px:,.0f} "
                              f"({abs(gap_pct)*100:.0f}% {'above' if gap_pct > 0 else 'below'} IV). "
                              f"A 1% change in WACC changes the IV by ~13%. "
                              f"The gap does not automatically mean the stock is mis-priced — "
                              f"it means the market's assumptions about future growth are more "
                              f"{'optimistic' if gap_pct > 0 else 'pessimistic'} than Intrynsic's."),
                'data':      f"IV = ₹{iv:,.0f}  |  CMP = ₹{px:,.0f}  |  Gap = {gap_pct*100:+.0f}%",
                'direction': 'premium' if gap_pct > 0 else 'discount',
                'severity':  'low',
            })
    except Exception:
        pass

    return reasons


class EVEBITDAModel:
    def __init__(self, ext: FinancialDataExtractor, ctype: str, overrides: Dict = None):
        self.ext, self.ctype, self.o = ext, ctype, overrides or {}

    def run(self) -> ValuationResult:
        ext     = self.ext
        debt    = ext.debt()
        cash    = ext.cash()
        sh      = ext.shares_cr()
        _co_info      = self.ext.raw.get('company_info', {})
        _screener_sec = _co_info.get('sector') or _co_info.get('industry') or ''
        _co_name      = _co_info.get('name', '')
        _ticker       = self.ext.raw.get('ticker', '')
        mult    = self.o.get('ev_ebitda',
                             get_sector_ev_ebitda_benchmark(_screener_sec, self.ctype, _co_name, _ticker))
        mkt     = ext.km.get('market_cap_cr', 0)

        # ── Damodaran: cyclical sectors must use mid-cycle normalised EBITDA ──
        # For Commodities, a single trailing year reflects peak or trough
        # (commodity cycle). Use 5-year average to smooth the cycle.
        if self.ctype == 'Commodities':
            ebitda_series = [v for v in ext.last_n('profit_loss', 'Operating Profit', 5)
                             if v is not None and v > 0]
            if not ebitda_series:
                ebitda_series = [v for v in [ext.ebitda()] if v > 0]
            ebitda = (sum(ebitda_series) / len(ebitda_series)) if ebitda_series else ext.ebitda()
            ebitda_note = (f"5yr avg EBITDA ({len(ebitda_series)} yrs) — "
                           f"mid-cycle normalised (Damodaran Ch. 17)")
        else:
            ebitda = ext.ebitda()
            ebitda_note = "Latest year Operating Profit (Screener.in P&L)"

        # ── Other Income check ────────────────────────────────────────────────
        # Screener.in "Operating Profit" excludes Other Income by design, which
        # is correct for EV/EBITDA (we're valuing the operating business only).
        # But if Other Income is large (e.g. Maruti's treasury income), the
        # reported EBITDA may understate total earnings power. Flag it.
        other_inc     = ext.latest('profit_loss', 'Other Income') or 0
        other_inc_pct = (other_inc / ebitda * 100) if ebitda else 0
        other_inc_note = ''
        if other_inc_pct >= 5:
            other_inc_note = (
                f"⚠ Other Income = ₹{other_inc:,.0f} Cr "
                f"({other_inc_pct:.1f}% of EBITDA). "
                f"Screener's 'Operating Profit' excludes this — correct for EV/EBITDA "
                f"since we value only the operating business. However, if Other Income "
                f"is recurring (e.g. treasury / investment income), the true earning "
                f"power may be higher than EBITDA alone suggests."
            )

        # ── Sector label for transparency ─────────────────────────────────────
        _inferred_sec = _screener_sec or _infer_screener_sector(_co_name)
        mult_label    = f"{mult:.1f}x  (sector: {_inferred_sec or self.ctype})"

        cur_ev  = mkt + debt - cash
        cur_m   = cur_ev / ebitda if ebitda else 0
        tgt_ev  = ebitda * mult
        eq_cr   = tgt_ev - debt + cash
        iv_ps   = eq_cr / sh if sh else 0
        px      = ext.km.get('current_price', 0)
        details = {
            'EBITDA Source':          ebitda_note,
            'EBITDA (₹ Cr)':          f"₹{ebitda:,.0f}",
            'Target EV/EBITDA (x)':   mult_label,
            'Current EV/EBITDA (x)':  f"{cur_m:.1f}x",
            'Target EV (₹ Cr)':       f"₹{tgt_ev:,.0f}",
            'Less: Debt (₹ Cr)':      f"₹{debt:,.0f}",
            'Add: Cash (₹ Cr)':       f"₹{cash:,.0f}",
            'Equity Value (₹ Cr)':    f"₹{eq_cr:,.0f}",
            'Intrinsic Value/Share':   f"₹{iv_ps:,.0f}",
            '_ebitda':           ebitda,
            '_ebitda_note':      ebitda_note,
            '_other_inc':        other_inc,
            '_other_inc_pct':    round(other_inc_pct, 1),
            '_other_inc_note':   other_inc_note,
            '_mult':             mult,
            '_cur_mult':         cur_m,
            '_tgt_ev':           tgt_ev,
            '_cur_ev':           cur_ev,
            '_debt':             debt,
            '_cash':             cash,
            '_mkt':              mkt,
            '_sh':               sh,
            '_eq_cr':            eq_cr,
            '_iv':               iv_ps,
        }
        return ValuationResult('EV/EBITDA', iv_ps, px, details)


class PEModel:
    def __init__(self, ext: FinancialDataExtractor, ctype: str, overrides: Dict = None):
        self.ext, self.ctype, self.o = ext, ctype, overrides or {}

    def run(self) -> ValuationResult:
        ext   = self.ext
        # Use normalized EPS (3-year average) to exclude exceptional one-time items
        # such as demerger gains that inflate/depress the TTM EPS.
        eps   = ext.eps_for_pe()
        _co_info2     = ext.raw.get('company_info', {})
        _screener_sec = _co_info2.get('sector') or _co_info2.get('industry') or ''
        _co_name2     = _co_info2.get('name', '')
        _ticker2      = ext.raw.get('ticker', '')
        mult  = self.o.get('pe', get_sector_pe_benchmark(_screener_sec, self.ctype, _co_name2, _ticker2))
        iv_ps = eps * mult
        px    = ext.km.get('current_price', 0)
        cur_pe = ext.km.get('pe_ratio', 0)
        sh     = ext.shares_cr()
        details = {
            'EPS (₹) — normalized':  f"₹{eps:.2f}",
            'Target P/E (x)':        f"{mult:.1f}x  (sector: {_screener_sec or _infer_screener_sector(_co_name2) or self.ctype})",
            'Current P/E (x)':       f"{cur_pe:.1f}x",
            'Screener EPS (TTM)':    f"₹{ext.eps():.2f}",
            'Intrinsic Value/Share':  f"₹{iv_ps:,.0f}",
            '_eps':       eps,
            '_target_pe': mult,
            '_cur_pe':    cur_pe,
            '_sh':        sh,
            '_iv':        iv_ps,
        }
        return ValuationResult('P/E Multiple', iv_ps, px, details)


class EVEBITModel:
    """
    EV/EBIT — Damodaran Ch. 18. Preferred over EV/EBITDA when D&A is economically
    meaningful (e.g. Commodities, heavy manufacturing). EBIT already deducts D&A,
    preventing the illusion of profitability in capital-intensive businesses.
    """
    def __init__(self, ext: FinancialDataExtractor, ctype: str, overrides: Dict = None):
        self.ext, self.ctype, self.o = ext, ctype, overrides or {}

    def run(self) -> ValuationResult:
        ext  = self.ext
        ebit = ext.ebit()
        debt = ext.debt()
        cash = ext.cash()
        sh   = ext.shares_cr()
        px   = ext.km.get('current_price', 0)
        if ebit <= 0:
            reason = f"EBIT is ≤ 0 (₹{ebit:,.0f} Cr) — EV/EBIT model cannot run."
            return ValuationResult('EV/EBIT', 0, px,
                {'Note': reason, '_skipped': True, '_skip_reasons': [reason]})
        # EV/EBIT multiple: typically ~15% above EV/EBITDA since it nets out D&A
        _co_info3      = ext.raw.get('company_info', {})
        _screener_sec2 = _co_info3.get('sector') or _co_info3.get('industry') or ''
        _ticker3       = ext.raw.get('ticker', '')
        _ev_ebitda_bench = get_sector_ev_ebitda_benchmark(_screener_sec2, self.ctype,
                                                           _co_info3.get('name', ''), _ticker3)
        mult    = self.o.get('ev_ebit', round(_ev_ebitda_bench * 1.15, 1))
        mkt     = ext.km.get('market_cap_cr', 0)
        cur_ev  = mkt + debt - cash
        cur_m   = cur_ev / ebit if ebit else 0
        tgt_ev  = ebit * mult
        eq_cr   = tgt_ev - debt + cash
        iv_ps   = eq_cr / sh if sh else 0
        details = {
            'EBIT (₹ Cr)':            f"₹{ebit:,.0f}",
            'Target EV/EBIT (x)':     f"{mult:.1f}x",
            'Current EV/EBIT (x)':    f"{cur_m:.1f}x",
            'Target EV (₹ Cr)':       f"₹{tgt_ev:,.0f}",
            'Less: Debt (₹ Cr)':      f"₹{debt:,.0f}",
            'Add: Cash (₹ Cr)':       f"₹{cash:,.0f}",
            'Equity Value (₹ Cr)':    f"₹{eq_cr:,.0f}",
            'Intrinsic Value/Share':   f"₹{iv_ps:,.0f}",
            '_ebit':     ebit,
            '_mult':     mult,
            '_cur_mult': cur_m,
            '_tgt_ev':   tgt_ev,
            '_cur_ev':   cur_ev,
            '_debt':     debt,
            '_cash':     cash,
            '_mkt':      mkt,
            '_sh':       sh,
            '_eq_cr':    eq_cr,
            '_iv':       iv_ps,
        }
        return ValuationResult('EV/EBIT', iv_ps, px, details)


class PBExcessReturnModel:
    def __init__(self, ext: FinancialDataExtractor, overrides: Dict = None,
                 ctype: str = None):
        self.ext, self.o, self.ctype = ext, overrides or {}, ctype

    def run(self) -> ValuationResult:
        ext  = self.ext
        bvps = ext.km.get('book_value', 0)
        roe  = ext.roe() / 100                       # average equity (DuPont-correct)
        beta = self.o.get('beta', ext.infer_beta(self.ctype))
        ke   = self.o.get('ke', INDIA_RISK_FREE_RATE + beta * INDIA_MARKET_PREMIUM)

        # ── Sustainable growth: Damodaran formula g = ROE × Retention Ratio ───
        # Previously hardcoded at 0.10. Now derived from fundamentals.
        # Retention Ratio = 1 − Dividend Payout Ratio.
        # Capped at 2× terminal growth (10%) to prevent runaway g in GGM.
        # P/B is a stable-growth perpetuity — g must be the long-run terminal rate,
        # NOT the near-term ROE×retention rate. Using near-term growth here collapses
        # the (Ke − g) denominator for banks (where Ke ≈ 10%) and blows up the P/B.
        g        = self.o.get('growth', INDIA_TERMINAL_GROWTH)
        g_method = (f"Long-run India nominal GDP growth ({INDIA_TERMINAL_GROWTH*100:.0f}%) "
                    f"— P/B is a stable-growth perpetuity; near-term ROE×retention "
                    f"is not appropriate here")

        denom = ke - g
        if denom <= 0:
            denom = 0.03
        jPB   = max((roe - g) / denom, 0.5)
        iv_ps = jPB * bvps
        px    = ext.km.get('current_price', 0)
        cur_pb = px / bvps if bvps else 0
        details = {
            'Book Value/Share (₹)':   f"₹{bvps:.0f}",
            'ROE (%)':                f"{roe*100:.1f}%",
            'Cost of Equity (%)':     f"{ke*100:.1f}%",
            'Growth Rate (g) Method': g_method,
            'Sustainable Growth (%)': f"{g*100:.1f}%",
            'Justified P/B (x)':      f"{jPB:.2f}x",
            'Current P/B (x)':        f"{cur_pb:.2f}x",
            'Intrinsic Value/Share':   f"₹{iv_ps:,.0f}",
            '_rf':      INDIA_RISK_FREE_RATE,
            '_erp':     INDIA_MARKET_PREMIUM,
            '_beta':    beta,
            '_ke':      ke,
            '_roe':     roe,
            '_g':       g,
            '_g_method':g_method,
            '_jpb':     jPB,
            '_bvps':    bvps,
            '_cur_pb':  cur_pb,
            '_iv':      iv_ps,
        }
        return ValuationResult('P/B + Excess Return', iv_ps, px, details)


class DDMModel:
    def __init__(self, ext: FinancialDataExtractor, overrides: Dict = None,
                 ctype: str = None):
        self.ext, self.o, self.ctype = ext, overrides or {}, ctype

    def run(self) -> ValuationResult:
        ext  = self.ext
        # Dividend base: payout % × EPS — captures interim + final dividends paid across
        # the year (not just a single declared figure). Fall back to the latest declared
        # annual DPS only when the payout ratio is unavailable.
        _payout = ext.latest('profit_loss', 'Dividend Payout %') or \
                  ext.latest('ratios', 'Dividend Payout %') or 0
        _eps_ddm = ext.eps()
        if _payout and _payout > 0 and _eps_ddm and _eps_ddm > 0:
            dps = _eps_ddm * _payout / 100.0
            dps_source = "Dividend payout × EPS (full-year basis)"
        else:
            dps = ext.dividend_per_share()
            dps_source = "Latest declared annual dividend"
        beta = self.o.get('beta', ext.infer_beta(self.ctype))
        ke   = self.o.get('ke', INDIA_RISK_FREE_RATE + beta * INDIA_MARKET_PREMIUM)
        px   = ext.km.get('current_price', 0)

        if dps <= 0:
            reason = ('No dividend history is available for this company, so the '
                      'dividend discount model was not applied.')
            print("[DDM] Skipped: no dividend data (corporate_actions empty / no yield); "
                  "use P/B + Excess Return for banks.")
            return ValuationResult('DDM', 0, px,
                {'Note': f'DDM not run — {reason}',
                 '_skipped': True, '_skip_reasons': [reason]})

        g = self.o.get('div_growth', ext.dividend_growth())

        # Determine g derivation label for the trace
        is_bank = ext._is_bank_or_nbfc()
        roe     = ext.roe()                            # average equity (DuPont-correct)
        payout  = ext.latest('profit_loss', 'Dividend Payout %') or \
                  ext.latest('ratios', 'Dividend Payout %') or 0
        if is_bank and roe > 0:
            retention_pct = 100 - payout
            g_near = roe * (retention_pct / 100)
            g_method = (f"India long-run nominal GDP growth ({INDIA_TERMINAL_GROWTH*100:.1f}%)  "
                        f"[near-term capacity: ROE {roe:.1f}% × Retention {retention_pct:.1f}% "
                        f"= {g_near*100:.1f}% — capped at perpetual GDP rate for GGM]")
        else:
            g_method = "Historical DPS CAGR (actual declared dividends)"


        if ke <= g:
            reason = (f'Ke ({ke*100:.1f}%) ≤ g ({g*100:.1f}%) even after sustainable-growth '
                      f'formula — DDM denominator collapses. Check ROE and payout inputs.')
            print(f"[DDM] Skipped: {reason}")
            return ValuationResult('DDM', 0, px,
                {'Note': f'DDM not run — {reason}',
                 '_skipped': True, '_skip_reasons': [reason]})

        d1 = dps * (1 + g)
        # Floor (Ke − g) at 3.5% — prevents a thin spread from producing
        # astronomically high IVs when Ke is close to g.
        _KE_MINUS_G_FLOOR = 0.035
        raw_denom = ke - g
        denom     = max(raw_denom, _KE_MINUS_G_FLOOR)
        if raw_denom < _KE_MINUS_G_FLOOR:
            print(f"[DDM] (Ke−g) = {raw_denom*100:.1f}% < floor {_KE_MINUS_G_FLOOR*100:.1f}%"
                  f" → floored to {_KE_MINUS_G_FLOOR*100:.1f}%")
        iv_ps = d1 / denom
        details = {
            'DPS Source':             dps_source,
            'DPS (₹)':               f"₹{dps:.2f}",
            'D1 – Expected DPS (₹)': f"₹{d1:.2f}",
            'Growth Rate (g) Method': g_method,
            'Dividend Growth (g)':    f"{g*100:.1f}%",
            'Cost of Equity (Ke)':    f"{ke*100:.1f}%",
            'Ke − g':                 f"{denom*100:.1f}% (raw {raw_denom*100:.1f}%)"
                                      if raw_denom < _KE_MINUS_G_FLOOR
                                      else f"{denom*100:.1f}%",
            'Intrinsic Value/Share':  f"₹{iv_ps:,.0f}",
            '_rf':    INDIA_RISK_FREE_RATE,
            '_erp':   INDIA_MARKET_PREMIUM,
            '_beta':  beta,
            '_ke':    ke,
            '_dps':   dps,
            '_d1':    d1,
            '_g':     g,
            '_iv':    iv_ps,
        }
        return ValuationResult('DDM', iv_ps, px, details)


class BankFCFEModel:
    """
    Free Cash Flow to Equity (FCFE) DCF — specifically designed for banks & NBFCs.

    Why not standard DCF for banks?
    ─────────────────────────────────
    Banks don't have a meaningful WACC because debt (deposits) is an input to
    their business, not a financing choice.  FCFE discounts cash flows available
    to equity holders at the cost of equity (Ke), bypassing the debt issue.

    Formula:
        FCFE  = Net Income × (1 − Equity Reinvestment Rate)
        ERR   = ΔBook Equity / Net Income   (how much of profit is retained to grow)
        Growth (explicit) = ROE × Retention Ratio  (= ROE × ERR)
        Terminal Value    = NI_n × (1 − ERR_stable) × (1 + g_stable) / (Ke − g_stable)
                          where ERR_stable = g_stable / ROE  (Damodaran reinvestment-consistency)
                          NOTE: current-period ERR (high-growth retention) must NOT be used
                          for TV — that underestimates TV ~4× for low-payout banks.
        IV per Share      = [PV of FCFEs + PV of TV] / Shares

    Conditions checked before running:
        ✅ Positive average Net Income (≥ 2 years)
        ✅ Positive Book Equity
        ✅ At least 3 years of profit_loss data
        ✅ Ke > g_stable  (otherwise TV is infinite — model collapses)
        ✅ Ke > g_explicit (same; caught per-year)
    """

    def __init__(self, ext: FinancialDataExtractor, overrides: Dict = None,
                 ctype: str = None):
        self.ext   = ext
        self.o     = overrides or {}
        self.ctype = ctype

    def run(self) -> ValuationResult:
        ext = self.ext
        km  = ext.km
        px  = km.get('current_price', 0)

        # ── 1. Data availability checks ─────────────────────────────────────
        np_series  = ext.last_n('profit_loss', 'Net Profit', 5)
        eq_series  = [
            (ext.latest('balance_sheet', 'Share Capital') or 0) +
            (ext.latest('balance_sheet', 'Reserves') or 0)
        ]  # we only need current equity for book-value check
        bv_series  = ext.last_n('balance_sheet', 'Reserves', 5)  # proxy for equity trend

        reasons_skipped = []

        if len(np_series) < 3:
            reasons_skipped.append(
                f"Insufficient net profit history: only {len(np_series)} year(s) found "
                f"(need ≥ 3). Cannot estimate stable reinvestment rate."
            )

        avg_np = (sum(np_series) / len(np_series)) if np_series else 0
        if avg_np <= 0:
            reasons_skipped.append(
                f"Average net profit is ₹{avg_np:,.0f} Cr — negative or zero. "
                f"FCFE model requires consistently positive earnings."
            )

        bvps = km.get('book_value', 0) or 0
        if bvps <= 0:
            reasons_skipped.append(
                "Book value per share is zero or unavailable. "
                "Cannot compute equity reinvestment rate or growth."
            )

        beta = self.o.get('beta', ext.infer_beta(self.ctype))
        ke   = self.o.get('ke',   INDIA_RISK_FREE_RATE + beta * INDIA_MARKET_PREMIUM)
        tg = self.o.get('terminal_growth', INDIA_TERMINAL_GROWTH)
        if ke <= tg:
            reasons_skipped.append(
                f"Cost of equity (Ke = {ke*100:.1f}%) ≤ terminal growth rate "
                f"(g = {tg*100:.1f}%). Terminal value formula collapses — "
                f"model cannot run."
            )

        if reasons_skipped:
            note = ("Bank FCFE DCF was NOT run for the following reason(s):\n"
                    + "\n".join(f"  • {r}" for r in reasons_skipped))
            print(f"\n[BankFCFE] ⚠  Model skipped:\n" +
                  "\n".join(f"   • {r}" for r in reasons_skipped))
            return ValuationResult(
                'Bank FCFE DCF', 0, px,
                {'Note': note, '_skipped': True, '_skip_reasons': reasons_skipped}
            )

        # ── 2. Equity Reinvestment Rate (ERR) ───────────────────────────────
        # Best source: 1 − dividend payout ratio (most stable, unaffected by mergers).
        # Fallback: ΔBook Equity / Net Income — but this is distorted by mergers,
        # capital raises, or goodwill writedowns, so we cap it conservatively.
        err_source = 'default'

        payout_pct = ext.latest('profit_loss', 'Dividend Payout %') or 0
        if not payout_pct:
            payout_pct = ext.latest('ratios', 'Dividend Payout %') or 0

        if payout_pct and 0 < payout_pct <= 100:
            # Primary: use retained earnings directly from dividend payout.
            # No cap applied — if Screener.in reports payout=16%, ERR=84% is correct.
            # Caps only belong on the ΔBook Equity fallback (which is distorted by mergers).
            err = 1 - payout_pct / 100
            err_source = f"1 − payout ({payout_pct:.1f}%)"
        else:
            # Fallback: ΔBook Equity / Net Income (cap tightly to avoid merger distortion)
            sc_series  = ext.last_n('balance_sheet', 'Share Capital', 5)
            res_series = ext.last_n('balance_sheet', 'Reserves',      5)
            if len(sc_series) >= 2 and len(res_series) >= 2:
                ml = min(len(sc_series), len(res_series))
                eq_vals = [sc_series[i] + res_series[i] for i in range(ml)]
                deltas  = [eq_vals[i] - eq_vals[i - 1] for i in range(1, len(eq_vals))]
                np_for_err = np_series[-(len(deltas)):]
                errs = []
                for delta, n in zip(deltas, np_for_err):
                    if n and n > 0:
                        # Cap each year's ERR at 0.80 — values above this usually
                        # signal merger accounting inflating ΔEquity, not real reinvestment
                        errs.append(max(0.0, min(delta / n, 0.80)))
                err = sum(errs) / len(errs) if errs else 0.40
                err_source = "ΔBook Equity / Net Income"
            else:
                err = 0.40
                err_source = "default (40%)"

        # ── 3. Growth rate (explicit phase) ─────────────────────────────────
        roe = ext.roe() / 100                         # average equity (DuPont-correct)
        if roe <= 0:
            # Fallback: derive from net profit CAGR
            roe = ext.cagr(np_series) or 0.12

        g_explicit = min(roe * err, 0.20)   # cap at 20% — prevents runaway projections

        # Guard: if explicit growth ≥ Ke, the explicit-phase projections still work
        # (year-by-year discounting), but we need to make sure stable growth < Ke.
        # Ke > tg is already checked above. If g_explicit >= Ke, the bank is in a
        # supernormal phase; we run but note this.
        if g_explicit >= ke:
            print(f"[BankFCFE] Note: g_explicit ({g_explicit*100:.1f}%) ≥ Ke ({ke*100:.1f}%). "
                  f"Supernormal phase — explicit DCF runs, terminal uses g_stable={tg*100:.1f}%.")

        yrs = self.o.get('projection_years', 10)

        # ── 4. Base FCFE ─────────────────────────────────────────────────────
        base_ni    = _stats.median(np_series) if len(np_series) >= 3 else avg_np
        base_fcfe  = base_ni * (1 - err)

        # ── 5. Project FCFE ──────────────────────────────────────────────────
        gr = []
        for i in range(yrs):
            if i < 5:
                gr.append(g_explicit)
            else:
                fade = (i - 4) / (yrs - 4)
                gr.append(g_explicit + (tg - g_explicit) * fade)

        proj_fcfe, fcfe = [], base_fcfe
        for g in gr:
            fcfe *= (1 + g)
            proj_fcfe.append(fcfe)

        # ── 6. Discount ──────────────────────────────────────────────────────
        pv_f = [f / (1 + ke) ** (i + 1) for i, f in enumerate(proj_fcfe)]

        # Damodaran reinvestment-consistency fix for terminal value.
        # During the explicit phase, ERR = 1 − payout (e.g. 84%) is correct — the bank
        # retains heavily to fund high growth.  But at terminal growth (g_stable = 5%),
        # the bank only needs to retain:  ERR_stable = g_stable / ROE.
        # For ICICI:  5% / 16.1% = 31%  →  stable payout = 69%, not 16%.
        # Using the current low payout for TV understates terminal value ~4×.
        # The FCFF model already applies this same correction (see DCFModel line ~1850).
        ni_yr10    = proj_fcfe[-1] / (1 - err)            # recover NI from final FCFE
        err_stable = tg / roe if roe > tg else err         # g/ROE (or fall back to current)
        err_stable = min(err_stable, 0.90)                 # cap: never retain >90% in stable state
        fcfe_tv    = ni_yr10 * (1 - err_stable)            # terminal FCFE at stable payout
        tv         = fcfe_tv * (1 + tg) / (ke - tg)
        pv_t = tv / (1 + ke) ** yrs

        equity_value_cr = sum(pv_f) + pv_t
        sh = ext.shares_cr()
        iv_ps = equity_value_cr / sh if sh else 0

        details = {
            'Equity Reinvestment Rate (ERR)': f"{err*100:.1f}%",
            'ERR (Stable, Terminal)':          f"{err_stable*100:.1f}%  (= g/ROE = {tg*100:.0f}%/{roe*100:.1f}%)",
            'ERR Source':                      err_source,
            'ROE (used for growth)':           f"{roe*100:.1f}%",
            'Explicit Growth Rate (g)':        f"{g_explicit*100:.1f}%",
            'Terminal Growth Rate':            f"{tg*100:.1f}%",
            'Cost of Equity (Ke)':             f"{ke*100:.1f}%",
            'Projection Years':                yrs,
            'Base Net Income (₹ Cr)':          f"₹{base_ni:,.0f}",
            'Base FCFE (₹ Cr)':                f"₹{base_fcfe:,.0f}",
            'PV of FCFEs (₹ Cr)':              f"₹{sum(pv_f):,.0f}",
            'Terminal Value (₹ Cr)':           f"₹{tv:,.0f}",
            'PV of Terminal Value (₹ Cr)':     f"₹{pv_t:,.0f}",
            'Total Equity Value (₹ Cr)':       f"₹{equity_value_cr:,.0f}",
            'Shares (Cr)':                     f"{sh:.2f}",
            'Intrinsic Value/Share':           f"₹{iv_ps:,.0f}",
            '_proj_fcfe':                      proj_fcfe,
            '_pv_f':                           pv_f,
            '_gr':                             gr,
            '_yrs':                            yrs,
            '_err':                            err,
            '_err_stable':                     err_stable,
            '_ni_yr10':                        ni_yr10,
            '_fcfe_tv':                        fcfe_tv,
            '_beta':                           beta,
            '_ke':                             ke,
            '_tg':                             tg,
            '_base_ni':                        base_ni,
            '_roe_used':                       roe,
            '_g_explicit':                     g_explicit,
            '_sh_raw':                         sh,
        }

        print(f"[BankFCFE] ERR={err*100:.1f}% ({err_source}) | ROE={roe*100:.1f}% | "
              f"g={g_explicit*100:.1f}% | Ke={ke*100:.1f}% | "
              f"Base FCFE=₹{base_fcfe:,.0f} Cr | IV=₹{iv_ps:,.0f}")

        return ValuationResult('Bank FCFE DCF', iv_ps, px, details)


class EVRevenueModel:
    def __init__(self, ext: FinancialDataExtractor, ctype: str, overrides: Dict = None):
        self.ext, self.ctype, self.o = ext, ctype, overrides or {}

    def run(self) -> ValuationResult:
        ext   = self.ext
        rev   = ext.revenue()
        debt  = ext.debt()
        cash  = ext.cash()
        sh    = ext.shares_cr()
        mkt   = ext.km.get('market_cap_cr', 0)
        cur_ev = mkt + debt - cash
        cur_m  = cur_ev / rev if rev else 0

        # ── EV/Revenue multiple: derived, not hardcoded ────────────────────
        # Approach: sector EV/EBITDA benchmark × this company's EBITDA margin.
        # Rationale: EV/Rev = EV/EBITDA × (EBITDA / Revenue).  Using the company's
        # own margin ensures capital-heavy and capital-light businesses in the same
        # sector get different multiples, reflecting their actual profitability.
        if 'ev_rev' in self.o:
            mult = self.o['ev_rev']   # explicit override always wins
        else:
            ticker  = ext.raw.get('company_info', {}).get('ticker', '').upper()
            ev_ebitda_bmark = get_sector_ev_ebitda_benchmark('', self.ctype, ticker=ticker)
            ebitda  = ext.km.get('ebitda') or ext.latest('profit_loss', 'OPM %')
            rev_val = rev or 1
            # Compute EBITDA margin: prefer km.ebitda / rev, else OPM % directly
            raw_ebitda_cr = ext.km.get('ebitda')
            if raw_ebitda_cr and rev_val:
                ebitda_margin = raw_ebitda_cr / rev_val
            else:
                opm_pct = ext.latest('profit_loss', 'OPM %') or ext.latest('ratios', 'OPM %')
                ebitda_margin = (opm_pct / 100) if opm_pct else 0.20  # fallback 20%
            ebitda_margin = max(0.05, min(ebitda_margin, 0.60))  # clip to [5%, 60%]
            mult = round(ev_ebitda_bmark * ebitda_margin, 1)
            mult = max(1.5, mult)   # floor at 1.5x

        tgt_ev = rev * mult
        eq_cr  = tgt_ev - debt + cash
        iv_ps  = eq_cr / sh if sh else 0
        px     = ext.km.get('current_price', 0)
        if 'ev_rev' in self.o:
            mult_note = "Manual override"
        else:
            mult_note = f"Derived: sector EV/EBITDA × EBITDA margin ({ebitda_margin*100:.1f}%)"
        details = {
            'Revenue (₹ Cr)':          f"₹{rev:,.0f}",
            'EBITDA (₹ Cr)':           f"₹{raw_ebitda_cr:,.0f}",
            'EBITDA Margin':           f"{ebitda_margin*100:.1f}%",
            'Sector EV/EBITDA (x)':    f"{ev_ebitda_bmark:.1f}x",
            'Target EV/Revenue (x)':   f"{mult:.1f}x  [{mult_note}]",
            'Current EV/Revenue (x)':  f"{cur_m:.1f}x",
            'Target EV (₹ Cr)':        f"₹{tgt_ev:,.0f}",
            'Less: Debt (₹ Cr)':       f"₹{debt:,.0f}",
            'Add: Cash (₹ Cr)':        f"₹{cash:,.0f}",
            'Equity Value (₹ Cr)':     f"₹{eq_cr:,.0f}",
            'Intrinsic Value/Share':    f"₹{iv_ps:,.0f}",
            '_rev':            rev,
            '_ebitda':         raw_ebitda_cr,
            '_ebitda_margin':  ebitda_margin,
            '_ev_ebitda_bmark':ev_ebitda_bmark,
            '_mult':           mult,
            '_cur_mult':       cur_m,
            '_tgt_ev':         tgt_ev,
            '_cur_ev':         cur_ev,
            '_debt':           debt,
            '_cash':           cash,
            '_mkt':            mkt,
            '_sh':             sh,
            '_eq_cr':          eq_cr,
            '_iv':             iv_ps,
        }
        return ValuationResult('EV/Revenue', iv_ps, px, details)


class NAVModel:
    def __init__(self, ext: FinancialDataExtractor, overrides: Dict = None):
        self.ext, self.o = ext, overrides or {}

    def run(self) -> ValuationResult:
        ext      = self.ext
        bv_total = ext.book_value_total_cr()
        sh       = ext.shares_cr()
        debt     = ext.debt()
        premium  = self.o.get('nav_premium', 1.5)
        adj_eq   = bv_total * premium
        iv_ps    = adj_eq / sh if sh else 0
        px       = ext.km.get('current_price', 0)
        bvps     = ext.km.get('book_value', 0)
        details  = {
            'Book Value of Equity (₹ Cr)': f"₹{bv_total:,.0f}",
            'NAV Premium Factor':           f"{premium:.1f}x",
            'Adjusted NAV (₹ Cr)':          f"₹{adj_eq:,.0f}",
            'Book Value/Share (₹)':          f"₹{bvps:.0f}",
            'Intrinsic Value/Share':          f"₹{iv_ps:,.0f}",
            'Note': 'NAV estimated via BV × premium. For precision, use company project disclosures.',
        }
        return ValuationResult('NAV', iv_ps, px, details)


class SOTPModel:
    def __init__(self, ext: FinancialDataExtractor, overrides: Dict = None):
        self.ext, self.o = ext, overrides or {}

    def run(self) -> ValuationResult:
        ext       = self.ext
        inv       = self.ext.latest('balance_sheet', 'Investments') or 0
        debt      = ext.debt()
        sh        = ext.shares_cr()
        ebitda    = ext.ebitda()
        op_val    = ebitda * 10
        discount  = self.o.get('holding_discount', 0.30)
        gross     = inv + op_val
        net       = gross * (1 - discount) - debt
        iv_ps     = net / sh if sh else 0
        px        = ext.km.get('current_price', 0)
        details = {
            'Investment Portfolio (₹ Cr)':  f"₹{inv:,.0f}",
            'Operating Business Value (₹ Cr)': f"₹{op_val:,.0f} (EBITDA×10)",
            'Gross SOTP (₹ Cr)':            f"₹{gross:,.0f}",
            'Holding Discount (%)':         f"{discount*100:.0f}%",
            'Less: Debt (₹ Cr)':            f"₹{debt:,.0f}",
            'Net SOTP (₹ Cr)':              f"₹{net:,.0f}",
            'Intrinsic Value/Share':         f"₹{iv_ps:,.0f}",
            'Note': 'SOTP estimated. Precise valuation needs detailed subsidiary analysis.',
        }
        return ValuationResult('SOTP', iv_ps, px, details)


class VCModel:
    def __init__(self, ext: FinancialDataExtractor, overrides: Dict = None):
        self.ext, self.o = ext, overrides or {}

    def run(self) -> ValuationResult:
        ext    = self.ext
        rev    = ext.revenue()
        debt   = ext.debt()
        cash   = ext.cash()
        sh     = ext.shares_cr()
        g      = self.o.get('rev_growth',    0.40)
        mult   = self.o.get('exit_ev_rev',   8.0)
        yrs    = self.o.get('horizon',       5)
        req    = self.o.get('req_return',    0.30)
        t_rev  = rev * ((1 + g) ** yrs)
        exit_ev= t_rev * mult
        exit_eq= exit_ev - debt + cash
        pv_exit= exit_eq / ((1 + req) ** yrs)
        iv_ps  = pv_exit / sh if sh else 0
        px     = ext.km.get('current_price', 0)
        details = {
            'Current Revenue (₹ Cr)':  f"₹{rev:,.0f}",
            'Revenue Growth (%):':     f"{g*100:.0f}% p.a.",
            'Investment Horizon':      f"{yrs} years",
            'Terminal Revenue (₹ Cr)': f"₹{t_rev:,.0f}",
            'Exit EV/Revenue Multiple':f"{mult:.1f}x",
            'Exit EV (₹ Cr)':          f"₹{exit_ev:,.0f}",
            'Required Return (%)':     f"{req*100:.0f}%",
            'PV of Exit Equity (₹ Cr)':f"₹{pv_exit:,.0f}",
            'Intrinsic Value/Share':    f"₹{iv_ps:,.0f}",
        }
        return ValuationResult('VC Method', iv_ps, px, details)


def select_models_with_rationale(
    ext:    'FinancialDataExtractor',
    ctype:  str,
    raw:    Dict,
    overrides: Dict = None,
) -> Dict:
    """
    Decision tree to select the right valuation models BEFORE running them.

    Based on Aswath Damodaran's model-selection framework (Damodaran on Valuation,
    2nd ed., esp. Ch. 2, 12–20) and the model-selection matrix in damodaranvaluation.md.

    Steps (following Damodaran's decision process):
      1.  Is the firm a financial services firm (bank, NBFC, insurance, AMC)?
          → Asset/liability structure makes EV/WACC models inappropriate
      2.  Does the firm pay dividends or have stable payout?  → DDM applicable
      3.  Is FCF positive and predictable?  → FCFF/FCFE DCF applicable
      4.  Is the firm a startup/VC-stage with negative earnings?  → VC method
      5.  Is the firm asset-heavy (real estate)?  → NAV
      6.  Is the firm a holding company?  → SOTP
      7.  Is the firm in a cyclical/commodity sector?  → normalised EV multiples
      8.  Apply relative valuation multiples appropriate to the sector

    Returns:
        {
            'selected':       ['ModelA', 'ModelB', ...],
            'rationale':      {'ModelA': 'reason', 'ModelB': 'reason', ...},
            'excluded':       {'ModelX': 'reason for exclusion', ...},
            'warnings':       ['Warning message 1', ...],
            'decision_steps': ['Step 1 finding', 'Step 2 finding', ...],
        }
    """
    overrides = overrides or {}
    km        = ext.km
    selected:  Dict[str, str] = {}   # model → inclusion reason
    excluded:  Dict[str, str] = {}   # model → exclusion reason
    warnings:  List[str]      = []
    steps:     List[str]      = []

    # ── Helper: data availability checks ──────────────────────────────────────
    has_fcf     = bool([v for v in ext.fcf_series(3) if v and v > 0])
    has_rev     = ext.revenue() > 0
    has_profit  = ext.net_profit() > 0
    has_ebitda  = ext.ebitda() > 0
    has_bvps    = (km.get('book_value') or 0) > 0
    has_roe     = ext.roe() > 0
    has_dps     = ext.dividend_per_share() > 0
    has_eps_hist= len([v for v in ext.last_n('profit_loss', 'EPS in Rs', 3) if v and v > 0]) >= 2
    has_mktcap  = (km.get('market_cap_cr') or 0) > 0

    is_financial = ctype in ('Banks', 'Insurance', 'AssetMgmt')
    is_bank_nbfc = ctype == 'Banks'
    is_insurance = ctype == 'Insurance'
    is_assetmgmt = ctype == 'AssetMgmt'
    is_cyclical  = ctype == 'Commodities'
    is_realestate= ctype == 'Real Estate'
    is_holding   = ctype == 'Holding Companies'
    is_startup   = ctype == 'Startups'
    is_saas      = ctype == 'SaaS'
    is_infra     = ctype == 'Infrastructure'
    is_pharma    = ctype == 'Pharma'
    is_mfg       = ctype == 'Manufacturing'

    # ── STEP 1: Financial services firm check ─────────────────────────────────
    if is_financial:
        steps.append(
            "Step 1 ✅ Financial services firm — EV/WACC models excluded. "
            "Debt is raw material, not financing; FCFF/WACC is undefined for financials."
        )
        excluded['DCF']    = ("Financial firm: WACC undefined — deposits/policyholder "
                              "reserves are operating items, not financial leverage.")
        excluded['EV/EBITDA'] = ("Financial firm: Enterprise Value adds debt back, but "
                                  "debt is raw material for banks/insurers — EV is meaningless.")
        excluded['EV/EBIT']  = ("Financial firm: Same as EV/EBITDA exclusion.")
        excluded['EV/Revenue']= ("Financial firm: Revenue is net interest income / premiums — "
                                  "EV/Revenue multiples are not used for financial firms.")
    else:
        steps.append("Step 1: Non-financial firm — FCFF/WACC models are applicable.")

    # ── STEP 2: Startup / VC-stage ────────────────────────────────────────────
    if is_startup:
        steps.append(
            "Step 2 ✅ Startup/VC-stage: Earnings likely negative. "
            "VC Method (exit-multiple + target return) is primary model."
        )
        selected['VC Method'] = ("VC-stage firm: Value = terminal revenue multiple "
                                  "discounted at VC target return rate.")
        if has_rev:
            selected['EV/Revenue'] = ("Revenue multiple used as exit-valuation anchor.")
        excluded['DCF']        = ("Startup: FCF is negative — terminal value dominates "
                                   "excessively; VC Method is more appropriate.")
        excluded['P/E Multiple']= ("Startup: Earnings likely negative or erratic.")
        excluded['EV/EBITDA']  = ("Startup: EBITDA likely negative in growth phase.")
        steps.append("Step 2 complete — VC Method selected; DCF/P/E/EV excluded.")
        # Return early for startups; remaining checks not applicable
        return {
            'selected':       list(selected.keys()),
            'rationale':      selected,
            'excluded':       excluded,
            'warnings':       warnings,
            'decision_steps': steps,
        }

    # ── STEP 3: Real Estate → NAV ─────────────────────────────────────────────
    if is_realestate:
        steps.append(
            "Step 3 ✅ Real estate firm: Value of land/projects drives worth. "
            "NAV (Net Asset Value) is the primary model."
        )
        selected['NAV'] = ("Real estate: intrinsic value = appraised land + project "
                            "value − debt. NAV is the standard industry metric.")
        if has_ebitda:
            selected['EV/EBITDA'] = ("Secondary: EV/EBITDA for rental-income / "
                                      "hospitality portion of the portfolio.")
        excluded['DCF']       = ("Real estate: FCF is lumpy (project completions). "
                                  "NAV is more reliable for land/project portfolios.")
        excluded['P/E Multiple']= ("Real estate: Net profit distorted by land revaluations "
                                    "and completion timing; P/E is unreliable.")

    # ── STEP 4: Holding Company → SOTP ───────────────────────────────────────
    elif is_holding:
        steps.append(
            "Step 4 ✅ Holding company: Value is the sum of subsidiary stakes. "
            "Sum-of-the-Parts (SOTP) is the primary model."
        )
        selected['SOTP'] = ("Holding company: total value = Σ(stake % × subsidiary IV) "
                             "minus holding company discount (typically 20–30%).")
        if has_bvps and has_roe:
            selected['P/B + Excess Return'] = ("Cross-check: P/B vs. ROE gives market-implied "
                                                "value of the holding entity itself.")
        excluded['DCF'] = ("Holding company: consolidated FCF obscures subsidiary-level "
                            "economics; SOTP is more informative.")

    # ── STEP 5: Banks/NBFCs ───────────────────────────────────────────────────
    elif is_bank_nbfc:
        steps.append(
            "Step 5 ✅ Bank/NBFC: Equity-based models only — FCFE, DDM, P/B. "
            "FCFF/WACC excluded (debt is raw material)."
        )
        if has_bvps and has_roe:
            selected['P/B + Excess Return'] = (
                "Primary: Justified P/B = (ROE − g)/(Ke − g). "
                "Best single metric for bank valuation quality."
            )
        if has_dps:
            selected['DDM'] = ("DDM applicable — dividends are a stable cash payout "
                                "signal for mature banks.")
        else:
            excluded['DDM'] = ("No dividend history in DB — run --dividends to populate. "
                                "P/B + Excess Return and Bank FCFE DCF are used instead.")
        if has_bvps and has_roe and has_eps_hist:
            selected['Bank FCFE DCF'] = ("Bank FCFE: projects equity cash flows at "
                                          "Ke — better than standard DCF for lenders.")
        else:
            excluded['Bank FCFE DCF'] = ("Insufficient book-value or EPS history for FCFE.")

    # ── STEP 6: Insurance ─────────────────────────────────────────────────────
    elif is_insurance:
        steps.append(
            "Step 6 ✅ Insurance company: Embedded Value (EV) model is the gold standard "
            "(Damodaran Ch. 14). Not yet implemented — proxying with P/B + DDM with caveat."
        )
        warnings.append(
            "⚠  Insurance: Embedded Value (EV = VIF + Adjusted Net Worth) is the "
            "definitive model per Damodaran. Implemented proxy: P/B + Excess Return "
            "uses book value as a base — results carry higher uncertainty than EV."
        )
        if has_bvps and has_roe:
            selected['P/B + Excess Return'] = (
                "Insurance proxy: P/B reflects net worth; ROE vs. CoE gives excess-return "
                "adjustment. Use with caution — EV model is more appropriate."
            )
        if has_dps:
            selected['DDM'] = ("DDM cross-check: life insurers pay stable dividends; "
                                "DDM gives a floor valuation based on dividend capacity.")
        else:
            excluded['DDM'] = ("No dividend history — P/B proxy used as sole model.")
        excluded['DCF']       = ("Insurance: FCFF is not defined; policyholder reserves "
                                  "are not financial debt.")
        excluded['EV/EBITDA'] = ("Insurance: EBITDA is not a meaningful metric for insurers "
                                  "(claims, reserves, and investment income dominate P&L).")

    # ── STEP 7: Asset Management ──────────────────────────────────────────────
    elif is_assetmgmt:
        steps.append(
            "Step 7 ✅ Asset Management / Brokerage: capital-light model. "
            "P/E and EV/EBITDA are standard. AUM-based multiples preferred but "
            "AUM data not available in this system."
        )
        if has_eps_hist:
            selected['P/E Multiple'] = ("AMC/Broker: capital-light, earnings-driven. "
                                         "P/E is the primary metric for established AMCs.")
        if has_ebitda:
            selected['EV/EBITDA'] = ("Secondary: EV/EBITDA cross-checks profitability "
                                      "before interest and tax.")
        excluded['DCF']    = ("AMC: Capital-light — CapEx and working capital are minimal; "
                               "FCFF is less meaningful than earnings multiples.")
        excluded['Bank FCFE DCF'] = ("AMC is not a lending institution.")
        excluded['P/B + Excess Return'] = (
            "AMC: Book value is not the primary value driver "
            "(AUM × fee rate drives earnings, not balance sheet)."
        )

    # ── STEP 8: Cyclical / Commodities ────────────────────────────────────────
    elif is_cyclical:
        # Oil & gas integrated companies (Reliance, ONGC, BPCL etc.) have more
        # predictable medium-term cash flows than pure metals/mining — DCF is
        # standard practice for them (Damodaran uses DCF for integrated oil majors).
        _ticker_upper = (ext.raw.get('ticker') or
                         ext.raw.get('company_info', {}).get('ticker', '')).upper()
        _is_oil_gas   = _COMPANIES_SECTOR_MAP.get(_ticker_upper) == 'Oil, Gas & Consumable Fuels'

        steps.append(
            "Step 8 ✅ Cyclical/Commodity sector: normalised (mid-cycle) EBITDA required. "
            "Trailing earnings are either peak or trough — use 5yr average."
            + (" Oil & gas sub-type: DCF also applicable (predictable medium-term FCF)."
               if _is_oil_gas else "")
        )
        if has_ebitda:
            selected['EV/EBITDA'] = ("Commodity: EV/EBITDA on 5yr average (mid-cycle "
                                      "normalised) EBITDA removes boom/bust distortion.")
            selected['EV/EBIT']   = ("EV/EBIT adjusts for D&A — preferred for high-CapEx "
                                      "commodity businesses (steel, mining, cement).")
        if has_eps_hist:
            selected['P/E Multiple'] = ("Normalised P/E as cross-check. Damodaran: "
                                         "use mid-cycle earnings, not trailing.")
        if _is_oil_gas:
            selected['DCF'] = ("Oil & gas DCF: integrated majors have predictable "
                                "medium-term FCF from refining/distribution. "
                                "Normalise over commodity price cycle.")
        else:
            excluded['DCF'] = ("Commodity DCF: FCF is highly cyclical — terminal value "
                                "dominates and is extremely sensitive to g and WACC. "
                                "Relative multiples with normalised EBITDA are more robust.")

    # ── STEP 9: Infrastructure ────────────────────────────────────────────────
    elif is_infra:
        steps.append(
            "Step 9 ✅ Infrastructure: long-dated, stable cash flows. "
            "DCF is appropriate; EV/EBITDA as cross-check."
        )
        if has_fcf:
            selected['DCF'] = ("Infrastructure: long concession periods generate "
                                "predictable FCF — DCF captures perpetuity value well.")
        else:
            warnings.append("⚠  Infrastructure DCF: FCF data sparse — results may be "
                             "less reliable. Verify CapEx and OCF inputs.")
            selected['DCF'] = ("Infrastructure DCF run despite sparse FCF — "
                                "check diagnostic output.")
        if has_ebitda:
            selected['EV/EBITDA'] = ("EV/EBITDA cross-check vs. listed infra peers.")
        excluded['P/E Multiple'] = ("Infrastructure: heavy D&A distorts net profit; "
                                     "EV/EBITDA and DCF are more appropriate.")

    # ── STEP 10: SaaS / IT ────────────────────────────────────────────────────
    elif is_pharma:
        steps.append(
            "Step 10a ✅ Pharma/Healthcare: DCF + EV/EBITDA + P/E are standard. "
            "R&D-intensive; Damodaran pharma beta applied."
        )
        if has_fcf:
            selected['DCF'] = ("Pharma DCF: stable FCF from branded/generic portfolio. "
                                "WACC uses Damodaran pharma beta (lower than manufacturing).")
        else:
            warnings.append("⚠  Pharma: FCF unavailable — DCF estimated from Net Profit × 65%.")
            selected['DCF'] = ("Pharma DCF on estimated FCF — treat as directional.")
        if has_ebitda:
            selected['EV/EBITDA'] = ("EV/EBITDA: peer comparison vs. listed pharma. "
                                      "Sector median ~23x (NSE Pharmaceuticals).")
        if has_eps_hist:
            selected['P/E Multiple'] = ("P/E: earnings-per-share anchor. "
                                         "Pharma sector benchmark ~30x (NSE median).")
        excluded['EV/Revenue'] = ("Pharma: Revenue multiples less standard; "
                                   "EBITDA better captures R&D-adjusted profitability.")
        excluded['DDM'] = ("Pharma: Dividends are secondary; growth drives value.")

    elif is_saas:
        steps.append(
            "Step 10b ✅ SaaS/IT: growth drives value. "
            "DCF + EV/Revenue + EV/EBITDA are the primary models."
        )
        if has_fcf:
            selected['DCF'] = ("SaaS DCF: positive FCF — discount at WACC with "
                                "high-growth phase reflecting re-investment in growth.")
        else:
            warnings.append("⚠  SaaS: FCF negative or unavailable — DCF will rely on "
                             "estimated FCF from earnings. Results carry higher uncertainty.")
            selected['DCF'] = ("SaaS DCF run on estimated FCF — treat as directional.")
        if has_rev:
            selected['EV/Revenue'] = ("EV/Revenue: standard for pre-profit or "
                                       "high-growth SaaS where ARR is the anchor.")
        if has_ebitda:
            selected['EV/EBITDA'] = ("EV/EBITDA: applicable for mature IT services firms "
                                      "(Infosys, TCS, Wipro) with stable EBITDA margins. "
                                      "Cross-checks EV/Revenue via EBITDA margin bridge.")
        if has_dps:
            selected['DDM'] = (
                "DDM applicable — mature IT/SaaS firm with consistent dividend track record. "
                "Gordon Growth Model gives a dividend-capacity floor valuation."
            )
        else:
            excluded['DDM'] = ("SaaS: No/minimal dividends — growth firms retain earnings.")
        excluded['P/B + Excess Return'] = (
            "SaaS: Book value is minimal (capital-light); P/B is not meaningful."
        )

    # ── STEP 11: Manufacturing (catch-all) ────────────────────────────────────
    else:  # Manufacturing or unknown
        steps.append(
            "Step 11 ✅ Manufacturing / General: "
            "DCF + EV/EBITDA + P/E are the standard trio."
        )
        if has_fcf:
            selected['DCF'] = ("Manufacturing DCF: positive FCF — Damodaran's "
                                "preferred primary model for established firms.")
        else:
            warnings.append("⚠  Manufacturing: FCF is negative or unavailable. "
                             "DCF estimated from Net Profit × 65%. Verify CapEx.")
            selected['DCF'] = ("Manufacturing DCF run on estimated FCF (NP × 65%).")
        if has_ebitda:
            selected['EV/EBITDA'] = ("Industry comparison via EV/EBITDA multiple — "
                                      "cross-checks the DCF result against peer pricing.")
        if has_eps_hist:
            selected['P/E Multiple'] = ("P/E: simple earnings-per-share anchor. "
                                         "Damodaran: useful cross-check for mature firms.")
        if not has_fcf and not has_ebitda:
            warnings.append("⚠  Insufficient data: FCF, EBITDA, and EPS all unavailable. "
                             "Results will be unreliable.")

    # ── STEP 12: Data quality warnings ───────────────────────────────────────
    if not has_mktcap:
        warnings.append("⚠  Market cap unavailable — upside calculations will be zero.")
    if not has_bvps and ctype in ('Banks', 'Insurance', 'AssetMgmt'):
        warnings.append("⚠  Book value per share unavailable — P/B model will produce ₹0.")
    if not has_rev:
        warnings.append("⚠  Revenue unavailable — revenue-based multiples will fail.")

    # ── Merge with VALUATION_METHODS default (add any not already selected) ──
    # If the decision tree's selected list is empty (edge case), fall back to defaults
    if not selected:
        default_methods = VALUATION_METHODS.get(ctype, ['DCF'])
        for m in default_methods:
            if m not in selected and m not in excluded:
                selected[m] = f"Default method for {ctype} — specific conditions not evaluated."
        warnings.append("⚠  Decision tree produced no selection — defaulting to "
                         f"standard methods for {ctype}.")

    steps.append(
        f"Final selection: {list(selected.keys())} | "
        f"Excluded: {list(excluded.keys())}"
    )

    return {
        'selected':       list(selected.keys()),
        'rationale':      selected,
        'excluded':       excluded,
        'warnings':       warnings,
        'decision_steps': steps,
    }


def run_all_models(ext: FinancialDataExtractor, ctype: str,
                   methods: List[str],
                   overrides: Dict = None) -> List[ValuationResult]:
    o = overrides or {}
    dispatch = {
        'DCF':               lambda: DCFModel(ext, overrides=o, ctype=ctype).run(),
        'EV/EBITDA':         lambda: EVEBITDAModel(ext, ctype, overrides=o).run(),
        'EV/EBIT':           lambda: EVEBITModel(ext, ctype, overrides=o).run(),
        'P/E Multiple':      lambda: PEModel(ext, ctype, overrides=o).run(),
        'P/B + Excess Return': lambda: PBExcessReturnModel(ext, overrides=o, ctype=ctype).run(),
        'DDM':               lambda: DDMModel(ext, overrides=o, ctype=ctype).run(),
        'Bank FCFE DCF':     lambda: BankFCFEModel(ext, overrides=o, ctype=ctype).run(),
        'EV/Revenue':        lambda: EVRevenueModel(ext, ctype, overrides=o).run(),
        'NAV':               lambda: NAVModel(ext, overrides=o).run(),
        'SOTP':              lambda: SOTPModel(ext, overrides=o).run(),
        'VC Method':         lambda: VCModel(ext, overrides=o).run(),
    }
    results = []
    for m in methods:
        try:
            r = dispatch[m]()
            results.append(r)
            if r.details.get('_skipped'):
                # Model ran but determined it cannot produce a valid IV
                reasons = r.details.get('_skip_reasons', [])
                print(f"   ⚠  {m:25s}  SKIPPED — conditions not met:")
                for reason in reasons:
                    print(f"         → {reason}")
            else:
                upd = f"{'↑' if r.upside >= 0 else '↓'}{abs(r.upside):.1f}%"
                print(f"   ✅ {m:25s}  ₹{r.iv:>9,.0f}  {upd:>8}  [{r.verdict}]")
        except Exception as e:
            print(f"   ⚠  {m}: {e}")
    return results


# ════════════════════════════════════════════════════════════════════════════
# LAY PERSON EXPLANATION
# ════════════════════════════════════════════════════════════════════════════

METHOD_PLAIN = {
    'DCF':               ("Future Cash Flows Method",
                          "We estimated all the cash this company will generate "
                          "over the next 10 years and asked: what is that stream of "
                          "future money worth in today's rupees? Think of it like "
                          "deciding the value of a shop based on its expected future profits."),
    'EV/EBITDA':         ("Industry Comparison Method",
                          "We compared the company's operating earnings against what "
                          "similar companies trade for in the market. If peers are valued at "
                          "₹12 for every ₹1 of operating profit, we apply that same yardstick."),
    'P/E Multiple':      ("Earnings Multiple Method",
                          "We looked at how many rupees investors pay per rupee of annual profit. "
                          "A P/E of 20 means you pay ₹20 for every ₹1 the company earns. "
                          "We compare this to industry peers."),
    'P/B + Excess Return': ("Bank Net Worth Method",
                            "For banks, the best measure is how much the market pays vs. the "
                            "bank's true net worth (assets minus liabilities). We adjust for "
                            "how profitable the bank is compared to its cost of capital."),
    'DDM':               ("Dividend Discount Method",
                          "We valued the stock like a rental property — based solely on the "
                          "dividends it pays out. If you buy this share, you get a stream of "
                          "dividends. What is that income stream worth today?"),
    'Bank FCFE DCF':     ("Bank Cash Flow Method",
                          "Banks can't use a standard DCF because their debt (deposits) is raw "
                          "material, not financing. Instead, we project the actual free cash "
                          "available to shareholders after the bank has retained enough equity "
                          "to keep growing — then discount those flows at the required return "
                          "on equity. Think of it as asking: what is this bank's future dividend "
                          "capacity (including retained growth) worth today?"),
    'EV/Revenue':        ("Revenue Multiple Method",
                          "For tech/SaaS companies that invest heavily in growth (sometimes at "
                          "the expense of current profits), we compare the company's total value "
                          "to its revenues, as peers are priced."),
    'NAV':               ("Asset Value Method",
                          "For real estate companies, what matters most is the value of "
                          "land, projects and buildings minus what they owe. We estimate "
                          "the 'Net Asset Value' of the company's property portfolio."),
    'SOTP':              ("Sum of Parts Method",
                          "Holding companies own pieces of many businesses. We value each "
                          "piece separately (like valuing different rooms in a house) and "
                          "add them up, applying a discount since the market usually prices "
                          "holding companies below the sum of their parts."),
    'VC Method':         ("Venture Capital Method",
                          "For high-growth startups, we estimate what the company might be "
                          "worth at exit in 5 years (using revenue multiples), then discount "
                          "that back to today at the return required by venture investors."),
    'EV/EBIT':           ("After-Depreciation Comparison Method",
                          "Similar to the EV/EBITDA comparison, but we deduct depreciation "
                          "first — making this better for capital-intensive businesses (metals, "
                          "mining, heavy industry) where equipment wear-and-tear is a real cost."),
}


def _blend_reason(method: str, code: str) -> str:
    """Plain-English, retail-friendly reason a method was set aside from the blend."""
    m = (method or "").lower()
    if "ddm" in m or "dividend" in m:
        if code == "ddm_payout":
            return "This company pays little or no dividend, so a dividend-based value isn't meaningful here."
        return "Dividends aren't the right lens for valuing this type of company."
    if "p/e" in m:
        return "Profits swing too much in this kind of business to value it on a simple P/E."
    if "ev/ebitda" in m or "ev/ebit" in m or "ev/revenue" in m:
        return "Enterprise-value multiples don't fit this type of company."
    if "dcf" in m:
        return "A standard DCF doesn't suit this type of company's balance sheet."
    return "This method doesn't fit this type of company, so it's set aside."


def generate_explanation(cname: str, ctype: str, results: List[ValuationResult],
                          km: Dict, nse_sector: str = None,
                          payout_pct: float = None) -> Dict:
    px  = km.get('current_price', 0)
    pe  = km.get('pe_ratio', 0)
    roe = km.get('roe', 0)
    roce = km.get('roce', 0)

    # ── C6 base-FCF plausibility gate: keep an unreliable-base DCF OUT of the blend ──
    # The DCF still appears in the per-model breakdown; it's simply not counted in the
    # blended IV, and is flagged with a plain-English reason. Fairly-valued names have a
    # sane base and are never touched.
    _c6_dropped = {}
    _blend_src  = []
    for r in results:
        if (r.method or '').upper().startswith('DCF') and r.details.get('_base_reliable') is False:
            _c6_dropped[r.method] = r.details.get('_base_flag') or \
                "DCF set aside: the cash-flow base looks unreliable for this company."
        else:
            _blend_src.append(r)

    valid = [r for r in _blend_src if r.iv > 0 and r.verdict != 'Insufficient Data']
    ivs   = [r.iv for r in valid]

    # ── H1 fix: sector-aware, reliability-weighted blend ─────────────────────
    # A weighted MEDIAN over the models that BOTH apply to this sector AND
    # produced a valid IV — replaces the old equal-weight mean + majority vote,
    # so a single off-model IV can no longer "spoil the broth". Sector weights,
    # DDM-if-payer, the SOTP company-level overlay, and drop-&-renormalise all
    # live in model_weight_resolver.py. Falls back to the legacy trimmed-mean
    # if the resolver can't be imported or yields no central value.
    if payout_pct is None:
        payout_pct = km.get('dividend_payout_pct')

    blend = None
    try:
        try:
            from equity_analyst.model_weight_resolver import resolve_blend, verdict_from
        except ImportError:
            from model_weight_resolver import resolve_blend, verdict_from
        blend = resolve_blend(_blend_src, nse_sector=nse_sector, ctype=ctype,
                              payout_pct=payout_pct)
    except Exception:
        blend = None

    blend_info = {}   # method -> {in_blend: bool, reason: str} for the UI
    if blend and blend.get('central', 0) > 0:
        # Displayed range uses the tightened band (negligible-weight methods excluded)
        low_iv  = blend.get('band_low', blend['low'])
        high_iv = blend.get('band_high', blend['high'])
        avg_iv  = blend['central']
        overall = verdict_from(avg_iv, px)
        for m in blend.get('weights', {}):
            blend_info[m] = {'in_blend': True, 'reason': ''}
        for m, code in blend.get('dropped_detail', {}).items():
            blend_info[m] = {'in_blend': False, 'reason': _blend_reason(m, code)}
    else:
        # ── legacy fallback: majority vote + trimmed mean ────────────────────
        votes = {}
        for r in valid:
            votes[r.verdict] = votes.get(r.verdict, 0) + 1
        overall = max(votes, key=votes.get) if votes else 'Insufficient Data'
        # Trim outlier IVs: if 3+ models, drop any > 4× or < ¼ of the median.
        if len(ivs) >= 3:
            sorted_ivs = sorted(ivs)
            median_iv  = sorted_ivs[len(sorted_ivs) // 2]
            trimmed    = [iv for iv in ivs if median_iv / 4 <= iv <= median_iv * 4]
            if len(trimmed) >= 2:
                ivs = trimmed
        low_iv  = min(ivs) if ivs else px
        high_iv = max(ivs) if ivs else px
        avg_iv  = sum(ivs) / len(ivs) if ivs else px

    # ── C6: record the set-aside DCF in the blend breakdown (shown, not counted) ──
    for _m, _note in _c6_dropped.items():
        blend_info[_m] = {'in_blend': False, 'reason': _note}

    upside  = (avg_iv - px) / px * 100 if px else 0

    # Neutral, factual headline — we present the gap between the market price and the
    # models' fair-value estimate as information only. We deliberately do NOT label a
    # stock overvalued/undervalued or imply a buy/sell view: Intrynsic is not a SEBI-
    # registered Research Analyst or Investment Adviser, and these are model estimates,
    # not advice. (The internal `overall` verdict is retained for blend logic/colours.)
    if overall == 'Insufficient Data':
        headline = (f"There isn't enough reliable data to estimate a fair value for {cname} "
                    f"with confidence.")
    elif px and round(abs(upside)) == 0:
        headline = (f"{cname}'s market price (₹{px:,.0f}) is broadly in line with our models' "
                    f"fair-value estimate of ₹{avg_iv:,.0f}.")
    else:
        _dir = "below" if upside > 0 else "above"
        headline = (f"{cname}'s market price (₹{px:,.0f}) is {abs(upside):.0f}% {_dir} our models' "
                    f"fair-value estimate of ₹{avg_iv:,.0f}. This is a model output for information "
                    f"only — not a recommendation to buy, sell, or hold.")

    plain_results = []
    for r in results:
        if r.method in METHOD_PLAIN:
            ttl, desc = METHOD_PLAIN[r.method]
            plain_results.append({
                'method': r.method, 'title': ttl,
                'description': desc,
                'iv': r.iv, 'upside': r.upside, 'verdict': r.verdict,
            })

    metrics_plain = []
    if pe:
        metrics_plain.append(
            f"P/E of {pe:.1f}x → you pay ₹{pe:.0f} for every ₹1 of annual profit. "
            + ("This is cheap vs. peers." if pe < SECTOR_BENCHMARKS.get(ctype, {}).get('pe', pe)
               else "This is at a premium to peers."))
    if roe:
        metrics_plain.append(
            f"ROE of {roe:.1f}% → for every ₹100 shareholders have invested, "
            f"the company earns ₹{roe:.0f} in profit.")
    if roce:
        metrics_plain.append(
            f"ROCE of {roce:.1f}% → shows how efficiently all capital (equity + debt) "
            f"is being deployed.")

    return {
        'overall': overall, 'headline': headline,
        'current_price': px, 'iv_low': low_iv, 'iv_high': high_iv, 'iv_avg': avg_iv,
        'upside': upside, 'plain_results': plain_results,
        'blend': blend_info,
        'metrics_plain': metrics_plain,
        'risks': [
            "⚠  This is an automated analysis, NOT investment advice.",
            "⚠  Models rely on assumptions (WACC, growth rates, multiples) which may be wrong.",
            "⚠  Past financial performance does not guarantee future results.",
            "⚠  Stock prices are influenced by macro factors not captured here.",
            "⚠  Please consult a SEBI-registered investment advisor before investing.",
        ]
    }


# ════════════════════════════════════════════════════════════════════════════
# EXCEL BUILDER
# ════════════════════════════════════════════════════════════════════════════

# ── Style helpers ────────────────────────────────────────────────────────────

def _font(bold=False, size=11, color="000000", italic=False):
    return Font(name='Arial', bold=bold, size=size, color=color, italic=italic)

def _fill(hex_color):
    return PatternFill("solid", fgColor=hex_color)

def _border(style='thin'):
    s = Side(style=style)
    return Border(left=s, right=s, top=s, bottom=s)

def _align(h='left', v='center', wrap=False):
    return Alignment(horizontal=h, vertical=v, wrap_text=wrap)

BLUE   = "0000FF"   # hardcoded inputs
BLACK  = "000000"   # formulas / calculated
GREEN  = "008000"   # cross-sheet links
RED    = "FF0000"   # external links

HDR_DARK  = "1F3864"   # dark navy header
HDR_MED   = "2F5496"   # medium blue subheader
ACCENT    = "C9DAF8"   # light blue accent
GREY_FILL = "F2F2F2"
WHITE     = "FFFFFF"
GREEN_FILL= "D9EAD3"
RED_FILL  = "FCE4D6"
AMBER_FILL= "FFF2CC"

VERDICT_COLORS = {
    'UNDERVALUED':     (GREEN_FILL, "375623"),
    'OVERVALUED':      (RED_FILL,   "9C0006"),
    'FAIRLY PRICED':   (AMBER_FILL, "7D6608"),
    'Insufficient Data': (GREY_FILL, "595959"),
}


def _write(ws, row, col, value, font=None, fill=None, align=None, border=None, num_fmt=None):
    cell = ws.cell(row=row, column=col, value=value)
    if font:   cell.font = font
    if fill:   cell.fill = fill
    if align:  cell.alignment = align
    if border: cell.border = border
    if num_fmt: cell.number_format = num_fmt
    return cell


def _header_row(ws, row, cols, texts, bg=HDR_DARK, fg=WHITE, size=11, bold=True):
    for col, text in zip(cols, texts):
        cell = ws.cell(row=row, column=col, value=text)
        cell.font    = Font(name='Arial', bold=bold, size=size, color=fg)
        cell.fill    = PatternFill("solid", fgColor=bg)
        cell.alignment = _align('center', 'center')
        cell.border  = _border()


def _section_title(ws, row, col, text, span_to=None):
    cell = ws.cell(row=row, column=col, value=text)
    cell.font  = _font(bold=True, size=11, color=WHITE)
    cell.fill  = _fill(HDR_MED)
    cell.alignment = _align('left', 'center')
    if span_to:
        ws.merge_cells(start_row=row, start_column=col,
                       end_row=row, end_column=span_to)


# ── Dashboard sheet ─────────────────────────────────────────────────────────

def build_dashboard(wb, raw: Dict, ctype: str, results: List[ValuationResult],
                    expl: Dict):
    ws = wb.create_sheet("Dashboard")
    ws.sheet_view.showGridLines = False

    col_widths = [2, 28, 18, 18, 18, 18, 18, 2]
    for i, w in enumerate(col_widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w

    km   = raw.get('key_metrics', {})
    info = raw.get('company_info', {})
    cname = info.get('name', raw['ticker'])
    px   = km.get('current_price', 0)

    # ── Title banner ─────────────────────────────────────────────────────
    ws.row_dimensions[1].height = 8
    ws.row_dimensions[2].height = 36
    ws.row_dimensions[3].height = 22

    ws.merge_cells('B2:G2')
    t = ws['B2']
    t.value     = f"📊 EQUITY RESEARCH — {cname}"
    t.font      = Font(name='Arial', bold=True, size=16, color=WHITE)
    t.fill      = _fill(HDR_DARK)
    t.alignment = _align('center', 'center')

    ws.merge_cells('B3:G3')
    s = ws['B3']
    s.value     = (f"Ticker: {raw['ticker']}  |  Sector: {info.get('sector','N/A')}  |  "
                   f"Type: {ctype}  |  As of: {raw['fetch_date']}  |  "
                   f"Source: screener.in")
    s.font      = Font(name='Arial', size=10, color=WHITE, italic=True)
    s.fill      = _fill(HDR_MED)
    s.alignment = _align('center', 'center')

    # ── Key metrics block ─────────────────────────────────────────────────
    ws.row_dimensions[5].height = 16
    _section_title(ws, 5, 2, "KEY FINANCIAL METRICS", span_to=7)

    metric_pairs = [
        [("Market Cap", f"₹{km.get('market_cap_cr',0):,.0f} Cr"),
         ("Current Price", f"₹{px:,.0f}")],
        [("P/E Ratio", f"{km.get('pe_ratio',0):.1f}x"),
         ("Book Value/Share", f"₹{km.get('book_value',0):,.0f}")],
        [("ROE", f"{km.get('roe',0):.1f}%"),
         ("ROCE", f"{km.get('roce',0):.1f}%")],
        [("52W High", f"₹{km.get('high_52w',0):,.0f}"),
         ("52W Low", f"₹{km.get('low_52w',0):,.0f}")],
        [("Dividend Yield", f"{km.get('dividend_yield',0):.2f}%"),
         ("EPS", f"₹{km.get('eps',0):.2f}")],
    ]

    for ri, pair in enumerate(metric_pairs, 6):
        ws.row_dimensions[ri].height = 20
        for ci, (label, value) in enumerate(pair):
            lc = 2 + ci * 3
            vc = lc + 1
            lbl = ws.cell(row=ri, column=lc, value=label)
            lbl.font      = _font(bold=True, size=10, color="2F5496")
            lbl.fill      = _fill(ACCENT)
            lbl.alignment = _align('right', 'center')
            lbl.border    = _border()

            val = ws.cell(row=ri, column=vc, value=value)
            val.font      = _font(bold=True, size=11)
            val.fill      = _fill(GREY_FILL)
            val.alignment = _align('left', 'center')
            val.border    = _border()
            ws.merge_cells(start_row=ri, start_column=vc,
                           end_row=ri, end_column=vc+1)

    # ── Valuation verdict ─────────────────────────────────────────────────
    ovr = expl['overall']
    vfill, vfont = VERDICT_COLORS.get(ovr, (GREY_FILL, "000000"))

    ws.row_dimensions[12].height = 10
    ws.row_dimensions[13].height = 46

    ws.merge_cells('B13:G13')
    vc_cell = ws['B13']
    vc_cell.value     = f"MARKET PRICE VS MODEL FAIR VALUE:  {neutral_verdict(ovr)}"
    vc_cell.font      = Font(name='Arial', bold=True, size=20, color=vfont)
    vc_cell.fill      = _fill(vfill)
    vc_cell.alignment = _align('center', 'center')
    vc_cell.border    = _border('medium')

    ws.row_dimensions[14].height = 22
    ws.merge_cells('B14:G14')
    sub = ws['B14']
    sub.value = (f"Intrinsic Value Range: ₹{expl['iv_low']:,.0f} – ₹{expl['iv_high']:,.0f}  "
                 f"(Avg: ₹{expl['iv_avg']:,.0f})   "
                 f"vs Current Price: ₹{px:,.0f}   "
                 f"Avg Upside/Downside: {expl['upside']:+.1f}%")
    sub.font      = _font(size=11, bold=True)
    sub.fill      = _fill(ACCENT)
    sub.alignment = _align('center', 'center')

    # ── Model results table ───────────────────────────────────────────────
    ws.row_dimensions[16].height = 10
    ws.row_dimensions[17].height = 18
    _section_title(ws, 17, 2, "VALUATION MODEL RESULTS", span_to=7)
    _header_row(ws, 18, [2, 3, 4, 5, 6, 7],
                ['Model', 'Intrinsic Value (₹)', 'Current Price (₹)',
                 'Upside/Downside', 'Verdict', 'Method'],
                bg=HDR_MED)

    for ri, r in enumerate(results, 19):
        ws.row_dimensions[ri].height = 18
        vf, vfc = VERDICT_COLORS.get(r.verdict, (GREY_FILL, "000000"))
        row_fill = _fill(GREY_FILL if ri % 2 == 0 else WHITE)

        def _rc(col, val, bold=False, color=BLACK, fill_=None, align_='center', num_fmt=None):
            c = ws.cell(row=ri, column=col, value=val)
            c.font      = _font(bold=bold, color=color)
            c.fill      = fill_ or row_fill
            c.alignment = _align(align_, 'center')
            c.border    = _border()
            if num_fmt:
                c.number_format = num_fmt

        _rc(2, r.method, bold=True, align_='left')
        _rc(3, round(r.iv, 0), color=BLUE, num_fmt='₹#,##0')
        _rc(4, round(r.px, 0), num_fmt='₹#,##0')
        upd = f"{r.upside:+.1f}%"
        _rc(5, upd, color="375623" if r.upside >= 0 else "9C0006", bold=True)
        vc2 = ws.cell(row=ri, column=6, value=neutral_verdict(r.verdict))
        vc2.font      = Font(name='Arial', bold=True, size=10, color=vfc)
        vc2.fill      = _fill(vf)
        vc2.alignment = _align('center', 'center')
        vc2.border    = _border()
        _rc(7, METHOD_PLAIN.get(r.method, ('',''))[0], align_='left')

    # ── Shareholding ──────────────────────────────────────────────────────
    sh_row = 19 + len(results) + 2
    ws.row_dimensions[sh_row].height = 16
    _section_title(ws, sh_row, 2, "SHAREHOLDING PATTERN", span_to=4)
    sh_data = raw.get('shareholding', {})
    for ri2, (name, pct) in enumerate(sh_data.items(), sh_row + 1):
        ws.row_dimensions[ri2].height = 18
        ws.cell(row=ri2, column=2, value=name).font = _font(bold=True)
        bar_len = int((pct or 0) / 2)
        bar = '█' * bar_len
        c = ws.cell(row=ri2, column=3, value=f"{bar} {pct:.1f}%")
        c.font = Font(name='Arial', size=10, color=HDR_MED)
        ws.merge_cells(start_row=ri2, start_column=3,
                       end_row=ri2, end_column=7)


# ── Financial Data sheet ─────────────────────────────────────────────────────

def build_financial_data(wb, raw: Dict):
    """Build Financial Data sheet.

    Returns two dicts so trace sheets can cross-reference live cell addresses:
      fd_rows  – {(section_key, metric_name): row_number}
      fd_ncols – {section_key: number_of_year_columns}

    Column layout per section: col A = metric label, col B onward = years
    (oldest → newest), so the LATEST year is always at col (1 + ncols).
    """
    ws = wb.create_sheet("Financial Data")
    ws.sheet_view.showGridLines = False

    ws.column_dimensions['A'].width = 32
    for i in range(2, 12):
        ws.column_dimensions[get_column_letter(i)].width = 14

    sections = [
        ('profit_loss',   '📈 PROFIT & LOSS STATEMENT (₹ Crores)'),
        ('balance_sheet', '📊 BALANCE SHEET (₹ Crores)'),
        ('cash_flow',     '💵 CASH FLOW STATEMENT (₹ Crores)'),
        ('ratios',        '📐 KEY FINANCIAL RATIOS'),
    ]

    fd_rows  = {}   # (sec_key, metric_name) -> row number
    fd_ncols = {}   # sec_key -> number of year columns

    row = 1
    for sec_key, sec_title in sections:
        sec = raw.get(sec_key, {})
        headers = sec.get('headers', [])
        rows    = sec.get('rows', {})
        if not headers or not rows:
            continue

        fd_ncols[sec_key] = len(headers)

        # Section header
        ws.row_dimensions[row].height = 20
        ws.merge_cells(start_row=row, start_column=1,
                       end_row=row, end_column=1 + len(headers))
        c = ws.cell(row=row, column=1, value=sec_title)
        c.font  = _font(bold=True, size=12, color=WHITE)
        c.fill  = _fill(HDR_DARK)
        c.alignment = _align('left', 'center')
        row += 1

        # Year headers
        ws.row_dimensions[row].height = 18
        ws.cell(row=row, column=1, value='').fill = _fill(HDR_MED)
        for ci, h in enumerate(headers, 2):
            c = ws.cell(row=row, column=ci, value=h)
            c.font      = _font(bold=True, color=WHITE)
            c.fill      = _fill(HDR_MED)
            c.alignment = _align('center', 'center')
        row += 1

        for ri2, (rname, vals) in enumerate(rows.items()):
            fd_rows[(sec_key, rname)] = row   # ← track row for cross-referencing
            ws.row_dimensions[row].height = 16
            bg = GREY_FILL if ri2 % 2 == 0 else WHITE
            c = ws.cell(row=row, column=1, value=rname)
            c.font      = _font(bold=(ri2 == 0))
            c.fill      = _fill(bg)
            c.alignment = _align('left', 'center')

            for ci, v in enumerate(vals[:len(headers)], 2):
                vc = ws.cell(row=row, column=ci, value=v)
                vc.fill = _fill(bg)
                vc.alignment = _align('right', 'center')
                if v is not None:
                    vc.number_format = '#,##0.00'
            row += 1

        row += 2  # blank rows between sections

    return fd_rows, fd_ncols


def _fd_col(fd_ncols: Dict, section: str, year: str = 'latest',
            dcf_col_idx: int = None) -> Optional[str]:
    """Return the Excel column letter in 'Financial Data' for a given year.

    Priority (first match wins):
      dcf_col_idx  → map DCF-trace col ci (2–6) to the corresponding year in
                     the Financial Data sheet (last-5 years window).
                     Formula: FD col = n + ci − 5  (where n = total year cols)
      year='oldest5' → oldest of the last-5 years column
      year='latest'  → newest year column  (default)

    Returns None when there aren't enough year columns.
    """
    n = fd_ncols.get(section, 0)
    if not n:
        return None
    if dcf_col_idx is not None:                   # explicit column mapping wins
        col = n + dcf_col_idx - 5                 # e.g. n=6, ci=2 → col 3 = C
        return get_column_letter(col) if col >= 2 else None
    if year == 'oldest5':
        col = n - 3                               # 2 + (n-5) for n≥5
        return get_column_letter(col) if col >= 2 else get_column_letter(2)
    # default: 'latest'
    return get_column_letter(n + 1)               # last data column


def _fd_ref(fd_rows: Dict, fd_ncols: Dict, section: str, metric: str,
            year: str = 'latest', dcf_col_idx: int = None,
            abs_val: bool = False) -> Optional[str]:
    """Return a complete cross-sheet formula string like ='Financial Data'!G23.

    abs_val=True wraps in ABS() — used for CapEx (stored as negative in CF).
    Returns None if the metric or column cannot be resolved.

    Uses the same fuzzy matching strategy as FinancialDataExtractor.get_series:
    exact match first, then substring search (search term contained in key).
    This handles Screener.in variants like 'Cash from Operating Activity' vs
    'Cash from Operations'.
    """
    # 1. Exact match
    row = fd_rows.get((section, metric))
    # 2. Fuzzy: metric (lowercased) is a substring of the stored key
    if not row:
        ml = metric.lower()
        for (sec, met), rn in fd_rows.items():
            if sec == section and ml in met.lower():
                row = rn
                break
    if not row:
        return None
    col = _fd_col(fd_ncols, section, year=year, dcf_col_idx=dcf_col_idx)
    if not col:
        return None
    ref = f"='Financial Data'!{col}{row}"
    return f"=ABS('Financial Data'!{col}{row})" if abs_val else ref


# ════════════════════════════════════════════════════════════════════════════
# FORMULA-BASED MODEL TRACE SHEETS
# Every cell is either a blue INPUT or a black FORMULA — fully auditable.
# Color guide:  Blue text + yellow bg = editable input
#               Black text + white bg = formula (click to see calculation)
#               Bold + colored bg     = key result
# ════════════════════════════════════════════════════════════════════════════

YELLOW_BG = "FFF2CC"   # editable input cells
FORMULA_BG = "FFFFFF"  # formula cells

def _inp(ws, row, col, label, value, num_fmt=None, col_width_a=40, note=None):
    """Write an INPUT row: label in A, blue editable value in B, optional note in C."""
    lc = ws.cell(row=row, column=col,     value=label)
    lc.font      = _font(bold=False, size=10)
    lc.fill      = _fill(GREY_FILL)
    lc.alignment = _align('left', 'center')
    lc.border    = _border()

    vc = ws.cell(row=row, column=col+1, value=value)
    vc.font      = Font(name='Arial', bold=True, size=10, color=BLUE)
    vc.fill      = _fill(YELLOW_BG)
    vc.alignment = _align('center', 'center')
    vc.border    = _border()
    if num_fmt:
        vc.number_format = num_fmt

    if note:
        nc = ws.cell(row=row, column=col+2, value=note)
        nc.font      = _font(size=9, italic=True, color="595959")
        nc.fill      = _fill(GREY_FILL)
        nc.alignment = _align('left', 'center', wrap=True)
        nc.border    = _border()

    ws.row_dimensions[row].height = 18


def _fml(ws, row, col, label, formula, num_fmt=None, bold=False,
         highlight=False, note=None):
    """Write a FORMULA row: label in A, formula string in B."""
    lc = ws.cell(row=row, column=col, value=label)
    lc.font      = _font(bold=bold, size=10)
    lc.fill      = _fill(GREY_FILL if not highlight else ACCENT)
    lc.alignment = _align('left', 'center')
    lc.border    = _border()

    vc = ws.cell(row=row, column=col+1, value=formula)
    vc.font      = Font(name='Arial', bold=bold, size=10 if not highlight else 12,
                        color=BLACK)
    vc.fill      = _fill(FORMULA_BG if not highlight else ACCENT)
    vc.alignment = _align('center', 'center')
    vc.border    = _border('medium' if highlight else 'thin')
    if num_fmt:
        vc.number_format = num_fmt

    if note:
        nc = ws.cell(row=row, column=col+2, value=note)
        nc.font      = _font(size=9, italic=True, color="595959")
        nc.fill      = _fill(GREY_FILL)
        nc.alignment = _align('left', 'center', wrap=True)
        nc.border    = _border()

    ws.row_dimensions[row].height = 20 if highlight else 18
    return vc


def _step_hdr(ws, row, text, span=3):
    """Write a step-header banner row."""
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=span)
    c = ws.cell(row=row, column=1, value=text)
    c.font      = Font(name='Arial', bold=True, size=11, color=WHITE)
    c.fill      = _fill(HDR_MED)
    c.alignment = _align('left', 'center')
    ws.row_dimensions[row].height = 20


def _blank(ws, row):
    ws.row_dimensions[row].height = 8


def _sheet_title(ws, title, subtitle, result: ValuationResult):
    """Standard title + verdict banner for formula trace sheets."""
    ws.sheet_view.showGridLines = False
    ws.column_dimensions['A'].width = 42
    ws.column_dimensions['B'].width = 22
    ws.column_dimensions['C'].width = 38

    # Title
    ws.merge_cells('A1:C1')
    t = ws['A1']
    t.value     = title
    t.font      = Font(name='Arial', bold=True, size=14, color=WHITE)
    t.fill      = _fill(HDR_DARK)
    t.alignment = _align('center', 'center')
    ws.row_dimensions[1].height = 32

    # Color legend
    ws.merge_cells('A2:C2')
    lg = ws['A2']
    lg.value = ("🔵 Blue cells = editable inputs (you can change these)   "
                "⚫ Black cells = Excel formulas (click to see the calculation)   "
                "★ Highlighted = key result")
    lg.font      = Font(name='Arial', size=9, italic=True, color="333333")
    lg.fill      = _fill(ACCENT)
    lg.alignment = _align('center', 'center')
    ws.row_dimensions[2].height = 16

    # Subtitle
    ws.merge_cells('A3:C3')
    st2 = ws['A3']
    st2.value    = subtitle
    st2.font     = Font(name='Arial', size=10, italic=True, color="444444")
    st2.fill     = _fill(GREY_FILL)
    st2.alignment = _align('center', 'center')
    ws.row_dimensions[3].height = 14

    # Verdict row
    vf, vfc = VERDICT_COLORS.get(result.verdict, (GREY_FILL, BLACK))
    ws.merge_cells('A4:C4')
    vr = ws['A4']
    vr.value     = (f"VS FAIR VALUE: {neutral_verdict(result.verdict)}   |   "
                    f"Intrinsic Value: ₹{result.iv:,.0f}   |   "
                    f"Current Price: ₹{result.px:,.0f}   |   "
                    f"Upside/(Downside): {result.upside:+.1f}%")
    vr.font      = Font(name='Arial', bold=True, size=11, color=vfc)
    vr.fill      = _fill(vf)
    vr.alignment = _align('center', 'center')
    ws.row_dimensions[4].height = 22


# ─────────────────────────────────────────────────────────────────────────────
# DCF FORMULA TRACE
# ─────────────────────────────────────────────────────────────────────────────

def build_dcf_trace(wb, result: ValuationResult, ext: FinancialDataExtractor,
                    raw: Dict, fd_rows: Dict = None, fd_ncols: Dict = None,
                    ctype: str = None):
    fd_rows  = fd_rows  or {}
    fd_ncols = fd_ncols or {}
    ws = wb.create_sheet("DCF — Full Trace")
    _sheet_title(ws, "DCF VALUATION — COMPLETE FORMULA TRACE",
                 "Discounted Cash Flow | Manufacturing & Infrastructure",
                 result)

    km = ext.km
    ocf_h   = ext.last_n('cash_flow', 'Cash from Oper', 5)
    cap_h_r = ext.get_series('cash_flow', 'Cash from Invest')
    cap_h   = [abs(v) for v in cap_h_r if v is not None][-5:]
    # Pad to 5 if shorter
    while len(ocf_h) < 5: ocf_h.insert(0, None)
    while len(cap_h) < 5: cap_h.insert(0, None)

    rev_h = ext.last_n('profit_loss', 'Sales', 5)
    while len(rev_h) < 5: rev_h.insert(0, None)

    rev_cagr = ext.cagr([v for v in rev_h if v is not None]) or 0.10

    hdrs = raw.get('cash_flow', {}).get('headers', [])[-5:]
    while len(hdrs) < 5: hdrs.insert(0, "—")

    # ── STEP 1: WACC ──────────────────────────────────────────  (rows 6-22)
    R = 6  # starting row

    _blank(ws, R-1)
    _step_hdr(ws, R, "  STEP 1 — WACC  (Weighted Average Cost of Capital)", span=3)
    R += 1

    _inp(ws, R, 1, "Risk-Free Rate (10-yr G-Sec yield)", INDIA_RISK_FREE_RATE,
         "0.0%", note="Source: RBI; update to current 10-yr G-Sec yield")
    RF_ROW = R; R += 1

    _inp(ws, R, 1, "Equity Risk Premium (India ERP)", INDIA_MARKET_PREMIUM,
         "0.0%", note="Additional return demanded by equity investors over risk-free")
    ERP_ROW = R; R += 1

    # Beta: inferred from sector/industry keywords; user can override
    inferred_beta = ext.infer_beta(ctype)
    _inp(ws, R, 1,
         f"Beta  [research-calibrated: {inferred_beta:.2f} — override if needed]",
         inferred_beta, "0.00",
         note=(
             f"Equity beta = {inferred_beta:.2f} (inferred from sector/industry).\n"
             "Beta < 1 = defensive (e.g. FMCG 0.70, Tobacco 0.70, Infra 0.70).\n"
             "Beta > 1 = cyclical (e.g. Metals 1.25, Coal 1.40).\n"
             "Source: 5-yr rolling beta vs Nifty 50 (research-calibrated defaults).\n"
             "Override this cell with your broker's reported beta if different."
         ))
    BETA_ROW = R; R += 1

    _fml(ws, R, 1,
         "Cost of Equity  [CAPM: Rf + β × ERP]",
         f"=B{RF_ROW}+B{BETA_ROW}*B{ERP_ROW}", "0.0%",
         note="Capital Asset Pricing Model formula")
    KE_ROW = R; R += 1

    _blank(ws, R); R += 1

    debt_val = ext.debt() or 0
    int_val  = ext.latest('profit_loss', 'Interest') or 0

    debt_ref = _fd_ref(fd_rows, fd_ncols, 'balance_sheet', 'Borrowings')
    int_ref  = _fd_ref(fd_rows, fd_ncols, 'profit_loss',   'Interest')

    if debt_ref:
        _fml(ws, R, 1, "Total Debt — Borrowings (₹ Cr)  [← Financial Data]",
             debt_ref, "#,##0", note="Live link to Balance Sheet → Borrowings (latest year)")
    else:
        _inp(ws, R, 1, "Total Debt — Borrowings (₹ Crores)", debt_val,
             "#,##0", note="From Balance Sheet → Borrowings (latest year)")
    DEBT_ROW = R; R += 1

    if int_ref:
        _fml(ws, R, 1, "Interest Expense (₹ Cr)  [← Financial Data]",
             int_ref, "#,##0", note="Live link to P&L → Interest (latest year)")
    else:
        _inp(ws, R, 1, "Interest Expense (₹ Crores)", int_val,
             "#,##0", note="From P&L → Interest (latest year)")
    INT_ROW = R; R += 1

    _fml(ws, R, 1, "Pre-tax Cost of Debt  [Interest ÷ Debt]",
         f"=IF(B{DEBT_ROW}>0,B{INT_ROW}/B{DEBT_ROW},0.08)", "0.0%",
         note="If debt=0, defaults to 8%")
    KD_PRE_ROW = R; R += 1

    _inp(ws, R, 1, "Corporate Tax Rate", INDIA_CORPORATE_TAX,
         "0%", note="Effective corporate tax rate (India: ~25%)")
    TAX_ROW = R; R += 1

    _fml(ws, R, 1, "After-tax Cost of Debt  [Kd × (1 − Tax)]",
         f"=B{KD_PRE_ROW}*(1-B{TAX_ROW})", "0.0%")
    KD_ROW = R; R += 1

    _blank(ws, R); R += 1

    mkt_val = km.get('market_cap_cr', 0) or 0
    _inp(ws, R, 1, "Market Capitalisation (₹ Crores)", mkt_val,
         "#,##0", note="From Screener.in key metrics")
    MKTCAP_ROW = R; R += 1

    _fml(ws, R, 1, "Equity Weight  [MktCap ÷ (MktCap + Debt)]",
         f"=IF(B{MKTCAP_ROW}+B{DEBT_ROW}>0,B{MKTCAP_ROW}/(B{MKTCAP_ROW}+B{DEBT_ROW}),0.7)",
         "0.0%")
    EW_ROW = R; R += 1

    _fml(ws, R, 1, "Debt Weight  [1 − Equity Weight]",
         f"=1-B{EW_ROW}", "0.0%")
    DW_ROW = R; R += 1

    _blank(ws, R); R += 1

    _fml(ws, R, 1, "★  WACC  [Ke × Ew + Kd × Dw]",
         f"=B{KE_ROW}*B{EW_ROW}+B{KD_ROW}*B{DW_ROW}", "0.0%",
         bold=True, highlight=True,
         note="This rate is used to discount all future cash flows")
    WACC_ROW = R; R += 1

    # ── STEP 2: FCF HISTORY ─────────────────────────────────── (rows R to R+6)
    R += 1
    _step_hdr(ws, R, "  STEP 2 — FREE CASH FLOW HISTORY (₹ Crores)", span=3)
    R += 1

    # ── Decide data source for FCF ───────────────────────────────────────────
    # PRIORITY 1: Screener's own 'Free Cash Flow' row.
    #   Screener computes FCF = OCF minus ACTUAL capital spending (fixed assets
    #   only).  This is correct.  Using ABS(total Investing CF) is WRONG for
    #   companies that had demergers / asset sales (e.g. ITC Hotels 2024):
    #   those years show POSITIVE Investing CF (cash inflow from asset sale)
    #   and ABS would record it as huge CapEx, decimating the valuation.
    # PRIORITY 2: OCF + OCF-based CapEx fallback (for demo / older data).
    has_fcf_row   = bool(_fd_ref(fd_rows, fd_ncols, 'cash_flow', 'Free Cash Flow'))
    has_ocf_row   = bool(_fd_ref(fd_rows, fd_ncols, 'cash_flow', 'Cash from Oper'))
    has_inv_row   = bool(_fd_ref(fd_rows, fd_ncols, 'cash_flow', 'Cash from Invest'))

    # Column header row (years)
    ws.row_dimensions[R].height = 16
    ws.cell(row=R, column=1, value="").fill = _fill(HDR_MED)
    for ci, h in enumerate(hdrs, 2):
        c = ws.cell(row=R, column=ci, value=h)
        c.font      = _font(bold=True, color=WHITE)
        c.fill      = _fill(HDR_MED)
        c.alignment = _align('center', 'center')
        c.border    = _border()
    HDR_ROW = R; R += 1

    def _write_cf_row(row_num, label, fd_metric, fallback_vals,
                      abs_formula=False, note=None):
        """Write one row of the CF history table with cross-sheet refs."""
        ws.row_dimensions[row_num].height = 18
        lbl = ws.cell(row=row_num, column=1, value=label)
        lbl.font = _font(bold=True); lbl.fill = _fill(GREY_FILL)
        for ci in range(2, 7):
            ref = _fd_ref(fd_rows, fd_ncols, 'cash_flow', fd_metric,
                          dcf_col_idx=ci, abs_val=abs_formula)
            if ref:
                vc = ws.cell(row=row_num, column=ci, value=ref)
                vc.font = _font(color=BLACK)
                vc.fill = _fill(FORMULA_BG)
            else:
                fb = fallback_vals[ci - 2] if (ci - 2) < len(fallback_vals) else None
                vc = ws.cell(row=row_num, column=ci, value=fb)
                vc.font = Font(name='Arial', bold=True, size=10, color=BLUE)
                vc.fill = _fill(YELLOW_BG)
            vc.alignment = _align('center', 'center')
            vc.border    = _border()
            vc.number_format = '#,##0'
        if note:
            nc = ws.cell(row=row_num, column=7, value=note)
            nc.font = _font(size=8, color='808080')

    if has_fcf_row:
        # ── Path A: Screener FCF row ─────────────────────────────────────────
        fcf_direct = ext.last_n('cash_flow', 'Free Cash Flow', 5)
        while len(fcf_direct) < 5: fcf_direct.insert(0, None)
        _write_cf_row(R, "Free Cash Flow  [← Screener.in]",
                      'Free Cash Flow', fcf_direct,
                      note="Screener's FCF = OCF − actual CapEx (excl. asset-sale proceeds)")
        FCF_ROW = R; R += 1
        OCF_ROW = FCF_ROW   # alias so later formula references still work
        CAP_ROW = FCF_ROW   # FCF is already net; base formula will reference FCF_ROW directly

    else:
        # ── Path B: OCF minus CapEx breakdown ────────────────────────────────
        # OCF row
        _write_cf_row(R, "Operating Cash Flow  [← 'Financial Data']",
                      'Cash from Oper', ocf_h)
        OCF_ROW = R; R += 1

        # CapEx: use ABS(negative Investing CF only) to exclude asset-sale inflows
        # Formula: =MAX(0, -InvestingCF)  — negative CF → positive CapEx; positive CF → 0
        ws.row_dimensions[R].height = 18
        lbl = ws.cell(row=R, column=1,
                      value="Capital Expenditure  [=MAX(0, −Investing CF) — excl. asset sales]")
        lbl.font = _font(bold=True); lbl.fill = _fill(GREY_FILL)
        nc = ws.cell(row=R, column=7,
                     value="Positive Investing CF (e.g. asset sales) is excluded to avoid overstating CapEx")
        nc.font = _font(size=8, color='808080')
        for ci in range(2, 7):
            inv_ref = _fd_ref(fd_rows, fd_ncols, 'cash_flow', 'Cash from Invest',
                              dcf_col_idx=ci)
            if inv_ref:
                # MAX(0, -InvestingCF) = treats only outflows as CapEx
                inner = inv_ref.lstrip('=')
                formula = f"=MAX(0,-({inner}))"
                vc = ws.cell(row=R, column=ci, value=formula)
                vc.font = _font(color=BLACK)
                vc.fill = _fill(FORMULA_BG)
            else:
                fb = cap_h[ci - 2] if (ci - 2) < len(cap_h) else None
                vc = ws.cell(row=R, column=ci, value=fb)
                vc.font = Font(name='Arial', bold=True, size=10, color=BLUE)
                vc.fill = _fill(YELLOW_BG)
            vc.alignment = _align('center', 'center')
            vc.border    = _border()
            vc.number_format = '#,##0'
        CAP_ROW = R; R += 1

        # FCF = OCF - CapEx
        ws.row_dimensions[R].height = 18
        ws.cell(row=R, column=1,
                value="Free Cash Flow  [OCF − CapEx]").font = _font(bold=True)
        ws.cell(row=R, column=1).fill = _fill(GREY_FILL)
        for ci in range(2, 7):
            col_l = get_column_letter(ci)
            formula = (f"=IF(AND({col_l}{OCF_ROW}<>\"\",{col_l}{CAP_ROW}<>\"\"),"
                       f"{col_l}{OCF_ROW}-{col_l}{CAP_ROW},\"\")")
            vc = ws.cell(row=R, column=ci, value=formula)
            vc.font = _font(bold=True, color=BLACK)
            vc.fill = _fill(FORMULA_BG)
            vc.alignment = _align('center', 'center')
            vc.border = _border()
            vc.number_format = '#,##0'
        FCF_ROW = R; R += 1

    _blank(ws, R); R += 1

    # Revenue for CAGR — live cross-references where available
    rev_old_ref = _fd_ref(fd_rows, fd_ncols, 'profit_loss', 'Sales', year='oldest5')
    rev_new_ref = _fd_ref(fd_rows, fd_ncols, 'profit_loss', 'Sales', year='latest')
    if rev_old_ref:
        _fml(ws, R, 1, "Revenue 5 Years Ago (₹ Cr)  [← Financial Data]",
             rev_old_ref, "#,##0", note="Oldest of last 5 years from P&L Sales row")
    else:
        _inp(ws, R, 1, "Revenue 5 Years Ago (₹ Cr)", rev_h[0] if rev_h[0] else 0,
             "#,##0", note="From P&L — oldest of last 5 years")
    REV_OLD_ROW = R; R += 1

    if rev_new_ref:
        _fml(ws, R, 1, "Revenue Latest Year (₹ Cr)  [← Financial Data]",
             rev_new_ref, "#,##0", note="Most recent year from P&L Sales row")
    else:
        _inp(ws, R, 1, "Revenue Latest Year (₹ Cr)", rev_h[-1] if rev_h[-1] else 0,
             "#,##0", note="From P&L — most recent year")
    REV_NEW_ROW = R; R += 1

    _fml(ws, R, 1,
         "Revenue CAGR (5yr)  [(New/Old)^(1/4) − 1]",
         f"=IF(B{REV_OLD_ROW}>0,(B{REV_NEW_ROW}/B{REV_OLD_ROW})^(1/4)-1,0.10)",
         "0.0%", note="Compound Annual Growth Rate of revenue over 5 years")
    CAGR_ROW = R; R += 1

    _fml(ws, R, 1,
         "★  Normalized Base FCF  [MEDIAN of all 5 years shown above]",
         f"=MEDIAN({get_column_letter(2)}{FCF_ROW}:{get_column_letter(6)}{FCF_ROW})",
         "#,##0", bold=True,
         note=(
             "Uses MEDIAN (not AVERAGE) of all 5 FCF years shown in the table above.\n"
             "Why median? One exceptional year — such as a demerger where the company\n"
             "received large asset-sale proceeds, inflating or distorting a single year's\n"
             "FCF — is excluded automatically by the median. The middle value of 5 data\n"
             "points is the 3rd-highest, so the best and worst years are both discarded.\n"
             "Override this cell if you want to use a different base (e.g. latest year,\n"
             "forward estimate, or analyst consensus FCF)."
         ))
    BASE_FCF_ROW = R; R += 1

    _fml(ws, R, 1, "High-Growth Rate  [CAGR × 80% — conservative haircut]",
         f"=B{CAGR_ROW}*0.8", "0.0%",
         note="We project conservatively at 80% of historical revenue growth")
    HG_ROW = R; R += 1

    # ── STEP 3: PROJECTIONS ─────────────────────────────────── (rows R onward)
    R += 1
    _step_hdr(ws, R, "  STEP 3 — 10-YEAR FCF PROJECTIONS (₹ Crores)", span=3)
    R += 1
    # Set extra columns for projection table
    for col_i, w in [(1, 8), (2, 14), (3, 18), (4, 16), (5, 18), (6, 16)]:
        ws.column_dimensions[get_column_letter(col_i)].width = w

    ws.row_dimensions[R].height = 18
    for ci, h in enumerate(
        ['Year', 'Growth Rate\n[formula]', 'Projected FCF\n[formula]',
         'Discount Factor\n[formula]', 'PV of FCF\n[formula]',
         'Cumulative PV\n[formula]'], 1):
        c = ws.cell(row=R, column=ci, value=h)
        c.font      = _font(bold=True, color=WHITE, size=9)
        c.fill      = _fill(HDR_MED)
        c.alignment = _align('center', 'center', wrap=True)
        c.border    = _border()
    PROJ_HDR_ROW = R; R += 1

    PROJ_START = R
    for yr in range(1, 11):
        bg = GREY_FILL if yr % 2 else WHITE
        ws.row_dimensions[R].height = 18

        # Col A: Year number (hardcoded)
        yr_c = ws.cell(row=R, column=1, value=yr)
        yr_c.font = _font(bold=True)
        yr_c.fill = _fill(bg)
        yr_c.alignment = _align('center', 'center')
        yr_c.border = _border()

        # Col B: Growth rate formula
        # Years 1-5: high growth; Years 6-10: linear fade to terminal growth
        # TERMINAL_GROWTH is at TG_ROW which is written later (we use fixed row = PROJ_START+10+5)
        # We'll reference it after writing all rows; for now use a forward reference
        # We'll compute TG_ROW = PROJ_START + 10 + 2 (after blank + step header + 1)
        TG_ROW_EST = PROJ_START + 10 + 4  # estimate; will be corrected after
        g_formula = (f"=IF(A{R}<=5,$B${HG_ROW},"
                     f"$B${HG_ROW}+($B${TG_ROW_EST}-$B${HG_ROW})*(A{R}-5)/5)")
        gc = ws.cell(row=R, column=2, value=g_formula)
        gc.font = _font(color=BLACK, size=9)
        gc.fill = _fill(FORMULA_BG)
        gc.alignment = _align('center', 'center')
        gc.border = _border()
        gc.number_format = "0.0%"

        # Col C: Projected FCF
        if yr == 1:
            fcf_formula = f"=$B${BASE_FCF_ROW}*(1+B{R})"
        else:
            fcf_formula = f"=C{R-1}*(1+B{R})"
        fc = ws.cell(row=R, column=3, value=fcf_formula)
        fc.font = _font(color=BLACK, size=9)
        fc.fill = _fill(FORMULA_BG)
        fc.alignment = _align('center', 'center')
        fc.border = _border()
        fc.number_format = "#,##0"

        # Col D: Discount factor = 1/(1+WACC)^year
        df_formula = f"=1/(1+$B${WACC_ROW})^A{R}"
        dc = ws.cell(row=R, column=4, value=df_formula)
        dc.font = _font(color=BLACK, size=9)
        dc.fill = _fill(FORMULA_BG)
        dc.alignment = _align('center', 'center')
        dc.border = _border()
        dc.number_format = "0.0000"

        # Col E: PV of FCF
        pv_formula = f"=C{R}*D{R}"
        pc = ws.cell(row=R, column=5, value=pv_formula)
        pc.font = _font(color=BLACK, size=9)
        pc.fill = _fill(FORMULA_BG)
        pc.alignment = _align('center', 'center')
        pc.border = _border()
        pc.number_format = "#,##0"

        # Col F: Cumulative PV
        if yr == 1:
            cum_formula = f"=E{R}"
        else:
            cum_formula = f"=F{R-1}+E{R}"
        cc = ws.cell(row=R, column=6, value=cum_formula)
        cc.font = _font(color=BLACK, size=9)
        cc.fill = _fill(FORMULA_BG)
        cc.alignment = _align('center', 'center')
        cc.border = _border()
        cc.number_format = "#,##0"

        R += 1

    PROJ_END = R - 1  # row of Year 10

    # ── STEP 4: TERMINAL VALUE ───────────────────────────────────────────────
    R += 1
    _step_hdr(ws, R, "  STEP 4 — TERMINAL VALUE (Gordon Growth Model)", span=3)
    R += 1

    cash_val   = ext.cash() or 0
    shares_val = ext.shares_cr() or 100
    px_val     = km.get('current_price', 0)

    _inp(ws, R, 1, "Terminal Growth Rate (long-run nominal GDP growth)",
         INDIA_TERMINAL_GROWTH, "0.0%",
         note="Conservative = 4.5%; Moderate = 5.5%; must be < WACC")
    TG_ROW = R; R += 1

    # Now go back and fix the TG_ROW_EST references in the projection table
    # (openpyxl allows editing already-written cells)
    for yr_r in range(PROJ_START, PROJ_END + 1):
        old_val = ws.cell(row=yr_r, column=2).value or ""
        if isinstance(old_val, str) and str(TG_ROW_EST) in old_val:
            ws.cell(row=yr_r, column=2).value = old_val.replace(
                f"$B${TG_ROW_EST}", f"$B${TG_ROW}")

    _fml(ws, R, 1, "Year 10 FCF (Terminal Year FCF)",
         f"=C{PROJ_END}", "#,##0",
         note="Final projected FCF in our explicit horizon")
    FCF10_ROW = R; R += 1

    _fml(ws, R, 1, "Terminal FCF (Year 11)  [FCF10 × (1 + g)]",
         f"=B{FCF10_ROW}*(1+B{TG_ROW})", "#,##0",
         note="FCF grows at terminal rate in perpetuity from Year 11 onward")
    TFCF_ROW = R; R += 1

    _fml(ws, R, 1, "Terminal Value  [Terminal FCF ÷ (WACC − g)]",
         f"=B{TFCF_ROW}/($B${WACC_ROW}-B{TG_ROW})", "#,##0",
         bold=True,
         note="Gordon Growth Model: this is the value of ALL cash flows beyond Year 10")
    TV_ROW = R; R += 1

    _fml(ws, R, 1, "PV Discount Factor for Year 10  [1 ÷ (1+WACC)^10]",
         f"=1/(1+$B${WACC_ROW})^10", "0.0000")
    TVDF_ROW = R; R += 1

    _fml(ws, R, 1, "★  PV of Terminal Value  [TV × Discount Factor]",
         f"=B{TV_ROW}*B{TVDF_ROW}", "#,##0",
         bold=True, highlight=True,
         note="Terminal value expressed in today's rupees")
    PVTV_ROW = R; R += 1

    # ── STEP 5: ENTERPRISE VALUE ─────────────────────────────────────────────
    R += 1
    _step_hdr(ws, R, "  STEP 5 — ENTERPRISE VALUE", span=3)
    R += 1

    _fml(ws, R, 1, "Sum of PV of Projected FCFs (Years 1–10)",
         f"=SUM(E{PROJ_START}:E{PROJ_END})", "#,##0")
    SUMPV_ROW = R; R += 1

    _fml(ws, R, 1, "PV of Terminal Value",
         f"=B{PVTV_ROW}", "#,##0")
    PVTV2_ROW = R; R += 1

    _fml(ws, R, 1, "★  Enterprise Value (EV)  [Sum PV FCF + PV Terminal]",
         f"=B{SUMPV_ROW}+B{PVTV2_ROW}", "#,##0",
         bold=True, highlight=True,
         note="Total value of the operating business")
    EV_ROW = R; R += 1

    # ── STEP 6: EQUITY BRIDGE ────────────────────────────────────────────────
    R += 1
    _step_hdr(ws, R, "  STEP 6 — EQUITY VALUE BRIDGE  (EV → Equity)", span=3)
    R += 1

    _fml(ws, R, 1, "Enterprise Value",
         f"=B{EV_ROW}", "#,##0")
    EV2_ROW = R; R += 1

    _fml(ws, R, 1, "Less: Total Debt  [from Step 1]",
         f"=B{DEBT_ROW}", "#,##0",
         note="Debt is subtracted — equity holders are residual claimants")
    R += 1

    _inp(ws, R, 1, "Add: Cash & Equivalents (₹ Crores)", cash_val,
         "#,##0", note="From Balance Sheet → Cash & Cash Equivalents")
    CASH_ROW = R; R += 1

    _fml(ws, R, 1, "★  Equity Value (₹ Crores)  [EV − Debt + Cash]",
         f"=B{EV2_ROW}-B{DEBT_ROW}+B{CASH_ROW}", "#,##0",
         bold=True, highlight=True,
         note="Total value attributable to equity shareholders")
    EQ_ROW = R; R += 1

    # ── STEP 7: PER SHARE ────────────────────────────────────────────────────
    R += 1
    _step_hdr(ws, R, "  STEP 7 — INTRINSIC VALUE PER SHARE", span=3)
    R += 1

    _inp(ws, R, 1, "Shares Outstanding (Crores)", round(shares_val, 2),
         "0.00", note="Share Capital ÷ Face Value (from Balance Sheet)")
    SH_ROW = R; R += 1

    _fml(ws, R, 1,
         "★★  INTRINSIC VALUE / SHARE (₹)  [Equity Value ÷ Shares]",
         f"=B{EQ_ROW}/B{SH_ROW}", "₹#,##0",
         bold=True, highlight=True,
         note="This is the per-share fair value estimate from DCF")
    IV_ROW = R; R += 1

    # ── STEP 8: VERDICT ─────────────────────────────────────────────────────
    R += 1
    _step_hdr(ws, R, "  STEP 8 — VERDICT", span=3)
    R += 1

    _inp(ws, R, 1, "Current Market Price (₹)", px_val,
         "₹#,##0", note="Live price from Screener.in — update if needed")
    PX_ROW = R; R += 1

    _fml(ws, R, 1, "Margin of Safety / (Premium)  [(IV − Price) ÷ Price]",
         f"=(B{IV_ROW}-B{PX_ROW})/B{PX_ROW}", "0.0%",
         note=">20% = undervalued; <−20% = overvalued; else fairly priced")
    R += 1

    _fml(ws, R, 1,
         "★  VERDICT",
         f'=IF((B{IV_ROW}-B{PX_ROW})/B{PX_ROW}>0.2,"🟢 UNDERVALUED",'
         f'IF((B{IV_ROW}-B{PX_ROW})/B{PX_ROW}<-0.2,"🔴 OVERVALUED","🟡 FAIRLY PRICED"))',
         bold=True, highlight=True)


# ─────────────────────────────────────────────────────────────────────────────
# EV/EBITDA FORMULA TRACE
# ─────────────────────────────────────────────────────────────────────────────

def build_evebitda_trace(wb, result: ValuationResult, ext: FinancialDataExtractor,
                          ctype: str, fd_rows: Dict = None, fd_ncols: Dict = None):
    fd_rows  = fd_rows  or {}
    fd_ncols = fd_ncols or {}
    ws = wb.create_sheet("EV-EBITDA — Trace")
    _sheet_title(ws, "EV/EBITDA VALUATION — FORMULA TRACE",
                 "Enterprise Value to EBITDA Multiple | Comparables Approach",
                 result)

    km = ext.km
    R = 6
    _blank(ws, R-1)

    _step_hdr(ws, R, "  STEP 1 — COMPUTE EBITDA", span=3); R += 1

    rev = ext.revenue() or 0
    opm = (ext.latest('profit_loss', 'OPM %') or 0)
    dep = (ext.latest('profit_loss', 'Depreciation') or 0)
    ebitda_val = ext.ebitda() or 0

    rev_ref = _fd_ref(fd_rows, fd_ncols, 'profit_loss', 'Sales')
    if rev_ref:
        _fml(ws, R, 1, "Revenue / Sales (₹ Cr)  [← Financial Data]",
             rev_ref, "#,##0", note="Live link to P&L Sales (latest year)")
    else:
        _inp(ws, R, 1, "Revenue / Sales (₹ Crores)", rev, "#,##0",
             note="From P&L Statement — latest year")
    REV_ROW = R; R += 1

    opm_ref = _fd_ref(fd_rows, fd_ncols, 'profit_loss', 'OPM %')
    if opm_ref:
        # OPM% is stored as a percentage number (e.g. 17.5), divide by 100
        _fml(ws, R, 1, "Operating Profit Margin (OPM%)  [← Financial Data]",
             f"={opm_ref.lstrip('=')}/100", "0.0%",
             note="Live link to P&L OPM % (latest year) ÷ 100")
    else:
        _inp(ws, R, 1, "Operating Profit Margin (OPM%)", opm/100, "0.0%",
             note="Operating Profit ÷ Sales (from Screener P&L)")
    OPM_ROW = R; R += 1

    _fml(ws, R, 1, "EBITDA  [Revenue × OPM%]  (₹ Crores)",
         f"=B{REV_ROW}*B{OPM_ROW}", "#,##0",
         bold=True, highlight=True,
         note="Earnings Before Interest, Tax, Depreciation & Amortisation")
    EBITDA_ROW = R; R += 1

    R += 1
    _step_hdr(ws, R, "  STEP 2 — CURRENT EV/EBITDA (Market Check)", span=3); R += 1

    mkt = km.get('market_cap_cr', 0) or 0
    debt = ext.debt() or 0
    cash = ext.cash() or 0
    _inp(ws, R, 1, "Market Capitalisation (₹ Crores)", mkt, "#,##0"); MCR = R; R += 1
    debt_ref2 = _fd_ref(fd_rows, fd_ncols, 'balance_sheet', 'Borrowings')
    if debt_ref2:
        _fml(ws, R, 1, "Total Debt (₹ Cr)  [← Financial Data]",
             debt_ref2, "#,##0", note="Live link to Balance Sheet → Borrowings")
    else:
        _inp(ws, R, 1, "Total Debt (₹ Crores)", debt, "#,##0")
    DR = R; R += 1
    _inp(ws, R, 1, "Cash & Equivalents (₹ Crores)", cash, "#,##0"); CR = R; R += 1
    _fml(ws, R, 1, "Current Enterprise Value  [MktCap + Debt − Cash]",
         f"=B{MCR}+B{DR}-B{CR}", "#,##0"); CUR_EV_ROW = R; R += 1
    _fml(ws, R, 1, "Current EV/EBITDA Multiple  [EV ÷ EBITDA]",
         f"=IF(B{EBITDA_ROW}>0,B{CUR_EV_ROW}/B{EBITDA_ROW},0)", "0.0x",
         note="This is what the market is currently pricing"); R += 1

    R += 1
    _step_hdr(ws, R, "  STEP 3 — APPLY TARGET MULTIPLE", span=3); R += 1

    bmark = SECTOR_BENCHMARKS.get(ctype, {}).get('ev_ebitda', 12.0)
    _inp(ws, R, 1, f"Target EV/EBITDA Multiple (sector: {ctype})",
         bmark, "0.0x",
         note=f"Industry median for {ctype}. Change to peer-based multiple if needed.")
    TGT_MULT_ROW = R; R += 1
    _fml(ws, R, 1, "★  Target Enterprise Value  [EBITDA × Multiple]",
         f"=B{EBITDA_ROW}*B{TGT_MULT_ROW}", "#,##0",
         bold=True, highlight=True); TGT_EV_ROW = R; R += 1

    R += 1
    _step_hdr(ws, R, "  STEP 4 — EQUITY BRIDGE  &  PER SHARE VALUE", span=3); R += 1

    _fml(ws, R, 1, "Target Enterprise Value", f"=B{TGT_EV_ROW}", "#,##0"); R += 1
    _fml(ws, R, 1, "Less: Debt", f"=B{DR}", "#,##0"); R += 1
    _fml(ws, R, 1, "Add: Cash", f"=B{CR}", "#,##0"); R += 1
    _fml(ws, R, 1, "★  Equity Value (₹ Crores)",
         f"=B{TGT_EV_ROW}-B{DR}+B{CR}", "#,##0",
         bold=True, highlight=True); EQ_ROW = R; R += 1

    sh = ext.shares_cr() or 100
    _inp(ws, R, 1, "Shares Outstanding (Crores)", round(sh, 2), "0.00"); SH_ROW = R; R += 1
    _fml(ws, R, 1, "★★  Intrinsic Value / Share",
         f"=B{EQ_ROW}/B{SH_ROW}", "₹#,##0",
         bold=True, highlight=True); IV_ROW = R; R += 1

    R += 1
    _step_hdr(ws, R, "  VERDICT", span=3); R += 1
    px = km.get('current_price', 0)
    _inp(ws, R, 1, "Current Market Price (₹)", px, "₹#,##0"); PX_ROW = R; R += 1
    _fml(ws, R, 1, "Upside / (Downside)",
         f"=(B{IV_ROW}-B{PX_ROW})/B{PX_ROW}", "0.0%"); R += 1
    _fml(ws, R, 1, "★  VERDICT",
         f'=IF((B{IV_ROW}-B{PX_ROW})/B{PX_ROW}>0.2,"🟢 UNDERVALUED",'
         f'IF((B{IV_ROW}-B{PX_ROW})/B{PX_ROW}<-0.2,"🔴 OVERVALUED","🟡 FAIRLY PRICED"))',
         bold=True, highlight=True)


# ─────────────────────────────────────────────────────────────────────────────
# P/E FORMULA TRACE
# ─────────────────────────────────────────────────────────────────────────────

def build_pe_trace(wb, result: ValuationResult, ext: FinancialDataExtractor,
                   ctype: str, fd_rows: Dict = None, fd_ncols: Dict = None,
                   overrides: Dict = None):
    fd_rows  = fd_rows  or {}
    overrides = overrides or {}
    fd_ncols = fd_ncols or {}
    ws = wb.create_sheet("P-E — Trace")
    _sheet_title(ws, "P/E MULTIPLE VALUATION — FORMULA TRACE",
                 "Price-to-Earnings Multiple | Earnings Capitalisation",
                 result)

    km = ext.km; R = 6; _blank(ws, R-1)
    _step_hdr(ws, R, "  STEP 1 — EARNINGS PER SHARE  [Normalized — outlier-adjusted]", span=3); R += 1

    np_        = ext.net_profit() or 0
    sh         = ext.shares_cr() or 100
    # Primary EPS: 3-year average of P&L 'EPS in Rs' — smooths exceptional items
    # such as one-time demerger gains/losses (e.g. ITC Hotels FY2025).
    eps_norm   = ext.eps_for_pe() or 0
    # Screener TTM EPS for reference / override
    eps_ttm    = ext.eps() or 0

    # Build the list of last-3 individual EPS years for transparency
    eps_series = [v for v in ext.get_series('profit_loss', 'EPS in Rs') if v is not None and v > 0]
    # Identify which year is being used as the normalized base
    eps_latest = eps_series[-1] if eps_series else 0
    eps_prev   = eps_series[-2] if len(eps_series) >= 2 else eps_latest
    is_outlier = (eps_prev > 0 and eps_latest > 0
                  and (eps_latest - eps_prev) / eps_prev > 0.50)
    eps_yrs    = ext._headers('profit_loss')
    # Label for normalized EPS
    if is_outlier and len(eps_yrs) >= 2:
        yr_label = f"Prior year {eps_yrs[-2]} — latest {eps_yrs[-1]} excluded as exceptional"
    elif eps_yrs:
        yr_label = f"Latest year {eps_yrs[-1]}"
    else:
        yr_label = "latest available year"

    np_ref = _fd_ref(fd_rows, fd_ncols, 'profit_loss', 'Net Profit')

    # ── PRIMARY: Normalized EPS ──────────────────────────────────────────────
    # Show the demerger-adjustment step explicitly when an outlier was detected
    demerger_note = ""
    if is_outlier:
        excess_eps   = round(eps_latest - eps_norm, 2) if eps_norm else 0
        demerger_est = round(excess_eps * sh, 0)
        demerger_note = (
            f"\n\n⚠  EXCEPTIONAL ITEM DETECTED:\n"
            f"   Latest year EPS ({eps_latest:.2f}) jumped {((eps_latest-eps_norm)/eps_norm*100 if eps_norm else 0):.0f}% "
            f"above prior year ({eps_norm:.2f}).\n"
            f"   Implied exceptional PAT: ₹{demerger_est:,.0f} Cr (e.g. demerger gain, asset sale).\n"
            f"   Normalized EPS = prior year EPS = ₹{eps_norm:.2f}.\n"
            f"   This keeps the P/E IV conservative and comparable across years."
        )
    _inp(ws, R, 1,
         f"★  Normalized EPS (₹)  [{yr_label}]",
         eps_norm, "₹0.00",
         note=(
             f"PRIMARY input — {yr_label}.\n"
             "If the latest year's EPS jumped >50% YoY, it is treated as exceptional\n"
             "(e.g. demerger gain, asset-sale windfall) and the prior year is used instead.\n"
             "The market P/E is also used as a sanity check: if this EPS implies a P/E\n"
             "far below the market's observed P/E, it is likely still inflated.\n"
             "Override this cell with analyst consensus / forward EPS if you have one."
             + demerger_note
         ))
    EPS_ROW = R; R += 1

    _blank(ws, R); R += 1

    # ── CROSS-CHECKS ────────────────────────────────────────────────────────
    _step_hdr(ws, R,
              "  CROSS-CHECKS — raw reported figures (for reference / override)", span=3)
    R += 1

    # Screener TTM EPS
    _inp(ws, R, 1,
         "Screener Key-Metric EPS — TTM (₹)",
         eps_ttm, "₹0.00",
         note=(
             "⚠ Screener's TTM EPS — may include exceptional items in the latest year "
             "(e.g. demerger gains). If it differs significantly from the 3-yr avg above, "
             "use the 3-yr avg for a more conservative base-case valuation."
         ))
    R += 1

    # Net Profit (linked to Financial Data)
    if np_ref:
        _fml(ws, R, 1,
             "Consolidated Net Profit — latest year (₹ Cr)  [← Financial Data]",
             np_ref, "#,##0",
             note=(
                 "⚠ Consolidated PAT for the latest reported year.\n"
                 "May INCLUDE: demerged subsidiaries (pro-rated for months held), "
                 "exceptional gains on asset transfer, and minority interest adjustments.\n"
                 "This is GROSS earnings — divide by Shares Outstanding to get reported EPS."
             ))
    else:
        _inp(ws, R, 1,
             "Consolidated Net Profit — latest year (₹ Crores)",
             np_, "#,##0",
             note="⚠ Consolidated PAT — may include discontinued operations & exceptional items")
    NP_ROW = R; R += 1

    _inp(ws, R, 1, "Shares Outstanding (Crores)", round(sh, 2), "0.00"); SH_ROW = R; R += 1

    _fml(ws, R, 1,
         "Reported EPS  [Latest Net Profit ÷ Shares]",
         f"=B{NP_ROW}/B{SH_ROW}", "₹0.00",
         note=(
             "Calculated from the latest-year consolidated PAT.\n"
             "Compare with the 3-yr normalized EPS in Step 1. "
             "Large divergence (>30%) signals an exceptional year — use the normalized figure."
         ))
    R += 1

    R += 1
    _step_hdr(ws, R, "  STEP 2 — APPLY SECTOR P/E MULTIPLE", span=3); R += 1

    bmark_pe = overrides.get('pe', SECTOR_BENCHMARKS.get(ctype, {}).get('pe', 22.0))
    cur_pe   = km.get('pe_ratio', 0) or 0
    _inp(ws, R, 1, f"Target P/E Multiple (sector: {ctype})", bmark_pe, "0.0x",
         note="Change to consensus analyst P/E or 3-yr avg sector P/E")
    TGT_PE_ROW = R; R += 1
    _inp(ws, R, 1, "Current P/E (from market)", cur_pe, "0.0x",
         note="Screener.in → Stock P/E"); R += 1

    _fml(ws, R, 1, "★★  Intrinsic Value / Share  [Normalized EPS × Target P/E]",
         f"=B{EPS_ROW}*B{TGT_PE_ROW}", "₹#,##0",
         bold=True, highlight=True,
         note=(
             "Uses the 3-year normalized EPS (Step 1 primary input) × Target P/E.\n"
             "This is conservative by design — normalizing EPS prevents over-valuing "
             "a company in an exceptional high-profit year (e.g. demerger gain year).\n"
             "Override the EPS cell in Step 1 to use a forward/consensus EPS."
         ))
    IV_ROW = R; R += 1

    R += 1
    _step_hdr(ws, R, "  VERDICT", span=3); R += 1
    px = km.get('current_price', 0)
    _inp(ws, R, 1, "Current Market Price (₹)", px, "₹#,##0"); PX_ROW = R; R += 1
    _fml(ws, R, 1, "Upside / (Downside)",
         f"=(B{IV_ROW}-B{PX_ROW})/B{PX_ROW}", "0.0%"); R += 1
    _fml(ws, R, 1, "★  VERDICT",
         f'=IF((B{IV_ROW}-B{PX_ROW})/B{PX_ROW}>0.2,"🟢 UNDERVALUED",'
         f'IF((B{IV_ROW}-B{PX_ROW})/B{PX_ROW}<-0.2,"🔴 OVERVALUED","🟡 FAIRLY PRICED"))',
         bold=True, highlight=True)


# ─────────────────────────────────────────────────────────────────────────────
# P/B EXCESS RETURN FORMULA TRACE
# ─────────────────────────────────────────────────────────────────────────────

def build_pb_trace(wb, result: ValuationResult, ext: FinancialDataExtractor,
                   ctype: str = None):
    ws = wb.create_sheet("P-B Excess Return — Trace")
    _sheet_title(ws, "P/B + EXCESS RETURN — FORMULA TRACE",
                 "Justified Price-to-Book | For Banks & NBFCs",
                 result)

    d  = result.details
    km = ext.km; R = 6; _blank(ws, R-1)

    # Beta: read from model result (same value the Python model used) — ensures
    # consistency across all tabs. For deposit banks this is Damodaran sector
    # levered β used directly (no relevering — deposits ≠ financial leverage).
    beta = d.get('_beta', ext.infer_beta(ctype))
    g_val = d.get('_g', INDIA_TERMINAL_GROWTH)

    _step_hdr(ws, R, "  STEP 1 — COST OF EQUITY", span=3); R += 1
    _inp(ws, R, 1, "Risk-Free Rate (10-yr G-Sec)", INDIA_RISK_FREE_RATE, "0.0%"); RF_R = R; R += 1
    _inp(ws, R, 1, "Equity Risk Premium (India)", INDIA_MARKET_PREMIUM, "0.0%"); ERP_R = R; R += 1
    _inp(ws, R, 1, "Beta", beta, "0.00",
         note="Damodaran sector levered β (used directly for deposit banks — "
              "deposits are not financial leverage; standard D/E relevering does not apply). "
              "Consistent with all other valuation tabs."); BETA_R = R; R += 1
    _fml(ws, R, 1, "Cost of Equity (Ke)  [Rf + β × ERP]",
         f"=B{RF_R}+B{BETA_R}*B{ERP_R}", "0.0%",
         note="CAPM. Same Ke used across P/B, DDM and Bank FCFE tabs."); KE_R = R; R += 1

    R += 1
    _step_hdr(ws, R, "  STEP 2 — JUSTIFIED P/B RATIO", span=3); R += 1
    roe = ext.roe() / 100                             # average equity (DuPont-correct)
    _inp(ws, R, 1, "Return on Equity (ROE)", roe, "0.0%",
         note="NP ÷ average(equity_t, equity_t-1) — DuPont standard. "
              "Screener's top-ratios widget uses year-end equity which understates ROE "
              "for fast-growing companies."); ROE_R = R; R += 1
    _inp(ws, R, 1, "Stable Growth Rate (g)", g_val, "0.0%",
         note="Long-run India nominal GDP growth — P/B is a stable-growth perpetuity. "
              "Near-term ROE×retention (13–15% for ICICI) is NOT used here: plugging "
              "it into a perpetuity formula collapses the (Ke−g) denominator and blows "
              "up the output. Same terminal g used in Bank FCFE DCF."); G_R = R; R += 1
    _fml(ws, R, 1,
         "★  Justified P/B  [(ROE − g) ÷ (Ke − g)]",
         f"=MAX((B{ROE_R}-B{G_R})/(B{KE_R}-B{G_R}),0.5)", "0.00x",
         bold=True, highlight=True,
         note="If ROE > Ke: P/B > 1 (value creation); ROE < Ke: P/B < 1 (value destruction)"); JPB_R = R; R += 1

    R += 1
    _step_hdr(ws, R, "  STEP 3 — INTRINSIC VALUE", span=3); R += 1
    bvps = km.get('book_value') or 0
    _inp(ws, R, 1, "Book Value per Share (₹)", bvps, "₹#,##0",
         note="From Screener.in Key Metrics"); BV_R = R; R += 1
    _fml(ws, R, 1, "★★  Intrinsic Value / Share  [Justified P/B × Book Value]",
         f"=B{JPB_R}*B{BV_R}", "₹#,##0",
         bold=True, highlight=True); IV_R = R; R += 1
    cur_pb = (km.get('current_price', 0) or 0) / bvps if bvps else 0
    _inp(ws, R, 1, "Current P/B (market)", round(cur_pb, 2), "0.00x"); R += 1

    R += 1
    _step_hdr(ws, R, "  VERDICT", span=3); R += 1
    px = km.get('current_price', 0)
    _inp(ws, R, 1, "Current Market Price (₹)", px, "₹#,##0"); PX_R = R; R += 1
    _fml(ws, R, 1, "Upside / (Downside)",
         f"=(B{IV_R}-B{PX_R})/B{PX_R}", "0.0%"); R += 1
    _fml(ws, R, 1, "★  VERDICT",
         f'=IF((B{IV_R}-B{PX_R})/B{PX_R}>0.2,"🟢 UNDERVALUED",'
         f'IF((B{IV_R}-B{PX_R})/B{PX_R}<-0.2,"🔴 OVERVALUED","🟡 FAIRLY PRICED"))',
         bold=True, highlight=True)


# ─────────────────────────────────────────────────────────────────────────────
# DDM FORMULA TRACE
# ─────────────────────────────────────────────────────────────────────────────

def build_ddm_trace(wb, result: ValuationResult, ext: FinancialDataExtractor,
                    ctype: str = None):
    ws = wb.create_sheet("DDM — Trace")
    _sheet_title(ws, "DIVIDEND DISCOUNT MODEL — FORMULA TRACE",
                 "Gordon Growth Model | For Dividend-Paying Banks",
                 result)

    km = ext.km; R = 6; _blank(ws, R-1)

    # ── If DDM was skipped, show explanation instead of formula steps ─────────
    if result.details.get('_skipped'):
        _step_hdr(ws, R, "  ⚠  DDM NOT RUN — CONDITIONS NOT MET", span=3); R += 1
        reasons = result.details.get('_skip_reasons', [result.details.get('Note', '')])
        for reason in reasons:
            cell = ws.cell(row=R, column=1, value=f"Reason: {reason}")
            cell.font      = Font(name='Arial', size=10, color='CC0000')
            cell.alignment = _align('left', 'center', wrap=True)
            ws.merge_cells(start_row=R, start_column=1, end_row=R, end_column=3)
            ws.row_dimensions[R].height = 55
            R += 1
        R += 1
        _step_hdr(ws, R, "  WHEN IS DDM APPLICABLE?", span=3); R += 1
        for line in [
            "✅  Bank consistently pays dividends (payout % > 0)",
            "✅  Dividend growth rate (g) < Cost of Equity (Ke)",
            "✅  Dividend payout % available in data source",
            "      Ke ≈ Risk-Free Rate (7.0%) + Equity Risk Premium (5.5%) ≈ 12.5%",
            "      If dividend yield is missing from local DB, run with live Screener.in data.",
        ]:
            cell = ws.cell(row=R, column=1, value=line)
            cell.font      = Font(name='Arial', size=10, color='1a1f36')
            cell.alignment = _align('left', 'center', wrap=True)
            ws.merge_cells(start_row=R, start_column=1, end_row=R, end_column=3)
            R += 1
        R += 1
        _step_hdr(ws, R, "  RECOMMENDED MODELS FOR THIS COMPANY", span=3); R += 1
        for line in [
            "• P/B + Excess Return  — primary valuation for banks (book value × ROE spread)",
            "• Bank FCFE DCF        — free cash flow to equity (see separate trace sheet)",
        ]:
            cell = ws.cell(row=R, column=1, value=line)
            cell.font      = Font(name='Arial', size=10, color='4338ca', italic=True)
            cell.alignment = _align('left', 'center', wrap=True)
            ws.merge_cells(start_row=R, start_column=1, end_row=R, end_column=3)
            R += 1
        ws.column_dimensions['A'].width = 70
        return
    _step_hdr(ws, R, "  STEP 1 — DIVIDEND PER SHARE", span=3); R += 1
    eps    = ext.eps() or 0
    dps_resolved = ext.dividend_per_share()  # uses 3-source fallback (P&L → ratios → div yield)
    payout = (dps_resolved / eps * 100) if eps > 0 else 0
    _inp(ws, R, 1, "EPS (₹)", eps, "₹0.00"); EPS_R = R; R += 1
    _inp(ws, R, 1, "Dividend Payout Ratio (%)", payout/100, "0.0%"); PAY_R = R; R += 1
    _fml(ws, R, 1, "Dividend Per Share (DPS)  [EPS × Payout%]",
         f"=B{EPS_R}*B{PAY_R}", "₹0.00"); DPS_R = R; R += 1

    R += 1
    _step_hdr(ws, R, "  STEP 2 — COST OF EQUITY & GROWTH", span=3); R += 1
    _inp(ws, R, 1, "Risk-Free Rate", INDIA_RISK_FREE_RATE, "0.0%"); RF_R = R; R += 1
    _inp(ws, R, 1, "Equity Risk Premium", INDIA_MARKET_PREMIUM, "0.0%"); ERP_R = R; R += 1
    beta_ddm = result.details.get('_beta', ext.infer_beta(ctype))
    _inp(ws, R, 1, "Beta", beta_ddm, "0.00",
         note="Same Damodaran sector beta used across all valuation tabs."); BETA_R = R; R += 1
    _fml(ws, R, 1, "Cost of Equity (Ke)  [Rf + β × ERP]",
         f"=B{RF_R}+B{BETA_R}*B{ERP_R}", "0.0%"); KE_R = R; R += 1
    g = ext.dividend_growth() or 0.05
    _inp(ws, R, 1, "Dividend Growth Rate (g)", g, "0.0%",
         note="Historical dividend CAGR; must be < Ke"); G_R = R; R += 1

    R += 1
    _step_hdr(ws, R, "  STEP 3 — DDM VALUATION (Gordon Growth)", span=3); R += 1
    _fml(ws, R, 1, "D1 — Next Year Expected Dividend  [DPS × (1+g)]",
         f"=B{DPS_R}*(1+B{G_R})", "₹0.00"); D1_R = R; R += 1
    _fml(ws, R, 1, "★★  Intrinsic Value  [D1 ÷ (Ke − g)]",
         f'=IF(B{PAY_R}=0,"N/A — No Dividends Paid",'
         f'IF(B{KE_R}>B{G_R},B{D1_R}/(B{KE_R}-B{G_R}),"N/A — Ke≤g"))',
         "₹#,##0", bold=True, highlight=True,
         note="Only valid when Ke > g and company pays dividends. For non-dividend payers (e.g. most Indian banks post-merger), DDM is inapplicable — use DCF or P-B Excess Return instead.")
    IV_R = R; R += 1

    R += 1
    _step_hdr(ws, R, "  VERDICT", span=3); R += 1
    px = km.get('current_price', 0)
    _inp(ws, R, 1, "Current Market Price (₹)", px, "₹#,##0"); PX_R = R; R += 1
    _fml(ws, R, 1, "Upside / (Downside)",
         f"=IF(ISNUMBER(B{IV_R}),(B{IV_R}-B{PX_R})/B{PX_R},\"N/A\")", "0.0%"); R += 1
    _fml(ws, R, 1, "★  VERDICT",
         f'=IF(ISNUMBER(B{IV_R}),IF((B{IV_R}-B{PX_R})/B{PX_R}>0.2,"🟢 UNDERVALUED",'
         f'IF((B{IV_R}-B{PX_R})/B{PX_R}<-0.2,"🔴 OVERVALUED","🟡 FAIRLY PRICED")),'
         '"DDM not applicable")',
         bold=True, highlight=True)


# ─────────────────────────────────────────────────────────────────────────────
# BANK FCFE DCF — FORMULA TRACE
# ─────────────────────────────────────────────────────────────────────────────

def build_bank_fcfe_trace(wb, result: ValuationResult, ext: FinancialDataExtractor,
                          ctype: str = None):
    """
    Excel formula-trace sheet for the Bank FCFE DCF model.
    If the model was skipped (conditions not met), shows a clear explanation sheet
    instead of a valuation so the user knows exactly why it didn't run.
    """
    ws = wb.create_sheet("Bank FCFE DCF — Trace")
    _sheet_title(ws, "BANK FCFE DCF — FORMULA TRACE",
                 "Free Cash Flow to Equity | For Banks & NBFCs",
                 result)

    km = ext.km
    R  = 6
    _blank(ws, R - 1)

    # ── Case A: Model was skipped — explain why ──────────────────────────────
    if result.details.get('_skipped'):
        _step_hdr(ws, R, "  ⚠  MODEL NOT RUN — CONDITIONS NOT MET", span=3); R += 1
        reasons = result.details.get('_skip_reasons', [result.details.get('Note', 'Unknown')])
        for i, reason in enumerate(reasons, 1):
            # Write reason as a wrapped text cell
            cell = ws.cell(row=R, column=1, value=f"Reason {i}: {reason}")
            cell.font      = Font(name='Arial', size=10, color='CC0000')
            cell.alignment = _align('left', 'center', wrap=True)
            ws.merge_cells(start_row=R, start_column=1, end_row=R, end_column=3)
            ws.row_dimensions[R].height = 50
            R += 1

        R += 1
        _step_hdr(ws, R, "  WHEN IS BANK FCFE DCF APPLICABLE?", span=3); R += 1
        conditions = [
            "✅  Positive average net income (≥ 2 profitable years)",
            "✅  Positive book equity (assets > liabilities)",
            "✅  At least 3 years of profit & loss history available",
            "✅  Cost of equity (Ke) > terminal growth rate (g)",
            "      Ke ≈ Risk-Free Rate + Beta × Equity Risk Premium",
            "      Typical Ke for Indian banks: 11–13%",
            "      Terminal growth: 5–6% (India nominal GDP growth)",
        ]
        for cond in conditions:
            cell = ws.cell(row=R, column=1, value=cond)
            cell.font      = Font(name='Arial', size=10, color='1a1f36')
            cell.alignment = _align('left', 'center', wrap=True)
            ws.merge_cells(start_row=R, start_column=1, end_row=R, end_column=3)
            R += 1

        R += 1
        _step_hdr(ws, R, "  ALTERNATIVE MODELS FOR THIS COMPANY", span=3); R += 1
        alts = [
            "• P/B + Excess Return — best primary model for banks (uses book value + ROE)",
            "• DDM (Dividend Discount Model) — valid when bank consistently pays dividends",
            "• These are available in separate trace sheets in this workbook.",
        ]
        for alt in alts:
            cell = ws.cell(row=R, column=1, value=alt)
            cell.font      = Font(name='Arial', size=10, color='4338ca', italic=True)
            cell.alignment = _align('left', 'center', wrap=True)
            ws.merge_cells(start_row=R, start_column=1, end_row=R, end_column=3)
            R += 1
        return

    # ── Case B: Model ran — full formula-linked trace ────────────────────────
    d         = result.details
    ke        = d.get('_ke', INDIA_RISK_FREE_RATE + INDIA_MARKET_PREMIUM * SECTOR_BETAS.get('Banks', 0.90))
    tg        = d.get('_tg', INDIA_TERMINAL_GROWTH)
    err       = d.get('_err', 0.40)
    base_ni   = d.get('_base_ni', ext.net_profit())
    yrs       = d.get('_yrs', 10)
    # Use the same beta the Python model computed — consistent with P/B and DDM tabs
    beta_bank = d.get('_beta', ext.infer_beta(ctype))
    roe       = ext.roe() / 100                       # average equity (DuPont-correct)
    sh        = ext.shares_cr()
    px        = km.get('current_price', 0)

    # ── STEP 1 — COST OF EQUITY ──────────────────────────────────────────────
    _step_hdr(ws, R, "  STEP 1 — COST OF EQUITY (Ke)", span=3); R += 1
    _inp(ws, R, 1, "Risk-Free Rate (10-yr G-Sec)", INDIA_RISK_FREE_RATE, "0.0%",
         note="RBI 10-yr G-Sec yield"); RF_R = R; R += 1
    _inp(ws, R, 1, "Equity Risk Premium (India)",  INDIA_MARKET_PREMIUM,  "0.0%",
         note="Additional return equity investors require above risk-free rate"); ERP_R = R; R += 1
    _inp(ws, R, 1, "Beta",                          beta_bank, "0.00",
         note="Damodaran sector levered β — same value used across P/B, DDM and "
              "Bank FCFE tabs. For deposit banks, used directly without relevering "
              "(deposits are not financial leverage)."); BETA_R = R; R += 1
    _fml(ws, R, 1, "★ Cost of Equity (Ke)  [Rf + β × ERP]",
         f"=B{RF_R}+B{BETA_R}*B{ERP_R}", "0.0%",
         note="Banks use Ke (not WACC) — deposits are raw material, not financing debt"); KE_R = R; R += 1

    # ── STEP 2 — EQUITY REINVESTMENT RATE ───────────────────────────────────
    R += 1
    _step_hdr(ws, R, "  STEP 2 — EQUITY REINVESTMENT RATE (ERR)", span=3); R += 1
    _inp(ws, R, 1, "Equity Reinvestment Rate (ERR)", err, "0.0%",
         note=f"Source: {d.get('ERR Source','ΔBook Equity/NI')}. "
              "ERR = fraction of net income retained to grow the equity base. "
              "Payout Ratio = 1 − ERR."); ERR_R = R; R += 1

    # ── STEP 3 — GROWTH RATE ────────────────────────────────────────────────
    R += 1
    _step_hdr(ws, R, "  STEP 3 — GROWTH RATE", span=3); R += 1
    _inp(ws, R, 1, "Return on Equity (ROE)", roe, "0.0%",
         note="From Screener.in Key Metrics"); ROE_R = R; R += 1
    _fml(ws, R, 1, "Explicit Growth Rate  [ROE × ERR]  — capped 20%",
         f"=MIN(B{ROE_R}*B{ERR_R},0.20)", "0.0%",
         note="Sustainable growth = profitability × retention. "
              "Capped at 20% to prevent runaway projections."); G_EXP_R = R; R += 1
    _inp(ws, R, 1, "Terminal Growth Rate (g_stable)", tg, "0.0%",
         note="Long-run India nominal GDP growth. "
              "Growth fades from Explicit → g_stable linearly over years 6–10."); TG_R = R; R += 1

    # ── STEP 4 — BASE FCFE ──────────────────────────────────────────────────
    R += 1
    _step_hdr(ws, R, "  STEP 4 — BASE FCFE", span=3); R += 1
    _inp(ws, R, 1, "Base Net Income (₹ Cr)  [median of last 5 yrs]", base_ni, "#,##0",
         note="Median is used (not mean) to neutralise exceptional one-off years"); NI_R = R; R += 1
    _fml(ws, R, 1, "★ Base FCFE  [Net Income × (1 − ERR)]",
         f"=B{NI_R}*(1-B{ERR_R})", "#,##0",
         note="FCFE = free cash available to equity shareholders "
              "after retaining enough capital to fund the bank's growth"); FCFE_R = R; R += 1

    # ── STEP 5 — PROJECTED FCFE (formula table) ─────────────────────────────
    R += 1
    _step_hdr(ws, R, "  STEP 5 — PROJECTED FCFE (10-Year, all cells are formulas)", span=4); R += 1

    # Table header
    for ci, h in enumerate(['Year', 'Growth Rate', 'FCFE (₹ Cr)', 'PV of FCFE (₹ Cr)'], 1):
        c = ws.cell(row=R, column=ci, value=h)
        c.font      = Font(name='Arial', bold=True, size=10, color=WHITE)
        c.fill      = _fill(HDR_DARK)
        c.alignment = _align('center', 'center')
    ws.row_dimensions[R].height = 18
    R += 1

    first_proj_row = R
    for i in range(yrs):
        year_num = i + 1

        # Growth rate: explicit for years 1-5, fading to g_stable for years 6-10
        if i < 5:
            gr_fml = f"=MIN(B{G_EXP_R},0.20)"
        else:
            fade_n = i - 4        # 1, 2, 3, 4, 5
            fade_d = yrs - 4      # 6
            gr_fml = (f"=B{G_EXP_R}+(B{TG_R}-B{G_EXP_R})*{fade_n}/{fade_d}")

        # FCFE: Year1 = Base FCFE × (1 + g); subsequent years = prior row × (1 + g)
        fcfe_fml = (f"=B{FCFE_R}*(1+B{R})"   if i == 0
                    else f"=C{R-1}*(1+B{R})")

        # PV of FCFE: FCFE / (1+Ke)^year
        pv_fml = f"=C{R}/(1+B{KE_R})^{year_num}"

        ws.cell(row=R, column=1, value=f"Year {year_num}").font = Font(name='Arial', size=10)
        for ci, (fml, fmt) in enumerate(
            [(gr_fml, "0.0%"), (fcfe_fml, "#,##0"), (pv_fml, "#,##0")], start=2
        ):
            c = ws.cell(row=R, column=ci, value=fml)
            c.number_format = fmt
            c.font          = Font(name='Arial', size=10, color='1a1f36')
            c.alignment     = _align('center', 'center')
            c.border        = _border()
        ws.cell(row=R, column=1).alignment = _align('center', 'center')
        ws.cell(row=R, column=1).border    = _border()
        R += 1

    last_proj_row = R - 1   # last data row of projection table

    # ── STEP 6 — TERMINAL VALUE & INTRINSIC VALUE (all formulas) ────────────
    R += 1
    _step_hdr(ws, R, "  STEP 6 — TERMINAL VALUE & INTRINSIC VALUE", span=4); R += 1

    # PV of FCFEs = SUM of column D in the projection table
    _fml(ws, R, 1,
         "Sum of PV of Projected FCFEs (₹ Cr)  [=SUM of column D above]",
         f"=SUM(D{first_proj_row}:D{last_proj_row})", "#,##0",
         note="Sum of discounted FCFE cash flows for all 10 projection years"); PV_FCFE_R = R; R += 1

    # Stable-state ERR = g_stable / ROE  (Damodaran reinvestment-consistency)
    _fml(ws, R, 1,
         "Stable-State ERR  [g_stable ÷ ROE]",
         f"=B{TG_R}/B{ROE_R}", "0.0%",
         note="Damodaran: at terminal growth the bank only needs to retain g/ROE of earnings. "
              "For ICICI: 5%/16.1% = 31% retention → 69% payout (vs 16% now). "
              "Applying current high-retention ERR to terminal value understates TV ~4×."); ERR_STABLE_R = R; R += 1

    # Recover NI Year-10 from projected FCFE
    _fml(ws, R, 1,
         "Net Income Year 10 (₹ Cr)  [FCFE_yr10 ÷ (1 − ERR)]",
         f"=C{last_proj_row}/(1-B{ERR_R})", "#,##0",
         note="Back-calculate Year 10 net income from the projected FCFE "
              "so we can re-apply the stable-state payout."); NI_YR10_R = R; R += 1

    # Terminal FCFE at stable-state payout
    _fml(ws, R, 1,
         "Terminal FCFE (₹ Cr)  [NI_yr10 × (1 − Stable ERR)]",
         f"=B{NI_YR10_R}*(1-B{ERR_STABLE_R})", "#,##0",
         note="FCFE in stable state — significantly higher than explicit-period FCFE "
              "because the bank distributes more (retains less) at lower growth."); FCFE_TV_R = R; R += 1

    # Terminal Value using stable FCFE
    _fml(ws, R, 1,
         "Terminal Value (₹ Cr)  [Terminal FCFE × (1+g) ÷ (Ke − g)]",
         f"=B{FCFE_TV_R}*(1+B{TG_R})/(B{KE_R}-B{TG_R})", "#,##0",
         note="Gordon Growth terminal value using stable-state FCFE — "
              "consistent with Damodaran's reinvestment approach. "
              "Using current-period FCFE (low payout) would understate TV ~4×."); TV_R = R; R += 1

    # PV of Terminal Value
    _fml(ws, R, 1,
         f"PV of Terminal Value (₹ Cr)  [TV ÷ (1+Ke)^{yrs}]",
         f"=B{TV_R}/(1+B{KE_R})^{yrs}", "#,##0",
         note=f"Discounted back {yrs} years at Cost of Equity"); PV_TV_R = R; R += 1

    # Total Equity Value
    _fml(ws, R, 1,
         "★ Total Equity Value (₹ Cr)  [PV FCFEs + PV Terminal Value]",
         f"=B{PV_FCFE_R}+B{PV_TV_R}", "#,##0",
         bold=True, highlight=True); EQV_R = R; R += 1

    # Shares — editable input so user can override if DB data is wrong
    _inp(ws, R, 1, "Shares Outstanding (Crores)", round(sh, 2), "#,##0.00",
         note="Derived from Market Cap ÷ Current Price. "
              "Edit this cell if the DB value looks wrong (e.g. post-merger data corruption)."); SH_R = R; R += 1

    # Intrinsic Value per Share
    _fml(ws, R, 1,
         "★★ Intrinsic Value per Share  [Total Equity Value ÷ Shares]",
         f"=B{EQV_R}/B{SH_R}", "₹#,##0",
         bold=True, highlight=True); IV_R = R; R += 1

    # ── VERDICT ─────────────────────────────────────────────────────────────
    R += 1
    _step_hdr(ws, R, "  VERDICT", span=3); R += 1
    _inp(ws, R, 1, "Current Market Price (₹)", px, "₹#,##0"); PX_R = R; R += 1
    _fml(ws, R, 1, "Upside / (Downside)",
         f"=(B{IV_R}-B{PX_R})/B{PX_R}", "0.0%"); R += 1
    _fml(ws, R, 1, "★  VERDICT",
         f'=IF((B{IV_R}-B{PX_R})/B{PX_R}>0.2,"🟢 UNDERVALUED",'
         f'IF((B{IV_R}-B{PX_R})/B{PX_R}<-0.2,"🔴 OVERVALUED","🟡 FAIRLY PRICED"))',
         bold=True, highlight=True)

    ws.column_dimensions['A'].width = 50
    ws.column_dimensions['B'].width = 18
    ws.column_dimensions['C'].width = 18
    ws.column_dimensions['D'].width = 20


# ─────────────────────────────────────────────────────────────────────────────
# EV/REVENUE, NAV, SOTP, VC — compact formula traces
# ─────────────────────────────────────────────────────────────────────────────

def _build_generic_trace(wb, sheet_name: str, title: str, subtitle: str,
                          result: ValuationResult, steps: list):
    """Generic formula trace builder for simpler models."""
    ws = wb.create_sheet(sheet_name[:31])
    _sheet_title(ws, title, subtitle, result)
    R = 6; _blank(ws, R-1)
    for step in steps:
        if step[0] == 'header':
            _step_hdr(ws, R, f"  {step[1]}", span=3); R += 1
        elif step[0] == 'inp':
            _, label, val, fmt, note = step
            _inp(ws, R, 1, label, val, fmt, note=note); R += 1
        elif step[0] == 'fml':
            _, label, formula, fmt, bold, highlight, note = step
            _fml(ws, R, 1, label, formula, fmt, bold=bold, highlight=highlight,
                 note=note); R += 1
        elif step[0] == 'blank':
            _blank(ws, R); R += 1


def build_ev_revenue_trace(wb, result: ValuationResult, ext: FinancialDataExtractor,
                            ctype: str):
    ws = wb.create_sheet("EV-Revenue — Trace")
    _sheet_title(ws, "EV/REVENUE VALUATION — FORMULA TRACE",
                 "Revenue Multiple | SaaS, IT Services, High-Growth", result)
    km = ext.km; R = 6; _blank(ws, R-1)

    # ── Derive the EV/Revenue multiple the same way as EVRevenueModel.run() ──
    rev   = ext.revenue() or 0
    debt  = ext.debt() or 0
    cash  = ext.cash() or 0
    sh    = ext.shares_cr() or 100
    mkt   = km.get('market_cap_cr', 0) or 0

    ticker = ext.raw.get('company_info', {}).get('ticker', '').upper()
    ev_ebitda_bmark = get_sector_ev_ebitda_benchmark('', ctype, ticker=ticker)

    raw_ebitda_cr = km.get('ebitda') or 0
    rev_val = rev or 1
    if raw_ebitda_cr:
        ebitda_margin = raw_ebitda_cr / rev_val
    else:
        opm_pct = ext.latest('profit_loss', 'OPM %') or ext.latest('ratios', 'OPM %')
        raw_ebitda_cr = (opm_pct / 100 * rev) if opm_pct else (0.20 * rev)
        ebitda_margin = (opm_pct / 100) if opm_pct else 0.20
    ebitda_margin = max(0.05, min(ebitda_margin, 0.60))
    derived_mult   = max(1.5, round(ev_ebitda_bmark * ebitda_margin, 1))

    _step_hdr(ws, R, "  STEP 1 — INPUTS", span=3); R += 1
    _inp(ws, R, 1, "Revenue (₹ Crores)", rev, "#,##0"); REV_R = R; R += 1
    _inp(ws, R, 1, "EBITDA (₹ Crores)", round(raw_ebitda_cr, 0), "#,##0",
         note="From financials (km.ebitda) or estimated via OPM%"); EBITDA_R = R; R += 1
    _inp(ws, R, 1, "Total Debt (₹ Crores)", debt, "#,##0"); DR = R; R += 1
    _inp(ws, R, 1, "Cash (₹ Crores)", cash, "#,##0"); CR = R; R += 1
    _inp(ws, R, 1, "Market Cap (₹ Crores)", mkt, "#,##0"); MCR = R; R += 1

    R += 1; _step_hdr(ws, R, "  STEP 2 — CURRENT EV/REVENUE", span=3); R += 1
    _fml(ws, R, 1, "Current EV  [MktCap + Debt − Cash]",
         f"=B{MCR}+B{DR}-B{CR}", "#,##0"); CUR_EV_R = R; R += 1
    _fml(ws, R, 1, "Current EV/Revenue Multiple",
         f"=IF(B{REV_R}>0,B{CUR_EV_R}/B{REV_R},0)", "0.0x"); R += 1

    R += 1; _step_hdr(ws, R, "  STEP 3 — DERIVING EV/REVENUE TARGET MULTIPLE", span=3); R += 1
    _inp(ws, R, 1, "Sector EV/EBITDA Benchmark (x)", ev_ebitda_bmark, "0.0x",
         note=f"Sector median EV/EBITDA from DB benchmarks for {ctype}"); EV_EBITDA_R = R; R += 1
    _fml(ws, R, 1, "EBITDA Margin  [EBITDA ÷ Revenue]",
         f"=IF(B{REV_R}>0,B{EBITDA_R}/B{REV_R},0)", "0.0%",
         note="Company's own margin — capital-light vs capital-heavy get different multiples"); MARGIN_R = R; R += 1
    _fml(ws, R, 1, "★  Derived EV/Revenue Multiple  [EV/EBITDA × EBITDA Margin]",
         f"=MAX(1.5,ROUND(B{EV_EBITDA_R}*B{MARGIN_R},1))", "0.0x",
         bold=True, highlight=True,
         note="EV/Rev = EV/EBITDA × (EBITDA/Revenue). Floored at 1.5x."); TMULT_R = R; R += 1

    R += 1; _step_hdr(ws, R, "  STEP 4 — TARGET VALUATION", span=3); R += 1
    _fml(ws, R, 1, "Target EV  [Revenue × Target Multiple]",
         f"=B{REV_R}*B{TMULT_R}", "#,##0",
         bold=True, highlight=True); TEV_R = R; R += 1
    _fml(ws, R, 1, "Equity Value  [Target EV − Debt + Cash]",
         f"=B{TEV_R}-B{DR}+B{CR}", "#,##0"); EQ_R = R; R += 1
    _inp(ws, R, 1, "Shares Outstanding (Crores)", round(sh, 2), "0.00"); SH_R = R; R += 1
    _fml(ws, R, 1, "★★  Intrinsic Value / Share",
         f"=B{EQ_R}/B{SH_R}", "₹#,##0", bold=True, highlight=True); IV_R = R; R += 1

    R += 1; _step_hdr(ws, R, "  VERDICT", span=3); R += 1
    px = km.get('current_price', 0)
    _inp(ws, R, 1, "Current Price (₹)", px, "₹#,##0"); PX_R = R; R += 1
    _fml(ws, R, 1, "Upside / (Downside)",
         f"=(B{IV_R}-B{PX_R})/B{PX_R}", "0.0%"); R += 1
    _fml(ws, R, 1, "★  VERDICT",
         f'=IF((B{IV_R}-B{PX_R})/B{PX_R}>0.2,"🟢 UNDERVALUED",'
         f'IF((B{IV_R}-B{PX_R})/B{PX_R}<-0.2,"🔴 OVERVALUED","🟡 FAIRLY PRICED"))',
         bold=True, highlight=True)


def build_nav_trace(wb, result: ValuationResult, ext: FinancialDataExtractor):
    ws = wb.create_sheet("NAV — Trace")
    _sheet_title(ws, "NAV VALUATION — FORMULA TRACE",
                 "Net Asset Value | Real Estate Companies", result)
    km = ext.km; R = 6; _blank(ws, R-1)
    _step_hdr(ws, R, "  INPUTS", span=3); R += 1
    sc   = ext.latest('balance_sheet', 'Share Capital') or 0
    res  = ext.latest('balance_sheet', 'Reserves') or 0
    sh   = ext.shares_cr() or 100
    _inp(ws, R, 1, "Share Capital (₹ Cr)", sc, "#,##0"); SC_R = R; R += 1
    _inp(ws, R, 1, "Reserves (₹ Cr)", res, "#,##0"); RES_R = R; R += 1
    _fml(ws, R, 1, "Book Value of Equity  [Capital + Reserves]",
         f"=B{SC_R}+B{RES_R}", "#,##0"); BV_R = R; R += 1
    _inp(ws, R, 1, "NAV Premium Factor",  1.5, "0.0x",
         note="Land/project appreciation over book value; adjust based on project pipeline")
    PREM_R = R; R += 1
    _fml(ws, R, 1, "Adjusted NAV  [Book Value × Premium]",
         f"=B{BV_R}*B{PREM_R}", "#,##0", bold=True, highlight=True); ADJ_R = R; R += 1
    _inp(ws, R, 1, "Shares Outstanding (Crores)", round(sh, 2), "0.00"); SH_R = R; R += 1
    _fml(ws, R, 1, "★★  NAV per Share",
         f"=B{ADJ_R}/B{SH_R}", "₹#,##0", bold=True, highlight=True); IV_R = R; R += 1
    R += 1; _step_hdr(ws, R, "  VERDICT", span=3); R += 1
    px = km.get('current_price', 0)
    _inp(ws, R, 1, "Current Price (₹)", px, "₹#,##0"); PX_R = R; R += 1
    _fml(ws, R, 1, "Upside / (Downside)",
         f"=(B{IV_R}-B{PX_R})/B{PX_R}", "0.0%"); R += 1
    _fml(ws, R, 1, "★  VERDICT",
         f'=IF((B{IV_R}-B{PX_R})/B{PX_R}>0.2,"🟢 UNDERVALUED",'
         f'IF((B{IV_R}-B{PX_R})/B{PX_R}<-0.2,"🔴 OVERVALUED","🟡 FAIRLY PRICED"))',
         bold=True, highlight=True)


def build_sotp_trace(wb, result: ValuationResult, ext: FinancialDataExtractor):
    ws = wb.create_sheet("SOTP — Trace")
    _sheet_title(ws, "SUM OF THE PARTS — FORMULA TRACE",
                 "SOTP | Holding Companies & Conglomerates", result)
    km = ext.km; R = 6; _blank(ws, R-1)
    _step_hdr(ws, R, "  INPUTS", span=3); R += 1
    inv    = ext.latest('balance_sheet', 'Investments') or 0
    ebitda = ext.ebitda() or 0
    debt   = ext.debt() or 0
    sh     = ext.shares_cr() or 100
    _inp(ws, R, 1, "Investment Portfolio (₹ Cr) — from Balance Sheet", inv, "#,##0"); INV_R = R; R += 1
    _inp(ws, R, 1, "EBITDA (₹ Cr) — operating businesses", ebitda, "#,##0"); EBITDA_R = R; R += 1
    _inp(ws, R, 1, "Operating Business EV/EBITDA Multiple", 10.0, "0.0x"); OP_MULT_R = R; R += 1
    _fml(ws, R, 1, "Operating Business Value  [EBITDA × Multiple]",
         f"=B{EBITDA_R}*B{OP_MULT_R}", "#,##0"); OP_VAL_R = R; R += 1
    _fml(ws, R, 1, "Gross SOTP  [Investments + Op Value]",
         f"=B{INV_R}+B{OP_VAL_R}", "#,##0", bold=True, highlight=True); GROSS_R = R; R += 1
    _inp(ws, R, 1, "Holding Company Discount (%)", 0.30, "0%",
         note="Typical 20-40% discount for Indian holding companies"); DISC_R = R; R += 1
    _inp(ws, R, 1, "Total Debt (₹ Cr)", debt, "#,##0"); DR = R; R += 1
    _fml(ws, R, 1, "Net SOTP  [Gross × (1-Discount) − Debt]",
         f"=B{GROSS_R}*(1-B{DISC_R})-B{DR}", "#,##0",
         bold=True, highlight=True); NET_R = R; R += 1
    _inp(ws, R, 1, "Shares Outstanding (Crores)", round(sh, 2), "0.00"); SH_R = R; R += 1
    _fml(ws, R, 1, "★★  SOTP per Share",
         f"=B{NET_R}/B{SH_R}", "₹#,##0", bold=True, highlight=True); IV_R = R; R += 1
    R += 1; _step_hdr(ws, R, "  VERDICT", span=3); R += 1
    px = km.get('current_price', 0)
    _inp(ws, R, 1, "Current Price (₹)", px, "₹#,##0"); PX_R = R; R += 1
    _fml(ws, R, 1, "Upside / (Downside)",
         f"=(B{IV_R}-B{PX_R})/B{PX_R}", "0.0%"); R += 1
    _fml(ws, R, 1, "★  VERDICT",
         f'=IF((B{IV_R}-B{PX_R})/B{PX_R}>0.2,"🟢 UNDERVALUED",'
         f'IF((B{IV_R}-B{PX_R})/B{PX_R}<-0.2,"🔴 OVERVALUED","🟡 FAIRLY PRICED"))',
         bold=True, highlight=True)


def build_vc_trace(wb, result: ValuationResult, ext: FinancialDataExtractor):
    ws = wb.create_sheet("VC Method — Trace")
    _sheet_title(ws, "VC METHOD VALUATION — FORMULA TRACE",
                 "Venture Capital Method | Startups & High-Growth", result)
    km = ext.km; R = 6; _blank(ws, R-1)
    _step_hdr(ws, R, "  INPUTS", span=3); R += 1
    rev  = ext.revenue() or 0
    debt = ext.debt() or 0
    cash = ext.cash() or 0
    sh   = ext.shares_cr() or 100
    _inp(ws, R, 1, "Current Revenue (₹ Cr)", rev, "#,##0"); REV_R = R; R += 1
    _inp(ws, R, 1, "Expected Annual Revenue Growth (%)", 0.40, "0%"); G_R = R; R += 1
    _inp(ws, R, 1, "Investment Horizon (years)", 5, "0"); YR_R = R; R += 1
    _inp(ws, R, 1, "Exit EV/Revenue Multiple", 8.0, "0.0x",
         note="Multiple at which comparable companies trade at exit"); MULT_R = R; R += 1
    _inp(ws, R, 1, "Total Debt (₹ Cr)", debt, "#,##0"); DR = R; R += 1
    _inp(ws, R, 1, "Cash (₹ Cr)", cash, "#,##0"); CR = R; R += 1
    _inp(ws, R, 1, "Required Return (IRR)", 0.30, "0%",
         note="Typical VC hurdle rate; 25-35% for early stage"); RR_R = R; R += 1
    _inp(ws, R, 1, "Shares Outstanding (Crores)", round(sh, 2), "0.00"); SH_R = R; R += 1

    R += 1; _step_hdr(ws, R, "  CALCULATION", span=3); R += 1
    _fml(ws, R, 1, "Terminal Revenue  [Current × (1+g)^n]",
         f"=B{REV_R}*(1+B{G_R})^B{YR_R}", "#,##0"); TREV_R = R; R += 1
    _fml(ws, R, 1, "Exit EV  [Terminal Revenue × Multiple]",
         f"=B{TREV_R}*B{MULT_R}", "#,##0",
         bold=True, highlight=True); EXIT_EV_R = R; R += 1
    _fml(ws, R, 1, "Exit Equity Value  [EV − Debt + Cash]",
         f"=B{EXIT_EV_R}-B{DR}+B{CR}", "#,##0"); EXIT_EQ_R = R; R += 1
    _fml(ws, R, 1, "PV of Exit Equity  [Exit Equity ÷ (1+IRR)^n]",
         f"=B{EXIT_EQ_R}/(1+B{RR_R})^B{YR_R}", "#,##0",
         bold=True, highlight=True); PV_R = R; R += 1
    _fml(ws, R, 1, "★★  Intrinsic Value / Share",
         f"=B{PV_R}/B{SH_R}", "₹#,##0", bold=True, highlight=True); IV_R = R; R += 1

    R += 1; _step_hdr(ws, R, "  VERDICT", span=3); R += 1
    px = km.get('current_price', 0)
    _inp(ws, R, 1, "Current Price (₹)", px, "₹#,##0"); PX_R = R; R += 1
    _fml(ws, R, 1, "Upside / (Downside)",
         f"=(B{IV_R}-B{PX_R})/B{PX_R}", "0.0%"); R += 1
    _fml(ws, R, 1, "★  VERDICT",
         f'=IF((B{IV_R}-B{PX_R})/B{PX_R}>0.2,"🟢 UNDERVALUED",'
         f'IF((B{IV_R}-B{PX_R})/B{PX_R}<-0.2,"🔴 OVERVALUED","🟡 FAIRLY PRICED"))',
         bold=True, highlight=True)


# ─────────────────────────────────────────────────────────────────────────────
# DISPATCH: pick the right trace builder for each model
# ─────────────────────────────────────────────────────────────────────────────

def build_formula_trace(wb, result: ValuationResult,
                         ext: FinancialDataExtractor, raw: Dict, ctype: str,
                         fd_rows: Dict = None, fd_ncols: Dict = None,
                         overrides: Dict = None):
    fd_rows  = fd_rows  or {}
    fd_ncols = fd_ncols or {}
    overrides = overrides or {}
    m = result.method
    if m == 'DCF':
        build_dcf_trace(wb, result, ext, raw, fd_rows, fd_ncols, ctype=ctype)
    elif m == 'EV/EBITDA':
        build_evebitda_trace(wb, result, ext, ctype, fd_rows, fd_ncols)
    elif m == 'P/E Multiple':
        build_pe_trace(wb, result, ext, ctype, fd_rows, fd_ncols, overrides=overrides)
    elif m == 'P/B + Excess Return':
        build_pb_trace(wb, result, ext, ctype=ctype)
    elif m == 'DDM':
        build_ddm_trace(wb, result, ext, ctype=ctype)
    elif m == 'Bank FCFE DCF':
        build_bank_fcfe_trace(wb, result, ext, ctype=ctype)
    elif m == 'EV/Revenue':
        build_ev_revenue_trace(wb, result, ext, ctype)
    elif m == 'NAV':
        build_nav_trace(wb, result, ext)
    elif m == 'SOTP':
        build_sotp_trace(wb, result, ext)
    elif m == 'VC Method':
        build_vc_trace(wb, result, ext)


# ── Assumptions sheet ────────────────────────────────────────────────────────

def build_assumptions(wb, ext: FinancialDataExtractor, ctype: str,
                       methods: List[str]):
    ws = wb.create_sheet("Assumptions")
    ws.sheet_view.showGridLines = False
    ws.column_dimensions['A'].width = 36
    ws.column_dimensions['B'].width = 18
    ws.column_dimensions['C'].width = 40

    ws.merge_cells('A1:C1')
    t = ws['A1']
    t.value     = "⚙  MODEL ASSUMPTIONS (Blue cells are editable)"
    t.font      = Font(name='Arial', bold=True, size=13, color=WHITE)
    t.fill      = _fill(HDR_DARK)
    t.alignment = _align('center', 'center')
    ws.row_dimensions[1].height = 28

    assume_blocks = [
        ("🌏 MACRO DEFAULTS", [
            ("Risk-Free Rate (10-yr G-Sec)", f"{INDIA_RISK_FREE_RATE*100:.1f}%",
             "RBI 10-year government bond yield"),
            ("Equity Risk Premium (India)", f"{INDIA_MARKET_PREMIUM*100:.1f}%",
             "Additional return investors demand over risk-free rate"),
            ("Terminal Growth Rate", f"{INDIA_TERMINAL_GROWTH*100:.1f}%",
             "Long-run India nominal GDP growth"),
            ("Corporate Tax Rate", f"{INDIA_CORPORATE_TAX*100:.0f}%",
             "Effective corporate tax for Indian companies"),
        ]),
        ("📐 DCF ASSUMPTIONS", [
            ("Beta (Market Sensitivity)", "1.0",
             "1.0 = moves with market; >1 = more volatile"),
            ("High-Growth Phase (Years)", "5",
             "Years of above-average growth before fading"),
            ("Projection Horizon (Years)", "10",
             "Total years of explicit FCF projection"),
        ]),
        (f"📊 {ctype.upper()} SECTOR MULTIPLES", [
            ("Sector P/E Multiple (x)", f"{SECTOR_BENCHMARKS[ctype]['pe']:.1f}x",
             "Industry median P/E ratio"),
            ("Sector EV/EBITDA (x)", f"{SECTOR_BENCHMARKS[ctype]['ev_ebitda']:.1f}x",
             "Industry median EV/EBITDA"),
            ("Sector P/B (x)", f"{SECTOR_BENCHMARKS[ctype]['pb']:.1f}x",
             "Industry median Price-to-Book"),
            ("Sector EV/Revenue (x)", f"{SECTOR_BENCHMARKS[ctype]['ev_rev']:.1f}x",
             "Industry median EV-to-Revenue"),
        ]),
        ("🏦 BANK-SPECIFIC (if applicable)", [
            ("Sustainable Growth Rate", "10%",
             "Expected long-term earnings growth for bank"),
            ("Dividend Growth Rate", "8%",
             "Expected annual dividend growth"),
        ]),
        ("🏗  REAL ESTATE / SOTP (if applicable)", [
            ("NAV Premium over Book Value", "1.5x",
             "Land/project appreciation factor"),
            ("Holding Company Discount", "30%",
             "Typical discount applied to holding company SOTP"),
        ]),
        ("🚀 STARTUP / VC (if applicable)", [
            ("Annual Revenue Growth Rate", "40%",
             "Expected growth during high-growth phase"),
            ("Exit EV/Revenue Multiple", "8.0x",
             "Multiple at which investors expect to exit"),
            ("Investment Horizon (Years)", "5",
             "Years to expected exit/IPO"),
            ("Required Return (IRR)", "30%",
             "Minimum annual return required by VC investors"),
        ]),
    ]

    row = 3
    for title, items in assume_blocks:
        _section_title(ws, row, 1, title, span_to=3)
        row += 1
        _header_row(ws, row, [1, 2, 3], ['Parameter', 'Value', 'Notes'], bg=HDR_MED)
        row += 1
        for i, (param, val, note) in enumerate(items):
            bg = GREY_FILL if i % 2 == 0 else WHITE
            pc = ws.cell(row=row, column=1, value=param)
            pc.font      = _font(bold=True)
            pc.fill      = _fill(bg)
            pc.alignment = _align('left', 'center')

            vc = ws.cell(row=row, column=2, value=val)
            vc.font      = Font(name='Arial', bold=True, color=BLUE, size=11)
            vc.fill      = _fill("FFF2CC")   # yellow = editable
            vc.alignment = _align('center', 'center')

            nc = ws.cell(row=row, column=3, value=note)
            nc.font      = _font(italic=True, color="595959")
            nc.fill      = _fill(bg)
            nc.alignment = _align('left', 'center')
            row += 1
        row += 1


# ── Lay Person Explanation sheet ─────────────────────────────────────────────

def build_explanation(wb, expl: Dict, cname: str):
    ws = wb.create_sheet("Plain English Summary")
    ws.sheet_view.showGridLines = False
    ws.column_dimensions['A'].width = 2
    ws.column_dimensions['B'].width = 22
    ws.column_dimensions['C'].width = 62
    ws.column_dimensions['D'].width = 2

    ovr = expl['overall']
    vf, vfc = VERDICT_COLORS.get(ovr, (GREY_FILL, "000000"))

    def _txt(row, col, text, bold=False, size=11, color=BLACK, fill_=WHITE,
             wrap=True, merge_to=None, height=None):
        if merge_to:
            ws.merge_cells(start_row=row, start_column=col,
                           end_row=row, end_column=merge_to)
        c = ws.cell(row=row, column=col, value=text)
        c.font      = Font(name='Arial', bold=bold, size=size, color=color)
        c.fill      = _fill(fill_)
        c.alignment = _align('left', 'center', wrap=wrap)
        if height:
            ws.row_dimensions[row].height = height
        return c

    row = 1
    ws.merge_cells('B1:C1')
    t = ws['B1']
    t.value     = f"📖 PLAIN ENGLISH GUIDE — {cname}"
    t.font      = Font(name='Arial', bold=True, size=15, color=WHITE)
    t.fill      = _fill(HDR_DARK)
    t.alignment = _align('center', 'center')
    ws.row_dimensions[1].height = 34
    row += 2

    # Verdict box
    ws.merge_cells(f'B{row}:C{row}')
    vc = ws.cell(row=row, column=2, value=expl['headline'])
    vc.font      = Font(name='Arial', bold=True, size=13, color=vfc)
    vc.fill      = _fill(vf)
    vc.alignment = _align('left', 'center', wrap=True)
    ws.row_dimensions[row].height = 54
    row += 2

    # Price range
    px = expl['current_price']
    _txt(row, 2, "🎯 Estimated Fair Value Range", bold=True, size=12,
         fill_=ACCENT, merge_to=3, height=22)
    row += 1
    text = (f"Our models estimate the intrinsic value of this stock is "
            f"₹{expl['iv_low']:,.0f} to ₹{expl['iv_high']:,.0f} per share "
            f"(average: ₹{expl['iv_avg']:,.0f}). "
            f"The stock is currently priced at ₹{px:,.0f}, "
            f"implying an average {'upside' if expl['upside']>=0 else 'downside'} "
            f"of {abs(expl['upside']):.1f}%.")
    _txt(row, 2, text, size=11, fill_=WHITE, merge_to=3, height=60, wrap=True)
    row += 2

    # Method explanations
    _txt(row, 2, "🔍 How We Valued This Company", bold=True, size=12,
         fill_=ACCENT, merge_to=3, height=22)
    row += 1

    for pr in expl['plain_results']:
        ws.row_dimensions[row].height = 18
        ws.cell(row=row, column=2,
                value=f"• {pr['method']} ({pr['title']})").font = _font(bold=True, size=11)
        ws.cell(row=row, column=2).fill = _fill(GREY_FILL)
        ws.merge_cells(start_row=row, start_column=2, end_row=row, end_column=3)
        row += 1

        ws.row_dimensions[row].height = 52
        dc = ws.cell(row=row, column=2, value=pr['description'])
        dc.font      = _font(size=10, italic=True)
        dc.fill      = _fill(WHITE)
        dc.alignment = _align('left', 'top', wrap=True)
        ws.merge_cells(start_row=row, start_column=2, end_row=row, end_column=3)
        row += 1

        rc = ws.cell(row=row, column=2,
                     value=(f"Result: ₹{pr['iv']:,.0f}/share  |  "
                            f"Gap to fair value: {pr['upside']:+.1f}%  |  {neutral_verdict(pr['verdict'])}"))
        prf, prc = VERDICT_COLORS.get(pr['verdict'], (GREY_FILL, BLACK))
        rc.font      = Font(name='Arial', bold=True, size=10, color=prc)
        rc.fill      = _fill(prf)
        rc.alignment = _align('left', 'center')
        ws.merge_cells(start_row=row, start_column=2, end_row=row, end_column=3)
        ws.row_dimensions[row].height = 18
        row += 2

    # Key metrics in plain terms
    if expl['metrics_plain']:
        _txt(row, 2, "📊 What The Numbers Mean (In Simple Terms)", bold=True,
             size=12, fill_=ACCENT, merge_to=3, height=22)
        row += 1
        for mp in expl['metrics_plain']:
            ws.row_dimensions[row].height = 40
            mc = ws.cell(row=row, column=2, value=f"✔  {mp}")
            mc.font      = _font(size=10)
            mc.fill      = _fill(GREEN_FILL)
            mc.alignment = _align('left', 'center', wrap=True)
            ws.merge_cells(start_row=row, start_column=2, end_row=row, end_column=3)
            row += 1
        row += 1

    # Risks
    _txt(row, 2, "⚠  Important Caveats & Risks", bold=True, size=12,
         fill_=RED_FILL, merge_to=3, height=22)
    row += 1
    for risk in expl['risks']:
        ws.row_dimensions[row].height = 22
        rc = ws.cell(row=row, column=2, value=risk)
        rc.font      = _font(size=10, color="9C0006")
        rc.fill      = _fill(RED_FILL)
        rc.alignment = _align('left', 'center', wrap=True)
        ws.merge_cells(start_row=row, start_column=2, end_row=row, end_column=3)
        row += 1


# ── Master Excel generator ───────────────────────────────────────────────────

def generate_excel(raw: Dict, ctype: str, results: List[ValuationResult],
                   expl: Dict, ext: FinancialDataExtractor,
                   methods: List[str], output_path: str, overrides: Dict = None):

    print(f"\n📝 Building Excel report…")
    wb = openpyxl.Workbook()
    wb.remove(wb.active)   # remove default sheet

    build_dashboard(wb, raw, ctype, results, expl)
    print("   ✅ Dashboard")

    fd_rows, fd_ncols = build_financial_data(wb, raw)
    print("   ✅ Financial Data")

    build_assumptions(wb, ext, ctype, methods)
    print("   ✅ Assumptions")

    for r in results:
        build_formula_trace(wb, r, ext, raw, ctype, fd_rows, fd_ncols, overrides=overrides or {})
        print(f"   ✅ {r.method} — Formula Trace")

    build_explanation(wb, expl, raw['company_info'].get('name', raw['ticker']))
    print("   ✅ Plain English Summary")

    # ── Forward-looking valuation model ──────────────────────────────────────
    try:
        import forward_model as fm
        # Map equity_analyst company types → forward_model templates
        _ctype_map = {
            'Manufacturing':     'fmcg_tobacco',   # FMCG/Tobacco → segment model
            'Banks':             'bank',
            'SaaS':              'generic',
            'Real Estate':       'generic',
            'Commodities':       'generic',
            'Infrastructure':    'generic',
            'Startups':          'generic',
            'Holding Companies': 'generic',
        }
        fwd_type = _ctype_map.get(ctype, 'generic')
        guidance = fm.fetch_guidance(raw.get('ticker', ''), fwd_type)
        fwd_model  = fm.ForwardValuationModel(raw, company_type=fwd_type, guidance=guidance)
        fwd_report = fwd_model.run()
        fm.add_forward_sheets(wb, fwd_report)
        print("   ✅ Forward Projection  (3-year P&L + FCF)")
        print("   ✅ Forward Valuation   (SOTP + DCF + Forward P/E)")
        print(f"\n   📈 Forward IV Range: ₹{min(list(fwd_report.forward_pe_iv.values())+[fwd_report.dcf_iv_per_share]):,.0f}"
              f" – ₹{max(list(fwd_report.forward_pe_iv.values())+[fwd_report.sotp_iv_per_share or 0, fwd_report.dcf_iv_per_share]):,.0f}"
              f"  vs CMP ₹{fwd_report.hist_price:,.0f}")
    except Exception as _fwd_err:
        print(f"   ⚠  Forward model skipped: {_fwd_err}")

    wb.save(output_path)
    print(f"\n✅ Report saved → {output_path}")


# ════════════════════════════════════════════════════════════════════════════
# MAIN
# ════════════════════════════════════════════════════════════════════════════

def _load_sector_benchmarks_from_db(db_path: str) -> Dict:
    """
    Load sector_benchmarks and companies.sector from DB at import time.

    Populates:
      _SECTOR_BENCHMARKS_RAW  — {sector: {metric: value}} for all sector_benchmarks rows
      _COMPANIES_SECTOR_MAP   — {ticker: companies.sector} for direct benchmark lookup

    sector_benchmarks.sector values now match companies.sector exactly (22 NSE broad
    sectors + '_MARKET' sentinel). No ctype aliases remain in the table.
    """
    try:
        import duckdb as _duckdb
        con = _duckdb.connect(db_path, read_only=True)

        # ── Load sector_benchmarks ─────────────────────────────────────────────
        rows = con.execute(
            "SELECT sector, metric, value FROM sector_benchmarks"
        ).fetchall()

        # ── Load companies.sector (direct benchmark key) ───────────────────────
        co_rows = con.execute(
            "SELECT symbol, sector FROM companies WHERE sector IS NOT NULL"
        ).fetchall()
        con.close()

        if not rows:
            return {}

        raw: Dict = {}
        for sector, metric, value in rows:
            if sector not in raw:
                raw[sector] = {}
            raw[sector][metric] = value

        # ── Store globally ─────────────────────────────────────────────────────
        global _SECTOR_BENCHMARKS_RAW, _COMPANIES_SECTOR_MAP
        _SECTOR_BENCHMARKS_RAW = raw
        _COMPANIES_SECTOR_MAP  = {sym.upper(): sec for sym, sec in co_rows}

        return raw

    except Exception:
        return {}


# ── Module-level bootstrap (runs once when equity_analyst is imported) ────────
# Must be called AFTER _load_sector_benchmarks_from_db is defined above.
try:
    _try_bootstrap_sector_benchmarks()
except Exception:
    pass  # Never crash on import — benchmarks fall back to hardcoded defaults


def main():
    parser = argparse.ArgumentParser(
        description='Indian Equity Research Analyst — generates Excel valuation report')
    parser.add_argument('ticker',
                        help='NSE/BSE ticker symbol (e.g. RELIANCE, HDFCBANK, TCS)')
    parser.add_argument('--standalone', action='store_true',
                        help='Use standalone (non-consolidated) financials')
    parser.add_argument('--output', default=None,
                        help='Output Excel filename (default: {TICKER}_report_{date}.xlsx)')
    parser.add_argument('--type', default=None,
                        choices=['Manufacturing', 'Banks', 'SaaS', 'Real Estate',
                                 'Commodities', 'Infrastructure', 'Startups',
                                 'Holding Companies'],
                        help='Override company type classification')
    parser.add_argument('--beta', type=float, default=None,
                        help='Override equity beta (e.g. 0.7)')
    parser.add_argument('--wacc', type=float, default=None,
                        help='Override WACC as a percentage (e.g. 11.5 for 11.5%%)')
    parser.add_argument('--target-pe', type=float, default=None,
                        help='Override target P/E multiple (e.g. 22)')
    parser.add_argument('--growth', type=float, default=None,
                        help='Override terminal / long-term growth rate as a percentage (e.g. 5)')
    parser.add_argument('--local', action='store_true', default=None,
                        help='Force use of local india_market.duckdb instead of Screener.in. '
                             'Auto-enabled when DB is found.')
    parser.add_argument('--db', default=None,
                        help='Path to india_market.duckdb (default: auto-detect)')
    args = parser.parse_args()

    ticker       = args.ticker.upper()
    output       = args.output or f"{ticker}_equity_report_{datetime.now().strftime('%Y%m%d')}.xlsx"
    consolidated = not args.standalone

    # Build user-supplied overrides dict (only set values are included)
    cli_overrides: Dict[str, float] = {}
    if args.beta       is not None: cli_overrides['beta']             = args.beta
    if args.wacc       is not None: cli_overrides['wacc']             = args.wacc / 100.0
    if args.target_pe  is not None: cli_overrides['pe']               = args.target_pe
    if args.growth     is not None: cli_overrides['terminal_growth']   = args.growth / 100.0

    print("\n" + "═" * 60)
    print(f"  🇮🇳  INDIAN EQUITY RESEARCH ANALYST")
    mode = "Consolidated" if consolidated else "Standalone"
    print(f"  Ticker: {ticker}  |  {mode}")
    print("═" * 60)

    # 1. Fetch data — prefer local DB, fall back to Screener.in
    raw = None

    # Auto-detect local DB unless explicitly disabled
    use_local = args.local is not False   # True or None → try local first
    if use_local:
        try:
            from local_db_fetcher import LocalDBFetcher, find_db
            db_path = find_db(args.db)
            if db_path:
                print(f"\n📂  Local DB found: {db_path}")
                print(f"   Fetching {ticker} from india_market.duckdb…", flush=True)
                raw = LocalDBFetcher(ticker, db_path=db_path).fetch()
                print(f"   ✅  Data loaded from local DB  "
                      f"(price ₹{raw['key_metrics'].get('current_price', '?')})")
        except FileNotFoundError:
            pass   # DB not found — fall through to live scrape
        except Exception as e:
            print(f"   ⚠  Local DB error ({e}), falling back to Screener.in…")

    if raw is None:
        print(f"\n🌐  Fetching {ticker} from Screener.in…", flush=True)
        fetcher = ScreenerFetcher(ticker, consolidated=consolidated)
        raw     = fetcher.fetch()

    # 2. Classify — inject ticker so TICKER_TYPE_OVERRIDES can fire
    raw['company_info']['ticker'] = ticker
    ctype = args.type or classify_company(raw['company_info'])
    source_label = "local DB" if "local://" in raw.get("url", "") else "Screener.in"
    print(f"\n🏭 Company Type: {ctype}  [source: {source_label}]")
    print(f"   Recommended methods: {', '.join(VALUATION_METHODS[ctype])}")

    # 2b. Fetch live sector P/E from NSE (skip if user already passed --target-pe)
    if 'pe' not in cli_overrides:
        print(f"\n📡  Fetching live sector P/E from NSE India…", flush=True)
        live_pe, nse_idx = fetch_nse_sector_pe(ctype, raw['company_info'])
        if live_pe:
            cli_overrides['pe'] = live_pe
            print(f"   ✅  NSE {nse_idx}  →  P/E: {live_pe:.1f}x  (replaces hardcoded default)")
        else:
            fallback = SECTOR_BENCHMARKS[ctype]['pe']
            idx_hint = nse_idx or ctype
            print(f"   ⚠   NSE fetch failed for '{idx_hint}' — using hardcoded default {fallback:.1f}x")

    # 3. Extract financials
    ext = FinancialDataExtractor(raw)

    # 3a. Patch km['roe'] with average-equity ROE (DuPont standard).
    # Screener's top-ratios widget uses year-end equity which understates ROE for
    # fast-growing companies (e.g. Bajaj Finance: 16.4% year-end vs 18.7% avg).
    corrected_roe = ext.roe()
    if corrected_roe > 0:
        raw['key_metrics']['roe'] = corrected_roe
        print(f"\n📐  ROE (avg equity): {corrected_roe:.1f}%  "
              f"(Screener top-ratios widget: {ext.km.get('roe', 0):.1f}%)")

    # 3b. Decision tree — select models and explain why BEFORE running valuations
    print(f"\n{'─'*60}")
    print(f"🌳  MODEL SELECTION DECISION TREE")
    print(f"{'─'*60}")
    selection = select_models_with_rationale(ext, ctype, raw, overrides=cli_overrides)

    print(f"\n  ✅ SELECTED models:")
    for m, reason in selection['rationale'].items():
        print(f"     • {m:<22}  {reason[:90]}")
    if selection['excluded']:
        print(f"\n  ❌ EXCLUDED models:")
        for m, reason in selection['excluded'].items():
            print(f"     • {m:<22}  {reason[:90]}")
    if selection['warnings']:
        print(f"\n  ⚠  WARNINGS:")
        for w in selection['warnings']:
            print(f"     {w}")

    # Use decision-tree selection rather than static VALUATION_METHODS default
    methods = selection['selected'] if selection['selected'] else VALUATION_METHODS.get(ctype, ['DCF'])

    # 4. Run valuation models
    print(f"\n{'─'*60}")
    print(f"{'Model':<26} {'Intrinsic Value':>15} {'Upside':>10} {'Verdict'}")
    print(f"{'─'*60}")
    results = run_all_models(ext, ctype, methods, overrides=cli_overrides)
    print(f"{'─'*60}")

    if not results:
        print("\n❌ No valuation results computed. Check data and try again.")
        sys.exit(1)

    # 5. Generate explanation
    expl = generate_explanation(
        raw['company_info'].get('name', ticker),
        ctype, results, raw['key_metrics'],
        nse_sector=raw['company_info'].get('sector'),
    )

    # 6. Print summary
    print(f"\n📋 SUMMARY")
    print(f"   Company   : {raw['company_info'].get('name', ticker)}")
    print(f"   Type      : {ctype}")
    print(f"   Price     : ₹{raw['key_metrics'].get('current_price', 0):,.0f}")
    print(f"   IV Range  : ₹{expl['iv_low']:,.0f} – ₹{expl['iv_high']:,.0f}")
    print(f"   Avg IV    : ₹{expl['iv_avg']:,.0f}  ({expl['upside']:+.1f}%)")
    print(f"\n   ▶  VERDICT: {expl['overall']}")

    # 7. Generate Excel
    generate_excel(raw, ctype, results, expl, ext, methods, output, overrides=cli_overrides)

    print(f"\n🎉 Done! Open: {output}\n")


if __name__ == '__main__':
    main()
