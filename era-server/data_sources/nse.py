"""
NSE India data source — company profile and key financials.
Uses NSE India's public API (no API key required).
Provides company name, sector, PE, 52-week high/low for Indian stocks.
"""

import requests
from typing import Optional

NSE_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nseindia.com/",
}

NSE_BASE = "https://www.nseindia.com"


def _get_session() -> requests.Session:
    """
    NSE requires a session cookie from the homepage before API calls work.
    """
    session = requests.Session()
    try:
        session.get(NSE_BASE, headers=NSE_HEADERS, timeout=8)
    except Exception:
        pass
    return session


def get_company_profile(ticker: str) -> dict:
    """
    Returns company name, sector, and basic info from NSE India.
    Falls back to empty dict if ticker not found or request fails.
    """
    session = _get_session()
    try:
        url = f"{NSE_BASE}/api/quote-equity?symbol={ticker.upper()}"
        resp = session.get(url, headers=NSE_HEADERS, timeout=8)
        if resp.status_code != 200:
            return {}
        data = resp.json()
        info = data.get("info", {})
        metadata = data.get("metadata", {})
        return {
            "name": info.get("companyName", ""),
            "sector": info.get("industry", ""),
            "isin": info.get("isin", ""),
            "listing_date": metadata.get("listingDate", ""),
            "exchange": "NSE",
            "currency": "INR",
        }
    except Exception as e:
        print(f"[NSE] company_profile error for {ticker}: {e}")
        return {}


def get_basic_financials(ticker: str) -> dict:
    """
    Returns PE, 52-week high/low, market cap from NSE India quote data.
    Falls back to empty dict if unavailable.
    """
    session = _get_session()
    try:
        url = f"{NSE_BASE}/api/quote-equity?symbol={ticker.upper()}"
        resp = session.get(url, headers=NSE_HEADERS, timeout=8)
        if resp.status_code != 200:
            return {}
        data = resp.json()
        pd = data.get("priceInfo", {})
        wk = pd.get("weekHighLow", {})
        metadata = data.get("metadata", {})
        return {
            "pe_ttm": metadata.get("pdSymbolPe") or None,
            "week52_high": wk.get("max") or None,
            "week52_low": wk.get("min") or None,
            "pb": None,
            "beta": None,
            "eps_ttm": None,
        }
    except Exception as e:
        print(f"[NSE] basic_financials error for {ticker}: {e}")
        return {}
