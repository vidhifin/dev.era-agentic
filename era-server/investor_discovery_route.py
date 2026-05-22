"""
ERA Investment Discovery  —  /api/investors, /api/strategies
Serves static metadata from knowledge/ JSON files.
Lightweight — no DB, no AI calls. Phase 2 will add live portfolio fetching.
"""

import json
import logging
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import JSONResponse

log = logging.getLogger("investor_discovery")

router = APIRouter()

# ── Knowledge base paths ──────────────────────────────────────────────────────
_HERE      = Path(__file__).parent
_INVESTORS = _HERE / "knowledge" / "investors.json"
_STRATEGIES = _HERE / "knowledge" / "strategies.json"


def _load(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        return {"error": str(e)}


# ── /api/investors ────────────────────────────────────────────────────────────
@router.get("/api/investors")
def list_investors(region: str = None):
    """
    Returns all investor metadata.
    Optional ?region=india or ?region=global filter.
    """
    data = _load(_INVESTORS)
    if isinstance(data, dict) and "error" in data:
        return JSONResponse(data, status_code=500)
    if region:
        data = [i for i in data if i.get("region", "").lower() == region.lower()]
    # Strip internal-only fields before sending to client
    safe = []
    for inv in data:
        safe.append({k: v for k, v in inv.items() if k != "query"})
    return {"investors": safe, "total": len(safe)}


@router.get("/api/investors/{slug}")
def get_investor(slug: str):
    """Returns full metadata for a single investor by slug."""
    data = _load(_INVESTORS)
    if isinstance(data, dict) and "error" in data:
        return JSONResponse(data, status_code=500)
    for inv in data:
        if inv.get("slug") == slug:
            return inv
    return JSONResponse({"error": f"Investor '{slug}' not found"}, status_code=404)


@router.get("/api/investors/{slug}/query")
def get_investor_query(slug: str):
    """
    Returns the prebuilt screener query for a given investor.
    Frontend uses this to auto-fill the screener input.
    """
    data = _load(_INVESTORS)
    if isinstance(data, dict) and "error" in data:
        return JSONResponse(data, status_code=500)
    for inv in data:
        if inv.get("slug") == slug:
            return {
                "slug":     slug,
                "name":     inv.get("name"),
                "query_nl": inv.get("query_nl"),
                "query":    inv.get("query"),
            }
    return JSONResponse({"error": f"Investor '{slug}' not found"}, status_code=404)


@router.get("/api/investors/{slug}/portfolio")
def get_investor_portfolio(slug: str, refresh: bool = False):
    """
    Phase 2: Returns live portfolio holdings for an investor.
    Tries cache → live scrape (Dataroma / Screener.in) → static JSON fallback.
    Pass ?refresh=true to force a fresh scrape.
    """
    # Verify investor exists
    inv_data = _load(_INVESTORS)
    if isinstance(inv_data, dict) and "error" in inv_data:
        return JSONResponse(inv_data, status_code=500)
    investor = next((i for i in inv_data if i.get("slug") == slug), None)
    if not investor:
        return JSONResponse({"error": f"Investor '{slug}' not found"}, status_code=404)

    try:
        from portfolio_scraper import get_portfolio, enrich_with_prices
        portfolio = get_portfolio(slug, force_refresh=refresh)
        if not portfolio:
            return JSONResponse(
                {"error": "No portfolio data available", "slug": slug},
                status_code=404
            )
        portfolio = enrich_with_prices(portfolio)
        portfolio["_meta"] = {
            "investor_name": investor.get("name"),
            "region":        investor.get("region"),
            "refreshed":     refresh,
        }
        return portfolio
    except Exception as e:
        log.error("[portfolio endpoint] %s: %s", slug, e)
        return JSONResponse(
            {"error": "Portfolio fetch failed", "detail": str(e), "slug": slug},
            status_code=500
        )


# ── /api/strategies ───────────────────────────────────────────────────────────
@router.get("/api/strategies")
def list_strategies(category: str = None):
    """
    Returns all strategy metadata.
    Optional ?category=fundamental|quantitative|technical|blended|quality|growth|income filter.
    """
    data = _load(_STRATEGIES)
    if isinstance(data, dict) and "error" in data:
        return JSONResponse(data, status_code=500)
    if category:
        data = [s for s in data if s.get("category", "").lower() == category.lower()]
    return {"strategies": data, "total": len(data)}


@router.get("/api/strategies/{strategy_id}")
def get_strategy(strategy_id: str):
    """Returns full metadata for a single strategy by id."""
    data = _load(_STRATEGIES)
    if isinstance(data, dict) and "error" in data:
        return JSONResponse(data, status_code=500)
    for s in data:
        if s.get("id") == strategy_id:
            return s
    return JSONResponse({"error": f"Strategy '{strategy_id}' not found"}, status_code=404)


@router.get("/api/strategies/{strategy_id}/query")
def get_strategy_query(strategy_id: str):
    """Returns the prebuilt NL screener query for a strategy."""
    data = _load(_STRATEGIES)
    if isinstance(data, dict) and "error" in data:
        return JSONResponse(data, status_code=500)
    for s in data:
        if s.get("id") == strategy_id:
            return {
                "id":       strategy_id,
                "title":    s.get("title"),
                "query_nl": s.get("query_nl"),
                "query":    s.get("query"),
            }
    return JSONResponse({"error": f"Strategy '{strategy_id}' not found"}, status_code=404)
