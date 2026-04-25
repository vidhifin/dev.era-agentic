"""
Reddit Agent — searches r/IndianStockMarket and r/IndianStreetBets for posts
mentioning the ticker (title-only, to avoid hallucinations). Claude Haiku
generates a one-line inference per post and a net sentiment signal.
"""

import os
import json
import requests
import anthropic
from pydantic import BaseModel
from typing import Optional

SUBREDDITS = ["IndianStockMarket", "IndianStreetBets"]

REDDIT_AGENT_PROMPT = """You are a financial sentiment analyst for Indian equity markets.

You will receive Reddit post titles from r/IndianStockMarket and r/IndianStreetBets mentioning a specific stock.

For each relevant post, write a one-line inference (max 15 words) that captures the SENTIMENT and REASON — not just a description.
Good: "Retail investors bullish — strong Q4 results beat estimates on NII growth"
Good: "Community bearish — concerned FII selling will push price below 52W support"
Bad: "Discussion about ICICI Bank's quarterly results" (this is a description, not a sentiment)

Rules:
- Express whether the post's community is bullish/bearish/neutral AND briefly why
- Base this ONLY on what the title states — do not invent specifics not in the title
- If the title is ambiguous, promotional, or off-topic, exclude that post
- Keep only posts where you can genuinely infer a directional sentiment

Then provide:
- overall sentiment: bullish / bearish / neutral / mixed
- signal: one sentence capturing the dominant retail mood and its main driver (e.g. "Reddit is cautiously bullish — recent Q4 earnings beat is offset by FII selling concern")

Return JSON only — no markdown. Format:
{
  "posts": [
    {
      "title": "<original post title>",
      "inference": "<sentiment + reason in max 15 words>",
      "url": "<post url>"
    }
  ],
  "sentiment": "<bullish|bearish|neutral|mixed>",
  "signal": "<one sentence: dominant mood + main driver>"
}

If no posts are relevant, return: {"posts": [], "sentiment": "neutral", "signal": "No notable Reddit discussion found for this stock."}
"""


class RedditPost(BaseModel):
    title: str
    inference: str
    url: str


class RedditSignal(BaseModel):
    posts: list[RedditPost]
    sentiment: str
    signal: str


def _extract_json(text: str) -> str:
    """
    Extract JSON object from Claude's response, handling:
    - markdown code fences (```json ... ```)
    - prose wrapping (text before/after the JSON object)
    """
    text = text.strip()
    # Strip markdown fences
    if text.startswith("```"):
        lines = text.split("\n")
        text = "\n".join(lines[1:-1]).strip()
    # Find the outermost JSON object if wrapped in prose
    start = text.find("{")
    end   = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        text = text[start:end+1]
    return text


def _search_subreddit(subreddit: str, ticker: str, company_name: str) -> list[dict]:
    """
    Search a subreddit for posts mentioning the ticker or company name.
    Reddit's JSON API requires a non-generic User-Agent and returns HTML/403
    for some user agents — we try several strategies.
    """
    headers = {
        "User-Agent": "Mozilla/5.0 (compatible; ERA-StockLens/1.0; +https://github.com/era)",
        "Accept": "application/json",
    }
    results = []
    seen    = set()

    # Build short name variants (e.g. "ICICI Bank" → ["ICICI Bank", "ICICI"])
    name_short = company_name.split()[0] if company_name else ticker
    queries = list(dict.fromkeys([ticker.upper(), company_name, name_short]))

    for query in queries:
        for sort in ["new", "hot"]:
            try:
                url    = f"https://www.reddit.com/r/{subreddit}/search.json"
                params = {"q": query, "restrict_sr": 1, "sort": sort,
                          "limit": 10, "t": "month"}
                resp   = requests.get(url, headers=headers, params=params, timeout=6)
                if resp.status_code != 200:
                    print(f"[RedditAgent] r/{subreddit} returned {resp.status_code} for '{query}'")
                    continue
                try:
                    data = resp.json()
                except ValueError:
                    print(f"[RedditAgent] Non-JSON response from Reddit for '{query}'")
                    continue

                posts = data.get("data", {}).get("children", [])
                for post in posts:
                    p        = post.get("data", {})
                    title    = p.get("title", "").strip()
                    post_url = f"https://reddit.com{p.get('permalink', '')}"
                    if not title or title in seen:
                        continue
                    title_up = title.upper()
                    # Loose match: ticker OR first word of company name
                    if (ticker.upper() in title_up
                            or name_short.upper() in title_up
                            or company_name.upper() in title_up):
                        results.append({"title": title, "url": post_url, "subreddit": subreddit})
                        seen.add(title)
            except Exception as e:
                print(f"[RedditAgent] Search error in r/{subreddit} ('{query}'): {e}")

    return results


def run(ticker: str, company_name: Optional[str] = None) -> RedditSignal:
    """
    Main entry point. Searches Reddit for ticker mentions and runs Claude Haiku.
    Returns a RedditSignal with posts, sentiment, and a signal summary.
    """
    from .news_agent import COMPANY_ALIASES
    name = company_name or COMPANY_ALIASES.get(ticker.upper(), ticker)

    all_posts = []
    seen_titles = set()
    for sub in SUBREDDITS:
        for post in _search_subreddit(sub, ticker, name):
            if post["title"] not in seen_titles:
                all_posts.append(post)
                seen_titles.add(post["title"])

    print(f"[RedditAgent] Found {len(all_posts)} posts for {ticker}")
    if not all_posts:
        return RedditSignal(posts=[], sentiment="neutral", signal="No notable Reddit discussion found.")

    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        return RedditSignal(posts=[], sentiment="neutral", signal="Claude API key not set.")

    client = anthropic.Anthropic(api_key=api_key)
    posts_text = "\n".join(
        [f"- [{p['subreddit']}] {p['title']} ({p['url']})" for p in all_posts[:10]]
    )

    try:
        message = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=700,
            messages=[
                {
                    "role": "user",
                    "content": f"{REDDIT_AGENT_PROMPT}\n\nStock: {name} ({ticker})\n\nPosts:\n{posts_text}",
                }
            ],
        )
        raw = message.content[0].text
        print(f"[RedditAgent] Raw Claude response: {raw[:300]}")
        raw = _extract_json(raw)
        parsed = json.loads(raw)
        result = RedditSignal(**parsed)
        print(f"[RedditAgent] Sentiment: {result.sentiment} | Posts: {len(result.posts)}")
        return result
    except json.JSONDecodeError as e:
        print(f"[RedditAgent] JSON parse error: {e} | raw snippet: {raw[:200]}")
        return RedditSignal(posts=[], sentiment="neutral", signal="Could not parse Reddit analysis.")
    except Exception as e:
        print(f"[RedditAgent] Error: {type(e).__name__}: {e}")
        return RedditSignal(posts=[], sentiment="neutral", signal="Could not analyse Reddit posts.")
