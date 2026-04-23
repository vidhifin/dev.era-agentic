#!/usr/bin/env python3
"""
India Market Dashboard Server
==============================
Serves india_market.duckdb data to stock_analyzer.html via a local REST API.

Run:   python3 stock_server.py
Stop:  Ctrl + C
"""

import os, sys, math, time, threading, subprocess

# ── Dependency bootstrap ───────────────────────────────────────────────────────
def _pip(*args):
    subprocess.check_call(
        [sys.executable, "-m", "pip", "install", "--quiet", "--break-system-packages", *args],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )

for _pkg, _imp in [("flask", "flask"), ("flask-cors", "flask_cors"), ("duckdb", "duckdb")]:
    try:
        __import__(_imp)
    except ImportError:
        print(f"Installing {_pkg}…", flush=True)
        _pip(_pkg)

from flask import Flask, jsonify
from flask_cors import CORS
import duckdb

# ══════════════════════════════════════════════════════════════════════════════
#  CONFIG
# ══════════════════════════════════════════════════════════════════════════════
SERVER_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH    = os.path.join(SERVER_DIR, "india_market.duckdb")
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
        _conn = duckdb.connect(DB_PATH, read_only=True)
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


# ══════════════════════════════════════════════════════════════════════════════
#  FLASK
# ══════════════════════════════════════════════════════════════════════════════
app = Flask(__name__, static_folder=SERVER_DIR)
CORS(app)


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
        co_rows = qry("SELECT company_name FROM companies WHERE symbol=?", [sym])
        if co_rows:
            company_name = co_rows[0][0] or sym
        else:
            # Symbol not in companies table (e.g. post-demerger old ticker)
            # Still serve price data if it exists
            price_check = qry("SELECT COUNT(*) FROM prices WHERE symbol=?", [sym])
            if not price_check or price_check[0][0] == 0:
                return jsonify({"success": False,
                                "error": f"'{sym}' not found. Check the ticker symbol."})
            company_name = sym  # use symbol as name for delisted tickers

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
            SELECT year, eps, revenue, net_profit, ebitda
            FROM   financials
            WHERE  symbol  = ?
              AND  period  = 'annual'
              AND  quarter = 0
            ORDER  BY year
        """, [sym])

        annual_data = []
        for r in fin_rows:
            yr, eps, rev, pat, ebitda = r
            if yr is None:
                continue
            annual_data.append({
                "year":       int(yr),
                "eps":        sf(eps),
                "revenue":    sf(rev),
                "net_profit": sf(pat),
                "ebitda":     sf(ebitda),
                "fy_date":    f"{yr}-03-31",
            })

        earnings = [
            {"date": a["fy_date"], "eps": a["eps"]}
            for a in annual_data if a["eps"] is not None
        ]

        result = {
            "success":      True,
            "symbol":       sym,
            "company_name": company_name,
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
        }

        cache_set(sym, result)
        ms = int((time.time() - t0) * 1000)
        print(f"  /api/stock/{sym}  {len(dates)} days, {len(annual_data)} FY records  ({ms}ms)", flush=True)
        return jsonify(result)

    except Exception as e:
        import traceback; traceback.print_exc()
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/")
def index():
    from flask import send_from_directory
    return send_from_directory(SERVER_DIR, "stock_analyzer.html")


# ══════════════════════════════════════════════════════════════════════════════
#  MAIN
# ══════════════════════════════════════════════════════════════════════════════
if __name__ == "__main__":
    if not os.path.exists(DB_PATH):
        print(f"❌  Database not found: {DB_PATH}")
        sys.exit(1)

    # Warm-up — open a connection in the main thread to verify DB is accessible
    print("🔌  Opening database…", flush=True)
    _warmup = duckdb.connect(DB_PATH, read_only=True)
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
