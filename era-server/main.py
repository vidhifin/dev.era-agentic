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
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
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


# ══════════════════════════════════════════════════════════════════════════════
#  HTML VIEWS
# ══════════════════════════════════════════════════════════════════════════════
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


def _warm_news_caches():
    """Pre-fetch news endpoints in a background thread so the first dashboard
    load doesn't pay the cold-cache cost (~10-30s for 5 ticker news fetches
    + Claude Haiku market-news analysis)."""
    import threading
    def _run():
        try:
            import asyncio as _asyncio
            loop = _asyncio.new_event_loop()
            _asyncio.set_event_loop(loop)
            loop.run_until_complete(_asyncio.gather(
                get_market_news(),
                get_global_news(force=0),
                return_exceptions=True,
            ))
            loop.close()
            print("[news] caches warmed at startup", flush=True)
        except Exception as e:
            print(f"[news] cache warm failed (non-fatal): {e}", flush=True)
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


def _fetch_market_rss(query: str, max_items: int = 5) -> list:
    try:
        import feedparser
        import requests as _req
        import calendar
        from datetime import datetime, timezone, timedelta

        _NOISE = ["live update", "stock price today", "share price", "intraday", "nse bse price"]
        _CUTOFF = datetime.now(timezone.utc) - timedelta(days=30)

        url = f"https://news.google.com/rss/search?q={_req.utils.quote(query)}&hl=en-IN&gl=IN&ceid=IN:en"
        feed = feedparser.parse(url)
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
            if len(out) >= max_items:
                break
        return out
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

    top_tickers = _get_top_viewed_tickers(5, user_id if user_id != "anon" else "")
    if not top_tickers:
        return JSONResponse({"tickers": [], "news": {}})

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


async def _fetch_rss_parallel(queries_with_categories, max_items=3):
    """Fetch all RSS feeds concurrently."""
    async def _one(query, category):
        arts = await asyncio.to_thread(_fetch_market_rss, query, max_items)
        for a in arts:
            a["category"] = category
        return arts

    batches = await asyncio.gather(*[_one(q, c) for q, c in queries_with_categories], return_exceptions=True)
    return [art for batch in batches if isinstance(batch, list) for art in batch]


@app.get("/api/market-news")
async def get_market_news():
    global _market_news_cache
    now = _time_mod.time()
    if _market_news_cache["data"] and now - _market_news_cache["ts"] < _MARKET_NEWS_TTL:
        return JSONResponse(_market_news_cache["data"])

    all_articles = await _fetch_rss_parallel(_MARKET_NEWS_QUERIES, max_items=3)

    if not all_articles:
        return JSONResponse({"items": [], "error": "No articles fetched"})

    # Build indexed article list (1-based) for Haiku — newer articles have higher IDs
    articles_text = "\n".join(
        [f"{i+1}. [{a['category']}] {a['headline']} — {a['snippet']}"
         for i, a in enumerate(all_articles)]
    )

    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        items = [
            {"headline": a["headline"], "theme": a.get("category"), "impact": "neutral",
             "timeframe": "immediate", "insight": a["headline"][:80],
             "url": a.get("url", ""), "pub_date": a.get("pub_date", ""), "source": a.get("source", "")}
            for a in all_articles[:8]
        ]
        return JSONResponse({"items": items})

    try:
        import anthropic as _ant
        client = _ant.Anthropic(api_key=api_key)
        resp = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=1800,
            messages=[{"role": "user", "content": f"{_MARKET_NEWS_PROMPT}\n\nArticles:\n{articles_text}"}],
        )
        raw = resp.content[0].text.strip()
        if raw.startswith("```"):
            raw = "\n".join(raw.split("\n")[1:-1]).strip()
        start, end = raw.find("["), raw.rfind("]")
        if start != -1 and end > start:
            raw = raw[start:end + 1]
        parsed = _json_mod.loads(raw)

        # Map article_id back to url / pub_date / source
        for item in parsed:
            aid = item.pop("article_id", None)
            if aid and 1 <= aid <= len(all_articles):
                src = all_articles[aid - 1]
                item["url"]      = src.get("url", "")
                item["pub_date"] = src.get("pub_date", "")
                item["source"]   = src.get("source", "")
            else:
                # Fuzzy fallback by headline match
                hl = item.get("headline", "")
                item["url"] = ""; item["pub_date"] = ""; item["source"] = ""
                for a in all_articles:
                    words = set(hl.lower().split()[:5])
                    if len(words & set(a["headline"].lower().split())) >= 3:
                        item["url"]      = a.get("url", "")
                        item["pub_date"] = a.get("pub_date", "")
                        item["source"]   = a.get("source", "")
                        break

        result = {"items": parsed, "fetched_at": int(now)}
        _market_news_cache = {"ts": now, "data": result}
        return JSONResponse(result)
    except Exception as e:
        print(f"[market-news] Claude error: {e}", flush=True)
        fallback = [
            {"headline": a["headline"], "theme": a["category"], "impact": "neutral",
             "timeframe": "immediate", "insight": a["headline"][:80],
             "url": a.get("url", ""), "pub_date": a.get("pub_date", ""), "source": a.get("source", "")}
            for a in all_articles[:8]
        ]
        return JSONResponse({"items": fallback, "error": str(e)})


_global_news_cache: dict = {"ts": 0.0, "data": None}
_GLOBAL_NEWS_TTL = 900  # 15 min


@app.get("/api/global-news")
async def get_global_news(force: int = 0):
    global _global_news_cache
    now = _time_mod.time()
    if not force and _global_news_cache["data"] and now - _global_news_cache["ts"] < _GLOBAL_NEWS_TTL:
        return JSONResponse(_global_news_cache["data"])

    all_articles = await _fetch_rss_parallel(_GLOBAL_NEWS_QUERIES, max_items=3)

    if not all_articles:
        return JSONResponse({"items": [], "error": "No articles fetched"})

    articles_text = "\n".join(
        [f"{i+1}. [{a['category']}] {a['headline']} — {a['snippet']}"
         for i, a in enumerate(all_articles)]
    )

    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        items = [
            {"headline": a["headline"], "theme": a.get("category"), "impact": "neutral",
             "timeframe": "immediate", "insight": a["headline"][:80],
             "url": a.get("url", ""), "pub_date": a.get("pub_date", ""), "source": a.get("source", "")}
            for a in all_articles[:6]
        ]
        return JSONResponse({"items": items})

    try:
        import anthropic as _ant
        client = _ant.Anthropic(api_key=api_key)
        resp = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=1000,
            messages=[{"role": "user", "content": f"{_GLOBAL_NEWS_PROMPT}\n\nArticles:\n{articles_text}"}],
        )
        raw = resp.content[0].text.strip()
        if raw.startswith("```"):
            raw = "\n".join(raw.split("\n")[1:-1]).strip()
        start, end = raw.find("["), raw.rfind("]")
        if start != -1 and end > start:
            raw = raw[start:end + 1]
        parsed = _json_mod.loads(raw)

        for item in parsed:
            aid = item.pop("article_id", None)
            if aid and 1 <= aid <= len(all_articles):
                src = all_articles[aid - 1]
                item["url"]      = src.get("url", "")
                item["pub_date"] = src.get("pub_date", "")
                item["source"]   = src.get("source", "")
            else:
                item["url"] = ""; item["pub_date"] = ""; item["source"] = ""
                hl = item.get("headline", "")
                for a in all_articles:
                    words = set(hl.lower().split()[:5])
                    if len(words & set(a["headline"].lower().split())) >= 3:
                        item["url"]      = a.get("url", "")
                        item["pub_date"] = a.get("pub_date", "")
                        item["source"]   = a.get("source", "")
                        break

        result = {"items": parsed, "fetched_at": int(now)}
        _global_news_cache = {"ts": now, "data": result}
        return JSONResponse(result)
    except Exception as e:
        print(f"[global-news] Claude error: {e}", flush=True)
        fallback = [
            {"headline": a["headline"], "theme": a["category"], "impact": "neutral",
             "timeframe": "immediate", "insight": a["headline"][:80],
             "url": a.get("url", ""), "pub_date": a.get("pub_date", ""), "source": a.get("source", "")}
            for a in all_articles[:6]
        ]
        return JSONResponse({"items": fallback, "error": str(e)})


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
