"""
Shared DuckDB connection layer for era-server.

Uses thread-local connections so each uvicorn worker thread gets its own
handle — avoids DuckDB's concurrency limitations while still being safe
under FastAPI's default thread-pool execution.

Connection resolution order:
  1. MotherDuck  — when MOTHERDUCK_TOKEN is set in .env
                   DB name taken from MOTHERDUCK_DB (default: india_market_updated_07052026)
  2. LOCAL_DB_PATH env var (explicit local override)
  3. era-agentic/india_market.duckdb  (sibling)
  4. Desktop/ERA/india_market.duckdb  (original location)
"""

import os
import math
import time
import threading

from dotenv import load_dotenv

_ERA_SERVER_DIR = os.path.dirname(os.path.abspath(__file__))
_env_path = os.path.join(_ERA_SERVER_DIR, ".env")
if not os.path.exists(_env_path):
    _env_path = os.path.join(os.path.dirname(_ERA_SERVER_DIR), ".env")
load_dotenv(_env_path)

# ── Connection mode detection ─────────────────────────────────────────────────

_MOTHERDUCK_TOKEN = os.getenv("MOTHERDUCK_TOKEN", "").strip()
_MOTHERDUCK_DB    = os.getenv("MOTHERDUCK_DB", "india_market_updated_07052026").strip()
_DB_MODE          = os.getenv("DB_MODE", "local").strip().lower()
_USE_MOTHERDUCK   = bool(_MOTHERDUCK_TOKEN) and _DB_MODE == "online"


def _find_local_db() -> str:
    """Return an absolute path to a local india_market.duckdb, or '' if not found."""
    explicit = os.getenv("LOCAL_DB_PATH", "").strip()
    if explicit:
        p = explicit if os.path.isabs(explicit) else os.path.join(_ERA_SERVER_DIR, explicit)
        if os.path.exists(p):
            return p

    candidates = [
        os.path.join(_ERA_SERVER_DIR, "india_market.duckdb"),
        os.path.join(_ERA_SERVER_DIR, "..", "india_market.duckdb"),
        os.path.join(_ERA_SERVER_DIR, "..", "..", "india_market.duckdb"),
    ]
    for c in candidates:
        p = os.path.normpath(c)
        if os.path.exists(p) and os.path.getsize(p) > 1_000_000:
            return p
    return ""


# Resolved at startup
if _USE_MOTHERDUCK:
    DB_PATH      = f"md:{_MOTHERDUCK_DB}"
    _IS_REMOTE   = True
    print(f"[DB] MotherDuck mode — database: {_MOTHERDUCK_DB}", flush=True)
else:
    DB_PATH    = _find_local_db()
    _IS_REMOTE = False
    if DB_PATH:
        print(f"[DB] Local mode — database: {DB_PATH}", flush=True)
    else:
        print("[DB] WARNING: no database found. Stock data routes will not work.", flush=True)


# ── Thread-local connections ──────────────────────────────────────────────────
_tls = threading.local()

# Generation counter for the copy-swap write engine. The Data-Ops worker writes
# a fresh DuckDB file and atomically renames it over DB_PATH (no API downtime),
# then calls reopen_db() (via the internal endpoint). Bumping this generation
# makes every worker thread lazily close its now-stale read-only handle (it still
# points at the OLD inode) and reopen the new file on its next get_db() call.
_db_generation = 0
_gen_lock = threading.Lock()


def get_db():
    """Return a thread-local DuckDB connection (MotherDuck or local).

    Reconnects when the process-wide generation has advanced (after a copy-swap),
    so the swapped-in file is served without a process restart.
    """
    if not DB_PATH:
        raise RuntimeError("No DuckDB database found. Set MOTHERDUCK_TOKEN or LOCAL_DB_PATH.")
    conn = getattr(_tls, "conn", None)
    if conn is not None and getattr(_tls, "gen", -1) != _db_generation:
        try:
            conn.close()
        except Exception:
            pass
        conn = None
    if conn is None:
        import duckdb
        if _IS_REMOTE:
            # MotherDuck: token is picked up automatically from env
            os.environ["MOTHERDUCK_TOKEN"] = _MOTHERDUCK_TOKEN
            _tls.conn = duckdb.connect(DB_PATH)
        else:
            # read-only: the API server only reads india_market analytics (batch
            # jobs do the writing). read-only also lets multiple processes share
            # the same DuckDB file — required when dev + prod run on one host.
            _tls.conn = duckdb.connect(DB_PATH, read_only=True)
        _tls.gen = _db_generation
    return _tls.conn


def reopen_db() -> int:
    """Signal all threads to reopen their read-only DuckDB handle (after a
    copy-swap renamed a new file over DB_PATH). Returns the new generation.
    Cheap + non-blocking: threads reconnect lazily on their next get_db()."""
    global _db_generation
    with _gen_lock:
        _db_generation += 1
        gen = _db_generation
    print(f"[DB] reopen requested — generation now {gen} (threads reconnect lazily)", flush=True)
    return gen


def qry(sql: str, params=None):
    """Execute SQL and return all rows. Auto-reconnects once on error."""
    global _tls
    for attempt in range(2):
        try:
            conn = get_db()
            cur = conn.execute(sql, params) if params else conn.execute(sql)
            return cur.fetchall()
        except Exception as e:
            print(f"[DB] reconnect attempt {attempt+1}: {e}", flush=True)
            _tls.conn = None   # force reconnect
            if attempt == 1:
                raise


def sf(v, nd: int = 2):
    """Safe float round — returns None for NaN/Inf/non-numeric."""
    try:
        f = float(v)
        return None if math.isnan(f) or math.isinf(f) else round(f, nd)
    except Exception:
        return None


# ── Simple in-memory cache ────────────────────────────────────────────────────
_cache: dict = {}
_cache_lock = threading.Lock()
CACHE_TTL = 3600   # 1 hour default


def cache_get(key: str):
    with _cache_lock:
        entry = _cache.get(key)
        if entry and time.time() < entry["exp"]:
            return entry["val"]
        if entry:
            del _cache[key]
    return None


def cache_set(key: str, val, ttl: int = CACHE_TTL):
    with _cache_lock:
        _cache[key] = {"val": val, "exp": time.time() + ttl}


def db_available() -> bool:
    """True if the database file was found at startup."""
    return bool(DB_PATH)


# ── Fallback sector map (for symbols whose sector is NULL in DuckDB) ─────────
# Sector strings must match what Screener.in / NSE puts in the companies table
# so that causal_kb.resolve_sector() maps them correctly.
FALLBACK_SECTORS: dict[str, str] = {
    # Information Technology
    "TCS":        "Information Technology",
    "INFY":       "Information Technology",
    "WIPRO":      "Information Technology",
    "HCLTECH":    "Information Technology",
    "TECHM":      "Information Technology",
    "LTIM":       "Information Technology",
    "MPHASIS":    "Information Technology",
    "PERSISTENT": "Information Technology",
    "COFORGE":    "Information Technology",
    "KPITTECH":   "Information Technology",
    "LTTS":       "Information Technology",
    "OFSS":       "Information Technology",

    # Financial Services / Banks
    "HDFCBANK":   "Financial Services",
    "ICICIBANK":  "Financial Services",
    "SBIN":       "Financial Services",
    "KOTAKBANK":  "Financial Services",
    "AXISBANK":   "Financial Services",
    "INDUSINDBK": "Financial Services",
    "BANDHANBNK": "Financial Services",
    "FEDERALBNK": "Financial Services",
    "IDFCFIRSTB": "Financial Services",
    "KTKBANK":    "Financial Services",
    "RBLBANK":    "Financial Services",
    "YESBANK":    "Financial Services",
    "PNB":        "Financial Services",
    "BANKBARODA": "Financial Services",
    "CANBK":      "Financial Services",
    "UNIONBANK":  "Financial Services",
    "HDFCAMC":    "Financial Services",
    "BAJFINANCE": "Financial Services",
    "BAJAJFINSV": "Financial Services",
    "CHOLAFIN":   "Financial Services",
    "MUTHOOTFIN": "Financial Services",
    "SBICARD":    "Financial Services",
    "SBILIFE":    "Financial Services",
    "HDFCLIFE":   "Financial Services",
    "ICICIGI":    "Financial Services",
    "ICICIPRULI": "Financial Services",

    # Oil & Gas / Energy
    "RELIANCE":   "Oil & Gas",
    "ONGC":       "Oil & Gas",
    "IOC":        "Oil & Gas",
    "BPCL":       "Oil & Gas",
    "HINDPETRO":  "Oil & Gas",
    "GAIL":       "Oil & Gas",
    "OIL":        "Oil & Gas",
    "MGL":        "Oil & Gas",
    "IGL":        "Oil & Gas",
    "PETRONET":   "Oil & Gas",
    "NTPC":       "Power",
    "POWERGRID":  "Power",
    "ADANIGREEN": "Power",
    "ADANIPOWER": "Power",
    "TATAPOWER":  "Power",
    "CESC":       "Power",

    # Pharma / Healthcare
    "SUNPHARMA":  "Pharmaceuticals",
    "DRREDDY":    "Pharmaceuticals",
    "CIPLA":      "Pharmaceuticals",
    "DIVISLAB":   "Pharmaceuticals",
    "BIOCON":     "Pharmaceuticals",
    "ALKEM":      "Pharmaceuticals",
    "LUPIN":      "Pharmaceuticals",
    "AUROPHARMA": "Pharmaceuticals",
    "GLAND":      "Pharmaceuticals",
    "IPCALAB":    "Pharmaceuticals",
    "TORNTPHARM": "Pharmaceuticals",
    "MAXHEALTH":  "Hospital & Healthcare",
    "APOLLOHOSP": "Hospital & Healthcare",
    "FORTIS":     "Hospital & Healthcare",
    "NH":         "Hospital & Healthcare",

    # FMCG
    "HINDUNILVR": "Fast Moving Consumer Goods",
    "NESTLEIND":  "Fast Moving Consumer Goods",
    "BRITANNIA":  "Fast Moving Consumer Goods",
    "DABUR":      "Fast Moving Consumer Goods",
    "MARICO":     "Fast Moving Consumer Goods",
    "COLPAL":     "Fast Moving Consumer Goods",
    "GODREJCP":   "Fast Moving Consumer Goods",
    "ITC":        "Fast Moving Consumer Goods",
    "EMAMILTD":   "Fast Moving Consumer Goods",
    "VBL":        "Fast Moving Consumer Goods",
    "TATACONSUM": "Fast Moving Consumer Goods",

    # Auto
    "MARUTI":     "Automobile",
    "TATAMOTORS": "Automobile",
    "M&M":        "Automobile",
    "BAJAJ-AUTO": "Automobile",
    "HEROMOTOCO": "Automobile",
    "TVSMOTORS":  "Automobile",
    "EICHERMOT":  "Automobile",
    "ASHOKLEY":   "Automobile",
    "TVSMOTOR":   "Automobile",
    "MRF":        "Automobile",
    "MOTHERSON":  "Auto Components",
    "BOSCHLTD":   "Auto Components",
    "BALKRISIND": "Auto Components",
    "EXIDEIND":   "Auto Components",

    # Capital Goods / Industrials
    "LT":         "Capital Goods",
    "SIEMENS":    "Capital Goods",
    "ABB":        "Capital Goods",
    "BEL":        "Capital Goods",
    "HAL":        "Capital Goods",
    "BHEL":       "Capital Goods",
    "THERMAX":    "Capital Goods",
    "CUMMINSIND": "Capital Goods",
    "GRINDWELL":  "Capital Goods",
    "AIAENG":     "Capital Goods",

    # Metals / Mining
    "TATASTEEL":  "Metals & Mining",
    "JSWSTEEL":   "Metals & Mining",
    "HINDALCO":   "Metals & Mining",
    "VEDL":       "Metals & Mining",
    "COALINDIA":  "Metals & Mining",
    "NMDC":       "Metals & Mining",
    "SAIL":       "Metals & Mining",
    "NATIONALUM": "Metals & Mining",

    # Cement
    "ULTRACEMCO": "Cement",
    "SHREECEM":   "Cement",
    "AMBUJACEM":  "Cement",
    "ACC":        "Cement",
    "DALMIACEMENTB": "Cement",
    "RAMCOCEM":   "Cement",

    # Consumer Durables
    "TITAN":      "Consumer Durables",
    "VOLTAS":     "Consumer Durables",
    "HAVELLS":    "Consumer Durables",
    "VGUARD":     "Consumer Durables",
    "CROMPTON":   "Consumer Durables",
    "SYMPHONY":   "Consumer Durables",
    "BLUESTAR":   "Consumer Durables",
    "WHIRLPOOL":  "Consumer Durables",
    "AMBER":      "Consumer Durables",
    "KAYNES":     "Consumer Durables",

    # Telecom
    "BHARTIARTL": "Telecommunication",
    "IDEA":       "Telecommunication",

    # Realty
    "DLF":        "Realty",
    "GODREJPROP": "Realty",
    "OBEROIRLTY": "Realty",
    "PRESTIGE":   "Realty",
    "BRIGADE":    "Realty",
    "PHOENIXLTD": "Realty",

    # Chemicals
    "PIDILITIND": "Chemicals",
    "AARTIIND":   "Chemicals",
    "DEEPAKNTR":  "Chemicals",
    "VINATIORGA": "Chemicals",
    "NAVINFLUOR": "Chemicals",
    "CLEAN":      "Chemicals",
    "SUDARSCHEM": "Chemicals",

    # Retail / E-commerce
    "DMART":      "Retailing",
    "TRENT":      "Retailing",
    "NYKAA":      "Retailing",
    "ZOMATO":     "Retailing",

    # Media
    "ZEEL":       "Media & Entertainment",
    "SUNTV":      "Media & Entertainment",

    # Paints
    "ASIANPAINT": "Paints",
    "BERGER":     "Paints",
    "KANSAINER":  "Paints",

    # Infrastructure
    "ADANIENT":   "Infrastructure",
    "ADANIPORTS": "Infrastructure",
    "GMRINFRA":   "Infrastructure",
    "IRB":        "Infrastructure",
    "L&TFH":      "Financial Services",
}


def get_sector(symbol: str, db_sector: str | None) -> str | None:
    """Return sector for a symbol, using FALLBACK_SECTORS when DB has NULL."""
    if db_sector:
        return db_sector
    return FALLBACK_SECTORS.get(symbol.upper().replace("-", "").replace("&", "")
                                 ) or FALLBACK_SECTORS.get(symbol.upper())
