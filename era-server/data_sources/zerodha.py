"""
Zerodha data source — fetches live portfolio holdings from Kite Connect.
ERA server acts as a local proxy; holdings are fetched fresh each call.
"""

import os
import requests
from typing import Optional


KITE_BASE = "https://api.kite.trade"


def get_holdings(access_token: Optional[str] = None) -> list:
    """
    Fetches holdings from Zerodha Kite API.
    access_token can be passed explicitly or read from KITE_ACCESS_TOKEN env var.
    Returns list of holding dicts, or empty list on failure.
    """
    token   = access_token or os.getenv("KITE_ACCESS_TOKEN") or os.getenv("ZERODHA_ACCESS_TOKEN")
    api_key = os.getenv("KITE_API_KEY") or os.getenv("ZERODHA_API_KEY")

    if not token or not api_key:
        print("[Zerodha] Missing ZERODHA_ACCESS_TOKEN or ZERODHA_API_KEY")
        return []

    try:
        resp = requests.get(
            f"{KITE_BASE}/portfolio/holdings",
            headers={
                "X-Kite-Version": "3",
                "Authorization": f"token {api_key}:{token}",
            },
            timeout=5,
        )
        resp.raise_for_status()
        data = resp.json()
        return data.get("data", [])
    except Exception as e:
        print(f"[Zerodha] Holdings fetch error: {e}")
        return []


def get_holding_for_ticker(ticker: str, access_token: Optional[str] = None) -> Optional[dict]:
    """
    Returns the holding dict for a specific ticker, or None if not held.
    Matches on tradingsymbol (e.g. 'ICICIBANK').
    """
    holdings = get_holdings(access_token)
    for h in holdings:
        if h.get("tradingsymbol", "").upper() == ticker.upper():
            qty = h.get("quantity", 0)
            avg_price = h.get("average_price", 0)
            last_price = h.get("last_price", 0)
            pnl = h.get("pnl", 0)
            invested = qty * avg_price
            pnl_pct = round((pnl / invested) * 100, 2) if invested else 0
            day_change = h.get("day_change_percentage", 0)
            return {
                "ticker": ticker,
                "qty": qty,
                "avg_price": round(avg_price, 2),
                "current_price": round(last_price, 2),
                "invested": round(invested, 2),
                "pnl": round(pnl, 2),
                "pnl_pct": pnl_pct,
                "day_change_pct": round(day_change, 2),
            }
    return None
