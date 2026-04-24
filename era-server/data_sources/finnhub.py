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


def get_company_profile(ticker: str) -> dict:
    """
    Returns basic company profile: name, sector, market cap, exchange.
    Falls back to empty dict if Finnhub key not set or ticker not found.
    """
    client = _get_client()
    if not client:
        return {}
    try:
        profile = client.company_profile2(symbol=ticker)
        if not profile:
            return {}
        return {
            "name": profile.get("name", ""),
            "sector": profile.get("finnhubIndustry", ""),
            "market_cap": profile.get("marketCapitalization", None),
            "currency": profile.get("currency", ""),
            "exchange": profile.get("exchange", ""),
            "ipo": profile.get("ipo", ""),
        }
    except Exception as e:
        print(f"[Finnhub] company_profile error for {ticker}: {e}")
        return {}


def get_basic_financials(ticker: str) -> dict:
    """
    Returns key financial metrics: PE, 52-week high/low, beta, EPS.
    Falls back to empty dict if unavailable.
    """
    client = _get_client()
    if not client:
        return {}
    try:
        data = client.company_basic_financials(ticker, "all")
        metrics = data.get("metric", {})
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
        print(f"[Finnhub] basic_financials error for {ticker}: {e}")
        return {}
