"""
Market Agent — analyses broad market context (Nifty 50, Bank Nifty, Sensex)
alongside the stock's own move to determine if the move is stock-specific
or driven by broad market conditions. No Claude call needed — pure logic.

When the market is closed, previous session data is used and the card is
labelled clearly so users know they are looking at last session's numbers.
"""

from pydantic import BaseModel
from typing import Optional
from data_sources.yfinance import get_market_indices, get_stock_quote


BROAD_MARKET_THRESHOLD = 0.4  # If indices move >= 0.4% in same direction, it's market-driven


class MarketContext(BaseModel):
    move_type:            str            # "broad-market" | "stock-specific" | "counter-trend" | "market-closed"
    stock_price:          float          # Last known price
    stock_change_pct:     float          # Change vs previous close (previous session when closed)
    nifty_change_pct:     float
    banknifty_change_pct: float
    sensex_change_pct:    float
    label:                str            # Human-readable label for the card pill
    context_note:         str            # One-line explanation
    market_closed:        bool           # True when market is not in a live session
    last_trade_date:      str            # e.g. "Thu 24 Apr" — date of the data shown


def run(ticker: str) -> MarketContext:
    """
    Fetches market indices and stock price, determines move type.
    When market is closed, returns previous session data with appropriate labels.
    """
    indices = get_market_indices()
    stock   = get_stock_quote(ticker)

    nifty_chg   = (indices.get("Nifty 50")   or {}).get("change_pct", 0.0)
    bn_chg      = (indices.get("Bank Nifty") or {}).get("change_pct", 0.0)
    sensex_chg  = (indices.get("Sensex")     or {}).get("change_pct", 0.0)
    stock_chg   = stock.get("change_pct", 0.0)
    stock_price = stock.get("price", 0.0)

    # Detect market state from the stock quote (most reliable signal)
    market_closed   = stock.get("market_closed", False)
    last_trade_date = stock.get("last_trade_date", "") or \
                      (indices.get("Nifty 50") or {}).get("last_trade_date", "")

    # ── Market closed: return previous session data with clear labelling ──────
    if market_closed:
        date_label = f"Previous close · {last_trade_date}" if last_trade_date else "Previous close"
        avg_prev = (nifty_chg + sensex_chg) / 2

        if abs(avg_prev) >= BROAD_MARKET_THRESHOLD and (
            (stock_chg > 0 and avg_prev > 0) or (stock_chg < 0 and avg_prev < 0)
        ):
            move_type = "broad-market"
        elif (stock_chg > 0 and avg_prev < 0) or (stock_chg < 0 and avg_prev > 0):
            move_type = "counter-trend"
        else:
            move_type = "stock-specific"

        return MarketContext(
            move_type            = move_type,
            stock_price          = stock_price,
            stock_change_pct     = stock_chg,
            nifty_change_pct     = nifty_chg,
            banknifty_change_pct = bn_chg,
            sensex_change_pct    = sensex_chg,
            label                = f"📅 {date_label.upper()}",
            context_note         = (
                f"Market is closed. Showing {last_trade_date or 'previous'} session data — "
                f"Nifty {nifty_chg:+.2f}%, {ticker} {stock_chg:+.2f}%."
            ),
            market_closed        = True,
            last_trade_date      = last_trade_date,
        )

    # ── Live market: determine move type ────────────────────────────────────
    avg_market = (nifty_chg + sensex_chg) / 2

    if abs(avg_market) >= BROAD_MARKET_THRESHOLD and (
        (stock_chg > 0 and avg_market > 0) or (stock_chg < 0 and avg_market < 0)
    ):
        move_type    = "broad-market"
        label        = "🌐 BROAD MARKET MOVE"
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
            move_type    = "counter-trend"
            label        = "⚡ COUNTER-TREND MOVE"
            context_note = (
                f"{ticker} moving {stock_chg:+.2f}% "
                f"against market (Nifty {nifty_chg:+.2f}%) — strong stock-specific signal."
            )
        else:
            move_type    = "stock-specific"
            label        = "🎯 STOCK-SPECIFIC MOVE"
            context_note = (
                f"Market is flat (Nifty {nifty_chg:+.2f}%) — "
                f"{ticker}'s move is stock-specific."
            )
    else:
        move_type    = "stock-specific"
        label        = "🎯 STOCK-SPECIFIC MOVE"
        context_note = f"Nifty {nifty_chg:+.2f}% | {ticker} {stock_chg:+.2f}%"

    return MarketContext(
        move_type            = move_type,
        stock_price          = stock_price,
        stock_change_pct     = stock_chg,
        nifty_change_pct     = nifty_chg,
        banknifty_change_pct = bn_chg,
        sensex_change_pct    = sensex_chg,
        label                = label,
        context_note         = context_note,
        market_closed        = False,
        last_trade_date      = last_trade_date,
    )
