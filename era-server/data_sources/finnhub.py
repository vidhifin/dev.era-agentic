"""
Finnhub data source — company profile and basic financials.
Used to enrich ticker cards with sector, market cap, PE ratio, 52-week range.
Free tier: 60 calls/minute. Sufficient for ERA usage.
"""

import os
import finnhub
from typing import Optional

_client: Optional[finnhub.Client] = None


def _get_client() -> Optional[finnhub.Client]:
    global _client
    if _client is None:
        api_key = os.getenv("FINNHUB_API_KEY")
        if not api_key:
            return None
        _client = finnhub.Client(api_key=api_key)
    return _client


def _resolve_symbol(ticker: str) -> list[str]:
    """
    Returns a list of symbol formats to try for a given ticker.
    Indian stocks need NSE: or BSE: prefix for Finnhub.
    """
    ticker = ticker.upper()
    return [f"NSE:{ticker}", f"BSE:{ticker}", ticker]


def get_company_profile(ticker: str) -> dict:
    """
    Returns basic company profile: name, sector, market cap, exchange.
    Tries NSE: and BSE: prefixes for Indian stocks.
    Falls back to empty dict if Finnhub key not set or ticker not found.
    """
    client = _get_client()
    if not client:
        return {}
    for symbol in _resolve_symbol(ticker):
        try:
            profile = client.company_profile2(symbol=symbol)
            if profile and profile.get("name"):
                return {
                    "name": profile.get("name", ""),
                    "sector": profile.get("finnhubIndustry", ""),
                    "market_cap": profile.get("marketCapitalization", None),
                    "currency": profile.get("currency", ""),
                    "exchange": profile.get("exchange", ""),
                    "ipo": profile.get("ipo", ""),
                }
        except Exception as e:
            print(f"[Finnhub] company_profile error for {symbol}: {e}")
    return {}


def get_basic_financials(ticker: str) -> dict:
    """
    Returns key financial metrics: PE, 52-week high/low, beta, EPS.
    Tries NSE: and BSE: prefixes for Indian stocks.
    Falls back to empty dict if unavailable.
    """
    client = _get_client()
    if not client:
        return {}
    for symbol in _resolve_symbol(ticker):
        try:
            data = client.company_basic_financials(symbol, "all")
            metrics = data.get("metric", {})
            if metrics:
                return {
                    "pe_ttm": metrics.get("peNormalizedAnnual"),
                    "pb": metrics.get("pbAnnual"),
                    "week52_high": metrics.get("52WeekHigh"),
                    "week52_low": metrics.get("52WeekLow"),
                    "beta": metrics.get("beta"),
                    "eps_ttm": metrics.get("epsNormalizedAnnual"),
                    "roe": metrics.get("roeTTM"),
                    "revenue_growth": metrics.get("revenueGrowthTTMYoy"),
                }
        except Exception as e:
            print(f"[Finnhub] basic_financials error for {symbol}: {e}")
    return {}
