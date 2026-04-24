"""
Market Agent — analyses broad market context (Nifty 50, Bank Nifty, Sensex)
alongside the stock's own move to determine if the move is stock-specific
or driven by broad market conditions. No Claude call needed — pure logic.
"""

from pydantic import BaseModel
from data_sources.yfinance import get_market_indices, get_stock_quote


BROAD_MARKET_THRESHOLD = 0.4  # If indices move >= 0.4% in same direction, it's market-driven


class MarketContext(BaseModel):
    move_type: str          # "broad-market" | "stock-specific" | "counter-trend"
    stock_price: float      # Current stock price (0 if market closed / unavailable)
    stock_change_pct: float
    nifty_change_pct: float
    banknifty_change_pct: float
    sensex_change_pct: float
    label: str              # Human-readable label for the card pill
    context_note: str       # One-line explanation


def run(ticker: str) -> MarketContext:
    """
    Fetches market indices and stock price, determines move type.
    Falls back to safe defaults if data unavailable.
    """
    indices = get_market_indices()
    stock = get_stock_quote(ticker)

    nifty_chg = (indices.get("Nifty 50") or {}).get("change_pct", 0.0)
    bn_chg = (indices.get("Bank Nifty") or {}).get("change_pct", 0.0)
    sensex_chg = (indices.get("Sensex") or {}).get("change_pct", 0.0)
    stock_chg = stock.get("change_pct", 0.0)
    stock_price = stock.get("price", 0.0)

    avg_market = (nifty_chg + sensex_chg) / 2

    # Determine move type
    if abs(avg_market) >= BROAD_MARKET_THRESHOLD and (
        (stock_chg > 0 and avg_market > 0) or (stock_chg < 0 and avg_market < 0)
    ):
        move_type = "broad-market"
        label = "🌐 BROAD MARKET MOVE"
        context_note = (
            f"Market is {'up' if avg_market > 0 else 'down'} broadly "
            f"(Nifty {nifty_chg:+.2f}%) — {ticker}'s move likely market-driven."
        )
    elif abs(stock_chg) > 0 and (
        abs(avg_market) < BROAD_MARKET_THRESHOLD
        or (stock_chg > 0 and avg_market < 0)
        or (stock_chg < 0 and avg_market > 0)
    ):
        if (stock_chg > 0 and avg_market < 0) or (stock_chg < 0 and avg_market > 0):
            move_type = "counter-trend"
            label = "⚡ COUNTER-TREND MOVE"
            context_note = (
                f"{ticker} moving {'+' if stock_chg > 0 else ''}{stock_chg:.2f}% "
                f"against market (Nifty {nifty_chg:+.2f}%) — strong stock-specific signal."
            )
        else:
            move_type = "stock-specific"
            label = "🎯 STOCK-SPECIFIC MOVE"
            context_note = (
                f"Market is flat (Nifty {nifty_chg:+.2f}%) — "
                f"{ticker}'s move is stock-specific."
            )
    else:
        move_type = "stock-specific"
        label = "🎯 STOCK-SPECIFIC MOVE"
        context_note = f"Nifty {nifty_chg:+.2f}% | {ticker} {stock_chg:+.2f}%"

    return MarketContext(
        move_type=move_type,
        stock_price=stock_price,
        stock_change_pct=stock_chg,
        nifty_change_pct=nifty_chg,
        banknifty_change_pct=bn_chg,
        sensex_change_pct=sensex_chg,
        label=label,
        context_note=context_note,
    )
