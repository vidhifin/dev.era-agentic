"""
News Agent — fetches Google News RSS for a ticker and uses Claude Haiku
to extract structured insights: theme, impact direction, timeframe, and
a one-line insight per article. Returns a list of NewsInsight objects.
"""

import os
import json
import feedparser
import requests
import anthropic
from typing import Optional
from pydantic import BaseModel


RSS_NOISE_KEYWORDS = [
    "live update", "stock price today", "share price", "intraday",
    "nse bse", "today's price", "price target", "trading halt"
]

COMPANY_ALIASES = {
    "ICICIBANK": "ICICI Bank",
    "HDFCBANK": "HDFC Bank",
    "RELIANCE": "Reliance Industries",
    "TCS": "Tata Consultancy Services",
    "INFY": "Infosys",
    "WIPRO": "Wipro",
    "TATAMOTORS": "Tata Motors",
    "AXISBANK": "Axis Bank",
    "SBIN": "State Bank of India",
    "BAJFINANCE": "Bajaj Finance",
    "ITC": "ITC Limited",
    "HINDUNILVR": "Hindustan Unilever",
    "ADANIENT": "Adani Enterprises",
    "LT": "Larsen & Toubro",
    "KOTAKBANK": "Kotak Mahindra Bank",
}

NEWS_AGENT_PROMPT = """You are a financial news analyst specialising in Indian equity markets.

You will receive a list of news headlines and snippets for a stock. For each DISTINCT news event:
1. Categorise the news theme: one of [earnings, regulatory, strategic, competitive, macro, analyst_action, other]
2. Assess impact on the stock: positive / negative / neutral
3. Assess time horizon: immediate (0-1 week) or long_term (beyond 1 week)
4. Write a single concise insight (max 18 words) that tells an investor WHAT this means for the stock — include WHY it matters (e.g. "FII selling concentrated in ICICI, creating near-term price overhang" not "FII outflows reported")

DEDUPLICATION RULE — critical: If multiple articles cover the same underlying event (e.g. two FII outflow articles, two dividend announcement articles), report it ONLY ONCE using the most informative version. Do not repeat the same event with different headlines.

Return a JSON array only — no explanation, no markdown. Maximum 4 items. Format:
[
  {
    "headline": "<original headline of the best article for this event>",
    "theme": "<theme>",
    "impact": "<positive|negative|neutral>",
    "timeframe": "<immediate|long_term>",
    "insight": "<your one-line investor insight explaining what and why>"
  },
  ...
]

Filter out: live price trackers, intraday tips, or anything that doesn't convey new information.
If no articles are worth keeping, return an empty array [].
"""


class NewsInsight(BaseModel):
    headline: str
    theme: str
    impact: str
    timeframe: str
    insight: str
    url: str = ""   # source article URL (Google News link)


def _extract_json(text: str) -> str:
    """
    Extract JSON from Claude's response, handling fences and prose wrapping.
    Finds the outermost [ array ] or { object } and returns it.
    """
    text = text.strip()
    if text.startswith("```"):
        lines = text.split("\n")
        text = "\n".join(lines[1:-1]).strip()
    # Find outermost array or object
    for open_ch, close_ch in [("[", "]"), ("{", "}")]:
        start = text.find(open_ch)
        end   = text.rfind(close_ch)
        if start != -1 and end != -1 and end > start:
            return text[start:end+1]
    return text


def _fetch_rss_headlines(company_name: str, ticker: str, max_articles: int = 6) -> list:
    """Fetch Google News RSS for a company. Returns list of {headline, snippet} dicts."""
    query = f'"{company_name}" stock'
    url = f"https://news.google.com/rss/search?q={requests.utils.quote(query)}&hl=en-IN&gl=IN&ceid=IN:en"
    try:
        feed = feedparser.parse(url)
        articles = []
        for entry in feed.entries[:max_articles * 2]:
            headline = entry.get("title", "").replace("]]>", "").strip()
            snippet  = entry.get("summary", "")[:200]
            link     = entry.get("link", "")
            if not headline:
                continue
            if any(kw in headline.lower() for kw in RSS_NOISE_KEYWORDS):
                continue
            articles.append({"headline": headline, "snippet": snippet, "url": link})
            if len(articles) >= max_articles:
                break
        return articles
    except Exception as e:
        print(f"[NewsAgent] RSS fetch error: {e}")
        return []


def run(ticker: str, company_name: Optional[str] = None) -> list[NewsInsight]:
    """
    Main entry point. Fetches news for ticker and runs Claude Haiku analysis.
    Returns list of NewsInsight objects (may be empty).
    """
    name = company_name or COMPANY_ALIASES.get(ticker.upper(), ticker)
    articles = _fetch_rss_headlines(name, ticker)

    if not articles:
        return []

    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        print("[NewsAgent] ANTHROPIC_API_KEY not set — returning raw headlines")
        return [
            NewsInsight(
                headline=a["headline"],
                theme="other",
                impact="neutral",
                timeframe="immediate",
                insight=a["headline"][:80],
                url=a.get("url", ""),
            )
            for a in articles
        ]

    client = anthropic.Anthropic(api_key=api_key)
    articles_text = "\n".join(
        [f"{i+1}. {a['headline']} — {a['snippet']}" for i, a in enumerate(articles)]
    )

    try:
        message = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=800,
            messages=[
                {
                    "role": "user",
                    "content": f"{NEWS_AGENT_PROMPT}\n\nArticles for {name} ({ticker}):\n{articles_text}",
                }
            ],
        )
        raw = _extract_json(message.content[0].text)
        parsed = json.loads(raw)
        # Match each insight back to its source URL by best-matching headline
        url_map = {a["headline"]: a.get("url", "") for a in articles}
        insights = []
        for item in parsed:
            # Find the closest matching article URL
            item_headline = item.get("headline", "")
            url = url_map.get(item_headline, "")
            if not url:
                # Fallback: find first article whose headline contains key words
                words = set(item_headline.lower().split()[:5])
                for ah, au in url_map.items():
                    if len(words & set(ah.lower().split())) >= 3:
                        url = au
                        break
            item["url"] = url
            insights.append(NewsInsight(**item))
        return insights
    except Exception as e:
        print(f"[NewsAgent] Claude call error: {e}")
        return []
