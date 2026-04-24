"""
Synthesizer — the final Claude Sonnet step.
Takes outputs from all four agents and produces a unified card payload.
This is the only Sonnet call in the pipeline; everything else uses Haiku.
"""

import os
import json
import anthropic
from pydantic import BaseModel
from typing import Optional

from agents.news_agent import NewsInsight
from agents.reddit_agent import RedditSignal
from agents.market_agent import MarketContext
from agents.portfolio_agent import PortfolioContext


SYNTHESIZER_PROMPT = """You are ERA (Equity Research Assistant), an AI that gives investors a sharp, contextual summary of a stock.

You will receive structured data from four specialist agents:
1. News insights (theme, impact, timeframe per article)
2. Reddit sentiment signal
3. Market context (broad market vs stock-specific move)
4. Portfolio context (if the user holds this stock)

Your job: write a single synthesis paragraph (3-5 sentences, max 80 words) that:
- Leads with the most important thing an investor should know right now
- Connects the news themes to the price move type (broad market vs stock-specific)
- Incorporates Reddit sentiment if it adds signal (ignore if noise)
- If the user holds this stock, adds a brief portfolio-aware note at the end
- Uses plain language — no jargon, no bullet points, no markdown

Also return an overall_signal: "bullish" | "bearish" | "neutral" | "watch" (watch = conflicting signals, needs monitoring).

Return JSON only:
{
  "synthesis": "<your paragraph>",
  "overall_signal": "<bullish|bearish|neutral|watch>"
}
"""


def _extract_json(text: str) -> str:
    """Strip markdown code fences from Claude responses before JSON parsing."""
    text = text.strip()
    if text.startswith("```"):
        lines = text.split("\n")
        text = "\n".join(lines[1:-1]).strip()
    return text


class SynthesisResult(BaseModel):
    synthesis: str
    overall_signal: str


class CardPayload(BaseModel):
    ticker: str
    company_name: str

    # Market context
    move_type: str
    move_label: str
    stock_price: float
    stock_change_pct: float
    nifty_change_pct: float
    banknifty_change_pct: float
    sensex_change_pct: float

    # Financials (from Finnhub — may be None)
    pe_ttm: Optional[float]
    week52_high: Optional[float]
    week52_low: Optional[float]
    beta: Optional[float]

    # News
    news_insights: list[dict]

    # Reddit
    reddit_sentiment: str
    reddit_signal: str
    reddit_posts: list[dict]

    # Portfolio
    is_holding: bool
    portfolio_note: str
    portfolio_data: Optional[dict]

    # Synthesis (Sonnet)
    synthesis: str
    overall_signal: str


def run(
    ticker: str,
    company_name: str,
    news: list[NewsInsight],
    reddit: RedditSignal,
    market: MarketContext,
    portfolio: PortfolioContext,
    financials: dict,
) -> CardPayload:
    """
    Assembles all agent outputs and runs the final Claude Sonnet synthesis.
    Returns a CardPayload ready to be serialised and sent to the Chrome extension.
    """
    api_key = os.getenv("ANTHROPIC_API_KEY")

    synthesis = "Analysis unavailable — Claude API key not configured."
    overall_signal = "neutral"

    if api_key:
        client = anthropic.Anthropic(api_key=api_key)

        # Build the context block for Sonnet
        context_parts = []

        context_parts.append(f"STOCK: {company_name} ({ticker})")
        context_parts.append(f"PRICE MOVE: {market.stock_change_pct:+.2f}% — {market.move_type}")
        context_parts.append(f"MARKET: Nifty {market.nifty_change_pct:+.2f}%, Sensex {market.sensex_change_pct:+.2f}%")

        if news:
            context_parts.append("\nNEWS INSIGHTS:")
            for n in news:
                context_parts.append(
                    f"- [{n.theme.upper()} | {n.impact} | {n.timeframe}] {n.insight}"
                )
        else:
            context_parts.append("\nNEWS: No relevant news found.")

        context_parts.append(f"\nREDDIT: {reddit.sentiment.upper()} — {reddit.signal}")

        if portfolio.is_holding:
            context_parts.append(f"\nPORTFOLIO: {portfolio.note}")
        else:
            context_parts.append("\nPORTFOLIO: Not held by user.")

        if financials.get("pe_ttm"):
            context_parts.append(f"\nFINANCIALS: PE {financials['pe_ttm']:.1f} | "
                                  f"52W High ₹{financials.get('week52_high', 'N/A')} | "
                                  f"52W Low ₹{financials.get('week52_low', 'N/A')}")

        context_str = "\n".join(context_parts)

        try:
            message = client.messages.create(
                model="claude-sonnet-4-6",
                max_tokens=300,
                messages=[
                    {
                        "role": "user",
                        "content": f"{SYNTHESIZER_PROMPT}\n\n{context_str}",
                    }
                ],
            )
            raw = _extract_json(message.content[0].text)
            parsed = json.loads(raw)
            synthesis = parsed.get("synthesis", synthesis)
            overall_signal = parsed.get("overall_signal", "neutral")
        except Exception as e:
            print(f"[Synthesizer] Claude Sonnet error: {e}")

    return CardPayload(
        ticker=ticker,
        company_name=company_name,
        move_type=market.move_type,
        move_label=market.label,
        stock_price=market.stock_price,
        stock_change_pct=market.stock_change_pct,
        nifty_change_pct=market.nifty_change_pct,
        banknifty_change_pct=market.banknifty_change_pct,
        sensex_change_pct=market.sensex_change_pct,
        pe_ttm=financials.get("pe_ttm"),
        week52_high=financials.get("week52_high"),
        week52_low=financials.get("week52_low"),
        beta=financials.get("beta"),
        news_insights=[n.model_dump() for n in news],
        reddit_sentiment=reddit.sentiment,
        reddit_signal=reddit.signal,
        reddit_posts=[p.model_dump() for p in reddit.posts],
        is_holding=portfolio.is_holding,
        portfolio_note=portfolio.note,
        portfolio_data=portfolio.model_dump() if portfolio.is_holding else None,
        synthesis=synthesis,
        overall_signal=overall_signal,
    )
