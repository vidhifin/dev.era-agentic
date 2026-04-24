"""
Yahoo Finance data source — Indian market indices and stock price data.
Uses Yahoo Finance v7 batch API directly (no yfinance library) to avoid
rate-limiting and crumb issues that affect the yfinance package.
"""

import requests
from typing import Optional

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "application/json",
    "Referer": "https://finance.yahoo.com",
}

INDICES = {
    "Nifty 50":   "^NSEI",
    "Bank Nifty": "^NSEBANK",
    "Sensex":     "^BSESN",
}

YF_V7_URL = "https://query1.finance.yahoo.com/v7/finance/quote"
YF_V7_URL_FALLBACK = "https://query2.finance.yahoo.com/v7/finance/quote"


def _fetch_quotes(symbols: list[str]) -> dict:
    """
    Fetches quotes for a list of symbols using Yahoo Finance v7 batch API.
    Returns dict keyed by symbol with quote data.
    """
    params = {"symbols": ",".join(symbols), "fields": "regularMarketPrice,regularMarketChangePercent,regularMarketPreviousClose"}
    for url in [YF_V7_URL, YF_V7_URL_FALLBACK]:
        try:
            resp = requests.get(url, params=params, headers=HEADERS, timeout=8)
            if resp.status_code == 200:
                data = resp.json()
                results = data.get("quoteResponse", {}).get("result", [])
                return {r["symbol"]: r for r in results}
        except Exception as e:
            print(f"[YFinance] v7 fetch error ({url}): {e}")
    return {}


def get_market_indices() -> dict:
    """
    Fetches current day change % for Nifty 50, Bank Nifty, Sensex.
    Returns dict like: {"Nifty 50": {"price": 22400, "change_pct": +0.42}, ...}
    """
    symbols = list(INDICES.values())
    quotes = _fetch_quotes(symbols)

    result = {}
    for name, symbol in INDICES.items():
        q = quotes.get(symbol)
        if q:
            result[name] = {
                "price": round(q.get("regularMarketPrice", 0), 2),
                "change_pct": round(q.get("regularMarketChangePercent", 0), 2),
            }
        else:
            result[name] = None
    return result


def get_stock_quote(ticker_symbol: str) -> dict:
    """
    Fetches current price and day change % for a stock.
    Tries NSE (.NS) and BSE (.BO) suffixes.
    """
    for suffix in [".NS", ".BO"]:
        symbol = ticker_symbol + suffix
        quotes = _fetch_quotes([symbol])
        q = quotes.get(symbol)
        if q and q.get("regularMarketPrice"):
            return {
                "symbol": symbol,
                "price": round(q.get("regularMarketPrice", 0), 2),
                "prev_close": round(q.get("regularMarketPreviousClose", 0), 2),
                "change_pct": round(q.get("regularMarketChangePercent", 0), 2),
            }
    return {}
