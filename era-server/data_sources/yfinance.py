"""
Yahoo Finance data source — Indian market indices and stock price data.
Used for broad market context (Nifty 50, Bank Nifty, Sensex) and
current price / day change for detected ticker.
"""

import yfinance as yf
from typing import Optional


INDICES = {
    "Nifty 50":   "^NSEI",
    "Bank Nifty": "^NSEBANK",
    "Sensex":     "^BSESN",
}


def get_market_indices() -> dict:
    """
    Fetches current day change % for Nifty 50, Bank Nifty, Sensex.
    Returns dict like: {"Nifty 50": +0.42, "Bank Nifty": -0.18, "Sensex": +0.38}
    """
    result = {}
    for name, symbol in INDICES.items():
        try:
            ticker = yf.Ticker(symbol)
            info = ticker.fast_info
            prev_close = info.previous_close
            current = info.last_price
            if prev_close and current:
                change_pct = round((current - prev_close) / prev_close * 100, 2)
                result[name] = {
                    "price": round(current, 2),
                    "change_pct": change_pct,
                }
        except Exception as e:
            print(f"[YFinance] index fetch error for {name}: {e}")
            result[name] = None
    return result


def get_stock_quote(ticker_symbol: str) -> dict:
    """
    Fetches current price, day change %, and previous close for a stock.
    Tries NSE first (.NS suffix), falls back to BSE (.BO).
    """
    for suffix in [".NS", ".BO", ""]:
        symbol = ticker_symbol + suffix
        try:
            ticker = yf.Ticker(symbol)
            info = ticker.fast_info
            prev_close = info.previous_close
            current = info.last_price
            if prev_close and current:
                change_pct = round((current - prev_close) / prev_close * 100, 2)
                return {
                    "symbol": symbol,
                    "price": round(current, 2),
                    "prev_close": round(prev_close, 2),
                    "change_pct": change_pct,
                }
        except Exception:
            continue
    return {}
