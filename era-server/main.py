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
from fastapi import FastAPI, HTTPException, Request, Response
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

# Per-environment overlay: dev and prod run from the SAME checkout and share the
# base .env above, distinguished only by DB_TARGET (set per pm2 proc). Load an
# optional era-server/.env.{dev,prod} on top with override=True so env-specific
# secrets — notably the separate dev vs prod Google OAuth client — win over the
# shared base. These overlay files are gitignored (see .env.production.example).
_DB_TARGET = os.getenv("DB_TARGET", "").strip().lower()
if _DB_TARGET in ("dev", "prod"):
    _overlay = _HERE / f".env.{_DB_TARGET}"
    if _overlay.exists():
        load_dotenv(_overlay, override=True)

# ── Sub-routers (new unified modules) ────────────────────────────────────────
from db_routes            import router as db_router
from zerodha_oauth        import router as zerodha_router
from chat_route           import router as chat_router
from valuation_route      import router as valuation_router
from nse_ingest_route     import router as nse_ingest_router
from feedback_route       import router as feedback_router
from data_quality_route   import router as data_quality_router
from data_ops_route        import router as data_ops_router
from completeness_route     import router as completeness_router
from internal_route        import router as internal_router
from screen_route         import router as screen_router
from google_auth_route    import router as google_auth_router
from waitlist_route       import router as waitlist_router
from broker_connect_route  import router as broker_connect_router
from analyst_friend_route  import router as analyst_friend_router
from user_auth_route import router as user_auth_router
from recommendations_route import router as recommendations_router
from doc_chat_route        import router as doc_chat_router
from promise_score_route   import router as promise_score_router
from guidance_route        import router as guidance_router
from analytics_route            import router as analytics_router
from investor_discovery_route   import router as investor_discovery_router
from sotp_segments_route        import router as sotp_segments_router
from sector_hub_route           import router as sector_hub_router
from macro_analysis_route       import router as macro_analysis_route
from watchlist_route            import router as watchlist_router
from blog_route                 import router as blog_router
from options_screener_route     import router as options_screener_router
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
#   FINRPT_BASE_URL  = https://intrynsic.ai/report   (or your Vercel URL)
#   ALLOWED_ORIGIN   = https://intrynsic.ai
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
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── Global error handler ──────────────────────────────────────────────────────
# Any UNHANDLED exception otherwise returns Starlette's plain-text "Internal
# Server Error", which (a) breaks clients that expect JSON and (b) can leak
# internals. Always return a clean, generic JSON error instead. The full
# traceback is logged server-side for debugging.
@app.exception_handler(Exception)
async def _unhandled_exception_handler(request: Request, exc: Exception):
    import traceback
    print(f"[unhandled] {request.method} {request.url.path}: {exc!r}", flush=True)
    traceback.print_exc()
    return JSONResponse(
        status_code=500,
        content={"detail": "Something went wrong on our end. Please try again in a moment."},
    )


# ── Diagnostic: who is POSTing /api/save? ─────────────────────────────────────
# Nothing in this codebase (frontend source, node_modules, or the .next build)
# references /api/save — yet the access log is flooded with `POST /api/save 404`.
# This temporary handler captures the caller's identity (User-Agent / Origin /
# Referer + a body snippet) so we can identify the source, and returns 204 so the
# 404 noise disappears. Remove once the source is confirmed.
_SAVE_PROBE_LOGGED = {"n": 0}


@app.post("/api/save")
async def _diagnose_api_save(request: Request):
    if _SAVE_PROBE_LOGGED["n"] < 5:           # log only the first few, then stay quiet
        _SAVE_PROBE_LOGGED["n"] += 1
        try:
            body = (await request.body())[:300]
        except Exception:
            body = b""
        print(
            f"[/api/save probe] ua={request.headers.get('user-agent')!r} "
            f"origin={request.headers.get('origin')!r} "
            f"referer={request.headers.get('referer')!r} "
            f"content-type={request.headers.get('content-type')!r} "
            f"body={body!r}",
            flush=True,
        )
    # 204 No Content MUST have an empty body — JSONResponse(content=None) emits
    # b"null" and trips uvicorn's "content longer than Content-Length". Use a bare
    # Response so no body is written.
    return Response(status_code=204)


# ── Include sub-routers ───────────────────────────────────────────────────────
app.include_router(user_auth_router)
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
app.include_router(macro_analysis_route)
app.include_router(watchlist_router)
app.include_router(blog_router)
app.include_router(options_screener_router)
app.include_router(data_quality_router)
app.include_router(data_ops_router)
app.include_router(completeness_router)
app.include_router(internal_router)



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


def _warm_news_caches():
    """Warm the shared market/global news at startup via the unified pipeline,
    but only if it's stale — so a restart doesn't re-spend tokens when the cron
    already refreshed recently. Runs in a daemon thread (non-blocking boot)."""
    import threading

    def _run():
        try:
            import news_pipeline
            if news_pipeline.is_stale("__market__"):
                res = news_pipeline.ingest_market_global()
                print(f"[news] startup warm: {res}", flush=True)
            else:
                print("[news] startup warm skipped (fresh)", flush=True)
        except Exception as e:
            print(f"[news] startup warm failed (non-fatal): {e}", flush=True)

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


# ── Automated Blog Generator (Runs every 12 hours) ───────────────────────────
def _start_auto_blog_generator():
    """Runs the SEO blog pipeline as a background daemon process twice a day."""
    import threading
    import time
    import subprocess
    
    def _run():
        # Wait 10 minutes on boot before the first run so we don't slow down startup
        time.sleep(600)
        
        # 12 hours in seconds
        interval = 12 * 60 * 60
        
        blog_dir = _ERA_SERVER_DIR / "blog_generator"
        script_path = "seo_blog_agent.py"
        
        while True:
            try:
                print(f"[AutoBlog] Starting scheduled blog generation at {time.strftime('%Y-%m-%d %H:%M:%S')}...", flush=True)
                
                # We use python explicitly; Windows uses python, Linux might need python3
                # but standard environments link python.
                result = subprocess.run(
                    ["python", script_path],
                    cwd=str(blog_dir),
                    capture_output=True,
                    text=True
                )
                
                if result.returncode == 0:
                    print(f"[AutoBlog] Successfully generated and published blog.\n{result.stdout.splitlines()[-1]}", flush=True)
                else:
                    print(f"[AutoBlog] Script failed with code {result.returncode}.\nError:\n{result.stderr}", flush=True)
            except Exception as e:
                print(f"[AutoBlog] Fatal error executing blog pipeline: {e}", flush=True)
                
            # Sleep for 12 hours before running again
            time.sleep(interval)

    if (_ERA_SERVER_DIR / "blog_generator" / "seo_blog_agent.py").exists():
        threading.Thread(target=_run, daemon=True).start()
        print("[AutoBlog] Daemon started. First blog will generate in 10 minutes.", flush=True)

_start_auto_blog_generator()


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
#  NEWS  — thin reads over the unified pipeline (news_pipeline.py → shared Postgres)
# ══════════════════════════════════════════════════════════════════════════════
import time as _time_mod

# Short in-memory micro-cache (seconds) — purely to absorb dashboard poll storms.
# The shared Postgres table is the source of truth; these are lost on restart by
# design. Article fetching + LLM analysis live in news_pipeline.py.
_NEWS_MICRO_TTL = 60
_scope_news_cache: dict = {}          # scope   -> {"ts": float, "data": dict}
_my_stock_news_cache: dict = {}       # user_id -> {"ts": float, "data": dict}


def _kick_bg(fn, *args):
    """Fire-and-forget a blocking pipeline call in a daemon thread (non-blocking)."""
    import threading

    def _run():
        try:
            fn(*args)
        except Exception as e:
            print(f"[news] background ingest error: {e}", flush=True)

    threading.Thread(target=_run, daemon=True).start()


def _news_item(r) -> dict:
    """Map a NewsSummary row → the NewsItem shape the frontend expects."""
    return {
        "url_hash":  r.url_hash,
        "headline":  r.headline or "",
        "theme":     r.theme or "other",
        "impact":    r.impact or "neutral",
        "timeframe": r.timeframe or "immediate",
        "insight":   r.insight or (r.summary or ""),
        "url":       r.article_url or "",
        "pub_date":  r.pub_date or "",
        "source":    r.source or "",
        "image_url": getattr(r, "image_url", None) or "",
    }


@app.get("/api/news/detail/{url_hash}")
async def get_news_detail(url_hash: str):
    """Full news detail with a lazily-generated, cached long-form analysis."""
    from db.engine import CacheSessionLocal
    from db.models import NewsSummary
    from sqlalchemy import select, update as _sa_update
    try:
        with CacheSessionLocal() as s:
            r = s.get(NewsSummary, url_hash)
            if not r:
                return JSONResponse({"error": "not found"}, status_code=404)
            long_summary = r.long_summary
            if not long_summary:
                import news_pipeline
                try:
                    long_summary = news_pipeline.generate_long_summary(
                        r.headline or "", r.summary or r.insight or "",
                        impact=r.impact or "neutral", theme=r.theme or "",
                        source=r.source or "", date=r.pub_date or "",
                    )
                except Exception as e:
                    print(f"[news-detail] long summary gen failed: {e}", flush=True)
                    long_summary = ""
                if long_summary:
                    s.execute(
                        _sa_update(NewsSummary).where(NewsSummary.url_hash == url_hash)
                        .values(long_summary=long_summary, long_summary_at=str(int(_time_mod.time())))
                    )
                    s.commit()
            return JSONResponse({
                "url_hash":   r.url_hash,
                "headline":   r.headline or "",
                "summary":    r.summary or "",
                "insight":    r.insight or "",
                "long_summary": long_summary or "",
                "impact":     r.impact or "neutral",
                "theme":      r.theme or "",
                "timeframe":  r.timeframe or "",
                "source":     r.source or "",
                "pub_date":   r.pub_date or "",
                "url":        r.article_url or "",
                "image_url":  getattr(r, "image_url", None) or "",
                "ticker":     r.ticker or "",
                "tags":       r.tags or [],
            })
    except Exception as e:
        print(f"[news-detail] error: {e}", flush=True)
        return JSONResponse({"error": "failed"}, status_code=500)


def _read_scope_news(scope: str, limit: int = 12) -> list[dict]:
    """Read the freshest stored articles for a scope (market|global)."""
    from db.engine import CacheSessionLocal
    from db.models import NewsSummary
    from sqlalchemy import select
    try:
        with CacheSessionLocal() as s:
            rows = s.execute(
                select(NewsSummary)
                .where(NewsSummary.scope == scope)
                .order_by(NewsSummary.pub_date.desc(), NewsSummary.created_at.desc())
                .limit(limit)
            ).scalars().all()
        return [_news_item(r) for r in rows]
    except Exception as e:
        print(f"[news] read scope={scope} error: {e}", flush=True)
        return []


_USER_DB_PATH = _ERA_SERVER_DIR / "era_user.db"

def _get_top_viewed_tickers(n: int = 5, user_id: str = "") -> list[dict]:
    """Return top-N tickers by most recent click from era_stock_views (Postgres), optionally filtered by user."""
    try:
        from db.engine import SessionLocal
        from db.models import EraStockView
        from sqlalchemy import select, func
        conds = [EraStockView.ticker.isnot(None), EraStockView.ticker != ""]
        if user_id:
            conds.append(EraStockView.user_id == user_id)
        stmt = (
            select(EraStockView.ticker, func.count().label("cnt"))
            .where(*conds)
            .group_by(EraStockView.ticker)
            .order_by(func.max(EraStockView.viewed_at).desc())
            .limit(n)
        )
        with SessionLocal() as s:
            rows = s.execute(stmt).all()
        return [{"ticker": r[0], "views": r[1]} for r in rows]
    except Exception as e:
        print(f"[my-stock-news] DB read error: {e}", flush=True)
        return []


@app.get("/api/my-stock-news")
async def get_my_stock_news(request: Request, force: int = 0):
    """Personalised feed: the user's top-viewed tickers' news, read from the
    shared store via news_stock_links. Tickers whose last ingest is older than
    the lazy TTL trigger a non-blocking background refresh."""
    global _my_stock_news_cache
    now = _time_mod.time()
    user_id = request.cookies.get("era_user_email", "") or "anon"
    cached = _my_stock_news_cache.get(user_id)
    if not force and cached and now - cached["ts"] < _NEWS_MICRO_TTL:
        return JSONResponse(cached["data"])

    top_tickers = _get_top_viewed_tickers(5, user_id if user_id != "anon" else "")
    if not top_tickers:
        return JSONResponse({"tickers": [], "news": {}, "flat_news": []})

    symbols = [e["ticker"] for e in top_tickers]
    ticker_order = {sym: i for i, sym in enumerate(symbols)}

    # Non-blocking refresh for stale/missing tickers (lazy 6h TTL, batched).
    import news_pipeline
    stale = [s for s in symbols if news_pipeline.is_stale(s)]
    if stale:
        _kick_bg(news_pipeline.ingest_stocks, stale)

    # Read whatever is already stored for these symbols (instant; may be empty
    # for a never-seen ticker until the background ingest lands).
    result_news: dict = {s: [] for s in symbols}
    try:
        from db.engine import CacheSessionLocal
        from db.models import NewsSummary, NewsStockLink
        from sqlalchemy import select
        with CacheSessionLocal() as s:
            rows = s.execute(
                select(NewsStockLink.symbol, NewsSummary)
                .join(NewsSummary, NewsSummary.url_hash == NewsStockLink.url_hash)
                .where(NewsStockLink.symbol.in_(symbols))
                .order_by(NewsSummary.pub_date.desc(), NewsSummary.created_at.desc())
                .limit(60)
            ).all()
        for sym, r in rows:
            item = _news_item(r)
            item["ticker"] = sym
            result_news.setdefault(sym, []).append(item)
    except Exception as e:
        print(f"[my-stock-news] read error: {e}", flush=True)

    flat_news = [it for items in result_news.values() for it in items]
    flat_news.sort(key=lambda x: (
        x.get("pub_date", "") or "0000-00-00",
        -ticker_order.get(x.get("ticker"), 999),
    ), reverse=True)

    result = {
        "tickers": top_tickers,
        "news": result_news,
        "flat_news": flat_news,
        "fetched_at": int(now),
    }
    _my_stock_news_cache[user_id] = {"ts": now, "data": result}
    return JSONResponse(result)


@app.get("/api/market-news")
async def get_market_news():
    """India market news — thin read from the shared store (scope='market').
    Kicks a non-blocking refresh if the market/global set is past its cadence."""
    now = _time_mod.time()
    cached = _scope_news_cache.get("market")
    if cached and now - cached["ts"] < _NEWS_MICRO_TTL:
        return JSONResponse(cached["data"])
    import news_pipeline
    if news_pipeline.is_stale("__market__"):
        _kick_bg(news_pipeline.ingest_market_global)
    result = {"items": _read_scope_news("market", limit=12), "fetched_at": int(now)}
    _scope_news_cache["market"] = {"ts": now, "data": result}
    return JSONResponse(result)


@app.get("/api/global-news")
async def get_global_news(force: int = 0):
    """Global news relevant to Indian equities — thin read (scope='global')."""
    now = _time_mod.time()
    cached = _scope_news_cache.get("global")
    if not force and cached and now - cached["ts"] < _NEWS_MICRO_TTL:
        return JSONResponse(cached["data"])
    import news_pipeline
    if news_pipeline.is_stale("__global__"):
        _kick_bg(news_pipeline.ingest_market_global)
    result = {"items": _read_scope_news("global", limit=10), "fetched_at": int(now)}
    _scope_news_cache["global"] = {"ts": now, "data": result}
    return JSONResponse(result)


# ── Sector Pulse: group the unified stock-news feed by sector ──────────────────
_SECTOR_ICON_MAP = [
    (("pharma", "health", "drug", "hospital", "biotech", "life scien"), "💊"),
    (("bank", "financ", "nbfc", "insurance", "capital market"), "🏦"),
    (("metal", "mining", "steel", "iron", "alumin", "zinc"), "⛏️"),
    (("information technology", "software", " it ", "tech"), "💻"),
    (("auto", "automobile", "vehicle", "tyre"), "🚗"),
    (("oil", "gas", "energy", "petroleum", "power", "coal", "utilit"), "⚡"),
    (("fmcg", "consumer", "food", "beverage", "retail"), "🛒"),
    (("cement", "construction", "infra", "realty", "real estate"), "🏗️"),
    (("chemical", "fertil"), "🧪"),
    (("telecom", "communication", "media", "entertainment"), "📡"),
    (("textile", "apparel", "garment"), "🧵"),
    (("agri", "agro", "sugar"), "🌾"),
]


def _sector_icon(sector: str) -> str:
    s = f" {(sector or '').lower()} "
    for kws, ic in _SECTOR_ICON_MAP:
        if any(k in s for k in kws):
            return ic
    return "📊"


_sector_map_cache: dict = {"ts": 0.0, "map": {}}


def _symbol_sector_map() -> dict:
    """symbol → sector from the companies table (cached 1h)."""
    now = _time_mod.time()
    if _sector_map_cache["map"] and now - _sector_map_cache["ts"] < 3600:
        return _sector_map_cache["map"]
    m: dict = {}
    try:
        for sym, sec in qry("SELECT symbol, sector FROM companies WHERE sector IS NOT NULL"):
            if sym and sec:
                m[sym] = sec
    except Exception as e:
        print(f"[sector-news] sector map error: {e}", flush=True)
    if m:
        _sector_map_cache.update(ts=now, map=m)
    return m or _sector_map_cache["map"]


@app.get("/api/sector-news")
async def get_sector_news(force: int = 0):
    """Sector Pulse — groups the freshest stock-scope news by the company's sector.
    Each sector block: aggregate impact, a one-line pulse, and its top articles."""
    now = _time_mod.time()
    cached = _scope_news_cache.get("sector")
    if not force and cached and now - cached["ts"] < _NEWS_MICRO_TTL:
        return JSONResponse(cached["data"])

    sec_map = _symbol_sector_map()
    sectors: dict = {}     # sector -> {"items": {url_hash: item}, "impacts": []}
    try:
        from db.engine import CacheSessionLocal
        from db.models import NewsSummary, NewsStockLink
        from sqlalchemy import select
        with CacheSessionLocal() as s:
            rows = s.execute(
                select(NewsStockLink.symbol, NewsSummary)
                .join(NewsSummary, NewsSummary.url_hash == NewsStockLink.url_hash)
                .where(NewsSummary.scope == "stock")
                .order_by(NewsSummary.pub_date.desc(), NewsSummary.created_at.desc())
                .limit(400)
            ).all()
        for sym, r in rows:
            sector = sec_map.get(sym) or get_sector(sym, None)
            if not sector:
                continue
            bucket = sectors.setdefault(sector, {"items": {}, "impacts": []})
            uh = r.url_hash
            if uh not in bucket["items"]:
                item = _news_item(r)
                item["ticker"] = sym
                bucket["items"][uh] = item
                bucket["impacts"].append((r.impact or "neutral").lower())
    except Exception as e:
        print(f"[sector-news] read error: {e}", flush=True)

    blocks = []
    for sector, b in sectors.items():
        items = sorted(b["items"].values(), key=lambda x: x.get("pub_date", "") or "", reverse=True)
        if not items:
            continue
        pos = b["impacts"].count("positive")
        neg = b["impacts"].count("negative")
        impact = "positive" if pos > neg else "negative" if neg > pos else "neutral"
        blocks.append({
            "sector": sector,
            "icon": _sector_icon(sector),
            "impact": impact,
            "summary": items[0].get("insight", ""),   # pulse = freshest article's takeaway
            "items": items[:4],
            "count": len(items),
        })
    blocks.sort(key=lambda x: x["count"], reverse=True)
    result = {"sectors": blocks[:8], "fetched_at": int(now)}
    _scope_news_cache["sector"] = {"ts": now, "data": result}
    return JSONResponse(result)


# Pre-warm news caches at startup (must come after all news endpoints are defined)
_warm_news_caches()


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
    # PORT env lets one host run multiple environments (e.g. dev + prod) on
    # different ports; defaults to 5050 to preserve existing behaviour.
    _port = int(os.getenv("PORT", "5050"))
    print(f"[ERA] Starting uvicorn on :{_port}. _PROJECT_DIR={_PROJECT_DIR!r}", flush=True)
    uvicorn.run(app, host="0.0.0.0", port=_port, reload=False)
