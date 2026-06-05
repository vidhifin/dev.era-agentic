"""
ERA Unified Server — FastAPI entrypoint.
Runs on localhost:5050.

Serves:
  Chrome extension card pipeline  →  POST /synthesize
  Plotly stock dashboard          →  GET  /
  ERA chat interface              →  GET  /era
  DuckDB stock + portfolio data   →  GET  /api/stock/{ticker}, /api/symbols, …
  Zerodha OAuth flow              →  GET  /zerodha/login, /zerodha/callback, …
  ERA chat (Claude + DuckDB)      →  POST /api/era/chat
  Data explorer                   →  GET  /explore
"""

import asyncio
import os
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse
from pydantic import BaseModel
from typing import Optional

# Load .env — search era-server/, era-agentic/, ERA/ and load ALL levels.
# Keys are spread across files (e.g. OPENAI_API_KEY in ERA/.env,
# ANTHROPIC_API_KEY in era-server/.env), so we must not stop at the first hit.
_HERE = Path(__file__).parent
_loaded_any = False
for _env_candidate in [_HERE / ".env", _HERE.parent / ".env", _HERE.parent.parent / ".env"]:
    if _env_candidate.exists():
        load_dotenv(_env_candidate, override=False)  # nearest file wins
        _loaded_any = True
if not _loaded_any:
    load_dotenv()  # fallback: search from cwd

# ── Sub-routers (new unified modules) ────────────────────────────────────────
from db_routes            import router as db_router
from zerodha_oauth        import router as zerodha_router
from chat_route           import router as chat_router
from valuation_route      import router as valuation_router
from nse_ingest_route     import router as nse_ingest_router
from feedback_route       import router as feedback_router
from screen_route         import router as screen_router
from google_auth_route    import router as google_auth_router
from waitlist_route       import router as waitlist_router
from broker_connect_route  import router as broker_connect_router
from analyst_friend_route  import router as analyst_friend_router
from recommendations_route import router as recommendations_router
from doc_chat_route        import router as doc_chat_router
from promise_score_route   import router as promise_score_router
from guidance_route        import router as guidance_router
from analytics_route            import router as analytics_router
from investor_discovery_route   import router as investor_discovery_router
from sotp_segments_route        import router as sotp_segments_router
from sector_hub_route           import router as sector_hub_router
from macro_analysis_route       import router as macro_analysis_router
from watchlist_route            import router as watchlist_router
from db_connection              import db_available, qry, get_sector

# ── Original agents ───────────────────────────────────────────────────────────
from agents import news_agent, reddit_agent, market_agent, portfolio_agent, macro_agent
from data_sources.nse     import get_company_profile, get_basic_financials
from data_sources.zerodha import get_holdings, get_status, _load_env
from synthesizer          import run as synthesize

# ── HTML file locations ───────────────────────────────────────────────────────
# uvicorn WatchFiles sets __file__ in various ways depending on how the child
# process is spawned.  Rather than trusting __file__, locate the project root
# by searching upward from multiple candidates for a known marker file
# (stock_analyzer.html lives in era-agentic/, never inside era-server/).
def _find_project_root() -> Path:
    """Return the era-agentic/ directory regardless of __file__ weirdness."""
    import os
    candidates: list[Path] = []
    try:
        candidates.append(Path(__file__).resolve().parent.parent)   # resolved
    except Exception:
        pass
    try:
        candidates.append(Path(os.path.abspath(__file__)).parent.parent)  # abspath
    except Exception:
        pass
    try:
        candidates.append(Path.cwd().parent)   # CWD is era-server/, parent is era-agentic/
        candidates.append(Path.cwd())
    except Exception:
        pass
    candidates.append(Path("/home/ubuntu/era-agentic"))   # known EC2 path

    for c in candidates:
        if (c / "stock_analyzer.html").exists():
            return c
    return candidates[0]   # best-effort fallback

_PROJECT_DIR    = _find_project_root()
_ERA_SERVER_DIR = _PROJECT_DIR / "era-server"

def _html(name: str) -> Path:
    """Resolve path to a static HTML file in the project root."""
    return _PROJECT_DIR / name


# ── Production config (injected into HTML at serve time) ─────────────────────
# Set these in .env for production:
#   FINRPT_BASE_URL  = https://era.fintervue.com/report   (or your Vercel URL)
#   ALLOWED_ORIGIN   = https://era.fintervue.com
_FINRPT_BASE = os.getenv("FINRPT_BASE_URL", "http://localhost:3000")


# ── In-memory HTML cache (keyed by path → (mtime, rendered_bytes)) ────────────
# Avoids reading + string-manipulating 643 KB on every page load.
# Invalidates automatically when the file is updated on disk.
_html_cache: dict = {}

def _serve_html(path: Path) -> HTMLResponse:
    """
    Serve an HTML file with ERA runtime config injected just before </head>.
    Result is cached in memory and invalidated on file modification.
    GZipMiddleware compresses the response transparently.
    Cache-Control: public, max-age=300 lets the browser cache for 5 minutes —
    safe because the HTML is identical across ticker changes (ticker is a URL param
    read by JS at runtime, not baked into the HTML).
    """
    mtime = path.stat().st_mtime
    entry = _html_cache.get(str(path))
    if entry is None or entry[0] != mtime:
        html = path.read_text(encoding="utf-8")
        cfg  = (
            f'<script>window._ERA_CFG=({{"reportBase":"{_FINRPT_BASE}"}});</script>\n'
        )
        html = html.replace("</head>", cfg + "</head>", 1)
        _html_cache[str(path)] = (mtime, html)
    else:
        html = entry[1]
    return HTMLResponse(
        content=html,
        # no-cache → browser revalidates every load, so a deploy is visible
        # immediately (the in-memory mtime cache above still avoids re-reading
        # the 643 KB file on every request, so this costs almost nothing).
        headers={"Cache-Control": "no-cache"},
    )


app = FastAPI(title="ERA Unified Server", version="3.0.0")

# GZip compression — applied to all text/html and application/json responses >= 500 bytes.
# stock_analyzer.html:  643 KB → ~150 KB  (76% reduction)
# /api/stock JSON:      ~80 KB  → ~15 KB   (81% reduction)
# Must be added BEFORE CORS so it wraps the full response stack.
app.add_middleware(GZipMiddleware, minimum_size=500)

app.add_middleware(
    CORSMiddleware,
    allow_origins=([os.getenv("ALLOWED_ORIGIN", "*")] if os.getenv("ALLOWED_ORIGIN") else ["*"]),
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

# ── Include sub-routers ───────────────────────────────────────────────────────
app.include_router(db_router)
app.include_router(zerodha_router)
app.include_router(chat_router)
app.include_router(valuation_router)
app.include_router(nse_ingest_router)
app.include_router(feedback_router)
app.include_router(screen_router)
app.include_router(google_auth_router)
app.include_router(waitlist_router)
app.include_router(broker_connect_router)
app.include_router(analyst_friend_router)
app.include_router(recommendations_router)
app.include_router(doc_chat_router)
app.include_router(promise_score_router)
app.include_router(guidance_router)
app.include_router(analytics_router)
app.include_router(investor_discovery_router)
app.include_router(sotp_segments_router)
app.include_router(sector_hub_router)
app.include_router(macro_analysis_router)
app.include_router(watchlist_router)


# ══════════════════════════════════════════════════════════════════════════════
#  HTML VIEWS
# ══════════════════════════════════════════════════════════════════════════════
@app.get("/watchlist")
def watchlist_page():
    """Serve the user watchlist page."""
    p = _html("watchlist.html")
    if p.exists():
        return _serve_html(p)
    return JSONResponse({"error": "watchlist.html not found"}, status_code=404)


@app.get("/login")
def login_page():
    """Serve the ERA login / role-selection page."""
    p = _html("login.html")
    if p.exists():
        return FileResponse(str(p))
    # Expose _PROJECT_DIR in error so we can diagnose path resolution issues
    return JSONResponse(
        {"error": f"login.html not found. _PROJECT_DIR={_PROJECT_DIR!r} exists={_PROJECT_DIR.exists()}"},
        status_code=404,
    )


@app.get("/auth/google/callback")
def google_callback():
    """Serve the OAuth callback page (handles the redirect from Google)."""
    p = _html("auth_callback.html")
    if p.exists():
        return FileResponse(str(p))
    return JSONResponse({"error": "auth_callback.html not found in project root"}, status_code=404)


@app.get("/auth/google/callback")
def google_callback():
    """Serve the OAuth callback page (handles the redirect from Google)."""
    p = _html("auth_callback.html")
    if p.exists():
        return FileResponse(str(p))
    return JSONResponse({"error": "auth_callback.html not found in project root"}, status_code=404)


@app.get("/")
def index(request: Request, key: str = None):
    """
    / with key   → stock dashboard (existing behaviour — ticker links use this)
    / without key → landing page
    """
    if key:
        p = _html("stock_analyzer.html")
        if p.exists():
            return _serve_html(p)
        return JSONResponse({"error": "stock_analyzer.html not found"}, status_code=404)
    # No key — show landing page
    p = _html("landing.html")
    if p.exists():
        return FileResponse(str(p))
    return RedirectResponse("/login")


@app.get("/dashboard")
def dashboard(request: Request, key: str = None):
    """Explicit /dashboard route — same as / with key."""
    if not key:
        return RedirectResponse("/login")
    p = _html("stock_analyzer.html")
    if p.exists():
        return _serve_html(p)
    return JSONResponse({"error": "stock_analyzer.html not found"}, status_code=404)


@app.get("/era")
def era_chat_page():
    """Serve the ERA chat interface."""
    p = _html("era_chat.html")
    if p.exists():
        return FileResponse(str(p))
    return JSONResponse({"error": "era_chat.html not found in project root"}, status_code=404)


@app.get("/brokers-page")
def brokers_html_page():
    """Serve the broker connection management page (alias — /brokers is handled by router)."""
    p = _html("broker_connect.html")
    if p.exists():
        return FileResponse(str(p))
    return JSONResponse({"error": "broker_connect.html not found in project root"}, status_code=404)


@app.get("/waitlist")
def waitlist_page():
    """Serve the ERA waitlist registration page."""
    p = _html("waitlist.html")
    if p.exists():
        return FileResponse(str(p))
    return JSONResponse({"error": "waitlist.html not found in project root"}, status_code=404)


@app.get("/waitlist/status")
def waitlist_status_page():
    """Serve the ERA waitlist live-tracker page."""
    p = _html("waitlist_status.html")
    if p.exists():
        return FileResponse(str(p))
    return JSONResponse({"error": "waitlist_status.html not found in project root"}, status_code=404)


# ══════════════════════════════════════════════════════════════════════════════
#  PORTFOLIO STATUS  (Zerodha connection check)
# ══════════════════════════════════════════════════════════════════════════════
@app.get("/api/portfolio/status")
def portfolio_status():
    """
    Proper Zerodha connection check — calls Kite /user/profile to verify token.
    Used by both era_chat.html and the Chrome extension popup.
    """
    result = get_status()
    # Chrome extension popup expects "connected" + "user_name"
    # era_chat.html expects "connected"
    return result


# ══════════════════════════════════════════════════════════════════════════════
#  HEALTH  — stats cached at startup so /health always returns instantly
#  (MotherDuck COUNT queries over 9.5M rows can take 10-30s, exceeding the
#   JS fetch timeout and making the dashboard think the server is down)
# ══════════════════════════════════════════════════════════════════════════════
_health_cache: dict = {
    "db_rows":     0,
    "companies":   0,
    "fin_records": 0,
    "newest_date": None,
    "loaded":      False,
}

def _warm_health_cache():
    """Run once in a background thread at startup — fills _health_cache."""
    import threading
    def _run():
        if not db_available():
            return
        try:
            r = qry("SELECT COUNT(*) FROM prices")
            _health_cache["db_rows"] = r[0][0] if r else 0
        except Exception:
            pass
        try:
            r = qry("SELECT COUNT(*) FROM companies")
            _health_cache["companies"] = r[0][0] if r else 0
        except Exception:
            pass
        try:
            r = qry("SELECT COUNT(*) FROM financials")
            _health_cache["fin_records"] = r[0][0] if r else 0
        except Exception:
            pass
        try:
            r = qry("SELECT MAX(date) FROM prices")
            _health_cache["newest_date"] = str(r[0][0]) if r and r[0][0] else None
        except Exception:
            pass
        _health_cache["loaded"] = True
        print(f"[health] cache warmed — {_health_cache['db_rows']:,} price rows, "
              f"newest: {_health_cache['newest_date']}", flush=True)
    threading.Thread(target=_run, daemon=True).start()

# Kick off cache warming as soon as the module loads
_warm_health_cache()


def _install_cron():
    """
    Auto-install ERA cron jobs on first startup (Linux/macOS only).
    Runs era_cron_setup.sh in a background thread so it never blocks the server.
    Safe on every restart — the script is idempotent (rewrites a labelled block).
    Skipped silently on Windows or if the script is missing.
    """
    import platform
    import subprocess
    import threading

    def _run():
        if platform.system() == "Windows":
            return  # cron doesn't exist on Windows — skip silently
        script = _ERA_SERVER_DIR / "era_cron_setup.sh"
        if not script.exists():
            print("[cron] era_cron_setup.sh not found — skipping cron install", flush=True)
            return
        try:
            result = subprocess.run(
                ["bash", str(script)],
                cwd=str(_ERA_SERVER_DIR),
                capture_output=True,
                text=True,
                timeout=30,
            )
            if result.returncode == 0:
                print("[cron] cron jobs installed/verified ✓", flush=True)
            else:
                print(f"[cron] era_cron_setup.sh exited {result.returncode}: {result.stderr.strip()}", flush=True)
        except Exception as e:
            print(f"[cron] cron install failed (non-fatal): {e}", flush=True)

    threading.Thread(target=_run, daemon=True).start()

_install_cron()


_RSS_REFRESH_INTERVAL = 180  # 3 min


def _warm_news_caches():
    """Background thread that refreshes the Google-News RSS cache every 3 min
    so it never goes cold for a user. RSS fetching is free (no API cost), so
    the first user load only ever pays the fast per-article GPT calls.
    Runs once immediately at startup, then every _RSS_REFRESH_INTERVAL seconds."""
    import threading
    def _run():
        while True:
            try:
                for q, _cat in (_MARKET_NEWS_QUERIES + _GLOBAL_NEWS_QUERIES):
                    _fetch_market_rss(q, 3, force=True)   # force refresh _rss_cache
                print("[news] RSS caches refreshed", flush=True)
            except Exception as e:
                print(f"[news] RSS refresh failed (non-fatal): {e}", flush=True)
            _time_mod.sleep(_RSS_REFRESH_INTERVAL)
    threading.Thread(target=_run, daemon=True).start()

# ── Broker DB: migrate existing KITE_ACCESS_TOKEN from .env → DB ─────────────
def _migrate_broker_tokens():
    """One-time: copy KITE_ACCESS_TOKEN from .env to era_broker.db for admin user."""
    try:
        from broker_auth import migrate_kite_env_token
        admin_email = os.getenv("ERA_ADMIN_EMAIL", "era-local-user")
        migrate_kite_env_token(admin_email=admin_email)
    except Exception as e:
        print(f"[broker] Migration skipped: {e}", flush=True)

_migrate_broker_tokens()


@app.get("/analytics")
def analytics_dashboard(key: str = ""):
    """Admin analytics dashboard — served as HTML page."""
    if key != os.getenv("ADMIN_KEY", "Admin123"):
        return HTMLResponse("<h3 style='font-family:sans-serif;padding:40px'>Unauthorized</h3>", status_code=403)
    return _serve_html(_html("analytics_dashboard.html"))


@app.get("/health")
def health():
    from db_connection import DB_PATH
    db_ok = db_available()

    # Fast connectivity ping (SELECT 1 is instant even on MotherDuck)
    db_live = False
    if db_ok:
        try:
            qry("SELECT 1")
            db_live = True
        except Exception:
            db_live = False

    return {
        "status":        "ok",
        "anthropic_key":  bool(os.getenv("ANTHROPIC_API_KEY")),
        "zerodha_key":    bool(os.getenv("KITE_API_KEY")),
        "db_available":   db_ok,
        "db_live":        db_live,
        "db_path":        DB_PATH or "not found",
        # Serve cached stats (populated by background thread at startup)
        "db_rows":        _health_cache["db_rows"],
        "companies":      _health_cache["companies"],
        "fin_records":    _health_cache["fin_records"],
        "newest_date":    _health_cache["newest_date"],
        "stats_ready":    _health_cache["loaded"],
    }


# ══════════════════════════════════════════════════════════════════════════════
#  CHROME EXTENSION  —  synthesize pipeline (unchanged)
# ══════════════════════════════════════════════════════════════════════════════
class SynthesizeRequest(BaseModel):
    ticker:               str
    company_name:         Optional[str] = None
    zerodha_access_token: Optional[str] = None


@app.post("/synthesize")
async def synthesize_ticker(req: SynthesizeRequest):
    """
    Main Chrome-extension pipeline.
    Runs all agents in parallel, then synthesizes into a CardPayload.
    """
    ticker = req.ticker.upper().strip()
    if not ticker:
        raise HTTPException(status_code=400, detail="ticker is required")

    loop = asyncio.get_event_loop()
    (
        news_result,
        reddit_result,
        market_result,
        portfolio_result,
        profile,
        financials,
    ) = await asyncio.gather(
        loop.run_in_executor(None, news_agent.run,      ticker, req.company_name),
        loop.run_in_executor(None, reddit_agent.run,    ticker, req.company_name),
        loop.run_in_executor(None, market_agent.run,    ticker),
        loop.run_in_executor(None, portfolio_agent.run, ticker, req.zerodha_access_token),
        loop.run_in_executor(None, get_company_profile, ticker),
        loop.run_in_executor(None, get_basic_financials,ticker),
    )

    company_name = req.company_name or profile.get("name") or ticker

    # ── Sector: companies table (authoritative) → FALLBACK_SECTORS → NSE profile ──
    # NSE profile returns industry strings ("Computers - Software & Consulting"),
    # not the sector strings our KB understands. Always prefer the DB companies table.
    nse_sector = ""
    if db_available():
        try:
            _sec_rows = qry("SELECT sector FROM companies WHERE symbol=?", [ticker])
            if _sec_rows and _sec_rows[0][0]:
                nse_sector = _sec_rows[0][0]
        except Exception:
            pass
    if not nse_sector:
        nse_sector = get_sector(ticker, None) or profile.get("sector", "") or ""

    # ── Market price fallback: if yfinance returned ₹0, use last DuckDB price ─
    # market_result is a Pydantic MarketContext object — use attribute access
    if (not market_result.stock_price) and db_available():
        try:
            rows = qry(
                "SELECT close FROM prices WHERE symbol=? ORDER BY date DESC LIMIT 1",
                [ticker]
            )
            if rows and rows[0][0]:
                market_result = market_result.model_copy(
                    update={"stock_price": float(rows[0][0])}
                )
        except Exception:
            pass

    try:
        macro_result = await loop.run_in_executor(
            None, macro_agent.run, ticker, nse_sector
        )
    except Exception as _macro_err:
        import traceback
        print(f"[MacroAgent] RUNTIME ERROR for {ticker}:\n{traceback.format_exc()}", flush=True)
        from agents.macro_agent import MacroContext
        macro_result = MacroContext(
            sector_key="broad_market", sector_label="Broad Market",
            active_events=[], net_signal="neutral", net_score=0.0,
            immediate_view="Macro data temporarily unavailable.",
            medium_term_view="", primary_risks=[], primary_tailwinds=[],
            cascade_warnings=[],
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


# ══════════════════════════════════════════════════════════════════════════════
#  MARKET NEWS  (Google News RSS → Claude Haiku insights)
# ══════════════════════════════════════════════════════════════════════════════
import time as _time_mod
import json as _json_mod

_market_news_cache: dict = {"ts": 0.0, "data": None}
_MARKET_NEWS_TTL = 900  # 15 min

_MARKET_NEWS_QUERIES = [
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

_GLOBAL_NEWS_QUERIES = [
    ("US Federal Reserve interest rate decision", "fed"),
    ("S&P 500 Dow Jones Wall Street markets", "global_markets"),
    ("crude oil Brent WTI OPEC price", "commodities"),
    ("US dollar index DXY rupee INR", "currency"),
    ("China economy exports trade", "china"),
]

_GLOBAL_NEWS_PROMPT = """You are a financial analyst. The articles below are global news events.
For each DISTINCT event that could materially affect Indian equity markets:
1. Categorise: fed | global_markets | commodities | currency | china | other
2. Assess impact on Indian equities: positive / negative / neutral
3. Timeframe: immediate (0-1 week) or long_term (beyond 1 week)
4. Write ONE concise insight (max 22 words) explaining WHY it matters for Indian markets specifically.

DEDUPLICATION RULE: If multiple articles cover the same event, report it ONLY ONCE.

Return a JSON array only — no markdown. Maximum 6 items. Format:
[
  {
    "article_id": <integer>,
    "headline": "<original headline>",
    "theme": "<theme>",
    "impact": "<positive|negative|neutral>",
    "timeframe": "<immediate|long_term>",
    "insight": "<one-line insight for Indian investors>"
  }
]
If no articles are worth keeping, return []."""

_MARKET_NEWS_PROMPT = """You are a financial news analyst specialising in Indian equity markets.

You will receive a batch of news headlines with their article numbers. For each DISTINCT news event that is genuinely market-moving:
1. Categorise the news theme: one of [earnings, regulatory, strategic, macro, flows, index, other]
2. Assess impact on Indian equities overall: positive / negative / neutral
3. Assess time horizon: immediate (0-1 week) or long_term (beyond 1 week)
4. Write a single concise insight (max 22 words) that tells an investor WHAT this means — include WHY it matters.

DEDUPLICATION RULE: If multiple articles cover the same event, report it ONLY ONCE using the most recent/authoritative version.

CONFLICT RESOLUTION RULE: If two articles directly contradict each other on the same topic (e.g. one says "rates to rise", another says "rates to stay low"), DO NOT include both. Pick the more recent article (higher article number = more recent). If you cannot determine recency, pick the one from a more authoritative source (RBI, SEBI, government over opinion pieces). Never show contradictory signals on the same topic.

Return a JSON array only — no explanation, no markdown. Maximum 12 items. Use the article_id field to map back metadata. Format:
[
  {
    "article_id": <integer — the number from the input>,
    "headline": "<original headline>",
    "theme": "<theme>",
    "impact": "<positive|negative|neutral>",
    "timeframe": "<immediate|long_term>",
    "insight": "<your one-line investor insight>"
  }
]

Filter out: live price trackers, intraday tips, non-market content, opinion pieces with no factual basis.
If no articles are worth keeping, return [].
"""


_rss_cache: dict = {}        # query → {"ts": float, "data": list}
_RSS_CACHE_TTL = 600         # 10 min


def _fetch_market_rss(query: str, max_items: int = 5, force: bool = False) -> list:
    # Serve from short-lived cache to avoid re-hitting Google News on every load
    _now = _time_mod.time()
    _c = _rss_cache.get(query)
    if not force and _c and _now - _c["ts"] < _RSS_CACHE_TTL:
        return _c["data"][:max_items]
    try:
        import feedparser
        import requests as _req
        import calendar
        from datetime import datetime, timezone, timedelta

        _NOISE = ["live update", "stock price today", "share price", "intraday", "nse bse price"]
        _CUTOFF = datetime.now(timezone.utc) - timedelta(days=30)

        url = f"https://news.google.com/rss/search?q={_req.utils.quote(query)}&hl=en-IN&gl=IN&ceid=IN:en"
        # Fetch with an explicit timeout (feedparser.parse(url) has none and can hang)
        try:
            resp = _req.get(url, timeout=6,
                            headers={"User-Agent": "Mozilla/5.0 (ERA news fetcher)"})
            feed = feedparser.parse(resp.content)
        except Exception as _fe:
            print(f"[market-news] RSS timeout/error for '{query}': {_fe}", flush=True)
            return []
        out = []
        for entry in feed.entries[:max_items * 3]:
            hl = entry.get("title", "").replace("]]>", "").strip()
            if not hl or any(kw in hl.lower() for kw in _NOISE):
                continue

            # Parse publication date — skip articles older than 30 days
            pub_date = None
            pub_str  = ""
            pt = entry.get("published_parsed")
            if pt:
                try:
                    pub_date = datetime.fromtimestamp(calendar.timegm(pt), tz=timezone.utc)
                    if pub_date < _CUTOFF:
                        continue
                    pub_str = pub_date.strftime("%-d %b %Y")
                except Exception:
                    pass

            # Extract source name from title suffix "Headline - Source Name"
            source = ""
            if " - " in hl:
                parts = hl.rsplit(" - ", 1)
                hl     = parts[0].strip()
                source = parts[1].strip()

            out.append({
                "headline": hl,
                "snippet":  entry.get("summary", "")[:180],
                "url":      entry.get("link", ""),
                "pub_date": pub_str,
                "source":   source,
            })
            if len(out) >= max_items * 3:
                break
        _rss_cache[query] = {"ts": _now, "data": out}
        return out[:max_items]
    except Exception as e:
        print(f"[market-news] RSS error for '{query}': {e}", flush=True)
        return []


_USER_DB_PATH = _ERA_SERVER_DIR / "era_user.db"

def _get_top_viewed_tickers(n: int = 5, user_id: str = "") -> list[dict]:
    """Return top-N tickers by most recent click from era_stock_views, optionally filtered by user."""
    import sqlite3 as _sq
    if not _USER_DB_PATH.exists():
        return []
    try:
        con = _sq.connect(str(_USER_DB_PATH))
        if user_id:
            rows = con.execute(
                "SELECT ticker, COUNT(*) as cnt FROM era_stock_views "
                "WHERE ticker IS NOT NULL AND ticker != '' AND user_id=? "
                "GROUP BY ticker ORDER BY MAX(ts) DESC LIMIT ?", (user_id, n)
            ).fetchall()
        else:
            rows = con.execute(
                "SELECT ticker, COUNT(*) as cnt FROM era_stock_views "
                "WHERE ticker IS NOT NULL AND ticker != '' "
                "GROUP BY ticker ORDER BY MAX(ts) DESC LIMIT ?", (n,)
            ).fetchall()
        con.close()
        return [{"ticker": r[0], "views": r[1]} for r in rows]
    except Exception as e:
        print(f"[my-stock-news] DB read error: {e}", flush=True)
        return []


_my_stock_news_cache: dict = {}  # keyed by user_id → {"ts": float, "data": dict}
_MY_STOCK_NEWS_TTL = 900  # 15 min


@app.get("/api/my-stock-news")
async def get_my_stock_news(request: Request, force: int = 0):
    global _my_stock_news_cache
    now = _time_mod.time()
    user_id = request.cookies.get("era_user_email", "") or "anon"
    cached = _my_stock_news_cache.get(user_id)
    if not force and cached and now - cached["ts"] < _MY_STOCK_NEWS_TTL:
        return JSONResponse(cached["data"])

    top_tickers = _get_top_viewed_tickers(10, user_id if user_id != "anon" else "")
    if not top_tickers:
        return JSONResponse({"tickers": [], "news": {}})

    # Filter to only valid NSE stock tickers (must exist in companies table)
    if db_available():
        valid = set()
        try:
            rows = qry("SELECT symbol FROM companies WHERE symbol IN ({})".format(
                ",".join("?" * len(top_tickers))
            ), [e["ticker"] for e in top_tickers])
            valid = {r[0].upper() for r in rows}
        except Exception:
            valid = set()
        top_tickers = [e for e in top_tickers if e["ticker"].upper() in valid][:5]

    if not top_tickers:
        return JSONResponse({"tickers": [], "news": {}, "flat_news": []})

    async def _fetch_ticker(ticker):
        try:
            insights = await asyncio.to_thread(news_agent.run, ticker)
            return ticker, [i.model_dump() for i in insights]
        except Exception as e:
            print(f"[my-stock-news] news_agent error for {ticker}: {e}", flush=True)
            return ticker, []

    pairs = await asyncio.gather(*[_fetch_ticker(e["ticker"]) for e in top_tickers])
    result_news = {t: news for t, news in pairs}

    # Flatten all news with ticker info, sort by pub_date DESC (latest first),
    # then by ticker order (most recently viewed first)
    ticker_order = {e["ticker"]: i for i, e in enumerate(top_tickers)}
    flat_news = []
    for ticker, news_items in result_news.items():
        for item in news_items:
            item["ticker"] = ticker
            flat_news.append(item)

    flat_news.sort(key=lambda x: (
        x.get("pub_date", "") or "0000-00-00",          # newest first (will be reversed)
        -ticker_order.get(x.get("ticker"), 999)         # most recently viewed ticker first (negated so reverse makes it ascending)
    ), reverse=True)

    # Keep both flat list and map structure for backward compatibility with frontend
    result = {
        "tickers": top_tickers,
        "news": result_news,
        "flat_news": flat_news,  # new: all news sorted by date+recency
        "fetched_at": int(now)
    }
    _my_stock_news_cache[user_id] = {"ts": now, "data": result}
    return JSONResponse(result)


@app.get("/api/my-stock-news/stream")
async def stream_my_stock_news(request: Request, force: int = 0):
    """Stream news one ticker at a time so the UI can show results progressively."""
    import json as _j

    async def _generate():
        user_id = request.cookies.get("era_user_email", "") or "anon"
        top_tickers = _get_top_viewed_tickers(10, user_id if user_id != "anon" else "")

        if not top_tickers:
            yield f"data: {_j.dumps({'status': 'done'})}\n\n"
            return

        # Filter to valid NSE tickers only
        if db_available():
            try:
                rows = qry("SELECT symbol FROM companies WHERE symbol IN ({})".format(
                    ",".join("?" * len(top_tickers))
                ), [e["ticker"] for e in top_tickers])
                valid = {r[0].upper() for r in rows}
                top_tickers = [e for e in top_tickers if e["ticker"].upper() in valid][:5]
            except Exception:
                top_tickers = top_tickers[:5]

        if not top_tickers:
            yield f"data: {_j.dumps({'status': 'done'})}\n\n"
            return

        # Fetch all tickers CONCURRENTLY, collect all items, sort by pub_date desc
        async def _fetch(ticker):
            try:
                insights = await asyncio.to_thread(news_agent.run, ticker)
                return ticker, insights
            except Exception as e:
                print(f"[my-stock-news-stream] error for {ticker}: {e}", flush=True)
                return ticker, []

        tasks = [asyncio.create_task(_fetch(tk["ticker"])) for tk in top_tickers]
        all_items = []
        for fut in asyncio.as_completed(tasks):
            ticker, insights = await fut
            for i in insights:
                d = i.model_dump()
                d["ticker"] = ticker
                all_items.append(d)

        # Sort by pub_date descending (most recent first across all tickers)
        all_items.sort(key=lambda x: x.get("pub_date") or "", reverse=True)

        for d in all_items:
            yield f"data: {_j.dumps({'ticker': d['ticker'], 'item': d, 'status': 'ok'})}\n\n"
            await asyncio.sleep(0)

        yield f"data: {_j.dumps({'status': 'done'})}\n\n"

    return StreamingResponse(
        _generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
    )


async def _fetch_rss_parallel(queries_with_categories, max_items=3):
    """Fetch all RSS feeds concurrently."""
    async def _one(query, category):
        arts = await asyncio.to_thread(_fetch_market_rss, query, max_items)
        for a in arts:
            a["category"] = category
        return arts

    batches = await asyncio.gather(*[_one(q, c) for q, c in queries_with_categories], return_exceptions=True)
    return [art for batch in batches if isinstance(batch, list) for art in batch]


_ARTICLE_ANALYSE_PROMPT = """\
You are a financial analyst for Indian equity markets.
Analyse this ONE news headline and return ONLY a JSON object (no markdown):
{{
  "theme": "<{theme_choices}>",
  "impact": "<positive|negative|neutral>",
  "timeframe": "<immediate|long_term>",
  "insight": "<max 22 words — what this means for Indian investors and WHY>"
}}
Headline: {headline}
Snippet: {snippet}"""

_ARTICLE_ANALYSE_PROMPT_GLOBAL = """\
You are a financial analyst. Analyse this ONE global news headline for its impact on Indian equity markets.
Return ONLY a JSON object (no markdown):
{{
  "theme": "<fed|global_markets|commodities|currency|china|other>",
  "impact": "<positive|negative|neutral>",
  "timeframe": "<immediate|long_term>",
  "insight": "<max 22 words — why this matters specifically for Indian markets>"
}}
Headline: {headline}
Snippet: {snippet}"""


async def _analyse_article(oa, article: dict, prompt_tpl: str, theme_choices: str) -> dict | None:
    """Call GPT-4o mini for a single article. Returns enriched dict or None on failure."""
    try:
        prompt = prompt_tpl.format(
            headline=article["headline"],
            snippet=article.get("snippet", "")[:200],
            theme_choices=theme_choices,
        )
        resp = await oa.chat.completions.create(
            model="gpt-4o-mini",
            max_tokens=120,
            messages=[{"role": "user", "content": prompt}],
        )
        raw = resp.choices[0].message.content.strip()
        if raw.startswith("```"):
            raw = "\n".join(raw.split("\n")[1:-1]).strip()
        parsed = _json_mod.loads(raw)
        return {
            "headline":  article["headline"],
            "theme":     parsed.get("theme", article.get("category", "other")),
            "impact":    parsed.get("impact", "neutral"),
            "timeframe": parsed.get("timeframe", "immediate"),
            "insight":   parsed.get("insight", article["headline"][:80]),
            "url":       article.get("url", ""),
            "pub_date":  article.get("pub_date", ""),
            "source":    article.get("source", ""),
        }
    except Exception as e:
        print(f"[article-analyse] GPT error: {e}", flush=True)
        return {
            "headline":  article["headline"],
            "theme":     article.get("category", "other"),
            "impact":    "neutral",
            "timeframe": "immediate",
            "insight":   article["headline"][:80],
            "url":       article.get("url", ""),
            "pub_date":  article.get("pub_date", ""),
            "source":    article.get("source", ""),
        }


@app.get("/api/market-news")
async def get_market_news(request: Request, force: int = 0):
    """SSE stream — one event per article as each GPT call returns."""
    import json as _j

    async def _generate():
        global _market_news_cache
        now = _time_mod.time()

        # Serve cached items one by one with small delay for visual streaming
        if not force and _market_news_cache["data"] and now - _market_news_cache["ts"] < _MARKET_NEWS_TTL:
            for item in _market_news_cache["data"].get("items", []):
                yield f"data: {_j.dumps({'item': item, 'status': 'ok'})}\n\n"
                await asyncio.sleep(0.08)
            yield f"data: {_j.dumps({'status': 'done'})}\n\n"
            return

        all_articles = await _fetch_rss_parallel(_MARKET_NEWS_QUERIES, max_items=3)
        if not all_articles:
            yield f"data: {_j.dumps({'status': 'done'})}\n\n"
            return

        # Deduplicate headlines
        seen, deduped = set(), []
        for a in all_articles:
            if a["headline"] not in seen:
                seen.add(a["headline"])
                deduped.append(a)
        articles = deduped[:12]

        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            for a in articles:
                item = {"headline": a["headline"], "theme": a.get("category", "other"),
                        "impact": "neutral", "timeframe": "immediate",
                        "insight": a["headline"][:80], "url": a.get("url", ""),
                        "pub_date": a.get("pub_date", ""), "source": a.get("source", "")}
                yield f"data: {_j.dumps({'item': item, 'status': 'ok'})}\n\n"
                await asyncio.sleep(0)
            yield f"data: {_j.dumps({'status': 'done'})}\n\n"
            return

        from openai import AsyncOpenAI
        oa = AsyncOpenAI(api_key=api_key)
        tasks = [
            asyncio.create_task(_analyse_article(
                oa, a, _ARTICLE_ANALYSE_PROMPT,
                "earnings|regulatory|strategic|macro|flows|index|other"
            ))
            for a in articles
        ]
        collected = []
        for fut in asyncio.as_completed(tasks):
            item = await fut
            if item:
                collected.append(item)
                yield f"data: {_j.dumps({'item': item, 'status': 'ok'})}\n\n"
                await asyncio.sleep(0)

        _market_news_cache = {"ts": now, "data": {"items": collected, "fetched_at": int(now)}}
        yield f"data: {_j.dumps({'status': 'done'})}\n\n"

    return StreamingResponse(
        _generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
    )


_global_news_cache: dict = {"ts": 0.0, "data": None}
_GLOBAL_NEWS_TTL = 900  # 15 min


@app.get("/api/global-news")
async def get_global_news(request: Request, force: int = 0):
    """SSE stream — one event per article as each GPT call returns."""
    import json as _j

    async def _generate():
        global _global_news_cache
        now = _time_mod.time()

        if not force and _global_news_cache["data"] and now - _global_news_cache["ts"] < _GLOBAL_NEWS_TTL:
            for item in _global_news_cache["data"].get("items", []):
                yield f"data: {_j.dumps({'item': item, 'status': 'ok'})}\n\n"
                await asyncio.sleep(0.08)
            yield f"data: {_j.dumps({'status': 'done'})}\n\n"
            return

        all_articles = await _fetch_rss_parallel(_GLOBAL_NEWS_QUERIES, max_items=3)
        if not all_articles:
            yield f"data: {_j.dumps({'status': 'done'})}\n\n"
            return

        seen, deduped = set(), []
        for a in all_articles:
            if a["headline"] not in seen:
                seen.add(a["headline"])
                deduped.append(a)
        articles = deduped[:8]

        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            for a in articles:
                item = {"headline": a["headline"], "theme": a.get("category", "other"),
                        "impact": "neutral", "timeframe": "immediate",
                        "insight": a["headline"][:80], "url": a.get("url", ""),
                        "pub_date": a.get("pub_date", ""), "source": a.get("source", "")}
                yield f"data: {_j.dumps({'item': item, 'status': 'ok'})}\n\n"
                await asyncio.sleep(0)
            yield f"data: {_j.dumps({'status': 'done'})}\n\n"
            return

        from openai import AsyncOpenAI
        oa = AsyncOpenAI(api_key=api_key)
        tasks = [
            asyncio.create_task(_analyse_article(
                oa, a, _ARTICLE_ANALYSE_PROMPT_GLOBAL, "fed|global_markets|commodities|currency|china|other"
            ))
            for a in articles
        ]
        collected = []
        for fut in asyncio.as_completed(tasks):
            item = await fut
            if item:
                collected.append(item)
                yield f"data: {_j.dumps({'item': item, 'status': 'ok'})}\n\n"
                await asyncio.sleep(0)

        _global_news_cache = {"ts": now, "data": {"items": collected, "fetched_at": int(now)}}
        yield f"data: {_j.dumps({'status': 'done'})}\n\n"

    return StreamingResponse(
        _generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
    )


# ══════════════════════════════════════════════════════════════════════════════
#  SECTOR NEWS — SSE streaming, GPT-4o mini plain-language summaries
# ══════════════════════════════════════════════════════════════════════════════

_SECTOR_DEFS = [
    {"sector": "Banking & Finance",   "icon": "🏦", "key": "banking",
     "queries": ["India banking HDFC ICICI SBI RBI lending NPA results", "India NBFC fintech lending sector"]},
    {"sector": "IT & Technology",     "icon": "💻", "key": "it",
     "queries": ["India IT TCS Infosys Wipro HCL technology exports sector results"]},
    {"sector": "FMCG & Consumer",     "icon": "🛒", "key": "fmcg",
     "queries": ["India FMCG consumer HUL ITC Nestle Dabur Britannia rural demand"]},
    {"sector": "Pharma & Healthcare", "icon": "💊", "key": "pharma",
     "queries": ["India pharma healthcare Sun Cipla DrReddy USFDA approval results"]},
    {"sector": "Oil & Energy",        "icon": "⛽", "key": "energy",
     "queries": ["India oil gas energy Reliance ONGC BPCL crude sector"]},
    {"sector": "Metals & Mining",     "icon": "⚒️", "key": "metals",
     "queries": ["India metals steel Tata Steel JSW SAIL iron ore mining sector"]},
    {"sector": "Automobiles",         "icon": "🚗", "key": "auto",
     "queries": ["India automobile Tata Motors Maruti Mahindra Hero Honda EV sales sector"]},
    {"sector": "Infrastructure",      "icon": "🏗️", "key": "infra",
     "queries": ["India infrastructure L&T capex construction real estate sector"]},
]

_sector_news_cache: dict = {}   # key → {"ts": float, "data": dict}
_SECTOR_NEWS_TTL = 900          # 15 min

_SECTOR_SUMMARY_PROMPT = (
    "You are a financial news analyst for Indian equity markets. "
    "Write in PLAIN ENGLISH for retail investors — no jargon.\n\n"
    "Below are today's top news headlines for the {sector} sector.\n\n"
    "Your job:\n"
    "1. Write a 2-sentence plain-English summary of what is happening in this sector TODAY.\n"
    "2. For EACH article, write:\n"
    "   - A 12-word (max) plain-English explanation of what it means for investors.\n"
    "   - The impact on the stock/sector: positive / negative / neutral\n\n"
    "CONSISTENCY RULE: the impact for each item MUST directly reflect the headline content. "
    "Beat expectations → positive. Rising costs or falling margins → negative. "
    "Do NOT apply macro inferences that contradict the headline text.\n\n"
    "Return ONLY valid JSON (no markdown):\n"
    '{{"summary": "<2 sentences>", '
    '"items": [{{"article_id": 1, "plain_insight": "<12 words max>", "impact": "positive|negative|neutral"}}]}}\n'
    'If no relevant news: {{"summary": "No significant news for this sector today.", "items": []}}'
)


# Map DB sector names → SECTOR_DEF keys (DB uses different naming than our display names)
_DB_SECTOR_TO_KEY: dict[str, str] = {
    "financial services": "banking",
    "banking":            "banking",
    "information technology": "it",
    "technology":         "it",
    "fast moving consumer goods": "fmcg",
    "fmcg":               "fmcg",
    "consumer staples":   "fmcg",
    "pharmaceuticals":    "pharma",
    "healthcare":         "pharma",
    "hospital & healthcare": "pharma",
    "oil & gas":          "energy",
    "power":              "energy",
    "energy":             "energy",
    "metals & mining":    "metals",
    "metals":             "metals",
    "mining":             "metals",
    "automobile":         "auto",
    "auto components":    "auto",
    "automobiles":        "auto",
    "capital goods":      "infra",
    "infrastructure":     "infra",
    "realty":             "infra",
    "construction":       "infra",
}


def _get_user_sector_preferences(user_id: str) -> set[str]:
    """Return set of SECTOR_DEF keys (e.g. 'banking', 'it') from user's recently viewed stocks."""
    if not user_id:
        return set()
    try:
        tickers = _get_top_viewed_tickers(20, user_id)
        keys = set()
        for tk in tickers:
            ticker = tk.get("ticker", "")
            if not ticker or not db_available():
                continue
            rows = qry("SELECT sector FROM companies WHERE symbol = ?", [ticker.upper()])
            if rows and rows[0][0]:
                db_sec = rows[0][0].lower().strip()
                k = _DB_SECTOR_TO_KEY.get(db_sec)
                if k:
                    keys.add(k)
        return keys
    except Exception as e:
        print(f"[sector-prefs] error: {e}", flush=True)
        return set()


@app.get("/api/sector-news/stream")
async def stream_sector_news(request: Request, force: int = 0):
    import json as _j
    import time as _t

    async def _generate():
        now = _t.time()
        openai_key = os.getenv("OPENAI_API_KEY")
        user_id = request.cookies.get("era_user_email", "")
        user_sectors = _get_user_sector_preferences(user_id)

        # Reorder sectors: user's relevant sectors first (by key match), then others
        ordered_defs = sorted(
            _SECTOR_DEFS,
            key=lambda sd: (sd["key"] not in user_sectors, _SECTOR_DEFS.index(sd))
        )
        print(f"[sector-news] user_sectors={user_sectors} → order={[s['key'] for s in ordered_defs]}", flush=True)

        from openai import AsyncOpenAI
        oa = AsyncOpenAI(api_key=openai_key) if openai_key else None

        # Process one sector end to end: RSS → GPT → event dict (or None if empty)
        async def _process_sector(sd):
            key = sd["key"]

            cached = _sector_news_cache.get(key)
            if not force and cached and now - cached["ts"] < _SECTOR_NEWS_TTL:
                return cached["data"]

            # Fetch all RSS queries for this sector concurrently
            rss_results = await asyncio.gather(
                *[asyncio.to_thread(_fetch_market_rss, q, 3) for q in sd["queries"]]
            )
            articles = [a for arts in rss_results for a in arts]
            seen, deduped = set(), []
            for a in articles:
                if a["headline"] not in seen:
                    seen.add(a["headline"])
                    deduped.append(a)
            articles = deduped[:5]

            if not articles:
                return None

            if not oa:
                items = [{"headline": a["headline"],
                          "plain_insight": a["headline"][:80],
                          "url": a.get("url", ""), "pub_date": a.get("pub_date", ""),
                          "source": a.get("source", "")}
                         for a in articles]
                event = {"sector": sd["sector"], "icon": sd["icon"], "key": key,
                         "summary": f"Top stories from the {sd['sector']} sector.",
                         "impact": "neutral", "items": items, "status": "ok"}
                _sector_news_cache[key] = {"ts": now, "data": event}
                return event

            articles_text = "\n".join(
                [f"{i+1}. {a['headline']} — {a.get('snippet','')[:150]}"
                 for i, a in enumerate(articles)]
            )
            try:
                resp = await oa.chat.completions.create(
                    model="gpt-4o-mini",
                    max_tokens=500,
                    response_format={"type": "json_object"},
                    messages=[{
                        "role": "user",
                        "content": _SECTOR_SUMMARY_PROMPT.format(sector=sd["sector"])
                                   + f"\n\nArticles:\n{articles_text}"
                    }],
                )
                parsed = _j.loads(resp.choices[0].message.content)
                items = []
                for item in parsed.get("items", []):
                    aid = item.get("article_id", 0)
                    src = articles[aid - 1] if 1 <= aid <= len(articles) else {}
                    items.append({
                        "headline":      src.get("headline", ""),
                        "plain_insight": item.get("plain_insight", ""),
                        "impact":        item.get("impact", "neutral"),
                        "url":           src.get("url", ""),
                        "pub_date":      src.get("pub_date", ""),
                        "source":        src.get("source", ""),
                    })
                pos = sum(1 for i in items if i.get("impact") == "positive")
                neg = sum(1 for i in items if i.get("impact") == "negative")
                sector_impact = "positive" if pos > neg else "negative" if neg > pos else "neutral"
                event = {"sector": sd["sector"], "icon": sd["icon"], "key": key,
                         "summary": parsed.get("summary", ""),
                         "impact":  sector_impact,
                         "items": items, "status": "ok"}
            except Exception as exc:
                print(f"[sector-news] GPT error for {key}: {exc}", flush=True)
                items = [{"headline": a["headline"], "plain_insight": a["headline"][:80],
                          "url": a.get("url", ""), "pub_date": a.get("pub_date", ""),
                          "source": a.get("source", "")}
                         for a in articles]
                event = {"sector": sd["sector"], "icon": sd["icon"], "key": key,
                         "summary": f"Top stories from the {sd['sector']} sector.",
                         "impact": "neutral", "items": items, "status": "ok"}

            _sector_news_cache[key] = {"ts": now, "data": event}
            return event

        # Two concurrent phases so preferred sectors render first but everything
        # runs in parallel (total ≈ slowest single sector, not the sum).
        preferred = [sd for sd in ordered_defs if sd["key"] in user_sectors]
        rest      = [sd for sd in ordered_defs if sd["key"] not in user_sectors]

        for phase in (preferred, rest):
            if not phase:
                continue
            tasks = [asyncio.create_task(_process_sector(sd)) for sd in phase]
            for fut in asyncio.as_completed(tasks):
                event = await fut
                if event:
                    yield f"data: {_j.dumps(event)}\n\n"
                    await asyncio.sleep(0)

        yield f"data: {_j.dumps({'status': 'done'})}\n\n"

    return StreamingResponse(
        _generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
    )


# ── On-demand news summarizer ─────────────────────────────────────────────────

class _NewsSummarizeReq(BaseModel):
    url: str
    headline: str
    insight: str = ""   # short pre-existing insight (context for Claude)
    ticker: str = ""
    sector: str = ""


_SUMMARIZE_PROMPT = """You summarize ONE Indian stock-market news item for a retail investor.

Headline: {headline}
Brief analyst note: {insight}

Strict rules:
- Use ONLY facts stated in the headline and note above. Never add numbers, comparisons, expectations, causes, or outcomes that are not explicitly given. In particular, never claim a result "beat expectations", was "more than expected", or "than initially thought" unless the text literally says so.
- Be terse: 1–2 sentences, 40 words maximum. No filler phrases such as "this means", "as a result", "suggesting that", or "investors should watch".
- Plain English, no jargon, no bullet points, no labels, no speculation about what happens next.
- If only a headline is provided (no real note), simply restate it in one clear sentence — do not invent analysis.

Return the summary text only."""


_ARTICLE_SUMMARIZE_PROMPT = """You summarize ONE Indian stock-market news article for a retail investor.

Headline: {headline}

Article:
{body}

Rules:
- Summarize the article in 2-3 sentences, 60 words maximum.
- Use ONLY facts stated in the article above. Do not add numbers, comparisons, or claims not present in the text.
- Plain English, no jargon, no bullet points, no labels, no advice or speculation.

Return the summary text only."""


def _fetch_article_body(url: str, max_chars: int = 6000):
    """Resolve a Google-News redirect token to the real publisher URL and extract
    the article body via trafilatura. Returns clean text (truncated) or None when
    decode/fetch/extract fails (e.g. JS-rendered or bot-blocked sites ~25% of the
    time) — the caller then falls back to a headline-only summary."""
    try:
        real = url
        if "news.google.com" in url:
            from googlenewsdecoder import gnewsdecoder
            dec = gnewsdecoder(url, interval=1)
            real = dec.get("decoded_url") if isinstance(dec, dict) else None
            if not real:
                return None
        import trafilatura
        html = trafilatura.fetch_url(real)
        if not html:
            return None
        text = trafilatura.extract(html, include_comments=False, include_tables=False)
        if text and len(text) > 200:
            return text[:max_chars]
    except Exception as _e:
        print(f"[news-summarize] body fetch failed: {_e}", flush=True)
    return None


@app.post("/api/news/summarize")
async def summarize_news_item(req: _NewsSummarizeReq):
    """
    On-demand AI summary for a single news article. Decodes the Google-News
    link, extracts the real article body (trafilatura), and summarizes it with
    GPT-4o-mini. Cached in news_cache.duckdb (one summary per article URL).
    """
    from news_summaries_db import get_summary, save_summary

    if not req.url:
        raise HTTPException(status_code=400, detail="url is required")

    cached = get_summary(req.url)
    if cached:
        return JSONResponse({"summary": cached, "cached": True})

    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise HTTPException(status_code=502, detail="OPENAI_API_KEY not set — news summaries unavailable")
    model = "gpt-4o-mini"

    # Try to fetch the real article body (decode Google token → trafilatura).
    # Summarize the actual article when we get it; otherwise fall back to the
    # headline + snippet (~25% of sources are JS-rendered or block scrapers).
    body = await asyncio.to_thread(_fetch_article_body, req.url)
    if body:
        print(f"[news-summarize] body extracted ({len(body)} chars) — summarizing article", flush=True)
        prompt = _ARTICLE_SUMMARIZE_PROMPT.format(headline=req.headline, body=body)
    else:
        print("[news-summarize] no body — headline-only fallback", flush=True)
        prompt = _SUMMARIZE_PROMPT.format(
            headline=req.headline,
            insight=req.insight or "(none)",
        )

    try:
        from openai import AsyncOpenAI
        client = AsyncOpenAI(api_key=api_key)
        msg = await client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.3,
            max_tokens=150,
        )
        summary = msg.choices[0].message.content.strip()
        print(f"[news-summarize] OK via {model} (cached=False)", flush=True)
    except Exception as e:
        print(f"[news-summarize] GPT error: {e}", flush=True)
        raise HTTPException(status_code=502, detail=f"News summary failed: {e}")

    save_summary(req.url, req.headline, summary,
                 ticker=req.ticker, sector=req.sector, model=model)
    return JSONResponse({"summary": summary, "cached": False})


# Pre-warm news caches at startup (must come after all news endpoints are defined)
_warm_news_caches()

# ── Pre-warm investor portfolio fallbacks at startup ─────────────────────────
# Runs in a background daemon thread — server starts immediately, portfolios
# are fetched from SEC EDGAR and saved as static fallbacks in the background.
# Skips any investor whose static file is < 90 days old.
def _warm_portfolios():
    try:
        from prewarm_portfolios import prewarm_all
        prewarm_all()
    except Exception as e:
        print(f"[prewarm] portfolio pre-warm failed: {e}", flush=True)

import threading as _threading
_threading.Thread(target=_warm_portfolios, daemon=True, name="prewarm-portfolios").start()


# ══════════════════════════════════════════════════════════════════════════════
#  WEEKLY PICKS SCHEDULER
#  Runs in a background thread — no cron/launchd setup needed on any device.
#  Fires every Monday between 08:00–09:00 IST (02:30–03:30 UTC).
#  Uses a sentinel file (weekly_picks_last_run.txt) to avoid double-firing
#  if the server restarts mid-Monday.
# ══════════════════════════════════════════════════════════════════════════════

def _weekly_picks_scheduler():
    """
    Background thread: wakes every 30 minutes, checks if it's Monday in the
    08:00–09:00 IST window, and runs the weekly picks engine if not already
    done this week.
    """
    import threading
    import time as _t
    from datetime import datetime, timezone, timedelta, date

    # IST = UTC + 5:30
    _IST_OFFSET = timedelta(hours=5, minutes=30)

    # NSE holidays — keeps server from running picks on market holidays
    _HOLIDAYS = {
        date(2025, 1, 26), date(2025, 2, 26), date(2025, 3, 14),
        date(2025, 3, 31), date(2025, 4, 10), date(2025, 4, 14),
        date(2025, 4, 18), date(2025, 5, 1),  date(2025, 8, 15),
        date(2025, 8, 27), date(2025, 10, 2), date(2025, 10, 20),
        date(2025, 10, 21),date(2025, 11, 5), date(2025, 12, 25),
        date(2026, 1, 26), date(2026, 2, 26), date(2026, 3, 20),
        date(2026, 4, 3),  date(2026, 4, 14), date(2026, 4, 21),
        date(2026, 5, 1),  date(2026, 8, 15), date(2026, 9, 16),
        date(2026, 10, 2), date(2026, 11, 9), date(2026, 11, 10),
        date(2026, 12, 25),
    }

    _SENTINEL = _ERA_SERVER_DIR / "weekly_picks_last_run.txt"

    def _last_run_week() -> str:
        """Return ISO week string (YYYY-Www) of the last successful run, or ''."""
        try:
            return _SENTINEL.read_text().strip()
        except Exception:
            return ""

    def _mark_run(monday: date):
        try:
            _SENTINEL.write_text(monday.isoformat())
        except Exception as e:
            print(f"[weekly-sched] Could not write sentinel: {e}", flush=True)

    def _run_loop():
        print("[weekly-sched] Scheduler started — checks every 30 min", flush=True)
        while True:
            try:
                now_ist  = datetime.now(timezone.utc) + _IST_OFFSET
                today    = now_ist.date()
                hour_ist = now_ist.hour

                # Only act on Mondays, between 08:00–09:00 IST, not a holiday
                if today.weekday() == 0 and hour_ist == 8 and today not in _HOLIDAYS:
                    monday = today
                    if _last_run_week() != monday.isoformat():
                        print(
                            f"[weekly-sched] Monday {monday} — firing weekly picks engine",
                            flush=True,
                        )
                        try:
                            import sys as _sys
                            _srv = str(_ERA_SERVER_DIR)
                            if _srv not in _sys.path:
                                _sys.path.insert(0, _srv)
                            from run_weekly_picks import run as _run_picks
                            _run_picks(force=False)
                            _mark_run(monday)
                            print(f"[weekly-sched] Picks run complete for {monday}", flush=True)
                        except Exception as e:
                            print(f"[weekly-sched] Picks run failed: {e}", flush=True)
                    else:
                        print(
                            f"[weekly-sched] Already ran for week of {monday} — skipping",
                            flush=True,
                        )
            except Exception as e:
                print(f"[weekly-sched] Loop error (non-fatal): {e}", flush=True)

            _t.sleep(30 * 60)   # check every 30 minutes

    threading.Thread(target=_run_loop, daemon=True, name="weekly-picks-sched").start()


_weekly_picks_scheduler()


# ══════════════════════════════════════════════════════════════════════════════
#  LEGACY  —  raw holdings list (used by older extension versions)
# ══════════════════════════════════════════════════════════════════════════════
@app.get("/holdings")
def holdings_raw(access_token: Optional[str] = None):
    data = get_holdings(access_token)
    return {"holdings": data}


if __name__ == "__main__":
    import uvicorn
    # Pass `app` object directly (not "main:app" string) so uvicorn does NOT
    # re-import main.py as a fresh module.  When passed as a string, uvicorn
    # calls importlib.import_module("main") which re-evaluates _PROJECT_DIR in
    # a new module context where __file__ may resolve differently.  Passing the
    # object reuses the already-initialised app and its captured _PROJECT_DIR.
    print(f"[ERA] Starting uvicorn. _PROJECT_DIR={_PROJECT_DIR!r}", flush=True)
    uvicorn.run(app, host="0.0.0.0", port=5050, reload=False)
