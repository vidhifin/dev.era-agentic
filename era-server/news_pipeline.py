"""
news_pipeline.py — the single, unified news ingestion engine.
=============================================================
Replaces the three separate news flows (market / global / per-ticker) that each
fetched RSS and called an LLM independently. Here every article is:

  1. Fetched once (Google News RSS), tagged with a scope (market|global|stock).
  2. Deduped BEFORE any LLM call — by url_hash AND by a normalized title_key
     + Jaccard token-overlap (catches the same story syndicated by multiple
     outlets under different URLs). The LLM only ever sees genuinely new stories.
  3. Analyzed in a BATCHED LLM pass → summary, theme, impact, timeframe, insight,
     tags, and the NSE-listed entities it concerns.
  4. Persisted to shared Postgres (news_summaries) and linked to stocks
     (news_stock_links, with a per-stock impact direction; impact_score stays
     NULL until quantitative price-reaction scoring is added later).

Storage uses the SHARED cache DB (CacheSessionLocal) so dev+prod reuse the same
analyzed articles. App data (watchlist / portfolio) is read from the per-env app
DB (SessionLocal). Analytics (companies / prices) come from DuckDB.

CLI (run by the box crontab — see module bottom):
    python news_pipeline.py --scope market_global
    python news_pipeline.py --scope daily          # saved (watchlist∪portfolio) ∪ top-20 traded
    python news_pipeline.py --scope saved
    python news_pipeline.py --scope top-traded
    python news_pipeline.py --scope stock --ticker RELIANCE
"""
from __future__ import annotations

import os
import re
import json
import time
import hashlib
from datetime import datetime, timezone, timedelta

import requests

from sqlalchemy import select, func
from sqlalchemy.dialects.postgresql import insert as pg_insert

from db.engine import CacheSessionLocal
from db.models import NewsSummary, NewsStockLink, NewsIngestLog

# ── Config ────────────────────────────────────────────────────────────────────
NEWS_STOCK_TTL_HOURS = int(os.getenv("NEWS_STOCK_TTL_HOURS", "6"))
BATCH_SIZE      = 25      # articles per LLM call
RECENT_WINDOW   = 400     # recent titles compared for near-dup detection
JACCARD_THRESH  = 0.8
MAX_AGE_DAYS    = 30
RSS_PER_QUERY   = 6

_NOISE = ["live update", "stock price today", "share price", "intraday",
          "nse bse", "today's price", "price target", "trading halt"]

MARKET_QUERIES = [
    ("Nifty 50 Sensex India stock market", "index"),
    ("Nifty Bank midcap smallcap India rally", "index"),
    ("RBI interest rate inflation Indian economy", "macro"),
    ("India government budget infrastructure capex policy", "macro"),
    ("SEBI regulation India stock market", "regulatory"),
    ("NSE BSE India company earnings results quarterly", "earnings"),
    ("India IPO listing merger acquisition", "strategic"),
    ("FII FPI DII flow India equity investment", "flows"),
    ("India IT technology Infosys TCS Wipro sector", "sector"),
    ("India pharma FMCG auto banking sector results", "sector"),
]
GLOBAL_QUERIES = [
    ("US Federal Reserve interest rate decision", "fed"),
    ("US inflation CPI jobs payrolls economy", "macro"),
    ("S&P 500 Dow Jones Nasdaq Wall Street markets", "global_markets"),
    ("US tech stocks Nvidia Apple Microsoft AI", "global_markets"),
    ("crude oil Brent WTI OPEC price", "commodities"),
    ("gold silver price safe haven", "commodities"),
    ("US dollar index DXY rupee INR exchange rate", "currency"),
    ("China economy exports trade stimulus", "china"),
    ("global geopolitics tariffs supply chain trade war", "macro"),
    ("emerging markets Asia equity foreign investment flows", "flows"),
]

_STOPWORDS = {
    "the", "a", "an", "of", "to", "in", "on", "for", "and", "or", "is", "are",
    "as", "at", "by", "with", "from", "its", "it", "be", "this", "that", "after",
    "over", "amid", "vs", "up", "down", "new", "says", "say", "will", "rs", "cr",
    "crore", "lakh", "stock", "stocks", "share", "shares", "market", "markets",
    "india", "indian", "ltd", "limited",
}

_UNIFIED_PROMPT = """You are a financial news analyst for Indian equity markets.
You receive a NUMBERED batch of news articles (headline — snippet). For each
DISTINCT, market-relevant article, return one JSON object. If several articles
cover the same event, MERGE them into one (keep the most authoritative/recent)
and report it once.

For each kept article return:
- "article_id": the input number (integer)
- "summary": a factual 1-2 sentence summary (max 40 words)
- "theme": one of [earnings, regulatory, strategic, macro, flows, index, commodities, currency, analyst_action, competitive, other]
- "impact": overall impact on the relevant Indian equities — "positive" | "negative" | "neutral"
- "timeframe": "immediate" (0-1 week) | "long_term"
- "insight": one-line investor takeaway (max 22 words) — WHAT it means and WHY
- "tags": 2-6 short lowercase tags (companies, sectors, people, topics)
- "entities": NSE-listed Indian companies the article is ABOUT or that it
  materially affects, as their common names (e.g. "Reliance Industries",
  "Infosys", "HDFC Bank"). Empty list if none specific.

Discard live price trackers, intraday tips, and pure opinion with no facts.
Return a JSON array ONLY — no markdown, no prose. If nothing is worth keeping, return [].
"""


# ── Helpers: hashing, title normalization, jaccard ──────────────────────────────
def _url_hash(url: str) -> str:
    return hashlib.sha256((url or "").encode()).hexdigest()[:24]


def _title_tokens(headline: str) -> list[str]:
    h = (headline or "").lower()
    if " - " in h:                       # strip "Headline - Source" suffix
        h = h.rsplit(" - ", 1)[0]
    h = re.sub(r"[^a-z0-9 ]+", " ", h)
    return [t for t in h.split() if t and t not in _STOPWORDS and len(t) > 1]


def normalize_title(headline: str) -> str:
    """Order-independent normalized key for exact near-duplicate matching."""
    return " ".join(sorted(set(_title_tokens(headline))))


def _jaccard(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


# ── RSS fetching ────────────────────────────────────────────────────────────────
def _fetch_rss(query: str, category: str, scope: str, max_items: int = RSS_PER_QUERY,
               query_symbol: str = "", edition: str = "IN") -> list[dict]:
    import feedparser
    cutoff = datetime.now(timezone.utc) - timedelta(days=MAX_AGE_DAYS)
    # Global news uses the US edition so genuinely-global stories surface (the IN
    # edition skews India-centric and starves the Global Macro feed).
    if edition == "US":
        loc = "hl=en-US&gl=US&ceid=US:en"
    else:
        loc = "hl=en-IN&gl=IN&ceid=IN:en"
    url = f"https://news.google.com/rss/search?q={requests.utils.quote(query)}&{loc}"
    out: list[dict] = []
    try:
        resp = requests.get(url, timeout=8, headers={"User-Agent": "Mozilla/5.0 (ERA news)"})
        feed = feedparser.parse(resp.content)
        for entry in feed.entries[:max_items * 4]:
            hl = entry.get("title", "").replace("]]>", "").strip()
            if not hl or any(kw in hl.lower() for kw in _NOISE):
                continue
            pub_str = ""
            pt = entry.get("published_parsed")
            if pt:
                try:
                    import calendar
                    pd = datetime.fromtimestamp(calendar.timegm(pt), tz=timezone.utc)
                    if pd < cutoff:
                        continue
                    pub_str = pd.strftime("%Y-%m-%d")
                except Exception:
                    pass
            source = ""
            if " - " in hl:
                hl, source = (p.strip() for p in hl.rsplit(" - ", 1))
            link = entry.get("link", "")
            if not link:
                continue
            # Best-effort article image from RSS media (Google News rarely has one;
            # captured for free now so the detail page can use it when present).
            image_url = ""
            try:
                mc = entry.get("media_content") or entry.get("media_thumbnail") or []
                if mc and isinstance(mc, list) and mc[0].get("url"):
                    image_url = mc[0]["url"]
                elif entry.get("enclosures"):
                    for enc in entry["enclosures"]:
                        if str(enc.get("type", "")).startswith("image"):
                            image_url = enc.get("href") or enc.get("url") or ""
                            break
            except Exception:
                pass
            out.append({
                "url": link, "url_hash": _url_hash(link), "headline": hl,
                "snippet": entry.get("summary", "")[:200], "source": source,
                "pub_date": pub_str, "scope": scope, "category": category,
                "query_symbol": query_symbol, "image_url": image_url,
            })
            if len(out) >= max_items:
                break
    except Exception as e:
        print(f"[news_pipeline] RSS error '{query}': {e}", flush=True)
    return out


# ── LLM ─────────────────────────────────────────────────────────────────────────
def _extract_json_array(text: str) -> list:
    text = (text or "").strip()
    if text.startswith("```"):
        text = "\n".join(text.split("\n")[1:-1]).strip()
    s, e = text.find("["), text.rfind("]")
    if s != -1 and e > s:
        text = text[s:e + 1]
    try:
        return json.loads(text)
    except Exception:
        return []


def _call_llm(prompt: str, max_tokens: int = 2200) -> str:
    """Prefer OpenAI gpt-4o-mini, else Anthropic Haiku. Returns raw text."""
    if os.getenv("OPENAI_API_KEY"):
        import openai
        client = openai.OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
        r = client.chat.completions.create(
            model="gpt-4o-mini", max_tokens=max_tokens, temperature=0.2,
            messages=[{"role": "user", "content": prompt}],
        )
        return r.choices[0].message.content or ""
    if os.getenv("ANTHROPIC_API_KEY"):
        import anthropic
        client = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
        r = client.messages.create(
            model="claude-haiku-4-5-20251001", max_tokens=max_tokens,
            messages=[{"role": "user", "content": prompt}],
        )
        return r.content[0].text or ""
    raise RuntimeError("No LLM API key (OPENAI_API_KEY / ANTHROPIC_API_KEY)")


_LONG_SUMMARY_PROMPT = """You are a senior equity research analyst writing for Indian
retail investors. Given a news headline and snippet, write a detailed but factual
markdown analysis (450-650 words). Use these sections exactly:

## Overview
2-3 sentences on what happened.

## Context & Background
Relevant background, the companies/sector involved, and why this is happening.

## Why the impact is {impact}
Explain clearly WHY the market impact is {impact} for the relevant Indian equities —
the transmission mechanism (margins, demand, regulation, sentiment, valuation, etc.).

## What to Watch
2-4 concrete things investors should monitor next.

Rules: be specific but DO NOT invent precise figures (prices, %, dates) that aren't
in the input — speak qualitatively when unsure. No preamble, no disclaimer. Markdown only.

ARTICLE
Headline: {headline}
Snippet: {snippet}
Theme: {theme} | Impact: {impact} | Source: {source} | Date: {date}
"""


def generate_long_summary(headline: str, snippet: str, impact: str = "neutral",
                          theme: str = "", source: str = "", date: str = "") -> str:
    """Lazily produce a detailed (multi-section) analysis for the news detail page."""
    prompt = _LONG_SUMMARY_PROMPT.format(
        headline=headline or "", snippet=(snippet or "")[:600],
        impact=(impact or "neutral"), theme=theme or "general",
        source=source or "", date=date or "",
    )
    return (_call_llm(prompt, max_tokens=1600) or "").strip()


def _analyze_batch(batch: list[dict]) -> dict[int, dict]:
    """One LLM call over a batch. Returns {article_id (1-based) -> analysis}."""
    listing = "\n".join(
        f"{i+1}. {a['headline']} — {a.get('snippet','')}" for i, a in enumerate(batch)
    )
    raw = _call_llm(f"{_UNIFIED_PROMPT}\n\nArticles:\n{listing}")
    out: dict[int, dict] = {}
    for item in _extract_json_array(raw):
        aid = item.get("article_id")
        if isinstance(aid, int) and 1 <= aid <= len(batch):
            out[aid] = item
    return out


# ── Symbol resolution (entity name → NSE symbol) ────────────────────────────────
def _norm_company(name: str) -> str:
    n = (name or "").lower()
    n = re.sub(r"[^a-z0-9 ]+", " ", n)
    toks = [t for t in n.split() if t not in {"ltd", "limited", "the", "and"}]
    return " ".join(toks).strip()


_resolver_cache: dict | None = None


def _build_resolver() -> dict:
    """normalized name/ticker/alias -> NSE symbol. Built once per process."""
    global _resolver_cache
    if _resolver_cache is not None:
        return _resolver_cache
    m: dict[str, str] = {}
    try:
        from db_connection import qry
        for sym, name in qry("SELECT symbol, company_name FROM companies"):
            if not sym:
                continue
            m[_norm_company(sym)] = sym
            if name:
                m[_norm_company(name)] = sym
    except Exception as e:
        print(f"[news_pipeline] resolver build error: {e}", flush=True)
    try:
        from agents.news_agent import COMPANY_ALIASES
        for tkr, friendly in COMPANY_ALIASES.items():
            m[_norm_company(friendly)] = tkr
            m[_norm_company(tkr)] = tkr
    except Exception:
        pass
    _resolver_cache = m
    return m


def _resolve_symbols(entities: list, resolver: dict) -> list[str]:
    out: list[str] = []
    for ent in entities or []:
        sym = resolver.get(_norm_company(ent if isinstance(ent, str) else ""))
        if sym and sym not in out:
            out.append(sym)
    return out


# ── Dedup (before LLM) ──────────────────────────────────────────────────────────
def _dedup_new(articles: list[dict]) -> list[dict]:
    """Drop articles already analyzed (url_hash) or near-duplicate (title_key /
    Jaccard) of an existing or earlier-in-batch article."""
    hashes = [a["url_hash"] for a in articles]
    with CacheSessionLocal() as s:
        existing_urls = set(
            s.execute(select(NewsSummary.url_hash).where(NewsSummary.url_hash.in_(hashes))).scalars()
        )
        recent_keys = list(
            s.execute(
                select(NewsSummary.title_key)
                .where(NewsSummary.title_key.isnot(None))
                .order_by(NewsSummary.created_at.desc())
                .limit(RECENT_WINDOW)
            ).scalars()
        )
    seen_keys = set(k for k in recent_keys if k)
    seen_tokensets = [set(k.split()) for k in seen_keys]

    accepted: list[dict] = []
    for a in articles:
        if a["url_hash"] in existing_urls:
            continue
        tk = normalize_title(a["headline"])
        if not tk:
            continue
        if tk in seen_keys:
            continue
        toks = set(tk.split())
        if any(_jaccard(toks, ts) >= JACCARD_THRESH for ts in seen_tokensets):
            continue
        a["title_key"] = tk
        accepted.append(a)
        seen_keys.add(tk)
        seen_tokensets.append(toks)
    return accepted


# ── Ingest log (lazy-TTL bookkeeping) ───────────────────────────────────────────
def _touch_log(session, entries: list[tuple[str, str]]):
    for symbol, scope in entries:
        stmt = pg_insert(NewsIngestLog).values(symbol=symbol, scope=scope)
        stmt = stmt.on_conflict_do_update(
            index_elements=["symbol"],
            set_={"scope": scope, "last_attempt_at": func.now()},
        )
        session.execute(stmt)


def is_stale(symbol: str) -> bool:
    """True if `symbol` has never been ingested or its last attempt is older than
    the lazy TTL. Best-effort — any error → treat as stale (allow a refresh)."""
    try:
        with CacheSessionLocal() as s:
            row = s.execute(
                select(NewsIngestLog.last_attempt_at).where(NewsIngestLog.symbol == symbol)
            ).first()
        if not row or not row[0]:
            return True
        last = row[0]
        if last.tzinfo is None:
            last = last.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - last) > timedelta(hours=NEWS_STOCK_TTL_HOURS)
    except Exception:
        return True


# ── Core ingest ─────────────────────────────────────────────────────────────────
def ingest(articles: list[dict], log_entries: list[tuple[str, str]] | None = None) -> dict:
    """Dedup → batch-analyze → persist. Each article carries its own `scope` and
    optional `query_symbol`. log_entries (symbol, scope) are always touched, even
    when 0 new articles, so quiet stocks aren't re-fetched on every view."""
    stats = {"fetched": len(articles), "new": 0, "llm_calls": 0, "links": 0}
    new = _dedup_new(articles) if articles else []

    analyzed: list[dict] = []
    if new:
        resolver = _build_resolver()
        for start in range(0, len(new), BATCH_SIZE):
            batch = new[start:start + BATCH_SIZE]
            try:
                results = _analyze_batch(batch)
                stats["llm_calls"] += 1
            except Exception as e:
                print(f"[news_pipeline] LLM batch error: {e}", flush=True)
                continue
            for i, art in enumerate(batch):
                a = results.get(i + 1)
                if not a:
                    continue
                art["_a"] = a
                art["_symbols"] = _resolve_symbols(a.get("entities"), resolver)
                if art["scope"] == "stock" and art.get("query_symbol"):
                    if art["query_symbol"] not in art["_symbols"]:
                        art["_symbols"].insert(0, art["query_symbol"])
                analyzed.append(art)

    if analyzed or log_entries:
        with CacheSessionLocal() as s:
            for art in analyzed:
                a = art["_a"]
                primary = (art.get("query_symbol")
                           or (art["_symbols"][0] if art["_symbols"] else ""))
                s.execute(
                    pg_insert(NewsSummary).values(
                        url_hash=art["url_hash"], article_url=art["url"],
                        headline=art["headline"], summary=(a.get("summary") or art["headline"])[:2000],
                        ticker=primary, sector="", model="auto",
                        source=art.get("source", ""), theme=a.get("theme"),
                        impact=a.get("impact"), timeframe=a.get("timeframe"),
                        insight=a.get("insight"), scope=art["scope"],
                        pub_date=art.get("pub_date", ""), tags=a.get("tags") or [],
                        title_key=art.get("title_key"), image_url=art.get("image_url") or None,
                    ).on_conflict_do_nothing(index_elements=["url_hash"])
                )
                for sym in art["_symbols"]:
                    s.execute(
                        pg_insert(NewsStockLink).values(
                            url_hash=art["url_hash"], symbol=sym, relevance="high",
                            impact=a.get("impact"), impact_score=None,
                        ).on_conflict_do_nothing(index_elements=["url_hash", "symbol"])
                    )
                    stats["links"] += 1
            if log_entries:
                _touch_log(s, log_entries)
            s.commit()

    stats["new"] = len(analyzed)
    return stats


# ── Scope drivers ───────────────────────────────────────────────────────────────
def ingest_market_global() -> dict:
    arts: list[dict] = []
    for q, cat in MARKET_QUERIES:
        arts += _fetch_rss(q, cat, "market")
    for q, cat in GLOBAL_QUERIES:
        arts += _fetch_rss(q, cat, "global", edition="US")
    return ingest(arts, log_entries=[("__market__", "market"), ("__global__", "global")])


def _company_name(symbol: str) -> str:
    try:
        from db_connection import qry
        rows = qry("SELECT company_name FROM companies WHERE symbol=?", [symbol])
        if rows and rows[0][0]:
            return rows[0][0]
    except Exception:
        pass
    try:
        from agents.news_agent import COMPANY_ALIASES
        return COMPANY_ALIASES.get(symbol, symbol)
    except Exception:
        return symbol


def ingest_stocks(symbols: list[str]) -> dict:
    """Fetch + ingest news for a set of stocks in ONE batched pass (cross-stock
    dedup + shared LLM batches)."""
    symbols = [s for s in dict.fromkeys(symbols) if s]   # de-dupe, keep order
    if not symbols:
        return {"fetched": 0, "new": 0, "llm_calls": 0, "links": 0}
    arts: list[dict] = []
    for sym in symbols:
        name = _company_name(sym)
        arts += _fetch_rss(f'"{name}" stock', "stock", "stock", max_items=4, query_symbol=sym)
    return ingest(arts, log_entries=[(s, "stock") for s in symbols])


def ingest_stock(ticker: str) -> dict:
    return ingest_stocks([ticker.upper().strip()])


# ── Demand-set helpers (app DB + DuckDB) ────────────────────────────────────────
def saved_symbols() -> list[str]:
    """Watchlist symbols ∪ symbols held in the latest portfolio snapshot per user.
    Reads the per-env APP DB (SessionLocal), not the shared cache DB."""
    syms: set[str] = set()
    try:
        from db.engine import SessionLocal
        from db.models import WatchlistStock, EraPortfolioSnapshot, EraPortfolioHealthSnapshot
        with SessionLocal() as s:
            syms.update(x for x in s.execute(select(WatchlistStock.symbol).distinct()).scalars() if x)
            # latest holdings/portfolio JSON per user
            for Model, col in ((EraPortfolioSnapshot, EraPortfolioSnapshot.holdings_json),
                               (EraPortfolioHealthSnapshot, EraPortfolioHealthSnapshot.portfolio_json)):
                rows = s.execute(
                    select(Model.user_id, col).order_by(Model.id.desc())
                ).all()
                seen_users: set[str] = set()
                for uid, blob in rows:
                    if uid in seen_users or not blob:
                        continue
                    seen_users.add(uid)
                    try:
                        holdings = json.loads(blob)
                        if isinstance(holdings, dict):
                            holdings = holdings.get("holdings", holdings.get("stocks", []))
                        for h in holdings or []:
                            sym = (h.get("symbol") if isinstance(h, dict) else h)
                            if sym:
                                syms.add(str(sym).upper().strip())
                    except Exception:
                        continue
    except Exception as e:
        print(f"[news_pipeline] saved_symbols error: {e}", flush=True)
    return sorted(syms)


def top_traded_symbols(n: int = 20) -> list[str]:
    """Top-N by turnover (close*volume) on the latest available trading date."""
    try:
        from db_connection import qry
        rows = qry(
            "SELECT symbol FROM prices "
            "WHERE date = (SELECT MAX(date) FROM prices) "
            "  AND close IS NOT NULL AND volume IS NOT NULL "
            "ORDER BY close * volume DESC LIMIT ?", [n]
        )
        return [r[0] for r in rows if r[0]]
    except Exception as e:
        print(f"[news_pipeline] top_traded error: {e}", flush=True)
        return []


# ── CLI (run by box crontab) ────────────────────────────────────────────────────
def _main():
    import argparse
    ap = argparse.ArgumentParser(description="ERA unified news ingestion")
    ap.add_argument("--scope", required=True,
                    choices=["market_global", "saved", "top-traded", "daily", "stock"])
    ap.add_argument("--ticker", default="")
    args = ap.parse_args()
    t0 = time.time()

    if args.scope == "market_global":
        res = ingest_market_global()
    elif args.scope == "saved":
        res = ingest_stocks(saved_symbols())
    elif args.scope == "top-traded":
        res = ingest_stocks(top_traded_symbols(20))
    elif args.scope == "daily":
        res = ingest_stocks(sorted(set(saved_symbols()) | set(top_traded_symbols(20))))
    elif args.scope == "stock":
        if not args.ticker:
            ap.error("--ticker required for --scope stock")
        res = ingest_stock(args.ticker)

    print(f"[news_pipeline] scope={args.scope} {res} in {time.time()-t0:.1f}s", flush=True)


if __name__ == "__main__":
    _main()
