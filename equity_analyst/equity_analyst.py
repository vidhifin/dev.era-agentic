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
INDIA_MARKET_PREMIUM   = 0.055   # Equity Risk Premium for India (2026 calibrated)
INDIA_TERMINAL_GROWTH  = 0.050   # Long-term nominal GDP growth
INDIA_CORPORATE_TAX    = 0.250   # Effective corporate tax rate

# ── Sector-level default betas (where beta = 1.0 is market-average) ──────────
SECTOR_BETAS: Dict[str, float] = {
    'Manufacturing':     0.80,   # broad; overridden by subsector below
    'Banks':             0.90,
    'SaaS':              1.10,
    'Real Estate':       0.85,
    'Commodities':       1.20,
    'Infrastructure':    0.70,
    'Startups':          1.40,
    'Holding Companies': 0.75,
}

# ── Sub-sector keyword overrides (checked FIRST, before sector-level beta) ────
# Based on published 5-year equity betas for Indian listed companies (2024–2026)
SUBSECTOR_BETA_KEYWORDS: List[tuple] = [
    # keyword (lowercase)        beta
    ('tobacco',                  0.70),
    ('cigarette',                0.70),
    ('fmcg',                     0.70),
    ('consumer goods',           0.75),
    ('household products',       0.75),
    ('personal care',            0.75),
    ('paint',                    0.75),
    ('pharma',                   0.75),
    ('healthcare',               0.80),
    ('cement',                   1.00),
    ('steel',                    1.30),
    ('aluminium',                1.25),
    ('metals',                   1.25),
    ('mining',                   1.35),
    ('coal',                     1.40),
    ('crude oil',                1.20),
    ('petroleum',                1.20),
    ('refinery',                 1.15),
    ('automobile',               1.05),
    ('auto component',           1.10),
    ('it services',              1.00),
    ('software',                 1.05),
    ('telecom',                  0.80),
    ('power generation',         0.65),
    ('electricity',              0.65),
    ('nbfc',                     1.00),
]

SECTOR_BENCHMARKS = {
    'Manufacturing':     {'pe': 22.0, 'ev_ebitda': 12.0, 'pb': 3.0, 'ev_rev': 2.5},
    'Banks':             {'pe': 15.0, 'ev_ebitda': 10.0, 'pb': 2.0, 'ev_rev': 4.0},
    'SaaS':              {'pe': 30.0, 'ev_ebitda': 20.0, 'pb': 5.0, 'ev_rev': 5.0},
    'Real Estate':       {'pe': 20.0, 'ev_ebitda': 15.0, 'pb': 2.5, 'ev_rev': 3.0},
    'Commodities':       {'pe': 10.0, 'ev_ebitda':  7.0, 'pb': 1.5, 'ev_rev': 1.5},
    'Infrastructure':    {'pe': 18.0, 'ev_ebitda': 10.0, 'pb': 2.5, 'ev_rev': 3.0},
    'Startups':          {'pe': 50.0, 'ev_ebitda': 30.0, 'pb': 8.0, 'ev_rev': 8.0},
    'Holding Companies': {'pe': 18.0, 'ev_ebitda': 12.0, 'pb': 1.5, 'ev_rev': 2.0},
}

SECTOR_KEYWORDS = {
    # Checked in order — first match wins
    'Banks':             ['bank', 'banking', 'nbfc', 'financial services',
                          'microfinance', 'housing finance'],
    'Real Estate':       ['realty', 'real estate', 'construction developer',
                          'housing developer', 'property developer'],
    'Commodities':       ['steel', 'metals & mining', 'mining', 'aluminium', 'copper',
                          'zinc', 'coal', 'crude oil', 'petroleum refinery',
                          'cement', 'fertiliser', 'fertilizer'],
    'Infrastructure':    ['power generation', 'electricity utility', 'energy utility',
                          'road developer', 'port operator', 'airport operator',
                          'telecom', 'transmission'],
    'Holding Companies': ['holding company', 'investment holding', 'diversified',
                          'conglomerate'],
    'SaaS':              ['information technology', 'it services', 'software services',
                          'computer software', 'saas', 'edtech', 'fintech', 'e-commerce'],
    'Manufacturing':     ['automobile', 'auto component', 'pharma', 'chemical',
                          'fmcg', 'consumer goods', 'textile', 'food processing',
                          'paint', 'plastic', 'rubber', 'glass', 'ceramics',
                          'engineering', 'capital goods', 'machinery', 'defence',
                          'tobacco', 'healthcare'],
}

VALUATION_METHODS = {
    'Manufacturing':     ['DCF', 'EV/EBITDA', 'P/E Multiple'],
    'Banks':             ['P/B + Excess Return', 'DDM', 'Bank FCFE DCF'],
    'SaaS':              ['DCF', 'EV/Revenue', 'EV/EBITDA', 'P/E Multiple'],
    'Real Estate':       ['NAV', 'EV/EBITDA'],
    'Commodities':       ['EV/EBITDA', 'P/E Multiple'],
    'Infrastructure':    ['DCF', 'EV/EBITDA'],
    'Startups':          ['VC Method', 'EV/Revenue'],
    'Holding Companies': ['SOTP', 'P/B + Excess Return'],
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
    # Prioritise the sector field (more reliable than free text)
    sector = company_info.get('sector', '').lower()
    name   = company_info.get('name',   '').lower()
    about  = company_info.get('about',  '').lower()[:300]

    # First try sector field alone (exact/partial)
    for company_type, keywords in SECTOR_KEYWORDS.items():
        for kw in keywords:
            if kw in sector:
                return company_type

    # Then try name + about combined
    text = f"{name} {about}"
    for company_type, keywords in SECTOR_KEYWORDS.items():
        for kw in keywords:
            if kw in text:
                return company_type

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

    def book_value_total_cr(self) -> float:
        sc = self.latest('balance_sheet', 'Share Capital') or 0
        rs = self.latest('balance_sheet', 'Reserves') or 0
        return sc + rs

    def shares_cr(self) -> float:
        sc = self.latest('balance_sheet', 'Share Capital')
        fv = self.km.get('face_value', 10) or 10
        if sc and fv:
            computed = sc / fv   # (sc × 1e7) / fv / 1e7 simplifies to sc / fv
            # Sanity check: no Indian listed company has more than 5,000 Cr shares
            # (50 billion shares). Values above this indicate corrupted DB data
            # (e.g. HDFCBANK post-merger where Screener stores wrong value in Share Capital).
            if 1 <= computed <= 5000:
                return computed
            print(f"[shares_cr] Ignoring Share Capital derived value {computed:.0f} Cr "
                  f"(unrealistic — likely DB data error). Falling back to market cap method.")
        mkt = self.km.get('market_cap_cr')
        px  = self.km.get('current_price')
        if mkt and px:
            return mkt / px   # market_cap_cr ÷ price = shares in Crores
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

    def infer_beta(self, ctype: str = None) -> float:
        """
        Look up equity beta for this company.

        Priority:
        1. MoneyControl live beta (1-year, market-observed) — most accurate
        2. Sub-sector keyword match against company sector + industry text
           (uses SUBSECTOR_BETA_KEYWORDS — covers tobacco 0.70, FMCG 0.70, etc.)
        3. Broad company-type default from SECTOR_BETAS
        4. Fallback: 1.0 (market-average beta)

        Returns the beta as a float, e.g. 0.88 for HDFCBANK from MC live.
        """
        symbol = self.km.get('symbol') or self.km.get('ticker', '')

        # ── 1. MoneyControl live beta (preferred) ─────────────────────────
        if symbol:
            mc_beta = fetch_beta_moneycontrol(symbol)
            if mc_beta is not None:
                return mc_beta
            print(f"[Beta] MC lookup failed for {symbol} — falling back to sector table")

        # ── 2. Sub-sector keyword table ───────────────────────────────────
        sector_text = (
            self.km.get('sector',   '') + ' ' +
            self.km.get('industry', '')
        ).lower()
        for kw, b in SUBSECTOR_BETA_KEYWORDS:
            if kw in sector_text:
                print(f"[Beta] Sector keyword match '{kw}' → β={b:.2f}")
                return b

        # ── 3. Broad sector default ───────────────────────────────────────
        if ctype and ctype in SECTOR_BETAS:
            b = SECTOR_BETAS[ctype]
            print(f"[Beta] Sector default '{ctype}' → β={b:.2f}")
            return b

        # ── 4. Market average ─────────────────────────────────────────────
        print(f"[Beta] No match — using market average β=1.0")
        return 1.0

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
        kd_pre = (interest / d) if d > 0 else 0.08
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
        Compute the long-run sustainable dividend growth rate for DDM.

        For BANKS / NBFCs — use the Gordon sustainable growth formula:
            g = ROE × Retention Ratio  =  ROE × (1 − Payout%)

          Rationale: banks cannot grow dividends faster than they grow earnings,
          and earnings growth is bounded by ROE × the fraction of profit retained.
          This is immune to Covid-rebound base distortions and merger share-count
          restatements that plague historical DPS CAGR for HDFCBANK etc.

        For NON-BANKS — use historical DPS CAGR from actual declared dividends
          (corporate_actions, populated by --dividends), capped at 20%.
          Fallback to EPS × payout% derived series if history unavailable.

        Floor: 3%  (India long-run nominal growth floor)
        Ceiling: min(Ke − 0.5%, 20%)  so DDM denominator never collapses
        """
        ke    = INDIA_RISK_FREE_RATE + INDIA_MARKET_PREMIUM
        FLOOR = 0.03
        CAP   = min(ke - 0.005, 0.20)   # must stay below Ke for GGM to be valid

        # ── Banks / NBFCs: fundamental sustainable growth ─────────────────
        # GGM requires a *perpetual* g — no bank grows at ROE×retention forever.
        # We use INDIA_TERMINAL_GROWTH (long-run nominal GDP) as the perpetual cap,
        # and ROE × retention as the near-term growth indicator (shown in trace).
        if self._is_bank_or_nbfc():
            roe = (self.km.get('roe') or 0) / 100
            if roe > 0:
                payout = self.latest('profit_loss', 'Dividend Payout %') or 0
                if not payout:
                    payout = self.latest('ratios', 'Dividend Payout %') or 0
                payout = max(0.0, min(payout, 100.0))
                retention     = 1.0 - payout / 100.0
                g_near_term   = roe * retention          # near-term capacity
                g_terminal    = INDIA_TERMINAL_GROWTH    # perpetual ceiling = long-run nominal GDP
                g = max(FLOOR, min(g_terminal, CAP))     # GGM uses terminal rate
                print(f"[DDM] Bank: near-term g = ROE({roe*100:.1f}%) × Retention({retention*100:.1f}%) "
                      f"= {g_near_term*100:.1f}%  |  GGM perpetual g = {g*100:.1f}% "
                      f"(capped at India long-run GDP {INDIA_TERMINAL_GROWTH*100:.1f}%)")
                return g

        # ── Non-banks: historical DPS CAGR from actual declared dividends ─
        hist = self._actual_dps_history()
        if len(hist) >= 3:
            sorted_fys = sorted(hist.keys())
            dps_vals   = [hist[fy] for fy in sorted_fys[-6:]]
            g_hist = self.cagr(dps_vals)
            if g_hist is not None:
                g = max(FLOOR, min(g_hist, CAP))
                if g_hist > CAP:
                    print(f"[DDM] Actual DPS CAGR {g_hist*100:.1f}% capped to {g*100:.1f}%")
                else:
                    print(f"[DDM] g from actual DPS CAGR: {g*100:.1f}%")
                return g

        # ── Fallback: EPS × payout% derived series ────────────────────────
        eps_s = self.last_n('profit_loss', 'EPS in Rs', 6)
        pay_s = self.last_n('profit_loss', 'Dividend Payout %', 6)
        if not pay_s:
            pay_s = self.last_n('ratios', 'Dividend Payout %', 6)
        ml  = min(len(eps_s), len(pay_s))
        dps = [eps_s[i] * pay_s[i] / 100 for i in range(ml) if eps_s[i] and pay_s[i]]
        g_hist = self.cagr(dps)
        if g_hist is not None:
            g = max(FLOOR, min(g_hist, CAP))
            print(f"[DDM] g from EPS×payout% CAGR (fallback): {g*100:.1f}%")
            return g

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
        if len(fcf_h) >= 3:
            # Use MEDIAN (not mean) so that one exceptional year
            # (e.g. demerger proceeds inflating a single year's FCF) is
            # excluded automatically.  Median of 5 values discards the
            # outlier; median of 3 values still gives a robust central estimate.
            base = _stats.median(fcf_h)
            fcf_method = f"Median of {len(fcf_h)} years"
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

        if guided_growth is not None:
            h_grow = guided_growth
            print(f"[DCF] Revenue growth from guidance: {h_grow*100:.1f}% (overrides historical CAGR)")
        else:
            hist_cagr = ext.cagr(rev_h) or 0.10
            h_grow    = self.o.get('high_growth', hist_cagr * 0.80)
            h_grow    = max(min(h_grow, 0.20), 0.03)   # cap 20%, floor 3%
            print(f"[DCF] Revenue growth from historical CAGR: {h_grow*100:.1f}%"
                  f" (no guidance found for {symbol or 'unknown'})")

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
        tv   = proj_fcf[-1] * (1 + tg) / (wacc - tg)
        pv_f = [f / (1 + wacc) ** (i + 1) for i, f in enumerate(proj_fcf)]
        pv_t = tv / (1 + wacc) ** yrs

        # ── WACC decomposition (for dashboard full-trace view) ──────────────
        _ke       = INDIA_RISK_FREE_RATE + beta * INDIA_MARKET_PREMIUM
        _interest = ext.latest('profit_loss', 'Interest') or 0
        _d_cr     = ext.debt()
        _cash_cr  = ext.cash()
        _kd_pre   = (_interest / _d_cr) if _d_cr > 0 else 0.08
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
            '_h_grow':      h_grow,
            '_rev_cagr':    _rev_cagr,
            '_pv_fcf_sum':  _pv_fcf_sum,
            '_tv':          tv,
            '_pv_t':        pv_t,
            '_ev':          ev,
            '_eq_cr':       eq_cr,
            '_sh':          sh,
        }
        return ValuationResult('DCF', iv_ps, px, details)


class EVEBITDAModel:
    def __init__(self, ext: FinancialDataExtractor, ctype: str, overrides: Dict = None):
        self.ext, self.ctype, self.o = ext, ctype, overrides or {}

    def run(self) -> ValuationResult:
        ext     = self.ext
        ebitda  = ext.ebitda()
        debt    = ext.debt()
        cash    = ext.cash()
        sh      = ext.shares_cr()
        mult    = self.o.get('ev_ebitda', SECTOR_BENCHMARKS[self.ctype]['ev_ebitda'])
        mkt     = ext.km.get('market_cap_cr', 0)
        cur_ev  = mkt + debt - cash
        cur_m   = cur_ev / ebitda if ebitda else 0
        tgt_ev  = ebitda * mult
        eq_cr   = tgt_ev - debt + cash
        iv_ps   = eq_cr / sh if sh else 0
        px      = ext.km.get('current_price', 0)
        details = {
            'EBITDA (₹ Cr)':          f"₹{ebitda:,.0f}",
            'Target EV/EBITDA (x)':   f"{mult:.1f}x",
            'Current EV/EBITDA (x)':  f"{cur_m:.1f}x",
            'Target EV (₹ Cr)':       f"₹{tgt_ev:,.0f}",
            'Less: Debt (₹ Cr)':      f"₹{debt:,.0f}",
            'Add: Cash (₹ Cr)':       f"₹{cash:,.0f}",
            'Equity Value (₹ Cr)':    f"₹{eq_cr:,.0f}",
            'Intrinsic Value/Share':   f"₹{iv_ps:,.0f}",
            '_ebitda':   ebitda,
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
        return ValuationResult('EV/EBITDA', iv_ps, px, details)


class PEModel:
    def __init__(self, ext: FinancialDataExtractor, ctype: str, overrides: Dict = None):
        self.ext, self.ctype, self.o = ext, ctype, overrides or {}

    def run(self) -> ValuationResult:
        ext   = self.ext
        # Use normalized EPS (3-year average) to exclude exceptional one-time items
        # such as demerger gains that inflate/depress the TTM EPS.
        eps   = ext.eps_for_pe()
        mult  = self.o.get('pe', SECTOR_BENCHMARKS[self.ctype]['pe'])
        iv_ps = eps * mult
        px    = ext.km.get('current_price', 0)
        cur_pe = ext.km.get('pe_ratio', 0)
        sh     = ext.shares_cr()
        details = {
            'EPS (₹) — normalized':  f"₹{eps:.2f}",
            'Target P/E (x)':        f"{mult:.1f}x",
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


class PBExcessReturnModel:
    def __init__(self, ext: FinancialDataExtractor, overrides: Dict = None):
        self.ext, self.o = ext, overrides or {}

    def run(self) -> ValuationResult:
        ext  = self.ext
        bvps = ext.km.get('book_value', 0)
        roe  = (ext.km.get('roe') or 0) / 100
        ke   = INDIA_RISK_FREE_RATE + INDIA_MARKET_PREMIUM
        g    = self.o.get('growth', 0.10)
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
            'Sustainable Growth (%)': f"{g*100:.1f}%",
            'Justified P/B (x)':      f"{jPB:.2f}x",
            'Current P/B (x)':        f"{cur_pb:.2f}x",
            'Intrinsic Value/Share':   f"₹{iv_ps:,.0f}",
            '_rf':    INDIA_RISK_FREE_RATE,
            '_erp':   INDIA_MARKET_PREMIUM,
            '_beta':  1.0,
            '_ke':    ke,
            '_roe':   roe,
            '_g':     g,
            '_jpb':   jPB,
            '_bvps':  bvps,
            '_cur_pb':cur_pb,
            '_iv':    iv_ps,
        }
        return ValuationResult('P/B + Excess Return', iv_ps, px, details)


class DDMModel:
    def __init__(self, ext: FinancialDataExtractor, overrides: Dict = None):
        self.ext, self.o = ext, overrides or {}

    def run(self) -> ValuationResult:
        ext  = self.ext
        dps  = ext.dividend_per_share()
        ke   = INDIA_RISK_FREE_RATE + INDIA_MARKET_PREMIUM
        px   = ext.km.get('current_price', 0)

        if dps <= 0:
            reason = ('No dividend data available — corporate_actions empty and '
                      'dividend yield not in key metrics. '
                      'Run: python3 india_market.py --dividends  to populate. '
                      'Use P/B + Excess Return as the primary bank valuation.')
            print(f"[DDM] Skipped: {reason}")
            return ValuationResult('DDM', 0, px,
                {'Note': f'DDM not run — {reason}',
                 '_skipped': True, '_skip_reasons': [reason]})

        g = self.o.get('div_growth', ext.dividend_growth())

        # Determine g derivation label for the trace
        is_bank = ext._is_bank_or_nbfc()
        roe     = (ext.km.get('roe') or 0)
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

        # DPS source label
        hist = ext._actual_dps_history()
        if hist:
            latest_fy = max(hist.keys())
            dps_source = f"Actual declared — FY{latest_fy} (corporate_actions / yfinance)"
        else:
            dps_source = "Estimated (dividend yield × price or EPS × payout%)"

        if ke <= g:
            reason = (f'Ke ({ke*100:.1f}%) ≤ g ({g*100:.1f}%) even after sustainable-growth '
                      f'formula — DDM denominator collapses. Check ROE and payout inputs.')
            print(f"[DDM] Skipped: {reason}")
            return ValuationResult('DDM', 0, px,
                {'Note': f'DDM not run — {reason}',
                 '_skipped': True, '_skip_reasons': [reason]})

        d1    = dps * (1 + g)
        iv_ps = d1 / (ke - g)
        details = {
            'DPS Source':             dps_source,
            'DPS (₹)':               f"₹{dps:.2f}",
            'D1 – Expected DPS (₹)': f"₹{d1:.2f}",
            'Growth Rate (g) Method': g_method,
            'Dividend Growth (g)':    f"{g*100:.1f}%",
            'Cost of Equity (Ke)':    f"{ke*100:.1f}%",
            'Ke − g':                 f"{(ke-g)*100:.1f}%",
            'Intrinsic Value/Share':  f"₹{iv_ps:,.0f}",
            '_rf':    INDIA_RISK_FREE_RATE,
            '_erp':   INDIA_MARKET_PREMIUM,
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
        Terminal Value    = FCFE_n × (1 + g_stable) / (Ke − g_stable)
        IV per Share      = [PV of FCFEs + PV of TV] / Shares

    Conditions checked before running:
        ✅ Positive average Net Income (≥ 2 years)
        ✅ Positive Book Equity
        ✅ At least 3 years of profit_loss data
        ✅ Ke > g_stable  (otherwise TV is infinite — model collapses)
        ✅ Ke > g_explicit (same; caught per-year)
    """

    def __init__(self, ext: FinancialDataExtractor, overrides: Dict = None):
        self.ext = ext
        self.o   = overrides or {}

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

        ke = self.o.get('ke', INDIA_RISK_FREE_RATE + INDIA_MARKET_PREMIUM * SECTOR_BETAS.get('Banks', 0.90))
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
            # Primary: use retained earnings ratio from dividend payout
            err = max(0.20, min(1 - payout_pct / 100, 0.80))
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
        roe = (km.get('roe') or 0) / 100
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
        tv   = proj_fcfe[-1] * (1 + tg) / (ke - tg)
        pv_t = tv / (1 + ke) ** yrs

        equity_value_cr = sum(pv_f) + pv_t
        sh = ext.shares_cr()
        iv_ps = equity_value_cr / sh if sh else 0

        details = {
            'Equity Reinvestment Rate (ERR)': f"{err*100:.1f}%",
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
        mult  = self.o.get('ev_rev', SECTOR_BENCHMARKS[self.ctype]['ev_rev'])
        mkt   = ext.km.get('market_cap_cr', 0)
        cur_ev = mkt + debt - cash
        cur_m  = cur_ev / rev if rev else 0
        tgt_ev = rev * mult
        eq_cr  = tgt_ev - debt + cash
        iv_ps  = eq_cr / sh if sh else 0
        px     = ext.km.get('current_price', 0)
        details = {
            'Revenue (₹ Cr)':          f"₹{rev:,.0f}",
            'Target EV/Revenue (x)':   f"{mult:.1f}x",
            'Current EV/Revenue (x)':  f"{cur_m:.1f}x",
            'Target EV (₹ Cr)':        f"₹{tgt_ev:,.0f}",
            'Less: Debt (₹ Cr)':       f"₹{debt:,.0f}",
            'Add: Cash (₹ Cr)':        f"₹{cash:,.0f}",
            'Equity Value (₹ Cr)':     f"₹{eq_cr:,.0f}",
            'Intrinsic Value/Share':    f"₹{iv_ps:,.0f}",
            '_rev':      rev,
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


def run_all_models(ext: FinancialDataExtractor, ctype: str,
                   methods: List[str],
                   overrides: Dict = None) -> List[ValuationResult]:
    o = overrides or {}
    dispatch = {
        'DCF':               lambda: DCFModel(ext, overrides=o, ctype=ctype).run(),
        'EV/EBITDA':         lambda: EVEBITDAModel(ext, ctype, overrides=o).run(),
        'P/E Multiple':      lambda: PEModel(ext, ctype, overrides=o).run(),
        'P/B + Excess Return': lambda: PBExcessReturnModel(ext, overrides=o).run(),
        'DDM':               lambda: DDMModel(ext, overrides=o).run(),
        'Bank FCFE DCF':     lambda: BankFCFEModel(ext, overrides=o).run(),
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
}


def generate_explanation(cname: str, ctype: str, results: List[ValuationResult],
                          km: Dict) -> Dict:
    px  = km.get('current_price', 0)
    pe  = km.get('pe_ratio', 0)
    roe = km.get('roe', 0)
    roce = km.get('roce', 0)

    valid = [r for r in results if r.iv > 0 and r.verdict != 'Insufficient Data']
    ivs   = [r.iv for r in valid]
    vc    = {r.verdict: vc + 1 for r, vc in
             zip(valid, [results.count(r) for r in valid])}  # vote count
    votes = {}
    for r in valid:
        votes[r.verdict] = votes.get(r.verdict, 0) + 1

    overall = max(votes, key=votes.get) if votes else 'Insufficient Data'
    low_iv  = min(ivs) if ivs else px
    high_iv = max(ivs) if ivs else px
    avg_iv  = sum(ivs) / len(ivs) if ivs else px
    upside  = (avg_iv - px) / px * 100 if px else 0

    if overall == 'UNDERVALUED':
        headline = (f"🟢 UNDERVALUED — Our models suggest {cname} may be worth MORE than "
                    f"the current market price. This could be a buying opportunity.")
    elif overall == 'OVERVALUED':
        headline = (f"🔴 OVERVALUED — Our models suggest {cname} appears to be priced ABOVE "
                    f"its intrinsic worth. The market may be expecting too much growth.")
    else:
        headline = (f"🟡 FAIRLY PRICED — {cname} appears to be trading close to its fair "
                    f"value. You're paying a reasonable price for the business.")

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
    vc_cell.value     = f"VALUATION VERDICT:  {ovr}"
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
        vc2 = ws.cell(row=ri, column=6, value=r.verdict)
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
    vr.value     = (f"VERDICT: {result.verdict}   |   "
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

def build_pb_trace(wb, result: ValuationResult, ext: FinancialDataExtractor):
    ws = wb.create_sheet("P-B Excess Return — Trace")
    _sheet_title(ws, "P/B + EXCESS RETURN — FORMULA TRACE",
                 "Justified Price-to-Book | For Banks & NBFCs",
                 result)

    km = ext.km; R = 6; _blank(ws, R-1)
    _step_hdr(ws, R, "  STEP 1 — COST OF EQUITY", span=3); R += 1
    _inp(ws, R, 1, "Risk-Free Rate (10-yr G-Sec)", INDIA_RISK_FREE_RATE, "0.0%"); RF_R = R; R += 1
    _inp(ws, R, 1, "Equity Risk Premium (India)", INDIA_MARKET_PREMIUM, "0.0%"); ERP_R = R; R += 1
    _inp(ws, R, 1, "Beta", 1.0, "0.00"); BETA_R = R; R += 1
    _fml(ws, R, 1, "Cost of Equity (Ke)  [Rf + β × ERP]",
         f"=B{RF_R}+B{BETA_R}*B{ERP_R}", "0.0%",
         note="CAPM; for banks beta ≈ 1 is reasonable"); KE_R = R; R += 1

    R += 1
    _step_hdr(ws, R, "  STEP 2 — JUSTIFIED P/B RATIO", span=3); R += 1
    roe = (km.get('roe') or 0) / 100
    _inp(ws, R, 1, "Return on Equity (ROE)", roe, "0.0%",
         note="From Screener.in Key Metrics"); ROE_R = R; R += 1
    _inp(ws, R, 1, "Sustainable Growth Rate (g)", 0.10, "0.0%",
         note="Long-term EPS/book value growth expected"); G_R = R; R += 1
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

def build_ddm_trace(wb, result: ValuationResult, ext: FinancialDataExtractor):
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
    _fml(ws, R, 1, "Cost of Equity (Ke)", f"=B{RF_R}+B{ERP_R}", "0.0%"); KE_R = R; R += 1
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

def build_bank_fcfe_trace(wb, result: ValuationResult, ext: FinancialDataExtractor):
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
    beta_bank = SECTOR_BETAS.get('Banks', 0.90)
    roe       = (km.get('roe') or 0) / 100
    sh        = ext.shares_cr()
    px        = km.get('current_price', 0)

    # ── STEP 1 — COST OF EQUITY ──────────────────────────────────────────────
    _step_hdr(ws, R, "  STEP 1 — COST OF EQUITY (Ke)", span=3); R += 1
    _inp(ws, R, 1, "Risk-Free Rate (10-yr G-Sec)", INDIA_RISK_FREE_RATE, "0.0%",
         note="RBI 10-yr G-Sec yield"); RF_R = R; R += 1
    _inp(ws, R, 1, "Equity Risk Premium (India)",  INDIA_MARKET_PREMIUM,  "0.0%",
         note="Additional return equity investors require above risk-free rate"); ERP_R = R; R += 1
    _inp(ws, R, 1, "Beta (Banks sector)",          beta_bank, "0.00",
         note="Damodaran calibrated beta for Indian banking sector"); BETA_R = R; R += 1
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

    # Terminal Value = last year FCFE × (1+g_stable) / (Ke − g_stable)
    _fml(ws, R, 1,
         "Terminal Value (₹ Cr)  [FCFE_yr10 × (1+g) ÷ (Ke − g)]",
         f"=C{last_proj_row}*(1+B{TG_R})/(B{KE_R}-B{TG_R})", "#,##0",
         note="Gordon Growth terminal value — assumes bank grows at g_stable forever after year 10"); TV_R = R; R += 1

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
    _step_hdr(ws, R, "  STEP 1 — INPUTS", span=3); R += 1
    rev  = ext.revenue() or 0
    debt = ext.debt() or 0
    cash = ext.cash() or 0
    sh   = ext.shares_cr() or 100
    mkt  = km.get('market_cap_cr', 0) or 0
    bmark = SECTOR_BENCHMARKS.get(ctype, {}).get('ev_rev', 5.0)

    _inp(ws, R, 1, "Revenue (₹ Crores)", rev, "#,##0"); REV_R = R; R += 1
    _inp(ws, R, 1, "Total Debt (₹ Crores)", debt, "#,##0"); DR = R; R += 1
    _inp(ws, R, 1, "Cash (₹ Crores)", cash, "#,##0"); CR = R; R += 1
    _inp(ws, R, 1, "Market Cap (₹ Crores)", mkt, "#,##0"); MCR = R; R += 1

    R += 1; _step_hdr(ws, R, "  STEP 2 — CURRENT EV/REVENUE", span=3); R += 1
    _fml(ws, R, 1, "Current EV  [MktCap + Debt − Cash]",
         f"=B{MCR}+B{DR}-B{CR}", "#,##0"); CUR_EV_R = R; R += 1
    _fml(ws, R, 1, "Current EV/Revenue Multiple",
         f"=IF(B{REV_R}>0,B{CUR_EV_R}/B{REV_R},0)", "0.0x"); R += 1

    R += 1; _step_hdr(ws, R, "  STEP 3 — TARGET MULTIPLE & VALUATION", span=3); R += 1
    _inp(ws, R, 1, f"Target EV/Revenue Multiple ({ctype})", bmark, "0.0x",
         note="Sector median; update to current peer comps"); TMULT_R = R; R += 1
    _fml(ws, R, 1, "Target EV", f"=B{REV_R}*B{TMULT_R}", "#,##0",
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
        build_pb_trace(wb, result, ext)
    elif m == 'DDM':
        build_ddm_trace(wb, result, ext)
    elif m == 'Bank FCFE DCF':
        build_bank_fcfe_trace(wb, result, ext)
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
                            f"Upside: {pr['upside']:+.1f}%  |  Verdict: {pr['verdict']}"))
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
    Read sector_benchmarks table and merge into the module-level SECTOR_BENCHMARKS dict.
    Maps metric names → SECTOR_BENCHMARKS keys:
      roe_median         → 'roe'  (kept as ratio, × 100 for display)
      pat_margin_median  → 'pat_margin'
      fcf_to_pat_median  → 'fcf_to_pat'
    The pe/ev_ebitda/pb benchmarks stay as hardcoded defaults unless overridden.
    Returns a fresh dict (does not mutate the module global).
    """
    try:
        import duckdb as _duckdb
        con = _duckdb.connect(db_path, read_only=True)
        rows = con.execute(
            "SELECT sector, metric, value FROM sector_benchmarks"
        ).fetchall()
        con.close()
        if not rows:
            return {}
        result = {}
        for sector, metric, value in rows:
            if sector not in result:
                result[sector] = {}
            result[sector][metric] = value
        return result
    except Exception:
        return {}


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

    # 2. Classify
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

    # 4. Run valuation models
    methods = VALUATION_METHODS[ctype]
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
        ctype, results, raw['key_metrics']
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
