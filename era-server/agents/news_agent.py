"""
News Agent — fetches Google News RSS for a ticker and uses GPT-4o mini
to extract structured insights: theme, impact direction, timeframe, and
a one-line insight per article. Returns a list of NewsInsight objects.
"""

import os
import json
import feedparser
import requests
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
from typing import Optional
from pydantic import BaseModel
import hashlib
import pickle
import time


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

You will receive a list of news headlines and snippets fetched for a specific Indian stock (NSE ticker).

STRICT FILTER — before analysing, discard any article that:
- Is about a DIFFERENT company (foreign or domestic) not directly related to the queried stock
- Is a global markets / macro headline (e.g. "Global Stocks Falter", "S&P 500 falls", "Fed rate decision")
- Is about a foreign-listed company with a similar name (e.g. "Global-e", "HDFC Ltd USA")
Only keep articles that are genuinely about this specific Indian stock/company.

For each KEPT DISTINCT news event:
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
    url: str = ""        # source article URL (Google News link)
    pub_date: str = ""   # ISO date string of publication, e.g. "2026-05-20"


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


_MAX_NEWS_AGE_DAYS = 45   # never show articles older than this
_CACHE_TTL_SECONDS = 1800  # cache results for 30 minutes
_CACHE_DIR = os.path.join(os.path.expanduser("~"), ".cache", "era_news_agent")  # cross-platform cache


def _ensure_cache_dir():
    """Ensure cache directory exists."""
    import os
    os.makedirs(_CACHE_DIR, exist_ok=True)


def _get_cache_path(ticker: str) -> str:
    """Get cache file path for a ticker."""
    hash_suffix = hashlib.md5(ticker.encode()).hexdigest()[:8]
    return os.path.join(_CACHE_DIR, f"news_{ticker}_{hash_suffix}.cache")


def _load_cache(ticker: str) -> Optional[list[NewsInsight]]:
    """Load cached news insights if fresh (< 30 min old)."""
    try:
        cache_path = _get_cache_path(ticker)
        if not os.path.exists(cache_path):
            return None
        age = time.time() - os.path.getmtime(cache_path)
        if age > _CACHE_TTL_SECONDS:
            return None  # cache expired
        with open(cache_path, 'rb') as f:
            cached = pickle.load(f)
            print(f"[NewsAgent] {ticker}: cache hit ({int(age)}s old)", flush=True)
            return cached
    except Exception as e:
        pass  # ignore cache errors
    return None


def _save_cache(ticker: str, insights: list[NewsInsight]):
    """Save insights to cache."""
    try:
        _ensure_cache_dir()
        cache_path = _get_cache_path(ticker)
        with open(cache_path, 'wb') as f:
            pickle.dump(insights, f)
    except Exception as e:
        pass  # ignore cache errors


def _parse_pub_date(entry) -> datetime:
    """Parse RSS pubDate → aware UTC datetime. Returns epoch-zero on failure."""
    raw = entry.get("published", "") or entry.get("updated", "")
    try:
        return parsedate_to_datetime(raw).astimezone(timezone.utc)
    except Exception:
        pass
    # feedparser also populates published_parsed (struct_time, UTC)
    pt = entry.get("published_parsed")
    if pt:
        try:
            return datetime(*pt[:6], tzinfo=timezone.utc)
        except Exception:
            pass
    return datetime(1970, 1, 1, tzinfo=timezone.utc)


def _fetch_rss_headlines(company_name: str, ticker: str, max_articles: int = 4) -> list:
    """
    Fetch Google News RSS for a company.
    Filters to articles published within the last 30 days and sorts newest-first.
    Returns list of {headline, snippet, url, pub_dt} dicts.
    """
    query = f'"{company_name}" stock'
    url = f"https://news.google.com/rss/search?q={requests.utils.quote(query)}&hl=en-IN&gl=IN&ceid=IN:en"
    cutoff = datetime.now(timezone.utc) - timedelta(days=_MAX_NEWS_AGE_DAYS)
    try:
        # Explicit timeout — feedparser.parse(url) has none and can hang on slow feeds
        resp = requests.get(url, timeout=6,
                            headers={"User-Agent": "Mozilla/5.0 (ERA news fetcher)"})
        feed = feedparser.parse(resp.content)
        raw_articles = []
        for entry in feed.entries:
            headline = entry.get("title", "").replace("]]>", "").strip()
            if not headline:
                continue
            if any(kw in headline.lower() for kw in RSS_NOISE_KEYWORDS):
                continue
            pub_dt = _parse_pub_date(entry)
            if pub_dt < cutoff:
                continue   # too old — skip
            raw_articles.append({
                "headline": headline,
                "snippet":  entry.get("summary", "")[:200],
                "url":      entry.get("link", ""),
                "pub_dt":   pub_dt,
            })

        # Sort newest-first, take top max_articles
        raw_articles.sort(key=lambda a: a["pub_dt"], reverse=True)
        articles = raw_articles[:max_articles]

        print(f"[NewsAgent] {ticker}: {len(feed.entries)} RSS entries → "
              f"{len(articles)} kept (≤{_MAX_NEWS_AGE_DAYS}d old)", flush=True)
        return articles
    except Exception as e:
        print(f"[NewsAgent] RSS fetch error: {e}")
        return []


def run(ticker: str, company_name: Optional[str] = None) -> list[NewsInsight]:
    """
    Main entry point. Fetches news for ticker and runs Claude Haiku analysis.
    Returns list of NewsInsight objects (may be empty).
    Caches results for 30 minutes to avoid redundant API calls.
    """
    # Check cache first
    cached = _load_cache(ticker)
    if cached is not None:
        return cached

    name = company_name or COMPANY_ALIASES.get(ticker.upper(), ticker)
    articles = _fetch_rss_headlines(name, ticker)

    if not articles:
        empty_result = []
        _save_cache(ticker, empty_result)
        return empty_result

    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        print("[NewsAgent] OPENAI_API_KEY not set — returning raw headlines")
        fallback_insights = [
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
        _save_cache(ticker, fallback_insights)
        return fallback_insights

    from openai import OpenAI
    client = OpenAI(api_key=api_key)
    articles_text = "\n".join(
        [f"{i+1}. {a['headline']} — {a['snippet']}" for i, a in enumerate(articles)]
    )

    try:
        message = client.chat.completions.create(
            model="gpt-4o-mini",
            max_tokens=800,
            messages=[
                {
                    "role": "user",
                    "content": f"{NEWS_AGENT_PROMPT}\n\nTarget stock: {name} (NSE: {ticker})\n\nArticles:\n{articles_text}",
                }
            ],
        )
        raw = _extract_json(message.choices[0].message.content)
        parsed = json.loads(raw)
        # Match each insight back to its source URL + pub_date by best-matching headline
        meta_map = {a["headline"]: a for a in articles}
        insights = []
        for item in parsed:
            item_headline = item.get("headline", "")
            matched = meta_map.get(item_headline)
            if not matched:
                # Fallback: find first article whose headline shares ≥3 key words
                words = set(item_headline.lower().split()[:5])
                for ah, am in meta_map.items():
                    if len(words & set(ah.lower().split())) >= 3:
                        matched = am
                        break
            item["url"]      = matched.get("url", "")      if matched else ""
            item["pub_date"] = matched["pub_dt"].strftime("%Y-%m-%d") if matched and matched.get("pub_dt") else ""
            insights.append(NewsInsight(**item))
        _save_cache(ticker, insights)
        return insights
    except Exception as e:
        print(f"[NewsAgent] GPT call error: {e}")
        return []
