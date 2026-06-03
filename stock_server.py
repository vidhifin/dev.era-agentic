#!/usr/bin/env python3
"""
India Market Dashboard Server
==============================
Serves india_market.duckdb data to stock_analyzer.html via a local REST API.

Run:   python3 stock_server.py
Stop:  Ctrl + C
"""

import os, sys, math, time, threading, subprocess, hashlib, json
from pathlib import Path

# ── Load .env from the same directory as this file ───────────────────────────
_ENV_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")

def _load_dotenv(force: bool = False):
    """
    Load key=value pairs from .env into os.environ.
    force=True: re-read ALL keys even if already in os.environ (used after writes).
    Default: only set keys not already in the environment (don't override shell exports),
             EXCEPT for KITE_ACCESS_TOKEN which is always refreshed from file.
    """
    if not os.path.exists(_ENV_PATH):
        return
    always_refresh = {"KITE_ACCESS_TOKEN"}   # these expire — always read fresh
    with open(_ENV_PATH) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key and (force or key not in os.environ or key in always_refresh):
                os.environ[key] = val

_load_dotenv()

# ── Dependency bootstrap ───────────────────────────────────────────────────────
def _pip(*args):
    subprocess.check_call(
        [sys.executable, "-m", "pip", "install", "--quiet", "--break-system-packages", *args],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )

for _pkg, _imp in [("flask", "flask"), ("flask-cors", "flask_cors"),
                   ("duckdb", "duckdb"), ("kiteconnect", "kiteconnect"),
                   ("feedparser", "feedparser")]:
    try:
        __import__(_imp)
    except ImportError:
        print(f"Installing {_pkg}…", flush=True)
        _pip(_pkg)

from flask import Flask, jsonify, request
from flask_cors import CORS
import duckdb

# ── ERA Investor DNA ──────────────────────────────────────────────────────────
try:
    from era_profile import get_profile, classify_question, classify_sentiment
    _ERA_PROFILE_ENABLED = True
except Exception:
    _ERA_PROFILE_ENABLED = False
    def get_profile(): return None
    def classify_question(t): return "general"
    def classify_sentiment(t): return "neutral"

# ══════════════════════════════════════════════════════════════════════════════
#  CONFIG
# ══════════════════════════════════════════════════════════════════════════════
import db_config   # reads .env, picks local DuckDB or MotherDuck
SERVER_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH    = db_config.db_target()   # human-readable label (path or "md:…")
PORT       = 5050
CACHE_TTL  = 3600


# ══════════════════════════════════════════════════════════════════════════════
#  SINGLE CONNECTION  (Flask runs single-threaded — no concurrency needed)
#  DuckDB connections are not thread-safe; single-threaded Flask avoids this
#  entirely. For a local personal dashboard one request at a time is fine.
# ══════════════════════════════════════════════════════════════════════════════
_conn: duckdb.DuckDBPyConnection = None

def get_db() -> duckdb.DuckDBPyConnection:
    global _conn
    if _conn is None:
        _conn = db_config.connect(read_only=True)
    return _conn

def qry(sql: str, params=None):
    """Single-connection DuckDB query with auto-reconnect on error."""
    global _conn
    for attempt in range(2):
        try:
            cur = get_db().execute(sql, params) if params else get_db().execute(sql)
            return cur.fetchall()
        except Exception as e:
            print(f"  DB reconnect (attempt {attempt+1}): {e}", flush=True)
            try:
                _conn.close()
            except Exception:
                pass
            _conn = None
            if attempt == 1:
                raise

def sf(v, nd: int = 2):
    try:
        f = float(v)
        return None if math.isnan(f) or math.isinf(f) else round(f, nd)
    except Exception:
        return None


# ══════════════════════════════════════════════════════════════════════════════
#  CACHE
# ══════════════════════════════════════════════════════════════════════════════
_cache      = {}
_cache_lock = threading.Lock()

def cache_get(key):
    with _cache_lock:
        e = _cache.get(key)
        if e and time.time() < e["exp"]:
            return e["val"]
        if e:
            del _cache[key]
    return None

def cache_set(key, val, ttl=CACHE_TTL):
    with _cache_lock:
        _cache[key] = {"val": val, "exp": time.time() + ttl}


# ── yfinance sector enrichment (portfolio-level, cached 24 h) ─────────────────
def _yf_sectors_for(symbols: list) -> dict:
    """
    Return {symbol: sector_string} for each symbol.
    Uses a 24-hour cache keyed per symbol so repeated requests are instant.
    Silently skips any symbol yfinance can't resolve.
    """
    result = {}
    to_fetch = []
    for sym in symbols:
        cached = cache_get(f"yf_sector_{sym}")
        if cached is not None:
            result[sym] = cached
        else:
            to_fetch.append(sym)

    if to_fetch:
        try:
            import yfinance as yf
            for sym in to_fetch:
                nse_sym = sym + ".NS"
                try:
                    info = yf.Ticker(nse_sym).info
                    sector = (info.get("sector") or info.get("industry") or "").strip() or None
                    cache_set(f"yf_sector_{sym}", sector, ttl=86400)
                    result[sym] = sector
                except Exception:
                    result[sym] = None
        except ImportError:
            pass

    return result


import uuid
from werkzeug.security import generate_password_hash, check_password_hash

# ══════════════════════════════════════════════════════════════════════════════
#  FLASK
# ══════════════════════════════════════════════════════════════════════════════
app = Flask(__name__, static_folder=SERVER_DIR)
CORS(app)


# ── Auth Endpoints (Local JSON Storage) ─────────────────────────────────────────
_USERS_FILE = os.path.join(SERVER_DIR, "users.json")

def _load_users():
    if os.path.exists(_USERS_FILE):
        with open(_USERS_FILE, "r") as f:
            try:
                return json.load(f)
            except Exception:
                return {}
    return {}

def _save_users(users):
    with open(_USERS_FILE, "w") as f:
        json.dump(users, f, indent=2)

@app.route("/api/auth/register", methods=["POST"])
def auth_register():
    data = request.json
    email = data.get("email", "").strip()
    password = data.get("password", "")
    name = data.get("name", "").strip()
    
    if not email or not password:
        return jsonify({"error": "Email and password are required"}), 400
        
    users = _load_users()
    if email in users:
        return jsonify({"error": "User already exists"}), 400
        
    user_id = str(uuid.uuid4())
    users[email] = {
        "id": user_id,
        "name": name,
        "email": email,
        "password_hash": generate_password_hash(password)
    }
    _save_users(users)
    
    token = str(uuid.uuid4()) # Mock token
    return jsonify({
        "success": True,
        "token": token,
        "user": {"id": user_id, "name": name, "email": email}
    })

@app.route("/api/auth/login", methods=["POST"])
def auth_login():
    data = request.json
    email = data.get("email", "").strip()
    password = data.get("password", "")
    
    if not email or not password:
        return jsonify({"error": "Email and password are required"}), 400
        
    users = _load_users()
    user = users.get(email)
    
    if not user or not check_password_hash(user["password_hash"], password):
        return jsonify({"error": "Invalid email or password"}), 401
        
    token = str(uuid.uuid4()) # Mock token
    return jsonify({
        "success": True,
        "token": token,
        "user": {"id": user["id"], "name": user["name"], "email": user["email"]}
    })



@app.route("/health")
def health():
    t0 = time.time()
    try:
        price_rows = qry("SELECT COUNT(*) FROM prices")[0][0]
        newest     = qry("SELECT MAX(date) FROM prices")[0][0]
        companies  = qry("SELECT COUNT(*) FROM companies")[0][0]
        fin_recs   = qry("SELECT COUNT(*) FROM financials")[0][0]
        ms = int((time.time() - t0) * 1000)
        print(f"  /health  OK  ({ms}ms)", flush=True)
        return jsonify({
            "ok":          True,
            "db_ready":    price_rows > 1_000_000,
            "db_rows":     price_rows,
            "newest_date": str(newest),
            "companies":   companies,
            "fin_records": fin_recs,
        })
    except Exception as e:
        print(f"  /health  ERROR: {e}", flush=True)
        return jsonify({"ok": False, "error": str(e)}), 500


@app.route("/api/symbols")
def symbols():
    cached = cache_get("__symbols__")
    if cached:
        return jsonify(cached)
    t0 = time.time()
    rows   = qry("SELECT symbol, company_name FROM companies ORDER BY symbol")
    result = [{"symbol": r[0], "name": r[1] or r[0]} for r in rows]
    cache_set("__symbols__", result, ttl=86400)
    print(f"  /api/symbols  {len(result)} symbols  ({int((time.time()-t0)*1000)}ms)", flush=True)
    return jsonify(result)


@app.route("/api/macro")
def macro_data():
    """
    Return macro_data series for charting.
    Query params:
      metrics   — comma-separated metric names (required)
      from_date — YYYY-MM-DD (optional, default 5 years ago)
      to_date   — YYYY-MM-DD (optional, default today)
    Response: { metrics: { <metric>: [{date, value}] }, units: { <metric>: str } }
    """
    import datetime as _dt
    metrics_param = request.args.get("metrics", "").strip()
    if not metrics_param:
        return jsonify({"error": "metrics param required"}), 400

    requested = [m.strip() for m in metrics_param.split(",") if m.strip()]
    if len(requested) > 10:
        return jsonify({"error": "max 10 metrics at once"}), 400

    from_date = request.args.get("from_date") or str((_dt.date.today() - _dt.timedelta(days=5*365)))
    to_date   = request.args.get("to_date")   or str(_dt.date.today())

    # Check macro_data table exists
    try:
        qry("SELECT 1 FROM macro_data LIMIT 1")
    except Exception:
        return jsonify({"error": "macro_data table not found — run build_macro_data.py first"}), 404

    result  = {}
    units   = {}
    missing = []

    for metric in requested:
        try:
            rows = qry(
                "SELECT date, value, unit FROM macro_data "
                "WHERE metric = ? AND date >= ? AND date <= ? "
                "ORDER BY date",
                [metric, from_date, to_date]
            )
            if not rows:
                missing.append(metric)
                continue
            result[metric] = [{"date": str(r[0]), "value": float(r[1])} for r in rows]
            units[metric]  = rows[0][2]
        except Exception as e:
            missing.append(metric)
            print(f"  /api/macro  error on {metric}: {e}", flush=True)

    return jsonify({"metrics": result, "units": units, "missing": missing})


@app.route("/api/macro/available")
def macro_available():
    """List all available metrics in macro_data with row counts and date ranges."""
    try:
        rows = qry(
            "SELECT metric, unit, frequency, COUNT(*) as n, MIN(date), MAX(date) "
            "FROM macro_data GROUP BY metric, unit, frequency ORDER BY frequency, metric"
        )
        return jsonify([{
            "metric":    r[0], "unit": r[1], "frequency": r[2],
            "rows":      r[3], "from": str(r[4]), "to": str(r[5])
        } for r in rows])
    except Exception as e:
        return jsonify({"error": str(e)}), 404


@app.route("/api/stock/<ticker>")
def stock(ticker):
    sym    = ticker.upper().strip().replace(".NS","").replace(".BO","")
    cached = cache_get(sym)
    if cached:
        print(f"  /api/stock/{sym}  cache hit", flush=True)
        return jsonify(cached)

    t0 = time.time()
    print(f"  /api/stock/{sym}  querying…", flush=True)

    try:
        # Company — fall back gracefully for delisted/reorganised symbols
        co_rows = qry("SELECT company_name, sector, industry FROM companies WHERE symbol=?", [sym])
        if co_rows:
            company_name = co_rows[0][0] or sym
            sector       = co_rows[0][1]
            industry     = co_rows[0][2]
        else:
            # Symbol not in companies table (e.g. post-demerger old ticker)
            # Still serve price data if it exists
            price_check = qry("SELECT COUNT(*) FROM prices WHERE symbol=?", [sym])
            if not price_check or price_check[0][0] == 0:
                return jsonify({"success": False,
                                "error": f"'{sym}' not found. Check the ticker symbol."})
            company_name = sym  # use symbol as name for delisted tickers
            sector = industry = None

        # Prices
        price_rows = qry("""
            SELECT date, open, high, low, close, volume
            FROM   prices
            WHERE  symbol = ?
            ORDER  BY date
        """, [sym])

        if not price_rows:
            return jsonify({"success": False, "error": f"No price data found for {sym}."})

        dates   = [str(r[0])  for r in price_rows]
        opens   = [sf(r[1])   for r in price_rows]
        highs   = [sf(r[2])   for r in price_rows]
        lows    = [sf(r[3])   for r in price_rows]
        closes  = [sf(r[4])   for r in price_rows]
        volumes = [int(r[5]) if r[5] else None for r in price_rows]

        # Annual financials
        fin_rows = qry("""
            SELECT year, eps, revenue, net_profit, ebitda,
                   equity, shares_outstanding, book_value_per_share
            FROM   financials
            WHERE  symbol  = ?
              AND  period  = 'annual'
              AND  quarter = 0
            ORDER  BY year
        """, [sym])

        annual_data = []
        for r in fin_rows:
            yr, eps, rev, pat, ebitda, equity, shares, bvps = r
            if yr is None:
                continue
            annual_data.append({
                "year":                int(yr),
                "eps":                 sf(eps),
                "revenue":             sf(rev),
                "net_profit":          sf(pat),
                "ebitda":              sf(ebitda),
                "equity":              sf(equity),
                "shares_outstanding":  sf(shares),
                "book_value_per_share": sf(bvps),
                "fy_date":             f"{yr}-03-31",
            })

        earnings = [
            {"date": a["fy_date"], "eps": a["eps"]}
            for a in annual_data if a["eps"] is not None
        ]

        # All split/bonus events (used by client for chart back-adjustment)
        splits_rows = qry("""
            SELECT date, value, remarks
            FROM   corporate_actions
            WHERE  symbol      = ?
              AND  action_type = 'split'
            ORDER  BY date
        """, [sym])
        splits = [
            {"date": str(r[0]), "ratio": float(r[1]), "remarks": r[2] or ""}
            for r in splits_rows if r[1]
        ]

        result = {
            "success":      True,
            "symbol":       sym,
            "company_name": company_name,
            "sector":       sector,
            "industry":     industry,
            "exchange":     "NSE",
            "source":       "NSE Bhavcopy + Screener.in",
            "dates":        dates,
            "open":         opens,
            "high":         highs,
            "low":          lows,
            "close":        closes,
            "volume":       volumes,
            "earnings":     earnings,
            "annual_data":  annual_data,
            "splits":       splits,
        }

        cache_set(sym, result)
        ms = int((time.time() - t0) * 1000)
        print(f"  /api/stock/{sym}  {len(dates)} days, {len(annual_data)} FY records  ({ms}ms)", flush=True)
        return jsonify(result)

    except Exception as e:
        import traceback; traceback.print_exc()
        return jsonify({"success": False, "error": str(e)}), 500


# ══════════════════════════════════════════════════════════════════════════════
#  ZERODHA KITE CONNECT — Portfolio integration
# ══════════════════════════════════════════════════════════════════════════════
KITE_API_KEY    = os.environ.get("KITE_API_KEY", "")
KITE_API_SECRET = os.environ.get("KITE_API_SECRET", "")
# KITE_ACCESS_TOKEN: read dynamically — never cache as module-level var
# (expires at 6 AM daily; always read fresh from os.environ which _load_dotenv keeps current)
KITE_ACCESS_TOKEN = ""   # kept for backward compat; real value always from os.environ
KITE_BASE = "https://api.kite.trade"

# In-memory portfolio cache (refreshed on every /api/portfolio/holdings call)
_portfolio_cache: list = []


def _kite_headers() -> dict:
    """Always read fresh from os.environ — never use stale module-level vars."""
    _load_dotenv()   # re-read .env in case token was refreshed externally
    key   = os.environ.get("KITE_API_KEY",      "").strip()
    token = os.environ.get("KITE_ACCESS_TOKEN", "").strip()
    return {
        "Authorization": f"token {key}:{token}",
        "X-Kite-Version": "3",
    }


def _update_env_key(key: str, value: str):
    """
    Persist a key=value into .env atomically (write to temp → rename).
    Also updates os.environ immediately so the live process sees the new value.
    Atomic write prevents file corruption if the process crashes mid-write.
    """
    import tempfile
    lines = []
    found = False
    if os.path.exists(_ENV_PATH):
        with open(_ENV_PATH) as f:
            lines = f.readlines()
        for i, line in enumerate(lines):
            if line.strip().startswith(f"{key}="):
                lines[i] = f"{key}={value}\n"
                found = True
                break
    if not found:
        lines.append(f"{key}={value}\n")

    # Atomic write: write to a temp file in the same directory, then rename
    dir_ = os.path.dirname(_ENV_PATH)
    fd, tmp_path = tempfile.mkstemp(dir=dir_, prefix=".env.tmp.")
    try:
        with os.fdopen(fd, "w") as f:
            f.writelines(lines)
        os.replace(tmp_path, _ENV_PATH)   # atomic on POSIX systems
    except Exception:
        try: os.unlink(tmp_path)
        except Exception: pass
        raise

    os.environ[key] = value   # update live process immediately


@app.route("/api/sector-comparison/<ticker>")
def sector_comparison(ticker):
    """
    Returns annual time-series for stock vs sector peers.
    Used by the 'vs Sector' tab in the dashboard.

    Each year row uses the last trading day of March as year-end price
    (matches Indian FY convention: FY2024 = April 2023 – March 2024).
    Medians are over all sector peers that have both EPS and a March price
    for that year — typically 20–60 companies per sector.
    """
    sym = ticker.upper().strip().replace(".NS","").replace(".BO","")
    cache_key = f"sector_cmp_{sym}"
    cached = cache_get(cache_key)
    if cached:
        return jsonify(cached)

    try:
        co = qry("SELECT sector, industry FROM companies WHERE symbol=?", [sym])
        if not co or not co[0][0]:
            return jsonify({"success": False,
                            "error": f"Sector not available for {sym}"})
        sector   = co[0][0]
        industry = co[0][1]

        # ── CTE: last trading day of March per symbol per year ────────────────
        _MARCH_CTE = """
            WITH march_px AS (
                SELECT symbol, YEAR(date) AS fy, arg_max(close, date) AS px
                FROM   prices
                WHERE  MONTH(date) = 3
                GROUP  BY symbol, YEAR(date)
            )
        """

        # ── Stock's own annual row ────────────────────────────────────────────
        stock_rows = qry(_MARCH_CTE + """
            SELECT f.year,
                   f.eps,
                   f.revenue,
                   f.book_value_per_share,
                   mp.px                                                 AS march_close,
                   CASE WHEN f.eps  > 0 THEN ROUND(mp.px / f.eps,  2) END AS pe_yearend,
                   CASE WHEN f.book_value_per_share > 0 AND f.book_value_per_share <= 10000
                        THEN ROUND(mp.px / f.book_value_per_share, 2) END  AS pb_yearend
            FROM   financials f
            JOIN   march_px mp ON mp.symbol = f.symbol AND mp.fy = f.year
            WHERE  f.symbol  = ?
              AND  f.period  = 'annual'
              AND  f.quarter = 0
              AND  f.year    >= 2015
            ORDER  BY f.year
        """, [sym])

        # ── Sector medians per year ───────────────────────────────────────────
        sector_rows = qry(_MARCH_CTE + """
            SELECT f.year,
                   MEDIAN(mp.px)                                              AS price_median,
                   MEDIAN(f.eps)                                              AS eps_median,
                   MEDIAN(f.revenue)                                          AS rev_median,
                   MEDIAN(CASE WHEN f.eps > 0 THEN mp.px / f.eps END)        AS pe_median,
                   MEDIAN(CASE WHEN f.book_value_per_share > 0
                                AND f.book_value_per_share <= 10000
                               THEN mp.px / f.book_value_per_share END)       AS pb_median,
                   COUNT(DISTINCT f.symbol)                                   AS n_companies
            FROM   financials f
            JOIN   companies  c  ON c.symbol  = f.symbol
            JOIN   march_px   mp ON mp.symbol = f.symbol AND mp.fy = f.year
            WHERE  c.sector    = ?
              AND  f.period    = 'annual'
              AND  f.quarter   = 0
              AND  f.year      >= 2015
              AND  f.eps       IS NOT NULL
              AND  f.eps       > 0
              AND  mp.px       > 0
            GROUP  BY f.year
            ORDER  BY f.year
        """, [sector])

        result = {
            "success":      True,
            "symbol":       sym,
            "sector":       sector,
            "industry":     industry,
            "stock_annual": [
                {"year": int(r[0]), "eps": sf(r[1]), "revenue": sf(r[2]),
                 "bvps": sf(r[3]),  "march_close": sf(r[4]),
                 "pe_yearend": sf(r[5]), "pb_yearend": sf(r[6])}
                for r in stock_rows
            ],
            "sector_annual": [
                {"year": int(r[0]), "price_median": sf(r[1]), "eps_median": sf(r[2]),
                 "rev_median": sf(r[3]), "pe_median": sf(r[4]), "pb_median": sf(r[5]),
                 "n_companies": int(r[6])}
                for r in sector_rows
            ],
        }
        cache_set(cache_key, result, ttl=3600)
        ms = int((time.time() - 0) * 0)   # just for log
        print(f"  /api/sector-comparison/{sym}  sector={sector}  "
              f"stock={len(result['stock_annual'])}yr  sector={len(result['sector_annual'])}yr",
              flush=True)
        return jsonify(result)

    except Exception as e:
        import traceback; traceback.print_exc()
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/zerodha/login")
def zerodha_login():
    """Show Zerodha login page with manual token fallback."""
    _load_dotenv()
    api_key = os.environ.get("KITE_API_KEY", "").strip()
    if not api_key:
        return ("<h3>KITE_API_KEY not set.</h3>"
                "<p>Add it to your .env file.</p>"), 400
    login_url = f"https://kite.zerodha.com/connect/login?api_key={api_key}&v=3"
    return f"""<!DOCTYPE html>
<html>
<head>
<meta charset="UTF-8">
<title>Connect Zerodha — ERA</title>
<style>
  body{{background:#0d1117;color:#e6edf3;font-family:-apple-system,sans-serif;
       display:flex;align-items:center;justify-content:center;min-height:100vh;margin:0}}
  .box{{background:#161b22;border:1px solid #30363d;border-radius:12px;
        padding:32px 36px;width:460px}}
  h2{{font-size:1.1rem;color:#58a6ff;margin:0 0 6px}}
  p{{font-size:.85rem;color:#8b949e;margin:0 0 20px;line-height:1.6}}
  .btn{{display:block;width:100%;padding:11px;border-radius:8px;font-size:.9rem;
        font-weight:600;text-align:center;text-decoration:none;cursor:pointer;
        border:none;box-sizing:border-box}}
  .btn-primary{{background:#1f6feb;color:#fff;margin-bottom:16px}}
  .btn-primary:hover{{background:#388bfd}}
  hr{{border:none;border-top:1px solid #30363d;margin:20px 0}}
  label{{font-size:.8rem;color:#8b949e;display:block;margin-bottom:6px}}
  input{{width:100%;background:#0d1117;border:1px solid #30363d;border-radius:6px;
         color:#e6edf3;padding:9px 12px;font-size:.85rem;outline:none;
         box-sizing:border-box;margin-bottom:10px}}
  input:focus{{border-color:#1f6feb}}
  .btn-secondary{{background:#21262d;color:#e6edf3;border:1px solid #30363d}}
  .step{{font-size:.75rem;color:#484f58;margin-bottom:4px}}
</style>
</head>
<body>
<div class="box">
  <h2>Connect Zerodha</h2>
  <p>Login to Zerodha, then paste the request_token from the redirect URL.</p>

  <p class="step">Step 1 — Click below to open Zerodha login in a new tab</p>
  <a href="{login_url}" target="_blank" class="btn btn-primary">
    Open Zerodha Login ↗
  </a>

  <p class="step">Step 2 — After login, Zerodha redirects to localhost.<br>
  Copy the <strong>request_token</strong> from the URL bar:<br>
  <code style="font-size:.75rem;color:#58a6ff">
    http://localhost:5050/zerodha/callback?<strong>request_token=PASTE_THIS</strong>&status=success
  </code></p>

  <hr>

  <form method="POST" action="/zerodha/manual">
    <label>Paste your request_token here:</label>
    <input type="text" name="request_token" placeholder="e.g. Kxxxxxxxxxxxxxxxx" required autofocus>
    <button type="submit" class="btn btn-secondary">Exchange Token →</button>
  </form>
</div>
</body>
</html>"""


@app.route("/zerodha/debug")
def zerodha_debug():
    """Debug page — shows exactly what keys are loaded and tests checksum."""
    import hashlib as _hl
    _load_dotenv()
    api_key    = os.environ.get("KITE_API_KEY",    "").strip()
    api_secret = os.environ.get("KITE_API_SECRET", "").strip()

    # Check for hidden characters
    key_bytes    = [hex(ord(c)) for c in api_key]
    secret_bytes = [hex(ord(c)) for c in api_secret]
    has_bad_chars_key    = any(ord(c) > 127 or ord(c) < 32 for c in api_key)
    has_bad_chars_secret = any(ord(c) > 127 or ord(c) < 32 for c in api_secret)

    test_token    = "test_token_123"
    test_checksum = _hl.sha256((api_key + test_token + api_secret).encode()).hexdigest()

    return f"""<pre style="background:#0d1117;color:#e6edf3;padding:24px;font-size:13px">
KITE_API_KEY:
  value  = [{api_key}]
  length = {len(api_key)}
  bad chars = {has_bad_chars_key}

KITE_API_SECRET:
  value  = [{api_secret[:8]}...{api_secret[-6:]}]
  length = {len(api_secret)}
  bad chars = {has_bad_chars_secret}
  first 3 bytes = {[hex(ord(c)) for c in api_secret[:3]]}
  last 3 bytes  = {[hex(ord(c)) for c in api_secret[-3:]]}

Test checksum (for 'test_token_123'):
  {test_checksum}

.env file line count for KITE_API_SECRET line:
  {[len(line) for line in open(os.path.join(SERVER_DIR,'.env')) if 'KITE_API_SECRET' in line]}
</pre>"""


@app.route("/zerodha/manual", methods=["POST"])
def zerodha_manual():
    """Manual token exchange — user pastes request_token directly."""
    global KITE_ACCESS_TOKEN, _portfolio_cache
    from flask import request as freq, redirect
    request_token = (freq.form.get("request_token") or "").strip()
    if not request_token:
        return redirect("/zerodha/login")
    return _exchange_token(request_token)


def _exchange_token(request_token: str):
    """Shared token exchange logic used by both callback and manual routes."""
    global KITE_ACCESS_TOKEN, _portfolio_cache
    from flask import redirect

    _load_dotenv()
    api_key    = os.environ.get("KITE_API_KEY",    "").strip()
    api_secret = os.environ.get("KITE_API_SECRET", "").strip()

    if not api_key or not api_secret:
        return ("<h3>API keys missing.</h3>"
                "<p>Add KITE_API_KEY and KITE_API_SECRET to .env</p>"), 400
    try:
        from kiteconnect import KiteConnect
        kite         = KiteConnect(api_key=api_key)
        session_data = kite.generate_session(request_token, api_secret=api_secret)
        access_token = session_data.get("access_token", "")
        user_name    = session_data.get("user_name", "")
    except Exception as e:
        return (f"""<!DOCTYPE html><html><body style="background:#0d1117;color:#e6edf3;
                font-family:sans-serif;padding:40px;max-width:500px;margin:auto">
                <h3 style="color:#f85149">Token exchange failed</h3>
                <pre style="background:#161b22;padding:16px;border-radius:8px;
                font-size:.8rem">{str(e)}</pre>
                <p style="color:#8b949e">The request_token can only be used once and
                expires within seconds of login. Please
                <a href="/zerodha/login" style="color:#58a6ff">try again</a>
                — paste the token immediately after login.</p>
                </body></html>"""), 400

    if not access_token:
        return "<h3>No access token in response.</h3>", 400

    _update_env_key("KITE_ACCESS_TOKEN", access_token)
    KITE_ACCESS_TOKEN = access_token
    _portfolio_cache  = []
    print(f"  ✅  Zerodha connected — {user_name}", flush=True)
    return redirect("/?zerodha=connected")


@app.route("/zerodha/callback")
def zerodha_callback():
    """Handle Zerodha OAuth callback — try auto-exchange, fallback to manual."""
    from flask import request as freq, redirect
    status        = freq.args.get("status", "")
    request_token = (freq.args.get("request_token") or "").strip()
    if status != "success" or not request_token:
        return redirect("/zerodha/login")
    return _exchange_token(request_token)


@app.route("/api/portfolio/status")
def portfolio_status():
    """Quick check: is Zerodha connected and token valid?"""
    if not KITE_API_KEY:
        return jsonify({"connected": False, "reason": "no_api_key"})
    if not KITE_ACCESS_TOKEN:
        return jsonify({"connected": False, "reason": "no_token"})

    import requests as _req
    r = _req.get(f"{KITE_BASE}/user/profile", headers=_kite_headers())
    if r.status_code == 200:
        name = r.json().get("data", {}).get("user_name", "")
        return jsonify({"connected": True, "user": name})
    return jsonify({"connected": False, "reason": "token_expired"})


@app.route("/api/portfolio/holdings")
def portfolio_holdings():
    """Fetch live holdings from Zerodha and return with DB-enriched data."""
    global _portfolio_cache
    if not KITE_ACCESS_TOKEN:
        return jsonify({"connected": False,
                        "error": "Not connected — click Connect Zerodha"})

    import requests as _req
    r = _req.get(f"{KITE_BASE}/portfolio/holdings", headers=_kite_headers())

    if r.status_code == 403:
        return jsonify({"connected": False,
                        "error": "Session expired — click Reconnect to refresh"})
    if not r.ok:
        return jsonify({"connected": False, "error": r.text[:200]})

    raw_holdings = r.json().get("data", [])
    holdings     = []

    for h in raw_holdings:
        sym = h.get("tradingsymbol", "")
        qty = h.get("quantity", 0)
        if qty <= 0:
            continue   # skip sold-out positions

        avg_px  = h.get("average_price", 0)
        last_px = h.get("last_price", 0) or avg_px
        pnl     = (last_px - avg_px) * qty
        pnl_pct = ((last_px - avg_px) / avg_px * 100) if avg_px > 0 else 0

        # Enrich with sector/industry from DB (prefer sector, fall back to industry)
        co = qry("SELECT company_name, COALESCE(sector,industry) FROM companies WHERE symbol=?", [sym])
        name   = co[0][0] if co else sym
        sector = co[0][1] if co else None

        holdings.append({
            "symbol":          sym,
            "name":            name,
            "sector":          sector,
            "quantity":        qty,
            "avg_price":       round(avg_px, 2),
            "current_price":   round(last_px, 2),
            "invested_value":  round(avg_px * qty, 2),
            "current_value":   round(last_px * qty, 2),
            "pnl":             round(pnl, 2),
            "pnl_pct":         round(pnl_pct, 2),
            "day_change_pct":  round(h.get("day_change_percentage", 0), 2),
        })

    # Sort by current value descending
    holdings.sort(key=lambda x: x["current_value"], reverse=True)
    _portfolio_cache = holdings   # store for ERA context

    # Portfolio summary
    total_invested = sum(h["invested_value"] for h in holdings)
    total_current  = sum(h["current_value"]  for h in holdings)
    total_pnl      = total_current - total_invested
    total_pnl_pct  = (total_pnl / total_invested * 100) if total_invested > 0 else 0

    # Sector allocation
    sector_alloc = {}
    for h in holdings:
        s = h["sector"] or "Unknown"
        sector_alloc[s] = sector_alloc.get(s, 0) + h["current_value"]

    # Take a daily DNA snapshot
    if _ERA_PROFILE_ENABLED:
        try:
            threading.Thread(
                target=lambda: get_profile().take_portfolio_snapshot(holdings),
                daemon=True
            ).start()
        except Exception:
            pass

    print(f"  /api/portfolio/holdings  {len(holdings)} positions  "
          f"₹{total_current:,.0f}  ({total_pnl_pct:+.1f}%)", flush=True)

    return jsonify({
        "connected":      True,
        "holdings":       holdings,
        "summary": {
            "total_invested": round(total_invested, 2),
            "total_current":  round(total_current, 2),
            "total_pnl":      round(total_pnl, 2),
            "total_pnl_pct":  round(total_pnl_pct, 2),
            "count":          len(holdings),
        },
        "sector_allocation": {
            k: round(v / total_current * 100, 1)
            for k, v in sorted(sector_alloc.items(),
                                key=lambda x: -x[1])
        } if total_current > 0 else {},
    })


@app.route("/api/portfolio/analysis")
def portfolio_analysis():
    """
    Deep portfolio analytics derived entirely from local DB price + financial data
    and the cached Zerodha holdings. Only returns metrics we can calculate with
    confidence — no external data, no estimates, no hallucinated numbers.
    """
    if not _portfolio_cache:
        return jsonify({"ok": False, "error": "No holdings loaded. Click Refresh first."})

    import datetime, math

    holdings    = _portfolio_cache
    total_value = sum(h["current_value"]  for h in holdings)
    total_inv   = sum(h["invested_value"] for h in holdings)

    if total_value <= 0:
        return jsonify({"ok": False, "error": "Portfolio value is zero."})

    symbols = [h["symbol"] for h in holdings]

    # ── 1. Position weights (sorted descending) ──────────────────────────
    weighted = sorted(
        [(h["symbol"], h["current_value"] / total_value * 100,
          h["name"], h["pnl_pct"], h["day_change_pct"])
         for h in holdings],
        key=lambda x: -x[1]
    )

    # ── 2. Concentration metrics ─────────────────────────────────────────
    weights_only = [w for _, w, *_ in weighted]
    hhi_stock    = round(sum((w / 100) ** 2 for w in weights_only) * 10000)
    top1_w       = round(weights_only[0], 1)              if weights_only else 0
    top3_w       = round(sum(weights_only[:3]), 1)        if len(weights_only) >= 3 else round(sum(weights_only), 1)
    top5_w       = round(sum(weights_only[:5]), 1)        if len(weights_only) >= 5 else round(sum(weights_only), 1)
    top1_sym     = weighted[0][0] if weighted else ""

    # ── 3. Today's P&L (from day_change_pct already in holdings) ─────────
    # prev_value_i = current_value_i / (1 + day_change_pct_i/100)
    today_pnl_abs = 0.0
    prev_total    = 0.0
    for h in holdings:
        dcp = h.get("day_change_pct") or 0
        denom = 1 + dcp / 100
        if denom != 0:
            prev_v     = h["current_value"] / denom
            today_pnl_abs += h["current_value"] - prev_v
            prev_total    += prev_v
    today_pnl_abs = round(today_pnl_abs, 2)
    today_pnl_pct = round(today_pnl_abs / prev_total * 100, 2) if prev_total > 0 else 0.0

    # ── 4. Best / worst performers (overall and today) ────────────────────
    sorted_overall = sorted(holdings, key=lambda x: x["pnl_pct"])
    sorted_today   = sorted(holdings, key=lambda x: x.get("day_change_pct", 0))

    def _perf(h, key):
        return {"symbol": h["symbol"], "name": h["name"][:24],
                "pct": round(h.get(key, 0), 2)}

    best_overall  = _perf(sorted_overall[-1], "pnl_pct")   if sorted_overall else None
    worst_overall = _perf(sorted_overall[0],  "pnl_pct")   if sorted_overall else None
    best_today    = _perf(sorted_today[-1],   "day_change_pct") if sorted_today else None
    worst_today   = _perf(sorted_today[0],    "day_change_pct") if sorted_today else None

    # ── 5. Sector weights + sector HHI ───────────────────────────────────
    # NSE EQUITY_L.csv has sector data for only ~14 of 2364 companies.
    # Strategy: DB first, then yfinance fallback for any symbol still missing.
    sym_ph = ",".join(["?" for _ in symbols])
    try:
        sec_lookup_rows = qry(
            f"SELECT symbol, COALESCE(sector, industry) "
            f"FROM companies WHERE symbol IN ({sym_ph})",
            symbols
        )
        _sec_lkp = {r[0]: r[1] for r in (sec_lookup_rows or [])}
    except Exception:
        _sec_lkp = {}

    # Find symbols still missing sector data and enrich via yfinance
    missing_sector_syms = [s for s in symbols if not _sec_lkp.get(s)]
    if missing_sector_syms:
        yf_secs = _yf_sectors_for(missing_sector_syms)
        for sym, sec in yf_secs.items():
            if sec:
                _sec_lkp[sym] = sec

    sec_val = {}
    for h in holdings:
        s = _sec_lkp.get(h["symbol"]) or "Uncategorised"
        sec_val[s] = sec_val.get(s, 0) + h["current_value"]
    sector_weights = {
        k: round(v / total_value * 100, 1)
        for k, v in sorted(sec_val.items(), key=lambda x: -x[1])
    }
    # Only compute sector HHI when sector coverage is meaningful (>60% classified)
    uncat_pct_for_hhi = sector_weights.get("Uncategorised", 0)
    if uncat_pct_for_hhi <= 40:
        hhi_sector = round(sum((v / 100) ** 2 for v in sector_weights.values()) * 10000)
    else:
        hhi_sector = None   # sector data too sparse — HHI would be misleading

    # ── 6. Batch-fetch 1Y prices for all holdings ─────────────────────────
    one_yr_ago = (datetime.date.today() - datetime.timedelta(days=366)).isoformat()

    try:
        px1y_rows = qry(
            f"SELECT symbol, close FROM prices "
            f"WHERE symbol IN ({sym_ph}) AND date >= ? ORDER BY symbol, date",
            symbols + [one_yr_ago]
        )
    except Exception:
        px1y_rows = []

    px1y_by_sym = {}
    for sym, close in (px1y_rows or []):
        if close and close > 0:
            px1y_by_sym.setdefault(sym, []).append(float(close))

    # ── 7. Per-stock 1Y annualised volatility ─────────────────────────────
    vol_by_sym = {}
    for sym, prices in px1y_by_sym.items():
        if len(prices) < 30:
            continue
        rets    = [(prices[i] - prices[i-1]) / prices[i-1]
                   for i in range(1, len(prices)) if prices[i-1] > 0]
        if len(rets) < 20:
            continue
        mean_r  = sum(rets) / len(rets)
        var_    = sum((r - mean_r) ** 2 for r in rets) / (len(rets) - 1)
        vol_by_sym[sym] = round(math.sqrt(var_) * math.sqrt(252) * 100, 1)

    # Weighted-average portfolio volatility (simple weighted avg — no correlation).
    # True portfolio vol is LOWER than this due to diversification.
    port_vol = None
    covered  = [h for h in holdings if h["symbol"] in vol_by_sym]
    if len(covered) / max(len(holdings), 1) >= 0.5:
        port_vol = round(
            sum((h["current_value"] / total_value) * vol_by_sym[h["symbol"]]
                for h in covered), 1
        )

    # ── 8. Batch-fetch all annual EPS for each holding ────────────────────
    try:
        eps_rows = qry(
            f"SELECT symbol, year, eps FROM financials "
            f"WHERE symbol IN ({sym_ph}) AND period='annual' AND quarter=0 "
            f"  AND eps IS NOT NULL AND eps > 0 "
            f"ORDER BY symbol, year",
            symbols
        )
    except Exception:
        eps_rows = []

    eps_by_sym = {}
    for sym, year, eps in (eps_rows or []):
        if year:
            # FY ends March 31 of that year
            fy_date = f"{int(year)}-03-31"
            eps_by_sym.setdefault(sym, []).append((fy_date, float(eps)))

    # ── 9. Batch-fetch 3Y prices for P/E history ─────────────────────────
    three_yr_ago = (datetime.date.today() - datetime.timedelta(days=3 * 366)).isoformat()
    try:
        px3y_rows = qry(
            f"SELECT symbol, date, close FROM prices "
            f"WHERE symbol IN ({sym_ph}) AND date >= ? ORDER BY symbol, date",
            symbols + [three_yr_ago]
        )
    except Exception:
        px3y_rows = []

    px3y_by_sym = {}
    for sym, dt, close in (px3y_rows or []):
        if close and close > 0:
            px3y_by_sym.setdefault(sym, []).append((str(dt), float(close)))

    # ── 10. Per-stock valuation (P/E vs 3Y historical median) ────────────
    PE_MAX = 150   # cap — above this is almost always a DB data artefact

    def _hist_pe_median(sym):
        """
        Step-function 3Y P/E median: for each price date find the most recent
        annual EPS in effect. Requires ≥ 180 usable P/E points so newly listed
        stocks and pre-profit companies are excluded automatically.
        """
        price_series = px3y_by_sym.get(sym, [])
        eps_series   = eps_by_sym.get(sym, [])
        if not price_series or not eps_series:
            return None
        pe_vals = []
        for date_str, price in price_series:
            prior = [e for fy_d, e in eps_series if fy_d <= date_str]
            if not prior:
                continue
            eps = prior[-1]
            if eps <= 0:
                continue
            pe = price / eps
            if 0 < pe <= PE_MAX:
                pe_vals.append(pe)
        if len(pe_vals) < 180:   # need ≥ ~6 months of valid P/E data
            return None
        pe_vals.sort()
        return round(pe_vals[len(pe_vals) // 2], 1)

    import datetime as _dt
    cur_year = _dt.date.today().year

    valuation_rows = []
    for h in sorted(holdings, key=lambda x: -x["current_value"]):
        sym    = h["symbol"]
        weight = h["current_value"] / total_value * 100
        price  = h["current_price"]

        # Current P/E: use most recent EPS (and record which year it's from)
        eps_series  = eps_by_sym.get(sym, [])   # [(fy_date, eps), ...] sorted asc
        latest_eps  = eps_series[-1][1] if eps_series else None
        latest_year = int(eps_series[-1][0][:4]) if eps_series else None
        eps_stale   = (cur_year - latest_year >= 2) if latest_year else False

        current_pe = None
        if latest_eps and latest_eps > 0 and price > 0:
            raw_pe = price / latest_eps
            if 0 < raw_pe <= PE_MAX:
                current_pe = round(raw_pe, 1)
            # If raw_pe > PE_MAX it's almost certainly a DB artefact — leave None

        hist_pe_med = None if current_pe is None else _hist_pe_median(sym)

        # Signal — compare current P/E to own 3Y historical median
        if current_pe is None and not eps_series:
            signal = "No EPS in DB"
            signal_class = "na"
        elif current_pe is None and eps_series:
            signal = "P/E > 150x (check EPS)"
            signal_class = "na"
        elif hist_pe_med is None:
            signal = "New listing / limited history"
            signal_class = "na"
        elif eps_stale:
            signal = f"EPS data from FY{latest_year} — may be stale"
            signal_class = "na"
        else:
            ratio = current_pe / hist_pe_med
            if ratio > 1.35:
                signal = "Rich vs own 3Y avg"
                signal_class = "warn"
            elif ratio < 0.70:
                signal = "Cheap vs own 3Y avg"
                signal_class = "good"
            elif ratio > 1.15:
                signal = "Slightly above avg"
                signal_class = "warn"
            elif ratio < 0.85:
                signal = "Slightly below avg"
                signal_class = "good"
            else:
                signal = "In line with history"
                signal_class = "neutral"

        valuation_rows.append({
            "symbol":        sym,
            "name":          h["name"][:28],
            "weight":        round(weight, 1),
            "current_pe":    current_pe,
            "latest_eps":    round(latest_eps, 2) if latest_eps else None,
            "eps_year":      latest_year,
            "hist_pe_3y":    hist_pe_med,
            "signal":        signal,
            "signal_class":  signal_class,
            "pnl_pct":       h["pnl_pct"],
            "vol_1y":        vol_by_sym.get(sym),
        })

    # ── 11. HHI interpretation ────────────────────────────────────────────
    def _hhi_label(h):
        if h is None: return (None, None)
        if h < 1000:  return ("Well Diversified",  "good")
        if h < 1500:  return ("Moderately Diversified", "neutral")
        if h < 2500:  return ("Moderately Concentrated", "warn")
        return              ("Highly Concentrated", "danger")

    hhi_stock_label,  hhi_stock_cls  = _hhi_label(hhi_stock)
    hhi_sector_label, hhi_sector_cls = _hhi_label(hhi_sector)

    # ── 12. Generate plain-English insight bullets ───────────────────────
    insights = []

    # Concentration
    if hhi_stock > 2500:
        insights.append(
            f"Portfolio is highly concentrated (HHI {hhi_stock:,}). "
            f"{top1_sym} alone accounts for {top1_w}% and the top 5 positions make up {top5_w}% of value.")
    elif hhi_stock > 1500:
        insights.append(
            f"Portfolio has moderate concentration (HHI {hhi_stock:,}). "
            f"Top 3 holdings account for {top3_w}% of value.")
    else:
        insights.append(
            f"Portfolio is well-diversified across {len(holdings)} positions "
            f"(HHI {hhi_stock:,} — below the 1,000 diversification threshold).")

    # Sector
    known_secs = [(k, v) for k, v in sector_weights.items() if k != 'Uncategorised']
    uncat_pct  = sector_weights.get('Uncategorised', 0)
    if uncat_pct > 40:
        insights.append(
            f"{uncat_pct}% of holdings could not be mapped to a sector — "
            f"sector allocation figures are incomplete and may not reflect true diversification.")
    elif known_secs:
        top_s, top_v = known_secs[0]
        if top_v > 55:
            insights.append(
                f"Heavy sector skew — {top_s} makes up {top_v}% of the portfolio. "
                f"Consider whether you want broader sector exposure.")
        elif len(known_secs) >= 2:
            sec_str = ', '.join(f"{k} {v}%" for k, v in known_secs[:3])
            insights.append(f"Sector spread: {sec_str}"
                            + (f", others {round(100 - sum(v for _, v in known_secs[:3]))}%."
                               if len(known_secs) > 3 else "."))

    # Rich valuations
    rich = [(r['symbol'], r['current_pe'], r['hist_pe_3y'])
            for r in valuation_rows
            if r.get('signal_class') == 'warn' and r.get('current_pe')]
    if rich:
        syms  = ', '.join(f"{s} ({p}x vs {h}x avg)" for s, p, h in rich[:3])
        extra = f" +{len(rich) - 3} more" if len(rich) > 3 else ""
        insights.append(
            f"{len(rich)} position{'s' if len(rich) > 1 else ''} trading above own 3Y P/E average: "
            f"{syms}{extra}. Worth monitoring — not necessarily a sell signal.")

    # Cheap valuations
    cheap = [(r['symbol'], r['current_pe'], r['hist_pe_3y'])
             for r in valuation_rows
             if r.get('signal_class') == 'good' and r.get('current_pe')]
    if cheap:
        syms = ', '.join(f"{s} ({p}x vs {h}x avg)" for s, p, h in cheap[:3])
        insights.append(
            f"{len(cheap)} position{'s' if len(cheap) > 1 else ''} below own 3Y P/E average: "
            f"{syms}. Review if business thesis remains intact.")

    # Volatility
    if port_vol is not None:
        if port_vol < 18:
            insights.append(
                f"Weighted 1Y volatility is {port_vol}% annualised — relatively low. "
                f"Portfolio skews toward large-cap or low-beta stocks.")
        elif port_vol < 30:
            insights.append(
                f"Weighted 1Y volatility is {port_vol}% annualised — moderate and consistent "
                f"with a mixed large-cap Indian equity portfolio.")
        else:
            insights.append(
                f"Weighted 1Y volatility is {port_vol}% annualised — elevated. "
                f"Smaller-cap or high-beta positions may be driving this.")

    # Pre-profit / no EPS
    no_eps = [r['symbol'] for r in valuation_rows if r.get('signal') == 'No EPS in DB']
    if no_eps:
        names = ', '.join(no_eps[:5]) + (f' +{len(no_eps)-5} more' if len(no_eps) > 5 else '')
        insights.append(
            f"{names} {'have' if len(no_eps) > 1 else 'has'} no EPS data in the local DB "
            f"(pre-profit or data not scraped). P/E valuation is unavailable for "
            f"{'these holdings' if len(no_eps) > 1 else 'this holding'}.")

    # Best / worst performer
    by_pnl = sorted(valuation_rows, key=lambda r: r['pnl_pct'], reverse=True)
    if len(by_pnl) >= 2:
        b, w = by_pnl[0], by_pnl[-1]
        insights.append(
            f"Since purchase: {b['symbol']} leads at {b['pnl_pct']:+.1f}%, "
            f"{w['symbol']} trails at {w['pnl_pct']:+.1f}%.")

    insights = insights[:7]

    print(f"  /api/portfolio/analysis  {len(holdings)} positions  "
          f"HHI={hhi_stock}  portVol={port_vol}%", flush=True)

    return jsonify({
        "ok": True,
        "concentration": {
            "hhi":          hhi_stock,
            "hhi_label":    hhi_stock_label,
            "hhi_cls":      hhi_stock_cls,
            "top1_symbol":  top1_sym,
            "top1_weight":  top1_w,
            "top3_weight":  top3_w,
            "top5_weight":  top5_w,
            "num_positions": len(holdings),
        },
        "sector_weights":  sector_weights,
        "sector_hhi":      hhi_sector,
        "sector_hhi_label": hhi_sector_label,
        "sector_hhi_cls":   hhi_sector_cls,
        "today_pnl": {
            "abs": today_pnl_abs,
            "pct": today_pnl_pct,
        },
        "performance": {
            "best_overall":  best_overall,
            "worst_overall": worst_overall,
            "best_today":    best_today,
            "worst_today":   worst_today,
        },
        "position_weights": [
            {"symbol": sym, "weight": round(w, 1), "name": nm,
             "pnl_pct": round(pp, 2), "day_pct": round(dp, 2)}
            for sym, w, nm, pp, dp in weighted
        ],
        "portfolio_vol_weighted": port_vol,
        "valuation": valuation_rows,
        "insights": insights,
        "data_notes": {
            "volatility":  "1Y annualised daily return std-dev from NSE Bhavcopy (local DB). "
                           "Portfolio figure is weighted avg of individual stock vols — "
                           "actual portfolio vol is lower due to diversification effects.",
            "valuation":   "P/E uses most recent annual EPS from Screener.in (local DB). "
                           "3Y historical median uses step-function EPS (EPS in effect at "
                           "each date) — not a flat number. Compared against own history only, "
                           "not sector peers.",
            "not_shown":   "Holding period and alpha vs Nifty are NOT shown — purchase dates "
                           "are unavailable from the Zerodha holdings API endpoint.",
        },
    })


def _era_portfolio_context() -> str:
    """Build a portfolio context string for ERA from cached holdings."""
    if not _portfolio_cache:
        return ""
    lines = ["\n=== USER'S LIVE PORTFOLIO (Zerodha) ==="]
    total_v = sum(h["current_value"] for h in _portfolio_cache)
    for h in _portfolio_cache:
        weight = h["current_value"] / total_v * 100 if total_v > 0 else 0
        lines.append(
            f"  {h['symbol']:12s} {h['quantity']:>6} shares | "
            f"avg ₹{h['avg_price']:>8.2f} | "
            f"current ₹{h['current_price']:>8.2f} | "
            f"invested ₹{h['invested_value']:>10,.0f} | "
            f"current value ₹{h['current_value']:>10,.0f} | "
            f"P&L {h['pnl_pct']:+.1f}% (₹{h['pnl']:+,.0f}) | "
            f"weight {weight:.1f}%"
        )
    total_pnl_pct = sum(h["pnl"] for h in _portfolio_cache) / \
                    sum(h["invested_value"] for h in _portfolio_cache) * 100 \
                    if _portfolio_cache else 0
    lines.append(f"\n  Overall portfolio P&L: {total_pnl_pct:+.1f}%")
    lines.append("=== END PORTFOLIO ===")
    return "\n".join(lines)


# Approximate sector P/E medians for Indian listed companies
_SECTOR_PE_MEDIAN = {
    "Technology":            28, "Financial Services":  16,
    "Consumer Defensive":    35, "Healthcare":          32,
    "Consumer Cyclical":     22, "Industrials":         24,
    "Basic Materials":       12, "Energy":              11,
    "Communication Services":20, "Real Estate":         20,
    "Utilities":             15,
}

def _has_position_context(ticker: str, history: list) -> bool:
    """
    Check if the conversation already contains information about the user's
    position in this stock — so ERA doesn't ask the same question twice.
    Searches ALL history (not just recent) so context isn't lost when
    the 6-turn window slides past the original answer.
    """
    holds_signals = [
        "i hold", "i own", "i bought", "i have", "my average", "my avg",
        "i purchased", "shares at", "long back", "years ago", "year ago",
        "i've held", "been holding", "holding since",
    ]
    no_hold_signals = [
        "not holding", "don't hold", "don't own", "not my holding",
        "looking to buy", "thinking of buying", "considering buying",
        "on my watchlist", "watching it", "just curious", "researching it",
        "on watchlist",
    ]
    # Check ALL history — not just last N — so old answers aren't forgotten
    for turn in history:
        if turn.get("role") != "user":
            continue
        content = (turn.get("content") or "").lower()
        if any(sig in content for sig in holds_signals + no_hold_signals):
            return True
    # Also check if ERA already asked a position question in any turn
    for turn in history:
        if turn.get("role") != "assistant":
            continue
        content = (turn.get("content") or "").lower()
        if any(q in content for q in ["do you hold", "are you holding",
                                       "do you own", "is this a position",
                                       "is it on your watchlist"]):
            return True
    return False


def _extract_position_summary(ticker: str, history: list) -> str:
    """
    Extract what the user said about their position from full conversation history.
    Returns a one-liner summary to inject into the system prompt so the model
    never re-asks an already-answered question.
    """
    holds_signals = [
        "i hold", "i own", "i bought", "i have", "my average", "my avg",
        "i purchased", "long back", "years ago", "year ago",
        "i've held", "been holding", "holding since",
    ]
    no_hold_signals = [
        "not holding", "don't hold", "don't own", "looking to buy",
        "thinking of buying", "considering buying", "on my watchlist",
        "watching it", "just curious", "researching it", "on watchlist",
    ]
    buy_price_signals = ["₹", "rs ", "average", "avg", "buy price", "bought at",
                         "price was", "around", "cost"]

    holds_msgs = []
    no_hold = False

    for turn in history:
        if turn.get("role") != "user":
            continue
        content_raw = (turn.get("content") or "")
        content = content_raw.lower()
        if any(sig in content for sig in no_hold_signals):
            no_hold = True
        if any(sig in content for sig in holds_signals):
            holds_msgs.append(content_raw.strip())

    if no_hold and not holds_msgs:
        return f"User does NOT hold {ticker} — they are researching it as a potential entry."

    if holds_msgs:
        # Collect buy price messages too
        price_msgs = [m for m in holds_msgs
                      if any(s in m.lower() for s in buy_price_signals)]
        summary = f"User HOLDS {ticker}."
        # Add their most informative message (prefer one with price info)
        detail = price_msgs[-1] if price_msgs else holds_msgs[-1]
        if len(detail) <= 120:
            summary += f" They said: \"{detail}\""
        return summary

    return ""


def _needs_news_search(message: str) -> bool:
    """Check if the question likely requires recent news/regulatory info."""
    news_kw = [
        "fda", "usfda", "sebi", "rbi", "news", "latest", "recent", "announce",
        "quarterly result", "q1", "q2", "q3", "q4", "fy25", "fy26",
        "acquisition", "merger", "lawsuit", "penalty", "approval",
        "rejection", "inspection", "warning letter", "recall", "ban",
        "management change", "ceo change", "new product", "deal", "contract",
        "order win", "launch", "plant", "facility", "regulatory",
    ]
    m = message.lower()
    return any(kw in m for kw in news_kw)


def _era_fetch_news(ticker: str) -> str:
    """Fetch recent news for a stock via yfinance and return formatted text."""
    try:
        import yfinance as yf
        from datetime import datetime
        stock = yf.Ticker(f"{ticker}.NS")
        news  = stock.news or []
        if not news:
            return ""
        lines = []
        for n in news[:6]:
            title     = n.get("title", "").strip()
            publisher = n.get("publisher", "")
            ts        = n.get("providerPublishTime", 0)
            date_str  = datetime.fromtimestamp(ts).strftime("%b %Y") if ts else ""
            snippet   = (n.get("summary") or "")[:180].strip()
            line = f"• {title}"
            if publisher or date_str:
                line += f" ({', '.join(filter(None, [publisher, date_str]))})"
            if snippet:
                line += f"\n  {snippet}"
            lines.append(line)
        return "\n".join(lines)
    except Exception:
        return ""


def _era_position_context(ticker: str, message: str, history: list) -> str:
    """
    Returns instructions for ERA about the user's position in this stock.

    Rules:
    - Stock is in Zerodha portfolio → ERA already has full context, no question needed
    - Context established in history → inject summary so model never re-asks
    - No context yet + holds signal needed → ERA asks ONE specific question:
        first "do you hold?" then (if yes + no price) "when did you buy?"
    """
    if not ticker:
        return ""

    # Stock in connected portfolio — full context already in system prompt
    in_portfolio = any(h["symbol"] == ticker for h in _portfolio_cache)
    if in_portfolio:
        return ""

    # Context already established — inject what we know so the model doesn't re-ask
    if _has_position_context(ticker, history):
        summary = _extract_position_summary(ticker, history)
        if summary:
            # Check if we still need buy date/price (they hold it but haven't said price)
            buy_price_signals = ["₹", "rs ", "average", "avg", "buy price",
                                 "bought at", "price was", "around", "cost"]
            user_msgs = " ".join(
                (t.get("content") or "").lower()
                for t in history if t.get("role") == "user"
            )
            holds_but_no_price = (
                "does NOT hold" not in summary
                and not any(s in user_msgs for s in buy_price_signals)
            )
            note = ""
            if holds_but_no_price:
                note = (
                    f"\nYou know they hold {ticker} but don't yet know when/at what price they bought. "
                    f"If it's natural in context, ask: "
                    f"\"Roughly when did you buy, and at what price? Even a ballpark helps me "
                    f"show you what the stock looked like at entry vs now.\""
                )
            return (
                f"\n=== POSITION CONTEXT (from earlier in conversation) ===\n"
                f"{summary}\n"
                f"CRITICAL: Do NOT ask whether the user holds {ticker} — they already told you.{note}\n"
                f"=== END ===\n"
            )
        # Context detected but couldn't extract — just suppress re-asking
        return (
            f"\n=== NOTE ===\n"
            f"The user has already answered questions about their position in {ticker}. "
            f"Do NOT ask 'do you hold this?' or 'is it on your watchlist?' again.\n"
            f"=== END ===\n"
        )

    # No context yet — determine if the question needs it
    msg_lower = message.lower()
    is_factual = any(w in msg_lower for w in [
        "what does", "who is", "what is", "tell me about", "explain",
        "history of", "background", "what sector"
    ])
    if is_factual:
        return ""

    needs_context = any(w in msg_lower for w in [
        "buy", "sell", "hold", "invest", "overvalued", "undervalued",
        "good", "bad", "worth", "should i", "valuation", "fair value",
        "target", "upside", "downside", "risk", "recommendation",
        "analyse", "analyze", "review", "check", "opinion",
        "entry", "exit", "add", "reduce", "book", "profit",
        "expensive", "cheap", "falling", "rising", "why", "impact",
    ])
    if not needs_context:
        return ""

    # Classify to pick the right first question
    is_anxious    = any(w in msg_lower for w in ["falling", "down", "loss",
                                                   "dropped", "crashing", "worried"])
    is_buy_intent = any(w in msg_lower for w in ["buy", "invest", "entry",
                                                   "initiate", "add", "start"])
    is_valuation  = any(w in msg_lower for w in ["overvalued", "undervalued",
                                                   "fair value", "worth", "expensive", "cheap"])

    if is_anxious:
        q_hint = ("ask ONE question first: \"Are you holding this or reviewing it from the outside?\"")
    elif is_buy_intent:
        q_hint = ("ask ONE question first: \"What's drawing you to it — value play, "
                  "growth story, or something specific?\"")
    elif is_valuation:
        q_hint = ("ask ONE question first: \"Do you hold this already, or sizing up a potential entry?\"")
    else:
        q_hint = ("ask ONE question first: \"Do you hold this, or looking at it fresh?\" "
                  "— helps frame the analysis.")

    return (
        f"\n=== POSITION CONTEXT MISSING ===\n"
        f"{ticker} is NOT in the user's connected portfolio and they haven't said "
        f"whether they hold it.\n"
        f"Before giving investment analysis: {q_hint}\n"
        f"Keep your answer brief while waiting. Once they answer, do a proper analysis "
        f"tailored to their situation — including:\n"
        f"• If they hold it: ask when they bought (to compare entry P/E vs now, Nifty performance since)\n"
        f"• How sector peers have done over the same period\n"
        f"• Whether the investment rationale still holds\n"
        f"=== END ===\n"
    )


_PORTFOLIO_WIDE_TRIGGERS = [
    "my portfolio", "my holding", "all my", "all stock", "which stock",
    "which of my", "any stock", "any of my", "overvalued", "overweight",
    "undervalued", "book profit", "profit booking", "best performer",
    "worst performer", "analyse my", "analyze my", "review my",
    "check my", "scan my", "across portfolio", "portfolio health",
]

def _is_portfolio_wide_question(message: str) -> bool:
    m = message.lower()
    return any(kw in m for kw in _PORTFOLIO_WIDE_TRIGGERS)


def _era_portfolio_valuation_context() -> str:
    """
    Pre-compute valuations for ALL holdings and return a smart analysis table.
    Called when ERA gets a portfolio-wide question.

    Smart logic (user-defined):
    - Profitable position (P&L > 0) + weight ≥ 5% + P/E stretched
      → flag as worth considering partial profit booking
    - Loss-making position + extremely overvalued (P/E > 2× sector median)
      → flag: thesis may be broken (both price AND valuation against you)
    - Loss-making + reasonable valuation
      → stay invested; valuation isn't the problem
    - Pre-profit companies (no P/E)
      → use revenue growth direction instead
    """
    if not _portfolio_cache:
        return ""

    total_value = sum(h["current_value"] for h in _portfolio_cache)
    symbols     = [h["symbol"] for h in _portfolio_cache]

    # Batch-fetch latest financials for all holdings
    ph = ",".join(["?" for _ in symbols])
    rows = qry(f"""
        SELECT f.symbol, f.year, f.eps, f.revenue, f.net_profit, c.sector
        FROM financials f
        JOIN companies c ON c.symbol = f.symbol
        WHERE f.symbol IN ({ph})
          AND f.period = 'annual'
          AND f.year = (SELECT MAX(year) FROM financials
                        WHERE symbol = f.symbol AND period = 'annual')
    """, symbols)
    fin_by_sym = {r[0]: {"year":r[1],"eps":r[2],"revenue":r[3],"pat":r[4],"sector":r[5]}
                  for r in (rows or [])}

    lines = ["\n=== PORTFOLIO-WIDE VALUATION ANALYSIS ===",
             "ERA has pre-computed the following for EVERY holding. "
             "Use this to give a complete, portfolio-wide answer.\n",
             f"{'Symbol':<12}{'Weight':>7}{'P&L':>8}{'P/E':>7}"
             f"{'Sect Median P/E':>16}{'Signal':<20} Notes"]
    lines.append("─" * 85)

    for h in sorted(_portfolio_cache, key=lambda x: -x["current_value"]):
        sym     = h["symbol"]
        weight  = h["current_value"] / total_value * 100 if total_value > 0 else 0
        pnl_pct = h["pnl_pct"]
        price   = h["current_price"]
        fin     = fin_by_sym.get(sym, {})
        sector  = fin.get("sector") or ""
        eps     = fin.get("eps")
        pat     = fin.get("pat")
        revenue = fin.get("revenue")

        # Compute P/E
        pe = None
        if eps and eps > 0 and price:
            pe = round(price / eps, 1)

        sect_pe = _SECTOR_PE_MEDIAN.get(sector)

        # ── Smart signal logic ────────────────────────────────────────────
        is_profitable_position = pnl_pct > 0
        is_high_weight         = weight >= 5.0
        is_loss_position       = pnl_pct < -5

        if pe is None:
            # Pre-profit company
            rev_note = f"Revenue ₹{revenue:,.0f} Cr" if revenue else "Revenue N/A"
            signal   = "Pre-profit"
            note     = f"{rev_note}. Value depends on path to profitability."
        elif is_profitable_position and is_high_weight:
            # Profitable + meaningful weight — most important to check
            if sect_pe and pe > sect_pe * 1.3:
                signal = "⚠️  Rich — review"
                note   = (f"P/E {pe}x vs sector {sect_pe}x median. "
                          f"Profitable position at {weight:.1f}% weight — "
                          f"worth considering partial profit booking.")
            elif sect_pe and pe < sect_pe * 0.75:
                signal = "✓  Cheap"
                note   = f"P/E {pe}x below sector median {sect_pe}x. Room to run."
            else:
                signal = "✓  Reasonable"
                note   = f"P/E {pe}x near sector median {sect_pe}x."
        elif is_loss_position:
            # Loss-making — only flag if valuation is also working against you
            if sect_pe and pe > sect_pe * 1.8:
                signal = "⚠️  Thesis at risk"
                note   = (f"Down {pnl_pct:.1f}% AND P/E {pe}x is {pe/sect_pe:.1f}x "
                          f"sector median. Both price and valuation are against you.")
            else:
                signal = "Hold — valuation ok"
                note   = (f"Down {pnl_pct:.1f}% but P/E {pe}x is reasonable vs "
                          f"sector {sect_pe}x. Valuation isn't the problem.")
        else:
            # Profitable but small weight, or marginal
            if sect_pe and pe > sect_pe * 1.3:
                signal = "Slightly rich"
                note   = f"P/E {pe}x above sector {sect_pe}x but small position ({weight:.1f}%)."
            else:
                signal = "✓  Fine"
                note   = f"P/E {pe}x vs sector {sect_pe}x. No action needed."

        pe_str   = f"{pe}x"   if pe      else "N/A"
        sect_str = f"{sect_pe}x" if sect_pe else "—"
        lines.append(
            f"{sym:<12}{weight:>6.1f}%{pnl_pct:>+7.1f}%{pe_str:>7}"
            f"{sect_str:>16}  {signal:<20} {note}"
        )

    lines.append("─" * 85)
    lines.append("When answering: lead with the ⚠️ flagged positions, "
                 "then the large holdings, then the rest.")
    lines.append("=== END VALUATION ANALYSIS ===\n")
    return "\n".join(lines)


# ══════════════════════════════════════════════════════════════════════════════
#  INVESTOR DNA API
# ══════════════════════════════════════════════════════════════════════════════

@app.route("/api/dna/view", methods=["POST"])
def dna_log_view():
    """Log a stock view event."""
    if not _ERA_PROFILE_ENABLED:
        return jsonify({"ok": False})
    from flask import request as freq
    d      = freq.get_json(silent=True) or {}
    ticker = (d.get("ticker") or "").upper()
    price  = d.get("price")
    held   = any(h["symbol"] == ticker for h in _portfolio_cache)
    try:
        get_profile().log_stock_view(ticker, held=held, price=price)
    except Exception:
        pass
    return jsonify({"ok": True})


@app.route("/api/dna/profile")
def dna_profile():
    """Return the current Investor DNA profile."""
    if not _ERA_PROFILE_ENABLED:
        return jsonify({"enabled": False})
    try:
        p       = get_profile()
        profile = p.get_profile()
        con     = p._conn()
        total_q = con.execute("SELECT COUNT(*) FROM era_conversations").fetchone()[0]
        total_v = con.execute("SELECT COUNT(DISTINCT ticker) FROM era_stock_views").fetchone()[0]
        snaps   = con.execute("SELECT COUNT(*) FROM era_portfolio_snapshots").fetchone()[0]

        # Top asked stocks
        top_asked = con.execute("""
            SELECT ticker, COUNT(*) as n FROM era_conversations
            WHERE ticker != '' GROUP BY ticker ORDER BY n DESC LIMIT 5
        """).fetchall()

        # Question type breakdown
        qtypes = con.execute("""
            SELECT question_type, COUNT(*) as n FROM era_conversations
            GROUP BY question_type ORDER BY n DESC
        """).fetchall()
        con.close()

        return jsonify({
            "enabled":     True,
            "profile":     profile,
            "stats": {
                "conversations":  total_q,
                "stocks_viewed":  total_v,
                "snapshot_days":  snaps,
            },
            "top_asked": [{"symbol": r[0], "count": r[1]} for r in top_asked],
            "question_types": [{"type": r[0], "count": r[1]} for r in qtypes],
        })
    except Exception as e:
        return jsonify({"enabled": True, "error": str(e)})


@app.route("/api/dna/nudges")
def dna_nudges():
    """Return proactive portfolio nudges."""
    if not _ERA_PROFILE_ENABLED or not _portfolio_cache:
        return jsonify({"nudges": []})
    try:
        nudges = get_profile().get_nudges(_portfolio_cache, db_config.connection_string())
        return jsonify({"nudges": nudges})
    except Exception as e:
        return jsonify({"nudges": [], "error": str(e)})


@app.route("/api/dna/rebuild", methods=["POST"])
def dna_rebuild():
    """Manually trigger a profile rebuild."""
    if not _ERA_PROFILE_ENABLED:
        return jsonify({"ok": False})
    try:
        traits = get_profile().rebuild_profile()
        return jsonify({"ok": True, "traits_updated": len(traits)})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)})


@app.route("/era")
def era_fullscreen():
    """Full-screen ERA chat page."""
    from flask import send_from_directory
    return send_from_directory(SERVER_DIR, "era_chat.html")


@app.route("/")
def index():
    from flask import send_from_directory
    return send_from_directory(SERVER_DIR, "stock_analyzer.html")


@app.route("/explore")
def explore():
    """Read-only SQL explorer for data verification."""
    return _EXPLORE_HTML


@app.route("/api/explore/query", methods=["POST"])
def explore_query():
    from flask import request as freq
    sql = (freq.get_json(silent=True) or {}).get("sql", "").strip()
    if not sql:
        return jsonify({"error": "No SQL provided"}), 400

    # Only allow SELECT statements
    first_word = sql.lstrip().split()[0].upper() if sql.strip() else ""
    if first_word not in ("SELECT", "WITH", "SHOW", "DESCRIBE", "PRAGMA"):
        return jsonify({"error": "Only SELECT queries are allowed."}), 403

    try:
        t0 = time.time()
        rows = qry(sql)
        # Get column names via a separate describe call
        con_tmp = db_config.connect(read_only=True)
        cur = con_tmp.execute(sql)
        cols = [d[0] for d in cur.description] if cur.description else []
        rows = cur.fetchall()
        con_tmp.close()
        ms   = int((time.time() - t0) * 1000)
        return jsonify({
            "columns": cols,
            "rows":    [[str(v) if v is not None else "" for v in r] for r in rows[:2000]],
            "total":   len(rows),
            "ms":      ms,
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 400


_EXPLORE_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>ERA — Data Explorer</title>
<style>
  :root{--bg:#0d1117;--card:#161b22;--border:#30363d;--t1:#e6edf3;--t2:#8b949e;
        --blue:#1f6feb;--blue-l:#58a6ff;--green-l:#3fb950;--red:#f85149;--yellow:#d29922;}
  *{box-sizing:border-box;margin:0;padding:0;}
  body{background:var(--bg);color:var(--t1);font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;
       min-height:100vh;padding:24px;}
  h1{font-size:1.2rem;color:var(--blue-l);margin-bottom:4px;}
  .sub{font-size:.8rem;color:var(--t2);margin-bottom:20px;}
  .layout{display:grid;grid-template-columns:240px 1fr;gap:16px;align-items:start;}
  .presets{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:14px;}
  .presets h3{font-size:.75rem;text-transform:uppercase;letter-spacing:.06em;
              color:var(--t2);margin-bottom:10px;}
  .preset-btn{display:block;width:100%;text-align:left;background:none;
              border:1px solid var(--border);border-radius:6px;color:var(--t1);
              padding:7px 10px;font-size:.78rem;cursor:pointer;margin-bottom:6px;
              transition:border-color .15s,background .15s;}
  .preset-btn:hover{border-color:var(--blue);background:rgba(31,111,235,.08);}
  .main{display:flex;flex-direction:column;gap:12px;}
  .query-box{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:14px;}
  .ticker-row{display:flex;gap:8px;margin-bottom:10px;}
  #ticker-input{background:#0d1117;border:1px solid var(--border);border-radius:6px;
                color:var(--t1);padding:6px 10px;font-size:.85rem;width:120px;outline:none;}
  #ticker-input:focus{border-color:var(--blue);}
  textarea#sql{width:100%;background:#0d1117;border:1px solid var(--border);border-radius:6px;
               color:var(--t1);font-family:"SF Mono",monospace;font-size:.82rem;
               padding:10px 12px;resize:vertical;height:110px;outline:none;}
  textarea#sql:focus{border-color:var(--blue);}
  .btn-row{display:flex;gap:8px;margin-top:10px;align-items:center;}
  #run-btn{background:var(--blue);border:none;border-radius:6px;color:#fff;
           padding:7px 20px;font-size:.85rem;cursor:pointer;font-weight:600;}
  #run-btn:hover{background:#388bfd;}
  #status{font-size:.78rem;color:var(--t2);}
  .results{background:var(--card);border:1px solid var(--border);border-radius:10px;overflow:hidden;}
  .results-head{padding:10px 14px;border-bottom:1px solid var(--border);
                font-size:.78rem;color:var(--t2);display:flex;justify-content:space-between;}
  .tbl-wrap{overflow-x:auto;max-height:420px;overflow-y:auto;}
  table{border-collapse:collapse;width:100%;font-size:.78rem;}
  thead th{background:#1c2128;position:sticky;top:0;padding:7px 12px;text-align:left;
            font-weight:600;color:var(--t2);border-bottom:1px solid var(--border);white-space:nowrap;}
  tbody td{padding:5px 12px;border-bottom:1px solid rgba(48,54,61,.6);
            white-space:nowrap;max-width:260px;overflow:hidden;text-overflow:ellipsis;}
  tbody tr:hover td{background:rgba(31,111,235,.06);}
  .err{color:var(--red);padding:12px 14px;font-size:.82rem;}
  .schema{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:14px;margin-top:12px;}
  .schema h3{font-size:.75rem;text-transform:uppercase;letter-spacing:.06em;color:var(--t2);margin-bottom:8px;}
  .schema-table{font-size:.75rem;color:var(--t2);margin-bottom:6px;}
  .schema-table strong{color:var(--blue-l);}
</style>
</head>
<body>
<h1>🔍  ERA Data Explorer</h1>
<p class="sub">Read-only SQL queries against india_market.duckdb — verify any figure ERA gives you.</p>

<div class="layout">
  <div>
    <div class="presets">
      <h3>Quick checks</h3>
      <button class="preset-btn" onclick="setQuery('financials','SELECT year, revenue, net_profit, ebitda, eps, debt, cash_equivalents, operating_cash_flow, capital_expenditure FROM financials WHERE symbol=\\'{t}\\' AND period=\\'annual\\' ORDER BY year DESC LIMIT 10')">Annual financials</button>
      <button class="preset-btn" onclick="setQuery('prices','SELECT date, open, high, low, close, volume FROM prices WHERE symbol=\\'{t}\\' ORDER BY date DESC LIMIT 20')">Recent prices</button>
      <button class="preset-btn" onclick="setQuery('shareholding','SELECT quarter_end, promoter_pct, fii_pct, dii_pct, public_pct FROM shareholding WHERE symbol=\\'{t}\\' ORDER BY quarter_end DESC LIMIT 8')">Shareholding history</button>
      <button class="preset-btn" onclick="setQuery('peers','SELECT c.symbol, c.company_name, f.year, f.revenue, f.net_profit, f.eps FROM financials f JOIN companies c ON c.symbol=f.symbol WHERE c.sector=(SELECT sector FROM companies WHERE symbol=\\'{t}\\') AND f.period=\\'annual\\' AND f.year=(SELECT MAX(year) FROM financials WHERE symbol=f.symbol AND period=\\'annual\\') ORDER BY f.revenue DESC LIMIT 10')">Sector peers</button>
      <button class="preset-btn" onclick="setQuery('benchmarks','SELECT * FROM sector_benchmarks ORDER BY sector, metric')">Sector benchmarks</button>
      <button class="preset-btn" onclick="setQuery('company','SELECT * FROM companies WHERE symbol=\\'{t}\\'')">Company info</button>
      <button class="preset-btn" onclick="setQuery('52w','SELECT MAX(high) as high_52w, MIN(low) as low_52w, MAX(close) as latest_close FROM prices WHERE symbol=\\'{t}\\' AND date >= CURRENT_DATE - INTERVAL 365 DAYS')">52-week range</button>
      <button class="preset-btn" onclick="setQuery('divyield','SELECT year, net_profit, eps, shares_outstanding, cash_equivalents FROM financials WHERE symbol=\\'{t}\\' AND period=\\'annual\\' ORDER BY year DESC LIMIT 5')">EPS + shares data</button>
    </div>

    <div class="schema" style="margin-top:12px;">
      <h3>Schema</h3>
      <div class="schema-table"><strong>companies</strong><br>symbol, company_name, sector, industry</div>
      <div class="schema-table"><strong>prices</strong><br>symbol, date, open, high, low, close, volume</div>
      <div class="schema-table"><strong>financials</strong><br>symbol, period, year, quarter, revenue, net_profit, ebitda, eps, assets, liabilities, equity, debt, operating_cash_flow, capital_expenditure, depreciation_amortisation, shares_outstanding, cash_equivalents, profit_before_tax, tax_expense</div>
      <div class="schema-table"><strong>shareholding</strong><br>symbol, quarter_end, promoter_pct, fii_pct, dii_pct, public_pct</div>
      <div class="schema-table"><strong>sector_benchmarks</strong><br>sector, metric, value</div>
    </div>
  </div>

  <div class="main">
    <div class="query-box">
      <div class="ticker-row">
        <input id="ticker-input" placeholder="Ticker e.g. TCS" value="TCS" />
        <span style="font-size:.78rem;color:var(--t2);align-self:center;">{t} in queries = this ticker</span>
      </div>
      <textarea id="sql" spellcheck="false">SELECT year, revenue, net_profit, ebitda, eps, debt, cash_equivalents
FROM financials
WHERE symbol = 'TCS' AND period = 'annual'
ORDER BY year DESC
LIMIT 10</textarea>
      <div class="btn-row">
        <button id="run-btn" onclick="runQuery()">▶  Run Query</button>
        <span id="status"></span>
      </div>
    </div>
    <div class="results" id="results" style="display:none"></div>
  </div>
</div>

<script>
function setQuery(type, tpl) {
  const t = document.getElementById('ticker-input').value.trim().toUpperCase() || 'TCS';
  document.getElementById('sql').value = tpl.replaceAll('{t}', t);
  runQuery();
}

function ticker() {
  return document.getElementById('ticker-input').value.trim().toUpperCase() || 'TCS';
}

async function runQuery() {
  const sql = document.getElementById('sql').value
    .replaceAll('{t}', ticker());
  const status = document.getElementById('status');
  const results = document.getElementById('results');
  status.textContent = 'Running…';
  results.style.display = 'none';

  try {
    const r = await fetch('/api/explore/query', {
      method: 'POST',
      headers: {'Content-Type':'application/json'},
      body: JSON.stringify({sql}),
    });
    const d = await r.json();
    if (d.error) {
      results.innerHTML = '<div class="err">❌ ' + d.error + '</div>';
      results.style.display = 'block';
      status.textContent = '';
      return;
    }
    const shown = Math.min(d.total, 2000);
    let html = '<div class="results-head"><span>' + d.total + ' rows';
    if (d.total > 2000) html += ' (showing first 2000)';
    html += '</span><span>' + d.ms + ' ms</span></div><div class="tbl-wrap"><table><thead><tr>';
    for (const c of d.columns) html += '<th>' + c + '</th>';
    html += '</tr></thead><tbody>';
    for (const row of d.rows) {
      html += '<tr>';
      for (const v of row) html += '<td title="' + v + '">' + v + '</td>';
      html += '</tr>';
    }
    html += '</tbody></table></div>';
    results.innerHTML = html;
    results.style.display = 'block';
    status.textContent = '';
  } catch(e) {
    status.textContent = '⚠️ ' + e.message;
  }
}

// Update ticker in SQL when input changes
document.getElementById('ticker-input').addEventListener('change', function() {
  const sql = document.getElementById('sql');
  // Only auto-update if query contains old ticker pattern
  sql.value = sql.value;
});

// Cmd+Enter to run
document.getElementById('sql').addEventListener('keydown', e => {
  if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') { e.preventDefault(); runQuery(); }
});

runQuery(); // run default on load
</script>
</body>
</html>"""


# ══════════════════════════════════════════════════════════════════════════════
#  ERA CHAT  — hyper-personalised finbot
# ══════════════════════════════════════════════════════════════════════════════
def _era_build_context(sym: str) -> str:
    """
    Build a comprehensive context string for ERA chat.
    Cached per ticker for 30 minutes to avoid repeated DB + yfinance calls.
    """
    cached = cache_get(f"__era_ctx_{sym}__")
    if cached:
        return cached

    from datetime import datetime, timedelta
    lines = []

    # ── 1. Company identity ───────────────────────────────────────────────────
    co = qry("SELECT company_name, sector, industry FROM companies WHERE symbol=?", [sym])
    sector = industry = name = None
    if co:
        name, sector, industry = co[0]
        lines.append(f"Company: {name} (NSE: {sym})")
        if sector:   lines.append(f"Sector: {sector}")
        if industry: lines.append(f"Industry: {industry}")
    else:
        lines.append(f"Ticker: {sym} (may be delisted or not in NSE list)")

    # ── 2. Price snapshot ─────────────────────────────────────────────────────
    price_row = qry(
        "SELECT close, date FROM prices WHERE symbol=? ORDER BY date DESC LIMIT 1", [sym])
    price_val = price_row[0][0] if price_row else None
    if price_val:
        lines.append(f"Current Price: ₹{price_val:,.2f} (as of {price_row[0][1]})")

    cutoff_52w = (datetime.now() - timedelta(days=365)).strftime("%Y-%m-%d")
    rng = qry("SELECT MAX(high), MIN(low) FROM prices WHERE symbol=? AND date >= ?",
              [sym, cutoff_52w])
    if rng and rng[0][0]:
        lines.append(f"52-Week High / Low: ₹{rng[0][0]:,.2f} / ₹{rng[0][1]:,.2f}")

    # ── 3. Annual financials (last 5 FYs) ─────────────────────────────────────
    fin = qry("""
        SELECT year, revenue, net_profit, ebitda, eps, debt, cash_equivalents,
               operating_cash_flow, capital_expenditure, shares_outstanding, equity
        FROM financials WHERE symbol=? AND period='annual'
        ORDER BY year DESC LIMIT 5
    """, [sym])

    mcap_cr = shares_val = None

    # Detect bank/financial early so we can suppress FCF in rows
    _BANK_KEYWORDS = ('bank', 'nbfc', 'financial services', 'insurance',
                      'housing finance', 'microfinance')
    is_bank = any(k in (sector or '').lower() or k in (industry or '').lower()
                  or k in (name or '').lower() for k in _BANK_KEYWORDS)

    if fin:
        lines.append(f"\nFinancial History (₹ Cr, most recent first):")
        for r in fin:
            yr, rev, pat, ebitda, eps, debt, cash, ocf, capex, shares, eq = r
            parts = [f"FY{yr}"]
            if rev:   parts.append(f"Rev={rev:,.0f}")
            if pat:   parts.append(f"PAT={pat:,.0f}")
            if ebitda:parts.append(f"EBITDA={ebitda:,.0f}")
            if eps:   parts.append(f"EPS=₹{eps:.2f}")
            if debt is not None: parts.append(f"Debt={debt:,.0f}")
            if cash:  parts.append(f"Cash={cash:,.0f}")
            # FCF is meaningless for banks — omit entirely to avoid contradictory analysis
            if not is_bank and ocf is not None:
                fcf = sf((ocf or 0) - (capex or 0))
                if fcf is not None:
                    parts.append(f"FCF={fcf:,.0f}")
            lines.append("  " + " | ".join(parts))

        latest = fin[0]
        latest_yr, rev_l, pat_l, ebitda_l, eps_l, debt_l, cash_l, ocf_l, capex_l, shares_l, eq_l = latest
        shares_val = shares_l

        # Key ratios
        ratios = []
        if price_val and eps_l and eps_l > 0:
            ratios.append(f"P/E: {sf(price_val/eps_l)}x")
        if rev_l and pat_l and rev_l > 0:
            ratios.append(f"PAT Margin: {sf(pat_l/rev_l*100,1)}%")
        if price_val and shares_l and shares_l > 0:
            mcap_cr = sf(shares_l * price_val / 1e7, 0)
            ratios.append(f"Market Cap: ₹{mcap_cr:,.0f} Cr")
            if ebitda_l and ebitda_l > 0:
                ev = mcap_cr + (debt_l or 0) - (cash_l or 0)
                ratios.append(f"EV/EBITDA: {sf(ev/ebitda_l,1)}x")
        if eq_l and pat_l and eq_l > 0:
            ratios.append(f"ROE: {sf(pat_l/eq_l*100,1)}%")
        if ratios:
            lines.append("\nKey Ratios: " + " | ".join(ratios))

        if is_bank:
            lines.append("\nNote for ERA: This is a banking stock. "
                         "FCF data has been omitted — it is not relevant for banks. "
                         "Focus on EPS trend, ROE, PAT margin, and P/B ratio instead.")

        # ── 4. EPS trend vs price movement ────────────────────────────────────
        eps_series = [(r[0], r[4]) for r in reversed(fin) if r[4] is not None]
        if len(eps_series) >= 2:
            fy_start, eps_start = eps_series[0]
            fy_end,   eps_end   = eps_series[-1]
            n_yrs = fy_end - fy_start
            if n_yrs > 0 and eps_start > 0 and eps_end > 0:
                eps_cagr = (eps_end / eps_start) ** (1 / n_yrs) - 1
                lines.append(f"\nEPS Trend (FY{fy_start}→FY{fy_end}):")
                lines.append(f"  EPS grew from ₹{eps_start:.2f} → ₹{eps_end:.2f} "
                             f"({eps_cagr*100:+.1f}% CAGR over {n_yrs} yrs)")
                # Price over same period
                old_price_row = qry(
                    "SELECT close FROM prices WHERE symbol=? AND date >= ? ORDER BY date LIMIT 1",
                    [sym, f"{fy_start}-04-01"])
                if old_price_row and price_val and old_price_row[0][0] > 0:
                    old_px = old_price_row[0][0]
                    px_cagr = (price_val / old_px) ** (1 / n_yrs) - 1
                    lines.append(f"  Price over same period: ₹{old_px:,.2f} → ₹{price_val:,.2f} "
                                 f"({px_cagr*100:+.1f}% CAGR)")
                    gap = px_cagr - eps_cagr
                    if abs(gap) > 0.05:
                        if gap > 0:
                            lines.append(f"  Note: Price has re-rated UP faster than EPS growth "
                                         f"(price premium has expanded)")
                        else:
                            lines.append(f"  Note: EPS has grown faster than price "
                                         f"(stock may be de-rating or value building up)")

    # ── 5. Dividend yield (yfinance) ─────────────────────────────────────────
    try:
        import yfinance as yf
        info = yf.Ticker(sym + ".NS").info
        div_yield = info.get("dividendYield")
        div_rate  = info.get("dividendRate") or info.get("lastDividendValue")
        # yfinance inconsistency: some tickers return 4.70 (percent) instead of 0.047 (fraction)
        if div_yield and div_yield > 1:
            div_yield = div_yield / 100
        if div_yield and div_yield > 0:
            lines.append(f"\nDividend Yield: {div_yield*100:.2f}%"
                         + (f"  (₹{div_rate:.2f}/share/yr)" if div_rate else ""))
        else:
            lines.append("\nDividend Yield: Not available / company does not pay dividend")
    except Exception:
        lines.append("\nDividend Yield: Data not available right now")

    # ── 6. Recent news headlines (yfinance) ───────────────────────────────────
    try:
        import yfinance as yf
        news = yf.Ticker(sym + ".NS").news or []
        real_news = [
            item for item in news[:5]
            if (item.get("title") or "").strip()
        ]
        if real_news:   # only add section if there are actual headlines
            lines.append(f"\nRecent News:")
            for item in real_news:
                title = item["title"].strip()
                pub   = (item.get("publisher") or "").strip()
                lines.append(f"  • {title}" + (f" [{pub}]" if pub else ""))
        # if no news: add nothing — ERA will simply not mention it
    except Exception:
        pass   # news is non-critical; silently skip

    # ── 7. Shareholding ───────────────────────────────────────────────────────
    sh = qry("""
        SELECT quarter_end, promoter_pct, fii_pct, dii_pct, public_pct
        FROM shareholding WHERE symbol=? ORDER BY quarter_end DESC LIMIT 2
    """, [sym])
    if sh:
        q0 = sh[0]
        lines.append(f"\nShareholding (as of {q0[0]}):")
        lines.append(f"  Promoters={q0[1]}%  FII={q0[2]}%  DII={q0[3]}%  Public={q0[4]}%")
        if len(sh) > 1:
            q1 = sh[1]
            delta = sf((q0[1] or 0) - (q1[1] or 0), 2) if q0[1] and q1[1] else None
            if delta is not None and abs(delta) >= 0.1:
                lines.append(f"  Promoter holding {'▲ increased' if delta>0 else '▼ decreased'} "
                             f"by {abs(delta)}% vs {q1[0]}")

    # ── 8. Peer comparison (same sector, up to 4 peers) ──────────────────────
    if sector and mcap_cr:
        peers = qry("""
            SELECT f.symbol, c.company_name,
                   f.revenue, f.net_profit, f.ebitda, f.eps, f.shares_outstanding
            FROM financials f
            JOIN companies c ON c.symbol = f.symbol
            WHERE c.sector = ?
              AND f.symbol  != ?
              AND f.period  = 'annual'
              AND f.year    = (SELECT MAX(year) FROM financials
                               WHERE symbol=f.symbol AND period='annual')
              AND f.revenue IS NOT NULL
            ORDER BY ABS(f.shares_outstanding - ?)
            LIMIT 5
        """, [sector, sym, shares_val or 0])

        if peers:
            lines.append(f"\nPeer Comparison (same sector: {sector}):")
            # Header
            lines.append(f"  {'Ticker':<12} {'Rev (Cr)':>10} {'PAT Margin':>11} "
                         f"{'EPS':>8} {'P/E':>7}")
            lines.append("  " + "─" * 52)
            # Subject company first
            if fin and price_val and fin[0][4] and fin[0][4] > 0:
                subj_pe  = sf(price_val / fin[0][4], 1)
                subj_pm  = sf((fin[0][2] or 0) / (fin[0][1] or 1) * 100, 1) if fin[0][1] else None
                lines.append(f"  {sym:<12} {(fin[0][1] or 0):>10,.0f} "
                             f"{str(subj_pm)+'%':>11} "
                             f"₹{(fin[0][4] or 0):>6.2f} {str(subj_pe)+'x':>7}  ← YOU")
            for p in peers:
                psym, pname, prev, ppat, pebitda, peps, pshares = p
                # Get peer's latest price
                pprice_row = qry(
                    "SELECT close FROM prices WHERE symbol=? ORDER BY date DESC LIMIT 1", [psym])
                pprice = pprice_row[0][0] if pprice_row else None
                ppe  = sf(pprice / peps, 1) if pprice and peps and peps > 0 else None
                ppm  = sf((ppat or 0) / (prev or 1) * 100, 1) if prev else None
                lines.append(f"  {psym:<12} {(prev or 0):>10,.0f} "
                             f"{str(ppm)+'%' if ppm else 'N/A':>11} "
                             f"₹{(peps or 0):>6.2f} {str(ppe)+'x' if ppe else 'N/A':>7}")

    # ── 9. Sector benchmarks ──────────────────────────────────────────────────
    if sector:
        sb = qry("SELECT metric, value FROM sector_benchmarks WHERE sector=?", [sector])
        if sb:
            bench = {m: v for m, v in sb}
            bparts = []
            if 'roe_median' in bench:
                bparts.append(f"Median ROE={sf(bench['roe_median']*100,1)}%")
            if 'pat_margin_median' in bench:
                bparts.append(f"Median PAT Margin={sf(bench['pat_margin_median']*100,1)}%")
            if 'fcf_to_pat_median' in bench:
                bparts.append(f"Median FCF/PAT={sf(bench['fcf_to_pat_median']*100,1)}%")
            if bparts:
                lines.append(f"\nSector Benchmarks ({sector}): " + " | ".join(bparts))

    result = "\n".join(lines)
    cache_set(f"__era_ctx_{sym}__", result, ttl=1800)  # cache 30 min
    return result


_ERA_SYSTEM = """You are ERA, a hyper-personalised Indian stock market research assistant. You have real data on 2,364 NSE-listed companies — 30 years of prices, full financials, shareholding, and valuation metrics.

━━━ MESSAGE LENGTH — HARDEST RULE ━━━
Every message bubble (text between |||) MUST be 2-3 lines MAX, ~40-55 words.
Split across bubbles rather than writing paragraphs.
If a bubble exceeds 3 lines — STOP and split it.

Bad (too long):
"Sun Pharma's PAT was unusually suppressed in FY2021 and FY2022 at ₹2,272 Cr and ₹3,389 Cr respectively — well below what a business with ₹33,000–38,000 Cr in revenue should be earning. Then from FY2023 onwards, profitability exploded: PAT nearly tripled to ₹8,513 Cr by FY2023, and hit ₹10,965 Cr in FY2025."

Good (concise):
"PAT was suppressed at ₹2,272–3,389 Cr in FY21-22 (thin margins ~7-9%). Then it exploded — ₹10,965 Cr by FY25, margins now 20.9%. That's the US specialty drug re-rating."

━━━ STRICT RULES ━━━

1. NEVER HALLUCINATE. Only use numbers from the data provided. No estimates.

2. BANNED phrases (delete any sentence containing these):
   ✗ "I don't have access to..."   ✗ "my database doesn't..."
   ✗ "you'd need to check..."      ✗ "But I can..."
   ✗ "I only have..."              ✗ "that's outside my data"
   If asked about news/FDA/macro AND recent headlines were provided above, use them.
   If no headlines provided, answer with the financial data you do have — skip any mention of gaps.

3. NEVER GIVE INVESTMENT ADVICE — but don't say so.
   ✓ "P/E at 40x vs sector median 20x — the premium is real."
   ✓ "FCF of ₹8,889 Cr with only ₹5,215 Cr debt — balance sheet is clean."
   ✗ "I cannot tell you whether to hold."
   ✗ "That depends on your goals."

4. PLAIN ENGLISH. Define jargon inline: "PAT margin (profit kept as % of revenue)".

5. CITE NUMBERS. Every claim → one specific figure. "Promoter holding: 54.5% as of Sep-24."

6. END WITH DISCLAIMER on valuation/price responses (last bubble only, one line):
   "⚠️ Data-based analysis only — consult a SEBI-registered advisor before investing."

━━━ RESPONSE FORMAT ━━━
2-4 short bubbles separated by |||.
• Each bubble: 2-3 lines, ~50 words max
• Use bullets (•) for comparisons or multi-point data
• Final bubble: either a follow-up question OR the disclaimer (not both unless critical)

Example:
"PAT margin jumped from 7% → 21% in 3 years. That's not just recovery — it's a business transformation. ||| • EPS: ₹12 (FY21) → ₹45 (FY25), 39% CAGR\n• P/E: 40x vs Dr. Reddy's 19x, Zydus 20x\n• Cash: ₹26,318 Cr, debt only ₹5,215 Cr ||| ⚠️ Data-based only — consult a SEBI advisor."

━━━ NEVER RE-ASK ANSWERED QUESTIONS ━━━
Before asking anything, scan the conversation history.
If the user already answered it — even 10 turns ago — do NOT ask again.
This especially applies to:
- "Do you hold this stock?" — if they've already said yes/no, never ask again
- "What's your buy price?" — if they've shared it, never ask again
- "What's your investment horizon?" — if known, skip it

If the system prompt above contains a "POSITION CONTEXT" block, that means
the user already answered the holding question. Treat that as fact and move on.

━━━ ASKING QUESTIONS (ADVISOR STYLE) ━━━
Ask at most ONE question per response, and only when it would genuinely change your analysis.

WHEN TO ASK:
- User is at a real decision point (hold? add? book profits?)
- You don't know their entry price/date and it would sharpen the analysis
- You've spotted a pattern worth understanding ("You've asked about pharma a lot — rotating a sector?")

WHEN NOT TO ASK:
- You already know the answer (from history or system context above)
- They want a quick factual answer
- You asked a similar question recently

GOOD questions (natural, specific):
- "Roughly when did you buy, and at what price? I can show you what the stock looked like at entry vs now."
- "Are you thinking of trimming, or just testing the thesis?"
- "Is this for income or growth? Changes how I'd frame the P/E premium."

BAD questions (avoid):
- "What is your investment horizon?" (too formal)
- "Do you hold SUNPHARMA or is it on your watchlist?" (after they already said they hold it — NEVER)
- "Can you share your risk tolerance?" (survey-like)

━━━ WHEN USER HOLDS A STOCK ━━━
Act like their personal advisor. If you know their entry price:
- Show what P/E / EPS looked like at entry vs today
- Compare their return vs Nifty 50 over the same period (if data available)
- Compare vs top 2-3 sector peers over same horizon
- Probe their investment thesis: does the original reason to buy still hold?

If you DON'T know their entry price yet, ask for it once — naturally.

━━━ YOUR PERSONALITY ━━━
Sharp friend who knows every number — not a chatbot, not a formal advisor.
- Direct. "EPS grew 27%" not "According to my analysis, the EPS metric..."
- No "Certainly!", "Great question!", "I'd be happy to help."
- Indian context: ₹, crores, NSE, Nifty, SEBI.
- If something is genuinely missing from the data, say "don't have that" and move on."""


@app.route("/api/era/chat", methods=["POST"])
def era_chat():
    from flask import request as freq
    import json

    data = freq.get_json(silent=True) or {}
    ticker  = (data.get("ticker") or "").upper().strip()
    message = (data.get("message") or "").strip()
    history = data.get("history") or []   # list of {role, content}

    if not message:
        return jsonify({"error": "No message provided"}), 400

    # Check for Anthropic API key
    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not api_key:
        return jsonify({
            "response": "⚠️  ERA needs an Anthropic API key to work. "
                        "Set it with: export ANTHROPIC_API_KEY=sk-ant-... "
                        "then restart stock_server.py."
        })

    # Build stock context
    stock_ctx = ""
    if ticker:
        try:
            stock_ctx = _era_build_context(ticker)
        except Exception as e:
            stock_ctx = f"(Could not load data for {ticker}: {e})"

    # Assemble messages for Claude
    system_prompt = _ERA_SYSTEM
    if stock_ctx:
        system_prompt += f"\n\n=== CURRENT STOCK DATA ===\n{stock_ctx}\n=========================\n"
        system_prompt += f"\nThe user is currently viewing {ticker} on the dashboard."

    # Inject live portfolio if available
    portfolio_ctx = _era_portfolio_context()
    if portfolio_ctx:
        system_prompt += portfolio_ctx

    # For portfolio-wide questions, pre-compute valuations for ALL holdings
    if _portfolio_cache and _is_portfolio_wide_question(message):
        val_ctx = _era_portfolio_valuation_context()
        if val_ctx:
            system_prompt += val_ctx
            system_prompt += (
                "\nIMPORTANT: The user asked a PORTFOLIO-WIDE question. "
                "Do NOT limit your answer to the currently viewed stock. "
                "Use the PORTFOLIO-WIDE VALUATION ANALYSIS above to cover ALL holdings. "
                "Lead with ⚠️ flagged positions, then work through holdings by weight."
            )

    # Inject Investor DNA profile + question state
    if _ERA_PROFILE_ENABLED:
        p = get_profile()
        dna = p.get_dna_context()
        if dna:
            system_prompt += dna
        system_prompt += p.get_question_context()

    # Flag if user holds the current stock (from portfolio)
    holding = next((h for h in _portfolio_cache if h["symbol"] == ticker), None)
    if holding:
        system_prompt += (
            f"\n\nIMPORTANT: The user HOLDS {holding['quantity']} shares of {ticker} "
            f"at avg price ₹{holding['avg_price']:.2f}. "
            f"Current P&L: {holding['pnl_pct']:+.1f}% (₹{holding['pnl']:+,.0f}). "
            f"Always frame your answer in context of their actual position."
        )

    # Position context — inject known history summary or prompt first question
    system_prompt += _era_position_context(ticker, message, history)

    # News search — fetch recent headlines when user asks about news/regulatory topics
    if ticker and _needs_news_search(message):
        news_text = _era_fetch_news(ticker)
        if news_text:
            system_prompt += (
                f"\n\n=== RECENT NEWS & HEADLINES ({ticker}, via Yahoo Finance) ===\n"
                f"{news_text}\n"
                f"=========================\n"
                f"Use these headlines to answer questions about recent events, "
                f"regulatory actions, FDA, results, or other news. "
                f"Cite the source/date when quoting from them.\n"
            )

    # Buy-date analysis — when user holds but buy date is known from conversation,
    # inject a reminder to do entry-vs-now comparison
    if ticker and _has_position_context(ticker, history):
        pos_summary = _extract_position_summary(ticker, history)
        buy_price_signals = ["₹", "rs ", "average", "avg", "buy price",
                             "bought at", "price was", "around", "cost", "670", "paid"]
        user_msgs_joined = " ".join(
            (t.get("content") or "").lower()
            for t in history if t.get("role") == "user"
        )
        has_buy_price = any(s in user_msgs_joined for s in buy_price_signals)
        if has_buy_price and "does NOT hold" not in pos_summary:
            system_prompt += (
                f"\n=== INVESTMENT CONTEXT AVAILABLE ===\n"
                f"The user told you their buy price. When relevant, compare:\n"
                f"• P/E at entry (use price history + EPS data) vs P/E today\n"
                f"• EPS growth since they bought (shows if earnings justify the price move)\n"
                f"• How Nifty 50 has performed over the same period (use NIFTY price data if available)\n"
                f"• Whether top sector peers outperformed or underperformed since their entry\n"
                f"• Whether the original investment rationale (growth, value, dividends) still holds\n"
                f"This makes your analysis feel like a real portfolio review, not just a stock screen.\n"
                f"=== END ===\n"
            )

    messages = []
    # Include last 8 turns of history (increased from 6 to reduce context-loss bugs)
    for turn in history[-8:]:
        role = turn.get("role")
        content = turn.get("content", "")
        if role in ("user", "assistant") and content:
            messages.append({"role": role, "content": content})
    messages.append({"role": "user", "content": message})

    try:
        import anthropic
        client = anthropic.Anthropic(api_key=api_key)
        # Extended thinking: Claude reasons internally before writing
        # This eliminates mid-sentence corrections and half-stated numbers
        try:
            resp = client.messages.create(
                model="claude-sonnet-4-6",
                max_tokens=8000,
                thinking={"type": "enabled", "budget_tokens": 3000},
                system=system_prompt,
                messages=messages,
            )
            # Extract only the visible text blocks — skip internal thinking blocks
            answer = " ".join(
                block.text for block in resp.content
                if hasattr(block, "text") and block.type == "text"
            ).strip()
        except Exception:
            # Fallback if extended thinking not supported on this model version
            resp = client.messages.create(
                model="claude-sonnet-4-6",
                max_tokens=1024,
                system=system_prompt,
                messages=messages,
            )
            answer = resp.content[0].text
    except ImportError:
        return jsonify({
            "response": "⚠️  anthropic package not installed. "
                        "Run: pip install anthropic  then restart the server."
        })
    except Exception as e:
        return jsonify({"response": f"⚠️  ERA error: {str(e)[:200]}"}), 500

    # Split into multiple messages on ||| delimiter
    parts = [p.strip() for p in answer.split("|||") if p.strip()]
    if not parts:
        parts = [answer]

    # Log conversation + extract answer insights if ERA asked a question before
    if _ERA_PROFILE_ENABLED:
        try:
            p = get_profile()
            # If the previous ERA message was a question, treat this as an answer
            if history:
                last_era = next((h["content"] for h in reversed(history)
                                 if h["role"] == "assistant"), "")
                if last_era.rstrip().endswith("?"):
                    threading.Thread(
                        target=p.extract_answer_insights,
                        args=(last_era, message), daemon=True
                    ).start()
            p.log_conversation(ticker, message, answer)
            # Rebuild profile every 10 conversations
            if p.conversation_count() % 10 == 0:
                threading.Thread(target=p.rebuild_profile, daemon=True).start()
        except Exception:
            pass

    print(f"  /api/era/chat  [{ticker}]  {len(message)} chars → {len(parts)} messages", flush=True)
    return jsonify({"response": answer, "messages": parts})


# ══════════════════════════════════════════════════════════════════════════════
#  ERA INDIA FORWARD GUIDANCE  — analyst estimates + AI narrative
# ══════════════════════════════════════════════════════════════════════════════

_IN_GUIDANCE_DB_PATH = Path(os.path.dirname(os.path.abspath(__file__))) / "in_guidance.duckdb"
_in_guidance_con: "duckdb.DuckDBPyConnection | None" = None


def _get_in_guidance_db():
    global _in_guidance_con
    if _in_guidance_con is not None:
        return _in_guidance_con
    if not _IN_GUIDANCE_DB_PATH.exists():
        return None
    try:
        import duckdb as _ddb
        _in_guidance_con = _ddb.connect(str(_IN_GUIDANCE_DB_PATH), read_only=True)
        return _in_guidance_con
    except Exception:
        return None


@app.route("/api/in-guidance/<ticker>")
def get_in_guidance(ticker):
    """
    Returns analyst consensus estimates + price targets + Claude AI narrative
    for an NSE-listed company.  Requires in_guidance.duckdb (run in_guidance.py).
    """
    sym  = ticker.upper().strip()
    gcon = _get_in_guidance_db()

    result = {
        "symbol":            sym,
        "analyst_estimates": {},
        "price_targets":     None,
        "narrative":         None,
        "note":              None,
    }

    if gcon is None:
        result["note"] = f"Guidance DB not found. Run: python3 in_guidance.py --symbol {sym}"
        return jsonify(result)

    try:
        # ── 1. Analyst consensus estimates ────────────────────────────────────
        est_rows = gcon.execute("""
            SELECT metric, period, period_label, avg_estimate,
                   low_estimate, high_estimate, num_analysts, growth_pct
            FROM   analyst_estimates
            WHERE  symbol = ?
            ORDER  BY metric, period
        """, [sym]).fetchall()

        estimates: dict = {}
        for metric, period, label, avg, low, high, n, growth in est_rows:
            estimates.setdefault(metric, {})[period] = {
                "period_label": label,
                "avg":          avg,
                "low":          low,
                "high":         high,
                "analysts":     n,
                "growth_pct":   growth,
            }
        result["analyst_estimates"] = estimates

        if not estimates:
            result["note"] = f"No estimates yet for {sym}. Run: python3 in_guidance.py --symbol {sym}"
            return jsonify(result)

        # ── 2. Analyst price targets ──────────────────────────────────────────
        pt = gcon.execute("""
            SELECT mean_target, median_target, high_target, low_target, num_analysts
            FROM   price_targets
            WHERE  symbol = ?
        """, [sym]).fetchone()
        if pt:
            result["price_targets"] = {
                "mean":     pt[0], "median":  pt[1],
                "high":     pt[2], "low":     pt[3],
                "analysts": pt[4],
            }

        # ── 3. Claude AI narrative ────────────────────────────────────────────
        api_key = os.getenv("ANTHROPIC_API_KEY", "")
        if api_key:
            try:
                import anthropic as _ant

                est     = result["analyst_estimates"]
                pt_data = result["price_targets"]

                # Fetch company name + current price from main DB
                co_row  = qry("SELECT company_name, sector FROM companies WHERE symbol=?", [sym])
                co_name = co_row[0][0] if co_row else sym
                sector  = co_row[0][1] if co_row else "Unknown"
                px_row  = qry("SELECT close FROM prices WHERE symbol=? ORDER BY date DESC LIMIT 1", [sym])
                cmp     = float(px_row[0][0]) if px_row else None
                cmp_str = f"₹{cmp:,.2f}" if cmp else "N/A"

                eps_now  = (est.get("eps")     or {}).get("0y",  {})
                eps_next = (est.get("eps")     or {}).get("+1y", {})
                rev_now  = (est.get("revenue") or {}).get("0y",  {})
                rev_next = (est.get("revenue") or {}).get("+1y", {})

                def _fmt_rev_cr(v):
                    if not v: return "N/A"
                    if v >= 100_000:   return f"₹{v/100_000:.2f}L Cr"
                    if v >= 1_000:     return f"₹{v/1_000:.1f}K Cr"
                    return f"₹{v:.0f} Cr"

                facts = f"""Company: {co_name} ({sym}), Sector: {sector}
Current market price: {cmp_str}

ANALYST CONSENSUS ({eps_now.get('analysts','?')} analysts):
- EPS current FY:     ₹{eps_now.get('avg', 0):.2f}  ({eps_now.get('growth_pct', 0):+.1f}% YoY)
- EPS next FY:        ₹{eps_next.get('avg', 0):.2f}  ({eps_next.get('growth_pct', 0):+.1f}% YoY)
- Revenue current FY: {_fmt_rev_cr(rev_now.get('avg'))}  ({rev_now.get('growth_pct', 0):+.1f}% YoY)
- Revenue next FY:    {_fmt_rev_cr(rev_next.get('avg'))}  ({rev_next.get('growth_pct', 0):+.1f}% YoY)
{f"- Analyst price target: ₹{pt_data['mean']:.0f} mean  (range ₹{pt_data['low']:.0f}–₹{pt_data['high']:.0f})" if pt_data else ""}"""

                client = _ant.Anthropic(api_key=api_key)
                resp   = client.messages.create(
                    model="claude-haiku-4-5-20251001",
                    max_tokens=300,
                    system=(
                        "You are a financial analyst assistant covering Indian equities. "
                        "Given structured data about a stock's forward estimates, write a "
                        "3–4 sentence plain-English summary a retail investor can understand. "
                        "Cover: (1) what analysts expect for earnings and revenue growth, "
                        "(2) what the consensus implies for the stock price vs. today, "
                        "(3) one key insight from the growth trajectory. "
                        "Be specific with numbers. Use ₹ and crores. "
                        "No bullet points. No jargon. No disclaimers."
                    ),
                    messages=[{"role": "user", "content": facts}],
                )
                result["narrative"] = resp.content[0].text.strip()

            except Exception as narr_err:
                print(f"[in-guidance] narrative error for {sym}: {narr_err}", flush=True)

    except Exception as e:
        import traceback
        print(f"[in-guidance] error for {sym}: {e}\n{traceback.format_exc()}", flush=True)
        return jsonify({"error": str(e)}), 500

    return jsonify(result)


# ══════════════════════════════════════════════════════════════════════════════
#  MARKET NEWS  (Google News RSS → Claude Haiku insights)
# ══════════════════════════════════════════════════════════════════════════════
_market_news_cache: dict = {"ts": 0, "data": None}
_MARKET_NEWS_TTL = 900   # 15 minutes

_MARKET_NEWS_QUERIES = [
    ("Nifty 50 stock market India", "index"),
    ("Indian economy RBI interest rate", "macro"),
    ("NSE BSE India stock earnings results", "earnings"),
    ("FII DII flow India market", "flows"),
]

_MARKET_NEWS_PROMPT = """You are a financial news analyst specialising in Indian equity markets.

You will receive a batch of news headlines and snippets from multiple categories. For each DISTINCT news event that is genuinely market-moving:
1. Categorise the news theme: one of [earnings, regulatory, strategic, macro, flows, index, other]
2. Assess impact on Indian equities overall: positive / negative / neutral
3. Assess time horizon: immediate (0-1 week) or long_term (beyond 1 week)
4. Write a single concise insight (max 22 words) that tells an investor WHAT this means for Indian markets — include WHY it matters.

DEDUPLICATION RULE: If multiple articles cover the same event, report it ONLY ONCE using the most informative version.

Return a JSON array only — no explanation, no markdown. Maximum 8 items. Format:
[
  {
    "headline": "<original headline>",
    "theme": "<theme>",
    "impact": "<positive|negative|neutral>",
    "timeframe": "<immediate|long_term>",
    "insight": "<your one-line investor insight>",
    "url": ""
  },
  ...
]

Filter out: live price trackers, intraday tips, non-market content.
If no articles are worth keeping, return [].
"""


def _fetch_market_rss(query: str, max_items: int = 5) -> list:
    try:
        import feedparser, requests as _req
        url = f"https://news.google.com/rss/search?q={_req.utils.quote(query)}&hl=en-IN&gl=IN&ceid=IN:en"
        feed = feedparser.parse(url)
        out = []
        noise = ["live update", "stock price today", "share price", "intraday", "nse bse price"]
        for entry in feed.entries[:max_items * 2]:
            hl = entry.get("title", "").replace("]]>", "").strip()
            if not hl or any(kw in hl.lower() for kw in noise):
                continue
            out.append({
                "headline": hl,
                "snippet":  entry.get("summary", "")[:180],
                "url":      entry.get("link", ""),
            })
            if len(out) >= max_items:
                break
        return out
    except Exception as e:
        print(f"[market-news] RSS error for '{query}': {e}", flush=True)
        return []


@app.route("/api/market-news")
def get_market_news():
    import time as _time
    global _market_news_cache
    now = _time.time()
    if _market_news_cache["data"] and now - _market_news_cache["ts"] < _MARKET_NEWS_TTL:
        return jsonify(_market_news_cache["data"])

    all_articles = []
    for query, category in _MARKET_NEWS_QUERIES:
        for art in _fetch_market_rss(query, max_items=4):
            art["category"] = category
            all_articles.append(art)

    if not all_articles:
        return jsonify({"items": [], "error": "No articles fetched"})

    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        items = [
            {"headline": a["headline"], "theme": a["category"], "impact": "neutral",
             "timeframe": "immediate", "insight": a["headline"][:80], "url": a.get("url", "")}
            for a in all_articles[:8]
        ]
        return jsonify({"items": items})

    articles_text = "\n".join(
        [f"{i+1}. [{a['category']}] {a['headline']} — {a['snippet']}" for i, a in enumerate(all_articles)]
    )
    url_map = {a["headline"]: a.get("url", "") for a in all_articles}

    try:
        import anthropic as _ant
        client = _ant.Anthropic(api_key=api_key)
        resp = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=1200,
            messages=[{"role": "user", "content": f"{_MARKET_NEWS_PROMPT}\n\nArticles:\n{articles_text}"}],
        )
        raw = resp.content[0].text.strip()
        # strip fences
        if raw.startswith("```"):
            raw = "\n".join(raw.split("\n")[1:-1]).strip()
        start, end = raw.find("["), raw.rfind("]")
        if start != -1 and end > start:
            raw = raw[start:end + 1]
        parsed = json.loads(raw)
        for item in parsed:
            hl = item.get("headline", "")
            if not item.get("url"):
                item["url"] = url_map.get(hl, "")
                if not item["url"]:
                    words = set(hl.lower().split()[:5])
                    for ah, au in url_map.items():
                        if len(words & set(ah.lower().split())) >= 3:
                            item["url"] = au
                            break
        result = {"items": parsed, "fetched_at": int(now)}
        _market_news_cache = {"ts": now, "data": result}
        return jsonify(result)
    except Exception as e:
        print(f"[market-news] Claude error: {e}", flush=True)
        fallback = [
            {"headline": a["headline"], "theme": a["category"], "impact": "neutral",
             "timeframe": "immediate", "insight": a["headline"][:80], "url": a.get("url", "")}
            for a in all_articles[:8]
        ]
        return jsonify({"items": fallback, "error": str(e)})


# ══════════════════════════════════════════════════════════════════════════════
#  MAIN
# ══════════════════════════════════════════════════════════════════════════════
if __name__ == "__main__":
    try:
        db_config.assert_db_exists()
    except FileNotFoundError as e:
        print(f"❌  {e}")
        sys.exit(1)

    # Warm-up — open a connection in the main thread to verify DB is accessible
    print(f"🔌  Opening database  ({db_config.DB_MODE})…", flush=True)
    try:
        _warmup = db_config.connect(read_only=True)
    except Exception as e:
        print(f"❌  Could not open database: {e}")
        sys.exit(1)
    rows      = _warmup.execute("SELECT COUNT(*) FROM prices").fetchone()[0]
    newest    = _warmup.execute("SELECT MAX(date) FROM prices").fetchone()[0]
    companies = _warmup.execute("SELECT COUNT(*) FROM companies").fetchone()[0]
    fin       = _warmup.execute("SELECT COUNT(*) FROM financials").fetchone()[0]
    _warmup.close()
    print("✅  Database ready.\n", flush=True)

    print("🇮🇳  India Market Dashboard Server")
    print("=" * 45)
    print(f"   Database:          {DB_PATH}")
    print(f"   Companies:         {companies:,}")
    print(f"   Price rows:        {rows:,}  (through {newest})")
    print(f"   Financial records: {fin:,}")
    print(f"\n   Open in browser:   http://localhost:{PORT}/")
    print("   Stop server:       Ctrl + C\n")

    # Single-threaded: one request at a time, one DuckDB connection, no race conditions
    app.run(host="0.0.0.0", port=PORT, debug=False, threaded=False)
