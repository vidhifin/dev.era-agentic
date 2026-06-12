"""
Community Sentiment Agent — searches Indian stock market communities for posts
mentioning the ticker and produces a net sentiment signal.

Sources:
  Reddit  — 7 Indian subreddits via RSS (no auth required)
  ValuePickr — forum.valuepickr.com via Discourse JSON API (no auth required)

MoneyControl MMB is JS-rendered and behind login; not scraped here.

Claude Haiku generates a one-line inference per post and a net sentiment signal.
"""

import os
import json
import time
import requests
import feedparser
import anthropic
from pydantic import BaseModel
from typing import Optional

# ── Community sources ──────────────────────────────────────────────────────────
SUBREDDITS = [
    "IndianStockMarket",
    "IndianStocks",
    "StockMarketIndia",
    "NSEbets",
    "IndiaInvestments",
    "IndiaGrowthStocks",
    "DalalStreetTalks",
]

COMMUNITY_AGENT_PROMPT = """You are a financial sentiment analyst for Indian equity markets.

You will receive post titles from Indian investment communities (Reddit subreddits and ValuePickr forum) mentioning a specific stock.

For each relevant post, write a one-line inference (max 15 words) capturing SENTIMENT and REASON — not just a description.
Good: "Retail investors bullish — strong Q4 results beat estimates on NII growth"
Good: "Community bearish — concerned FII selling will push price below 52W support"
Bad: "Discussion about ICICI Bank's quarterly results" (description, not sentiment)

Rules:
- Express whether the community is bullish / bearish / neutral AND briefly why
- Base ONLY on what the title states — do not invent specifics not in the title
- If a post is ambiguous, promotional, or off-topic, exclude it
- Keep only posts where you can genuinely infer a directional sentiment
- Include the source label (subreddit name or "ValuePickr") in the inference where helpful

Then provide:
- overall sentiment: bullish / bearish / neutral / mixed
- signal: one sentence capturing the dominant retail mood and its main driver
  e.g. "Indian investment communities cautiously bullish — Q4 beat offset by FII selling concern"

Return JSON only — no markdown. Format:
{
  "posts": [
    {
      "title": "<original post title>",
      "inference": "<sentiment + reason in max 15 words>",
      "url": "<post url>",
      "source": "<subreddit name or ValuePickr>"
    }
  ],
  "sentiment": "<bullish|bearish|neutral|mixed>",
  "signal": "<one sentence: dominant mood + main driver>"
}

If no relevant posts found: {"posts": [], "sentiment": "neutral", "signal": "No notable community discussion found for this stock."}
"""


class RedditPost(BaseModel):
    title: str
    inference: str
    url: str
    source: Optional[str] = None


class RedditSignal(BaseModel):
    posts: list[RedditPost]
    sentiment: str
    signal: str


def _extract_json(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        lines = text.split("\n")
        text = "\n".join(lines[1:-1]).strip()
    start = text.find("{")
    end   = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        text = text[start:end+1]
    return text


# ── Reddit via RSS ─────────────────────────────────────────────────────────────

def _search_subreddit_rss(subreddit: str, ticker: str, company_name: str) -> list[dict]:
    """
    Search a subreddit using the RSS feed endpoint — no auth required.
    Returns a list of {title, url, source} dicts.
    """
    headers = {
        "User-Agent": "ERA-StockLens/1.0 (Indian equity research bot; contact: hello@intrynsic.ai)",
    }
    results = []
    seen    = set()

    name_short = company_name.split()[0] if company_name else ticker
    # Build deduplicated query list: full ticker, full name, first word of name
    queries = list(dict.fromkeys([ticker.upper(), company_name, name_short]))

    for query in queries:
        try:
            rss_url = (
                f"https://www.reddit.com/r/{subreddit}/search.rss"
                f"?q={requests.utils.quote(query)}&restrict_sr=on&sort=new&t=month"
            )
            resp = requests.get(rss_url, headers=headers, timeout=8)
            if resp.status_code == 429:
                # Rate limited — back off briefly
                time.sleep(2)
                resp = requests.get(rss_url, headers=headers, timeout=8)
            if resp.status_code != 200:
                print(f"[CommunityAgent] r/{subreddit} RSS returned {resp.status_code} for '{query}'")
                continue

            feed = feedparser.parse(resp.text)
            if not feed.entries:
                continue

            for entry in feed.entries:
                title    = (entry.get("title") or "").strip()
                post_url = entry.get("link") or entry.get("id") or ""
                if not title or title in seen:
                    continue
                title_up = title.upper()
                if (
                    ticker.upper()        in title_up
                    or name_short.upper() in title_up
                    or company_name.upper() in title_up
                ):
                    results.append({"title": title, "url": post_url, "source": subreddit})
                    seen.add(title)

        except Exception as e:
            print(f"[CommunityAgent] Reddit RSS error for r/{subreddit} ('{query}'): {e}")

    return results


# ── ValuePickr via Discourse JSON API ─────────────────────────────────────────

def _search_valuepickr(ticker: str, company_name: str) -> list[dict]:
    """
    Query ValuePickr's Discourse JSON search endpoint.
    Returns a list of {title, url, source} dicts.
    """
    headers = {
        "User-Agent": "ERA-StockLens/1.0 (Indian equity research bot)",
        "Accept": "application/json",
    }
    results = []
    seen    = set()

    name_short = company_name.split()[0] if company_name else ticker
    queries    = list(dict.fromkeys([ticker.upper(), name_short]))

    for query in queries:
        try:
            url  = f"https://forum.valuepickr.com/search.json"
            params = {"q": query, "order": "latest"}
            resp = requests.get(url, headers=headers, params=params, timeout=10)
            if resp.status_code != 200:
                print(f"[CommunityAgent] ValuePickr returned {resp.status_code} for '{query}'")
                continue

            data   = resp.json()
            topics = data.get("topics") or []
            for t in topics[:8]:  # limit to 8 most recent topics per query
                title    = (t.get("title") or "").strip()
                slug     = t.get("slug", "")
                topic_id = t.get("id", "")
                post_url = f"https://forum.valuepickr.com/t/{slug}/{topic_id}"
                if not title or title in seen:
                    continue
                title_up = title.upper()
                if (
                    ticker.upper()        in title_up
                    or name_short.upper() in title_up
                    or company_name.upper() in title_up
                ):
                    results.append({"title": title, "url": post_url, "source": "ValuePickr"})
                    seen.add(title)

        except Exception as e:
            print(f"[CommunityAgent] ValuePickr error ('{query}'): {e}")

    return results


# ── Main entry point ───────────────────────────────────────────────────────────

def run(ticker: str, company_name: Optional[str] = None) -> RedditSignal:
    """
    Searches 7 Indian Reddit subreddits + ValuePickr for ticker mentions,
    then runs Claude Haiku to generate per-post inferences and a net signal.
    """
    from .news_agent import COMPANY_ALIASES
    name = company_name or COMPANY_ALIASES.get(ticker.upper(), ticker)

    all_posts: list[dict] = []
    seen_titles: set[str] = set()

    # ── Reddit (7 subreddits) ──────────────────────────────────────────────────
    for sub in SUBREDDITS:
        for post in _search_subreddit_rss(sub, ticker, name):
            if post["title"] not in seen_titles:
                all_posts.append(post)
                seen_titles.add(post["title"])

    # ── ValuePickr ────────────────────────────────────────────────────────────
    for post in _search_valuepickr(ticker, name):
        if post["title"] not in seen_titles:
            all_posts.append(post)
            seen_titles.add(post["title"])

    print(f"[CommunityAgent] {ticker} — {len(all_posts)} total posts "
          f"({sum(1 for p in all_posts if p['source'] != 'ValuePickr')} Reddit, "
          f"{sum(1 for p in all_posts if p['source'] == 'ValuePickr')} ValuePickr)",
          flush=True)

    if not all_posts:
        return RedditSignal(
            posts=[],
            sentiment="neutral",
            signal="No notable community discussion found for this stock.",
        )

    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        return RedditSignal(posts=[], sentiment="neutral", signal="Claude API key not set.")

    client     = anthropic.Anthropic(api_key=api_key)
    # Cap at 15 posts to keep token usage controlled
    posts_text = "\n".join(
        f"- [{p['source']}] {p['title']} ({p['url']})"
        for p in all_posts[:15]
    )

    try:
        message = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=700,
            messages=[{
                "role":    "user",
                "content": (
                    f"{COMMUNITY_AGENT_PROMPT}\n\n"
                    f"Stock: {name} ({ticker})\n\n"
                    f"Posts:\n{posts_text}"
                ),
            }],
        )
        raw    = _extract_json(message.content[0].text)
        parsed = json.loads(raw)
        result = RedditSignal(**parsed)
        print(f"[CommunityAgent] Sentiment: {result.sentiment} | Posts kept: {len(result.posts)}",
              flush=True)
        return result

    except json.JSONDecodeError as e:
        print(f"[CommunityAgent] JSON parse error: {e}")
        return RedditSignal(posts=[], sentiment="neutral", signal="Could not parse community analysis.")
    except Exception as e:
        print(f"[CommunityAgent] Error: {type(e).__name__}: {e}")
        return RedditSignal(posts=[], sentiment="neutral", signal="Could not analyse community posts.")
