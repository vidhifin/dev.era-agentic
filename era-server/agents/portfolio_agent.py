"""
Portfolio Agent — checks if the detected ticker is in the user's Zerodha holdings
and generates a contextual note for the card (e.g. P&L status, avg vs current).
No Claude call — pure data enrichment.
"""

from pydantic import BaseModel
from typing import Optional
from data_sources.zerodha import get_holding_for_ticker


class PortfolioContext(BaseModel):
    is_holding: bool
    ticker: str
    qty: Optional[int] = None
    avg_price: Optional[float] = None
    current_price: Optional[float] = None
    invested: Optional[float] = None
    pnl: Optional[float] = None
    pnl_pct: Optional[float] = None
    day_change_pct: Optional[float] = None
    note: str


def run(ticker: str, access_token: Optional[str] = None) -> PortfolioContext:
    """
    Looks up the ticker in Zerodha holdings and returns a PortfolioContext.
    If not held, returns is_holding=False with an empty note.
    """
    holding = get_holding_for_ticker(ticker, access_token)

    if not holding:
        return PortfolioContext(
            is_holding=False,
            ticker=ticker,
            note="Not in your portfolio.",
        )

    pnl = holding["pnl"]
    pnl_pct = holding["pnl_pct"]
    day_chg = holding["day_change_pct"]

    pnl_str = f"{'▲' if pnl >= 0 else '▼'} ₹{abs(pnl):,.0f} ({pnl_pct:+.2f}%)"
    day_str = f"{'▲' if day_chg >= 0 else '▼'} {day_chg:+.2f}% today"

    note = (
        f"You hold {holding['qty']} shares @ avg ₹{holding['avg_price']:,.2f}. "
        f"Overall P&L: {pnl_str}. {day_str}."
    )

    return PortfolioContext(
        is_holding=True,
        ticker=ticker,
        qty=holding["qty"],
        avg_price=holding["avg_price"],
        current_price=holding["current_price"],
        invested=holding["invested"],
        pnl=holding["pnl"],
        pnl_pct=holding["pnl_pct"],
        day_change_pct=holding["day_change_pct"],
        note=note,
    )
