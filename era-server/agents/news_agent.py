"""
News Agent — thin shim over the unified pipeline (news_pipeline.py).

Per-ticker RSS fetching + per-ticker LLM analysis + pickle file caching were
RETIRED: news is now fetched once and analyzed once into shared Postgres
(deduped by url_hash + title), and linked to stocks via news_stock_links.

`run(ticker)` now just READS the stored, stock-linked insights and kicks a
non-blocking background refresh when the ticker is stale (lazy TTL). Its return
type (list[NewsInsight]) is unchanged, so callers (the /analyze synthesis
pipeline) keep working.
"""
from typing import Optional
from pydantic import BaseModel


# Kept here because news_pipeline imports it for entity→symbol resolution.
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


class NewsInsight(BaseModel):
    headline: str
    theme: str
    impact: str
    timeframe: str
    insight: str
    url: str = ""
    pub_date: str = ""


def _read_insights(symbol: str, limit: int = 6) -> list[NewsInsight]:
    """Read stored, stock-linked news for a symbol from the shared store."""
    from db.engine import CacheSessionLocal
    from db.models import NewsSummary, NewsStockLink
    from sqlalchemy import select
    out: list[NewsInsight] = []
    try:
        with CacheSessionLocal() as s:
            rows = s.execute(
                select(NewsSummary)
                .join(NewsStockLink, NewsStockLink.url_hash == NewsSummary.url_hash)
                .where(NewsStockLink.symbol == symbol)
                .order_by(NewsSummary.pub_date.desc(), NewsSummary.created_at.desc())
                .limit(limit)
            ).scalars().all()
        for r in rows:
            out.append(NewsInsight(
                headline=r.headline or "",
                theme=r.theme or "other",
                impact=r.impact or "neutral",
                timeframe=r.timeframe or "immediate",
                insight=r.insight or (r.summary or ""),
                url=r.article_url or "",
                pub_date=r.pub_date or "",
            ))
    except Exception as e:
        print(f"[NewsAgent] read error for {symbol}: {e}", flush=True)
    return out


def run(ticker: str, company_name: Optional[str] = None) -> list[NewsInsight]:
    """Return stored news insights for a ticker; refresh in the background if
    the ticker's last ingest is older than the lazy TTL. Never blocks on
    RSS/LLM (the /analyze pipeline runs this synchronously in an executor)."""
    sym = (ticker or "").upper().strip()
    if not sym:
        return []
    try:
        import news_pipeline
        if news_pipeline.is_stale(sym):
            import threading
            threading.Thread(
                target=lambda: _safe_ingest(sym), daemon=True
            ).start()
        return _read_insights(sym)
    except Exception as e:
        print(f"[NewsAgent] run error for {sym}: {e}", flush=True)
        return []


def _safe_ingest(symbol: str):
    try:
        import news_pipeline
        news_pipeline.ingest_stock(symbol)
    except Exception as e:
        print(f"[NewsAgent] background ingest error for {symbol}: {e}", flush=True)
