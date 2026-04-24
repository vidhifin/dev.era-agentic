"""
ERA Agentic Server — FastAPI entrypoint.
Runs on localhost:5050 and serves the Chrome extension.

Routes:
  GET  /health           — server health check
  GET  /holdings         — raw Zerodha holdings list
  POST /synthesize       — main pipeline: ticker → full card payload
"""

import asyncio
import os
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional

load_dotenv()

from agents import news_agent, reddit_agent, market_agent, portfolio_agent, macro_agent
from data_sources.nse import get_company_profile, get_basic_financials
from data_sources.zerodha import get_holdings, get_holding_for_ticker
from synthesizer import run as synthesize

app = FastAPI(title="ERA Agentic Server", version="2.0.0")

# Allow requests from the Chrome extension (chrome-extension://* origin)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


class SynthesizeRequest(BaseModel):
    ticker: str
    company_name: Optional[str] = None
    zerodha_access_token: Optional[str] = None


@app.get("/health")
def health():
    """Quick health check — confirms server is running and env vars are set."""
    return {
        "status": "ok",
        "anthropic_key": bool(os.getenv("ANTHROPIC_API_KEY")),
        "finnhub_key": bool(os.getenv("FINNHUB_API_KEY")),
        "zerodha_key": bool(os.getenv("ZERODHA_API_KEY")),
    }


@app.get("/holdings")
def holdings(access_token: Optional[str] = None):
    """Returns raw Zerodha holdings list. access_token can be passed as query param."""
    data = get_holdings(access_token)
    return {"holdings": data}


@app.get("/api/portfolio/status")
def portfolio_status(access_token: Optional[str] = None):
    """
    Legacy endpoint — supports the era-market Chrome extension.
    Returns holdings in the same format as the original ERA server.
    """
    data = get_holdings(access_token)
    return {"status": "ok", "holdings": data}


@app.post("/synthesize")
async def synthesize_ticker(req: SynthesizeRequest):
    """
    Main pipeline. Runs all four agents in parallel, then synthesizes.
    Returns a full CardPayload for the Chrome extension to render.
    """
    ticker = req.ticker.upper().strip()
    if not ticker:
        raise HTTPException(status_code=400, detail="ticker is required")

    # Run all data fetching concurrently (profile first to get sector for macro_agent)
    loop = asyncio.get_event_loop()
    (
        news_result,
        reddit_result,
        market_result,
        portfolio_result,
        profile,
        financials,
    ) = await asyncio.gather(
        loop.run_in_executor(None, news_agent.run, ticker, req.company_name),
        loop.run_in_executor(None, reddit_agent.run, ticker, req.company_name),
        loop.run_in_executor(None, market_agent.run, ticker),
        loop.run_in_executor(None, portfolio_agent.run, ticker, req.zerodha_access_token),
        loop.run_in_executor(None, get_company_profile, ticker),
        loop.run_in_executor(None, get_basic_financials, ticker),
    )

    company_name = req.company_name or profile.get("name") or ticker
    nse_sector   = profile.get("sector", "")

    # Macro agent runs after profile (needs sector); still async via executor
    macro_result = await loop.run_in_executor(
        None, macro_agent.run, ticker, nse_sector
    )

    card = synthesize(
        ticker=ticker,
        company_name=company_name,
        news=news_result,
        reddit=reddit_result,
        market=market_result,
        portfolio=portfolio_result,
        financials=financials,
        macro=macro_result,
    )

    return card.model_dump()


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="127.0.0.1", port=5050, reload=True)
