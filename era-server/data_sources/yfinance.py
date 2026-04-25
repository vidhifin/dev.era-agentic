"""
Yahoo Finance data source — Indian market indices and stock price data.

Strategy:
  - v7 batch API  → market state, company name, quick quote
  - v8 chart API  → daily OHLCV bars (last 5 sessions), used for
                    change_pct because v7 returns 0 on weekends/holidays
                    (Yahoo sets regularMarketPreviousClose = regularMarketPrice
                    when there is no live session, making the computed change 0)
"""

import requests
import datetime
from typing import Optional

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "application/json",
    "Referer": "https://finance.yahoo.com",
}

INDICES = {
    "Nifty 50":   "^NSEI",
    "Bank Nifty": "^NSEBANK",
    "Sensex":     "^BSESN",
}

YF_V7_URLS    = [
    "https://query1.finance.yahoo.com/v7/finance/quote",
    "https://query2.finance.yahoo.com/v7/finance/quote",
]
YF_CHART_BASES = [
    "https://query1.finance.yahoo.com",
    "https://query2.finance.yahoo.com",
]


# ── v7 batch quote (market state, meta) ───────────────────────────────────────

def _fetch_quotes(symbols: list[str]) -> dict:
    """
    Fetches quotes for a list of symbols using Yahoo Finance v7 batch API.
    Returns dict keyed by symbol with raw quote fields.
    """
    fields = (
        "regularMarketPrice,regularMarketChangePercent,"
        "regularMarketPreviousClose,regularMarketTime,"
        "marketState,shortName,longName"
    )
    params = {"symbols": ",".join(symbols), "fields": fields}
    for url in YF_V7_URLS:
        try:
            resp = requests.get(url, params=params, headers=HEADERS, timeout=8)
            if resp.status_code == 200:
                results = resp.json().get("quoteResponse", {}).get("result", [])
                return {r["symbol"]: r for r in results}
        except Exception as e:
            print(f"[YFinance] v7 error ({url}): {e}")
    return {}


# ── v8 chart API (reliable daily OHLCV, works on weekends) ────────────────────

def _fetch_chart(symbol: str) -> dict:
    """
    Fetches last 5 daily bars from Yahoo Finance v8 chart API.
    Returns {"price": float, "change_pct": float, "last_trade_date": str}
    or an empty dict on failure.

    This is the primary source for change_pct because v7's
    regularMarketChangePercent is 0 on weekends — Yahoo sets prev_close = last
    close when no session is running, so the computed delta is always 0.
    The chart API gives actual OHLCV bars; comparing the last two gives us
    the true previous-session move (e.g. Friday's -1.14%).
    """
    params = {"interval": "1d", "range": "5d"}
    for base in YF_CHART_BASES:
        try:
            resp = requests.get(
                f"{base}/v8/finance/chart/{symbol}",
                params=params,
                headers=HEADERS,
                timeout=8,
            )
            if resp.status_code != 200:
                continue
            data   = resp.json()
            result = (data.get("chart") or {}).get("result") or []
            if not result:
                continue
            quotes = (result[0].get("indicators") or {}).get("quote", [{}])
            timestamps = result[0].get("timestamp") or []
            closes = [c for c in (quotes[0].get("close") or []) if c is not None]
            if len(closes) >= 2:
                prev      = closes[-2]
                last      = closes[-1]
                change_pct = round((last - prev) / prev * 100, 2) if prev else 0.0
                # Human-readable date of the last bar
                trade_date = ""
                if timestamps:
                    try:
                        ts = timestamps[len(closes) - 1]
                        trade_date = datetime.datetime.fromtimestamp(int(ts)).strftime("%a %d %b")
                    except Exception:
                        pass
                return {
                    "price":           round(last, 2),
                    "change_pct":      change_pct,
                    "last_trade_date": trade_date,
                }
            elif len(closes) == 1:
                return {"price": round(closes[0], 2), "change_pct": 0.0, "last_trade_date": ""}
        except Exception as e:
            print(f"[YFinance] chart error ({base}, {symbol}): {e}")
    return {}


# ── Market state helpers ───────────────────────────────────────────────────────

def _market_closed(q: dict) -> bool:
    """Returns True if the market is not in a live REGULAR session."""
    return (q.get("marketState") or "").upper() not in ("REGULAR",)


def _last_trade_date(q: dict) -> str:
    """Converts regularMarketTime Unix timestamp → 'Fri 25 Apr'."""
    ts = q.get("regularMarketTime")
    if not ts:
        return ""
    try:
        return datetime.datetime.fromtimestamp(int(ts)).strftime("%a %d %b")
    except Exception:
        return ""


# ── Public API ────────────────────────────────────────────────────────────────

def get_market_indices() -> dict:
    """
    Returns change % for Nifty 50, Bank Nifty, Sensex.
    change_pct comes from the v8 chart API (last 2 bars) so weekends/holidays
    show the actual previous-session move, not 0.
    """
    symbols = list(INDICES.values())
    quotes  = _fetch_quotes(symbols)   # for market state

    result = {}
    for name, symbol in INDICES.items():
        q     = quotes.get(symbol) or {}
        chart = _fetch_chart(symbol)

        price      = chart.get("price") or round(q.get("regularMarketPrice", 0), 2)
        change_pct = chart.get("change_pct", 0.0)
        trade_date = chart.get("last_trade_date") or _last_trade_date(q)

        if price:
            result[name] = {
                "price":           price,
                "change_pct":      change_pct,
                "market_closed":   _market_closed(q) if q else True,
                "last_trade_date": trade_date,
            }
        else:
            result[name] = None
    return result


def get_stock_quote(ticker_symbol: str) -> dict:
    """
    Fetches price and last-session change % for a stock (NSE then BSE).
    Primary source: v8 chart API (reliable on weekends).
    Fallback: v7 quote API.
    """
    for suffix in [".NS", ".BO"]:
        symbol = ticker_symbol + suffix

        # Try chart API first — most reliable for change_pct
        chart = _fetch_chart(symbol)
        if chart.get("price"):
            # Get market state from v7 (chart API doesn't expose it)
            q          = (_fetch_quotes([symbol]).get(symbol)) or {}
            return {
                "symbol":          symbol,
                "price":           chart["price"],
                "prev_close":      round(q.get("regularMarketPreviousClose", 0), 2),
                "change_pct":      chart["change_pct"],
                "market_closed":   _market_closed(q) if q else True,
                "last_trade_date": chart.get("last_trade_date") or _last_trade_date(q),
            }

        # Fallback: v7 only
        q = _fetch_quotes([symbol]).get(symbol)
        if q and q.get("regularMarketPrice"):
            raw_chg = q.get("regularMarketChangePercent", 0) or 0
            return {
                "symbol":          symbol,
                "price":           round(q["regularMarketPrice"], 2),
                "prev_close":      round(q.get("regularMarketPreviousClose", 0), 2),
                "change_pct":      round(raw_chg, 2),
                "market_closed":   _market_closed(q),
                "last_trade_date": _last_trade_date(q),
            }

    print(f"[YFinance] Could not fetch quote for {ticker_symbol}")
    return {}
