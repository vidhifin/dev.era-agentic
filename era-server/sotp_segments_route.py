"""
sotp_segments_route.py — Segment-based SOTP valuation via RAG + LLM
====================================================================

Extracts segment P&L from ingested annual report chunks (era_docs.duckdb),
applies industry-specific EV/EBIT multiples to each segment, then deducts
net debt from india_market.duckdb to arrive at a per-share intrinsic value.

Works for any company with annual report chunks ingested — especially
powerful for conglomerates (Reliance, ITC, Adani, CG Power, M&M, etc.)
where each business line deserves a different valuation multiple.

Endpoint:
    GET /api/sotp-segments/{symbol}

Cached in era_docs.duckdb → sotp_segments_cache table (24h TTL).
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Optional

import duckdb
from anthropic import Anthropic
from dotenv import load_dotenv
from fastapi import APIRouter
from fastapi.responses import JSONResponse
from openai import OpenAI

load_dotenv()
log = logging.getLogger(__name__)
router = APIRouter()

_SERVER_DIR  = Path(__file__).parent
_AGENT_DIR   = _SERVER_DIR.parent
# DOCS_DB_PATH = shared corpus we READ; DOCS_DB_WRITE = the cache we WRITE
# (prod → shared, dev → isolated). Routed through the single resolver (no symlink dep).
try:
    import sys as _sys
    _sys.path.insert(0, str(_AGENT_DIR))
    import db_config as _dbc
    DOCS_DB_PATH  = Path(_dbc.resolve_docs_db())                 # read → shared
    DOCS_DB_WRITE = Path(_dbc.resolve_docs_db(for_write=True))   # write → role-aware
except Exception:
    DOCS_DB_PATH = DOCS_DB_WRITE = _AGENT_DIR / "era_docs.duckdb"  # fallback: checkout symlink

HAIKU_MODEL = "claude-haiku-4-5-20251001"
EMBED_MODEL = "text-embedding-3-small"
EMBED_DIM   = 512
CACHE_TTL_H = 24   # hours before re-extracting

# ── Hardcoded fallback multiples (used only when peer computation fails) ──────
# These are last-resort fallbacks — the live peer computation below is always
# preferred. These values are approximate and based on general market knowledge.
SEGMENT_MULTIPLES: dict[str, float] = {
    # Banking (rejected at route level — listed here only for completeness)
    "retail_banking":       22.0,
    "wholesale_banking":    18.0,
    "treasury":             15.0,
    "banking":              20.0,
    # Insurance
    "life_insurance":       28.0,
    "general_insurance":    22.0,
    "insurance":            25.0,
    # Capital goods
    "capital_goods":        28.0,
    "defence":              35.0,
    "industrial_machinery": 22.0,
    "semiconductors":       35.0,
    "electronics_mfg":      25.0,
    # Consumer
    "fmcg_cigarettes":      30.0,   # tobacco — separate from packaged foods
    "fmcg":                 25.0,   # packaged foods, personal care, staples
    "consumer_durables":    27.0,
    "retail":               22.0,
    # Infrastructure / utilities
    "ports":                20.0,
    "airports":             25.0,
    "power_generation":     28.0,
    "renewables":           28.0,
    "oil_gas":              11.0,
    "petrochemicals":       22.0,
    "paper":                16.0,   # paperboards, paper & packaging
    # Services
    "telecom":              37.0,
    "it_services":          22.0,
    "financial_services":   26.0,
    "real_estate":          22.0,
    "hospitality":          23.0,
    "agribusiness":         22.0,
    "media":                20.0,
    "pharma":               36.0,
    "cement":               18.0,
    "steel":                19.0,
    "logistics":            21.0,
    # Catch-all
    "others":               20.0,
    "default":              22.0,
}

# ── Pure-play peer groups for live EV/EBIT computation ────────────────────────
# For each segment_type, NSE symbols of companies whose *entire* business IS
# that segment. Median EV/EBIT of these peers becomes the segment multiple.
# Computed live from india_market.duckdb (prices × financials). Refreshed every 24h.
PEER_GROUPS: dict[str, list[str]] = {
    "fmcg_cigarettes":  ["GODFRYPHLP", "VSTIND"],
    "fmcg":             ["BRITANNIA", "NESTLEIND", "MARICO", "DABUR", "EMAMILTD",
                         "HINDUNILVR", "COLPAL", "GODREJCP"],
    "capital_goods":    ["LT", "SIEMENS", "ABB", "BHEL", "THERMAX",
                         "AIAENG", "GRINDWELL"],
    "industrial_machinery": ["CUMMINSIND", "ELGIEQUIP", "TIMKEN", "SKFINDIA", "SCHAEFFLER"],
    "defence":          ["HAL", "BEL", "BEML", "MTARTECH"],
    "pharma":           ["SUNPHARMA", "DRREDDY", "CIPLA", "DIVISLAB", "LUPIN",
                         "AUROPHARMA", "TORNTPHARM"],
    "it_services":      ["TCS", "INFY", "WIPRO", "HCLTECH", "TECHM", "MPHASIS", "LTTS"],
    "power_generation": ["NTPC", "TATAPOWER", "CESC", "TORNTPOWER", "NHPC"],
    "renewables":       ["ADANIGREEN", "SJVN"],
    "oil_gas":          ["ONGC", "BPCL", "HINDPETRO", "IOC", "OIL"],
    "petrochemicals":   ["PIDILITIND", "DEEPAKNTR", "GNFC", "AARTIIND"],
    "cement":           ["ULTRACEMCO", "SHREECEM", "ACC", "AMBUJACEM",
                         "RAMCOCEM", "JKCEMENT"],
    "steel":            ["TATASTEEL", "JSWSTEEL", "SAIL", "NMDC"],
    "agribusiness":     ["PIIND", "RALLIS", "BAYERCROP", "DHANUKA",
                         "COROMANDEL", "CHAMBLFERT"],
    "hospitality":      ["INDHOTEL", "EIHOTEL", "LEMONTREE", "CHALET"],
    "real_estate":      ["DLF", "GODREJPROP", "PRESTIGE", "BRIGADE",
                         "SOBHA", "OBEROIRLTY"],
    "financial_services": ["BAJFINANCE", "CHOLAFIN", "MUTHOOTFIN",
                           "MANAPPURAM", "SUNDARMFIN", "SHRIRAMFIN"],
    "telecom":          ["BHARTIARTL"],
    "media":            ["ZEEL", "SUNTV", "PVRINOX"],
    "logistics":        ["BLUEDART", "ALLCARGO", "DELHIVERY"],
    "consumer_durables": ["VOLTAS", "BLUESTARCO", "WHIRLPOOL", "CROMPTON", "HAVELLS"],
    "retail":           ["DMART", "TRENT", "SHOPERSTOP"],
    "ports":            ["ADANIPORTS", "GPPL"],
    "life_insurance":   ["HDFCLIFE", "SBILIFE", "ICICIPRULI"],
    "general_insurance": ["ICICIGI", "STARHEALTH", "NIACL"],
    "semiconductors":   ["KAYNES", "SYRMA", "PGEL"],
    "electronics_mfg":  ["DIXON", "AMBER", "KAYNES"],
    "paper":            ["JKPAPER", "WSTCSTPAPR", "TNPL", "ANDHRAPAP"],
}

# ── Live peer multiple computation ────────────────────────────────────────────
_peer_multiples_cache: dict[str, float] = {}
_peer_multiples_ts:    Optional[datetime] = None
_PEER_CACHE_TTL_H = 24


def _compute_peer_multiples() -> dict[str, float]:
    """
    Query india_market.duckdb for latest EV/EBIT of each peer-group symbol.
    EV  = (latest_price × shares_outstanding / 1e7) + debt − cash_equivalents  [₹ Cr]
    EBIT = ebitda − depreciation_amortisation                                   [₹ Cr]
    Returns segment_type → median EV/EBIT across valid peers.
    """
    all_symbols = list({s for syms in PEER_GROUPS.values() for s in syms})
    if not all_symbols:
        return {}
    try:
        from db_connection import get_db
        con = get_db()
        try:
            placeholders = ",".join(["?" for _ in all_symbols])
            rows = con.execute(f"""
                WITH latest_price AS (
                    SELECT p.symbol, p.close
                    FROM   prices p
                    INNER JOIN (
                        SELECT symbol, MAX(date) AS max_date
                        FROM   prices GROUP BY symbol
                    ) lp ON p.symbol = lp.symbol AND p.date = lp.max_date
                ),
                latest_fin AS (
                    SELECT f.*
                    FROM   financials f
                    INNER JOIN (
                        SELECT symbol, MAX(year) AS max_year
                        FROM   financials
                        WHERE  quarter = 0 AND year >= 2023
                        GROUP  BY symbol
                    ) lf ON f.symbol = lf.symbol AND f.year = lf.max_year
                    WHERE  f.quarter = 0
                )
                SELECT
                    f.symbol,
                    CASE WHEN (f.ebitda - f.depreciation_amortisation) > 0
                         THEN (
                             (p.close * f.shares_outstanding / 1e7)
                             + f.debt
                             - COALESCE(f.cash_equivalents, 0)
                         ) / (f.ebitda - f.depreciation_amortisation)
                         ELSE NULL END AS ev_ebit
                FROM   latest_fin f
                JOIN   latest_price p ON p.symbol = f.symbol
                WHERE  f.symbol IN ({placeholders})
                  AND  f.ebitda IS NOT NULL
                  AND  f.depreciation_amortisation IS NOT NULL
                  AND  f.shares_outstanding IS NOT NULL
                  AND  f.shares_outstanding > 0
                  AND  f.debt IS NOT NULL
            """, all_symbols).fetchall()
        finally:
            pass  # db_connection uses thread-local connections — do not close

        # Build symbol → ev_ebit map (sanity filter: 5x – 200x)
        sym_map: dict[str, float] = {}
        for symbol, ev_ebit in rows:
            if ev_ebit is not None and 5.0 <= ev_ebit <= 200.0:
                sym_map[symbol] = ev_ebit

        log.info("peer multiples: got EV/EBIT for %d / %d symbols",
                 len(sym_map), len(all_symbols))

        # Compute median per segment type
        result: dict[str, float] = {}
        for seg_type, symbols in PEER_GROUPS.items():
            values = sorted(sym_map[s] for s in symbols if s in sym_map)
            if not values:
                continue
            n = len(values)
            median = (
                (values[n // 2 - 1] + values[n // 2]) / 2
                if n % 2 == 0 else values[n // 2]
            )
            result[seg_type] = round(median, 1)
            log.debug("peer multiple %s → %.1fx  (n=%d peers: %s)",
                      seg_type, median, n, [s for s in symbols if s in sym_map])
        return result

    except Exception as e:
        log.warning("_compute_peer_multiples failed: %s", e)
        return {}


def _get_peer_multiples() -> dict[str, float]:
    """Return cached peer multiples, refreshing every 24h."""
    global _peer_multiples_cache, _peer_multiples_ts
    now = datetime.now(timezone.utc)
    if (
        _peer_multiples_ts is None
        or not _peer_multiples_cache
        or (now - _peer_multiples_ts).total_seconds() > _PEER_CACHE_TTL_H * 3600
    ):
        computed = _compute_peer_multiples()
        if computed:
            _peer_multiples_cache = computed
            _peer_multiples_ts    = now
            log.info("peer multiples cache refreshed: %d segment types", len(computed))
    return _peer_multiples_cache


def _resolve_multiple(seg_type: str) -> tuple[float, str]:
    """
    Return (multiple, source) for a segment type.
    Priority: live peer median → hardcoded fallback → default.
    """
    peers = _get_peer_multiples()
    if seg_type in peers:
        return peers[seg_type], "peer_group"
    fallback = SEGMENT_MULTIPLES.get(seg_type, SEGMENT_MULTIPLES["default"])
    source   = "fallback" if seg_type in SEGMENT_MULTIPLES else "default"
    return fallback, source


# ── Sector-universe multiples (median over the FULL classified sector) ─────────
# Replaces hand-picked peer lists: for each companies.sector, the median EV/EBIT
# AND EV/Sales across ALL its constituents with valid data. Driven by the
# (corrected) companies.sector classification, refreshed every 24h.
_SEGMENT_TYPE_TO_SECTOR: dict[str, str] = {
    "financial_services":   "Finance",
    "banking":              "Banks",
    "retail_banking":       "Banks",
    "wholesale_banking":    "Banks",
    "treasury":             "Banks",
    "life_insurance":       "Insurance",
    "general_insurance":    "Insurance",
    "insurance":            "Insurance",
    "it_services":          "Information Technology",
    "pharma":               "Healthcare",
    "capital_goods":        "Capital Goods",
    "industrial_machinery": "Capital Goods",
    "defence":              "Capital Goods",
    "semiconductors":       "Capital Goods",
    "electronics_mfg":      "Capital Goods",
    "fmcg":                 "Fast Moving Consumer Goods",
    "fmcg_cigarettes":      "Fast Moving Consumer Goods",
    "consumer_durables":    "Consumer Durables",
    "retail":               "Consumer Services",
    "hospitality":          "Consumer Services",
    "telecom":              "Telecommunication",
    "power_generation":     "Power",
    "renewables":           "Power",
    "oil_gas":              "Oil, Gas & Consumable Fuels",
    "petrochemicals":       "Chemicals",
    "cement":               "Construction Materials",
    "steel":                "Metals & Mining",
    "mining":               "Metals & Mining",
    "coal":                 "Metals & Mining",
    "agribusiness":         "Chemicals",
    "real_estate":          "Realty",
    "media":                "Media, Entertainment & Publication",
    "logistics":            "Services",
    "ports":                "Services",
    "paper":                "Forest Materials",
}

_MIN_CONSTITUENTS  = 5      # need at least this many to trust a sector median
_sector_mult_cache: dict[str, dict] = {}
_sector_mult_ts:    Optional[datetime] = None


def _compute_sector_multiples() -> dict[str, dict]:
    """Median EV/EBIT and EV/Sales for every companies.sector, from the full
    classified universe in india_market.duckdb. No hand-picked peers."""
    try:
        from db_connection import get_db
        con = get_db()
        rows = con.execute("""
            WITH latest_price AS (
                SELECT p.symbol, p.close
                FROM   prices p
                INNER JOIN (SELECT symbol, MAX(date) md FROM prices GROUP BY symbol) lp
                       ON p.symbol = lp.symbol AND p.date = lp.md
            ),
            latest_fin AS (
                SELECT f.*
                FROM   financials f
                INNER JOIN (
                    SELECT symbol, MAX(year) my FROM financials
                    WHERE quarter = 0 AND year >= 2023 GROUP BY symbol
                ) lf ON f.symbol = lf.symbol AND f.year = lf.my
                WHERE f.quarter = 0
            )
            SELECT c.sector,
                   ((p.close * f.shares_outstanding / 1e7) + f.debt
                       - COALESCE(f.cash_equivalents, 0))           AS ev_cr,
                   (f.ebitda - f.depreciation_amortisation)         AS ebit_cr,
                   f.revenue                                        AS revenue_cr
            FROM   companies c
            JOIN   latest_fin f   ON f.symbol = c.symbol
            JOIN   latest_price p ON p.symbol = c.symbol
            WHERE  c.sector IS NOT NULL
              AND  f.ebitda IS NOT NULL
              AND  f.shares_outstanding IS NOT NULL AND f.shares_outstanding > 0
              AND  f.debt IS NOT NULL
        """).fetchall()
    except Exception as e:
        log.warning("_compute_sector_multiples failed: %s", e)
        return {}

    from collections import defaultdict
    ee: dict[str, list] = defaultdict(list)
    es: dict[str, list] = defaultdict(list)
    for sector, ev, ebit, rev in rows:
        if ev is None or ev < 500:            # drop micro-caps / junk (₹500 Cr min EV)
            continue
        if ebit and ebit > 0:
            r = ev / ebit
            if 5.0 <= r <= 200.0:
                ee[sector].append(r)
        if rev and rev > 0:
            r = ev / rev
            if 0.2 <= r <= 50.0:
                es[sector].append(r)

    def _median(v: list):
        v = sorted(v); n = len(v)
        if n == 0:
            return None
        return round((v[n // 2 - 1] + v[n // 2]) / 2 if n % 2 == 0 else v[n // 2], 2)

    out: dict[str, dict] = {}
    for sector in set(list(ee) + list(es)):
        out[sector] = {
            "ev_ebit":  _median(ee[sector]),
            "ev_sales": _median(es[sector]),
            "n_ebit":   len(ee[sector]),
            "n_sales":  len(es[sector]),
        }
    log.info("sector multiples computed for %d sectors", len(out))
    return out


def _get_sector_multiples() -> dict[str, dict]:
    global _sector_mult_cache, _sector_mult_ts
    now = datetime.now()
    if (_sector_mult_ts is None or not _sector_mult_cache
            or (now - _sector_mult_ts).total_seconds() > 24 * 3600):
        computed = _compute_sector_multiples()
        if computed:
            _sector_mult_cache = computed
            _sector_mult_ts    = now
    return _sector_mult_cache


def _resolve_segment_multiple(seg_type: str) -> dict:
    """Return both EV/EBIT and EV/Sales for a segment, sourced from the full
    sector universe; hardcoded EV/EBIT only as a last-resort fallback."""
    sector = _SEGMENT_TYPE_TO_SECTOR.get(seg_type)
    sm = _get_sector_multiples().get(sector, {}) if sector else {}
    ev_ebit  = sm.get("ev_ebit")  if (sm.get("n_ebit",  0) >= _MIN_CONSTITUENTS) else None
    ev_sales = sm.get("ev_sales") if (sm.get("n_sales", 0) >= _MIN_CONSTITUENTS) else None
    src = "sector_universe"
    if ev_ebit is None:
        ev_ebit = SEGMENT_MULTIPLES.get(seg_type, SEGMENT_MULTIPLES["default"])
        src = "fallback"
    return {
        "ev_ebit":  ev_ebit,
        "ev_sales": ev_sales,
        "sector":   sector,
        "n_ebit":   sm.get("n_ebit", 0),
        "n_sales":  sm.get("n_sales", 0),
        "source":   src,
    }

# ── Schema ───────────────────────────────────────────────────────────────────

_CACHE_SCHEMA = """
CREATE TABLE IF NOT EXISTS sotp_segments_cache (
    symbol       VARCHAR NOT NULL,
    fiscal_year  INTEGER NOT NULL,
    computed_at  TIMESTAMP NOT NULL,
    result_json  VARCHAR NOT NULL,
    PRIMARY KEY (symbol, fiscal_year)
);
"""


def _ensure_cache_table() -> None:
    if not DOCS_DB_WRITE.exists():
        return
    conn = duckdb.connect(str(DOCS_DB_WRITE), read_only=False)
    try:
        conn.execute(_CACHE_SCHEMA)
        # Migration: if table exists but lacks PRIMARY KEY (old EC2 schema),
        # recreate it so INSERT OR REPLACE works correctly.
        constraints = conn.execute("""
            SELECT constraint_type FROM duckdb_constraints()
            WHERE table_name = 'sotp_segments_cache'
              AND constraint_type IN ('PRIMARY KEY', 'UNIQUE')
        """).fetchall()
        if not constraints:
            log.info("sotp_segments_cache: missing PK — recreating table with correct schema")
            conn.execute("ALTER TABLE sotp_segments_cache RENAME TO sotp_segments_cache_old")
            conn.execute(_CACHE_SCHEMA)
            conn.execute("""
                INSERT INTO sotp_segments_cache
                SELECT symbol, fiscal_year, computed_at, result_json
                FROM sotp_segments_cache_old
            """)
            conn.execute("DROP TABLE sotp_segments_cache_old")
        conn.commit()
    finally:
        conn.close()


# ── Helpers ───────────────────────────────────────────────────────────────────

def _get_docs_db(read_only: bool = True) -> Optional[duckdb.DuckDBPyConnection]:
    path = DOCS_DB_PATH if read_only else DOCS_DB_WRITE   # read → shared, write → role-aware
    if not path.exists():
        return None
    return duckdb.connect(str(path), read_only=read_only)


def _get_openai() -> OpenAI:
    return OpenAI(api_key=os.environ["OPENAI_API_KEY"])


def _get_anthropic() -> Anthropic:
    return Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])


def _embed(text: str) -> list[float]:
    resp = _get_openai().embeddings.create(
        model=EMBED_MODEL, input=[text], dimensions=EMBED_DIM
    )
    return resp.data[0].embedding


def _sim_search(symbol: str, emb: list[float], fiscal_year: int,
                conn: duckdb.DuckDBPyConnection, top_k: int = 12) -> list[str]:
    """Return top-k chunk texts by cosine similarity for given symbol + year."""
    emb_lit = "[" + ",".join(map(str, emb)) + "]"
    rows = conn.execute(f"""
        SELECT c.text,
               array_cosine_similarity(c.embedding, {emb_lit}::FLOAT[{EMBED_DIM}]) AS sim
        FROM   doc_chunks   c
        JOIN   doc_registry r ON r.doc_id = c.doc_id
        WHERE  c.symbol = ?
          AND  TRY_CAST(r.fiscal_year AS INTEGER) = ?
          AND  r.doc_type = 'annual_report'
          AND  r.status = 'ingested'
        ORDER  BY sim DESC
        LIMIT  ?
    """, [symbol, fiscal_year, top_k]).fetchall()
    return [row[0] for row in rows]


def _latest_ingested_year(symbol: str, conn: duckdb.DuckDBPyConnection) -> Optional[int]:
    """Return the most recent fiscal_year for which annual report chunks exist."""
    row = conn.execute("""
        SELECT TRY_CAST(r.fiscal_year AS INTEGER) AS yr
        FROM   doc_registry r
        JOIN   doc_chunks   c ON c.doc_id = r.doc_id
        WHERE  r.symbol = ?
          AND  r.doc_type = 'annual_report'
          AND  r.status = 'ingested'
          AND  TRY_CAST(r.fiscal_year AS INTEGER) IS NOT NULL
        GROUP  BY yr
        HAVING COUNT(c.chunk_id) > 10
        ORDER  BY yr DESC
        LIMIT  1
    """, [symbol]).fetchone()
    return row[0] if row else None


def _load_cache(symbol: str, fiscal_year: int,
                conn: duckdb.DuckDBPyConnection) -> Optional[dict]:
    row = conn.execute("""
        SELECT result_json, computed_at
        FROM   sotp_segments_cache
        WHERE  symbol = ? AND fiscal_year = ?
    """, [symbol, fiscal_year]).fetchone()
    if not row:
        return None
    computed_at = row[1]
    if isinstance(computed_at, str):
        computed_at = datetime.fromisoformat(computed_at)
    if computed_at.tzinfo is None:
        computed_at = computed_at.replace(tzinfo=timezone.utc)
    age_h = (datetime.now(timezone.utc) - computed_at).total_seconds() / 3600
    if age_h > CACHE_TTL_H:
        return None
    try:
        return json.loads(row[0])
    except Exception:
        return None


def _save_cache(symbol: str, fiscal_year: int, result: dict) -> None:
    conn = _get_docs_db(read_only=False)
    if conn is None:
        return
    try:
        conn.execute("""
            INSERT OR REPLACE INTO sotp_segments_cache
                (symbol, fiscal_year, computed_at, result_json)
            VALUES (?, ?, ?, ?)
        """, [symbol, fiscal_year, datetime.now(timezone.utc), json.dumps(result)])
        conn.commit()
    except Exception as e:
        log.warning("sotp_segments cache write failed: %s", e)
    finally:
        conn.close()


# ── Bank sector check ─────────────────────────────────────────────────────────

def _is_banking_sector(symbol: str) -> bool:
    """Return True if company is a bank/NBFC based on sector/industry in companies table."""
    try:
        from db_connection import get_db
        con = get_db()
        row = con.execute(
            "SELECT sector, industry FROM companies WHERE symbol = ?", [symbol]
        ).fetchone()
        if row:
            sector   = (row[0] or "").lower()
            industry = (row[1] or "").lower()
            return "bank" in sector or "bank" in industry
        return False
    except Exception:
        return False


# Sectors whose reported "segments" are verticals of ONE business (e.g. an IT
# services firm splitting revenue by client industry), not separable businesses
# in different industries. Sum-of-the-parts is not a valid lens for them.
_SOTP_EXCLUDED_SECTORS = {"information technology"}


def _is_single_business_sector(symbol: str) -> bool:
    try:
        from db_connection import get_db
        row = get_db().execute(
            "SELECT sector FROM companies WHERE symbol = ?", [symbol]).fetchone()
        return bool(row) and (row[0] or "").strip().lower() in _SOTP_EXCLUDED_SECTORS
    except Exception:
        return False


# ── Net debt + shares from india_market.duckdb ────────────────────────────────

def _get_market_data(symbol: str) -> dict:
    """Fetch latest price, net debt, shares outstanding from india_market.duckdb."""
    try:
        from db_connection import get_db
        con = get_db()
        # Latest annual financials
        fin = con.execute("""
            SELECT debt, cash_equivalents, shares_outstanding, equity
            FROM   financials
            WHERE  symbol = ? AND quarter = 0
            ORDER  BY year DESC
            LIMIT  1
        """, [symbol]).fetchone()

        # Latest price
        price_row = con.execute("""
            SELECT close FROM prices
            WHERE  symbol = ?
            ORDER  BY date DESC LIMIT 1
        """, [symbol]).fetchone()

        # Shares from shareholding if missing (optional fallback — the table or its
        # columns may not exist on every DB; never let this zero out the whole result).
        shares_row = None
        try:
            shares_row = con.execute("""
                SELECT total_shares FROM shareholding
                WHERE  symbol = ?
                ORDER  BY quarter_end DESC LIMIT 1
            """, [symbol]).fetchone()
        except Exception:
            shares_row = None

        debt          = (fin[0] or 0) if fin else 0
        cash          = (fin[1] or 0) if fin else 0
        shares_raw    = (fin[2] or 0) if fin else 0
        equity        = (fin[3] or 0) if fin else 0
        net_debt      = debt - cash
        # shares_outstanding is stored as absolute count (e.g. 7.3 billion for ICICI).
        # Divide by 1e7 to convert to crores (consistent with how revenue/profit are in ₹ Cr).
        shares_fin_cr = shares_raw / 1e7 if shares_raw > 0 else 0
        shares_sh_cr  = shares_row[0] / 1e7 if (shares_row and shares_row[0]) else 0
        shares        = shares_fin_cr or shares_sh_cr
        current_price = price_row[0] if price_row else 0
        market_cap    = current_price * shares if (current_price and shares) else 0

        return {
            "debt_cr":        round(debt, 2),
            "cash_cr":        round(cash, 2),
            "net_debt_cr":    round(net_debt, 2),
            "shares_cr":      round(shares, 4),     # in crores
            "current_price":  round(current_price, 2),
            "market_cap_cr":  round(market_cap, 2),
            "equity_cr":      round(equity, 2),
        }
    except Exception as e:
        log.warning("market_data fetch failed for %s: %s", symbol, e)
        return {
            "debt_cr": 0, "cash_cr": 0, "net_debt_cr": 0,
            "shares_cr": 0, "current_price": 0, "market_cap_cr": 0, "equity_cr": 0,
        }


# ── LLM segment extraction ────────────────────────────────────────────────────

_EXTRACT_PROMPT = """\
You are an equity analyst. Extract the segment P&L from the following annual report \
excerpts for {symbol} FY{year}.

The report uses Indian accounting standards (Ind AS). Segment results = segment EBIT \
(operating profit before interest and tax).

Return ONLY a valid JSON object with this structure:
{{
  "fiscal_year": <integer, e.g. 2024>,
  "currency": "INR Crores",
  "segments": [
    {{
      "segment_name": "<exact name from report>",
      "segment_type": "<one of: retail_banking | wholesale_banking | treasury | banking | \
life_insurance | general_insurance | insurance | \
capital_goods | industrial_machinery | defence | \
semiconductors | electronics_mfg | fmcg_cigarettes | fmcg | consumer_durables | retail | ports | \
airports | power_generation | renewables | oil_gas | petrochemicals | paper | telecom | \
it_services | financial_services | real_estate | hospitality | agribusiness | \
media | pharma | cement | steel | mining | coal | logistics | others>",
      "revenue_cr": <number or null>,
      "ebit_cr": <number or null>,
      "ebit_margin_pct": <number or null>,
      "ebit_reported": <true ONLY if the report explicitly states this segment's EBIT/result \
or margin; false if it does not>
    }}
  ],
  "total_revenue_cr": <sum of segment revenues or null>,
  "notes": "<any important caveats, e.g. discontinued ops excluded>"
}}

Rules:
- Include ONLY reportable business segments (not geographic segments).
- Skip "Eliminations", "Unallocable", "Discontinued operations" — do not list them \
  as segments but note them in "notes".
- DO NOT estimate, infer, or back-calculate margins. Fill ebit_cr / ebit_margin_pct \
  ONLY when the report EXPLICITLY discloses that segment's profit or margin, and set \
  "ebit_reported": true. If the report gives the segment's revenue but NOT its profit/ \
  margin (common — e.g. companies that report a single operating segment with revenue \
  split by vertical/geography), leave ebit_cr and ebit_margin_pct null and set \
  "ebit_reported": false. Never invent a margin.
- If a value is genuinely absent, use null (not 0).
- segment_type must be one of the listed options — pick the closest match.
- Use "fmcg_cigarettes" ONLY for tobacco/cigarette segments. Use "fmcg" for all other \
  consumer staples (packaged foods, personal care, beverages, household products).
- Use "paper" for paperboards, paper & packaging segments.
- Use "power_generation" for thermal/hydro/nuclear power; "renewables" for solar/wind.

REPORT EXCERPTS:
{context}

JSON:"""


def _extract_segments(symbol: str, chunks: list[str], year: int) -> Optional[dict]:
    """Call Haiku to extract structured segment P&L from annual report chunks."""
    if not chunks:
        return None

    context = "\n\n---\n\n".join(chunks[:10])  # cap context size
    prompt  = _EXTRACT_PROMPT.format(symbol=symbol, year=year, context=context)

    client = _get_anthropic()
    resp = client.messages.create(
        model=HAIKU_MODEL,
        max_tokens=2000,
        messages=[{"role": "user", "content": prompt}],
    )
    raw = resp.content[0].text.strip()
    if "```" in raw:
        parts = raw.split("```")
        raw = parts[1] if len(parts) > 1 else raw
        if raw.startswith("json"):
            raw = raw[4:]
    try:
        data = json.loads(raw.strip())
        if not isinstance(data, dict) or "segments" not in data:
            log.warning("sotp_segments: unexpected Haiku response structure")
            return None
        return data
    except json.JSONDecodeError as e:
        log.warning("sotp_segments: JSON parse failed: %s | raw=%.200s", e, raw)
        return None


# ── Valuation math ────────────────────────────────────────────────────────────

def _consolidated_ebit(symbol: str):
    """Latest consolidated EBIT (= EBITDA − Depreciation) from india_market.duckdb,
    used to reconcile whether the LLM's segment EBITs are genuinely disclosed."""
    try:
        from db_connection import get_db
        row = get_db().execute(
            "SELECT ebitda, depreciation_amortisation FROM financials "
            "WHERE symbol = ? AND quarter = 0 ORDER BY year DESC LIMIT 1", [symbol]
        ).fetchone()
        if row and row[0] is not None and row[1] is not None:
            return row[0] - row[1]
    except Exception:
        pass
    return None


def _apply_multiples(segments: list[dict], consolidated_ebit: float = None) -> list[dict]:
    """Value each segment. Use EV/EBIT when the segment EBITs are GENUINELY
    disclosed — verified by reconciling their SUM against the company's
    consolidated EBIT (a reliable signal, unlike the LLM's self-report). If they
    don't reconcile (or aren't given), fall back to EV/Sales on disclosed
    revenue so we never depend on a fabricated margin. Multiples are sector-
    universe medians."""
    seg_ebits = [s.get("ebit_cr") for s in segments if s.get("ebit_cr") is not None]
    use_ebit  = False
    if seg_ebits and consolidated_ebit and consolidated_ebit > 0:
        recon = sum(seg_ebits) / consolidated_ebit
        # disclosed segment EBITs should sum to roughly the consolidated EBIT,
        # and most segments should carry one
        use_ebit = (0.6 <= recon <= 1.5) and (len(seg_ebits) >= max(1, len(segments) - 1))

    enriched = []
    for seg in segments:
        m    = _resolve_segment_multiple(seg.get("segment_type", "default"))
        rev  = seg.get("revenue_cr")
        ebit = seg.get("ebit_cr")
        basis = None; mult = None; ev_cr = None

        if use_ebit and ebit is not None and ebit > 0 and m.get("ev_ebit"):
            mult, basis = m["ev_ebit"], "EV/EBIT"
            ev_cr = round(ebit * mult, 2)
        elif rev is not None and rev > 0 and m.get("ev_sales"):
            mult, basis = m["ev_sales"], "EV/Sales"
            ev_cr = round(rev * mult, 2)
            ebit  = None                        # revenue-based → don't surface an EBIT

        enriched.append({
            **seg,
            "ebit_cr":          ebit,
            "ebit_margin_pct":  (round(ebit / rev * 100, 1) if (basis == "EV/EBIT" and ebit and rev) else None),
            "ev_multiple":      mult,
            "ev_basis":         basis,            # 'EV/EBIT' | 'EV/Sales' | None
            "ev_cr":            ev_cr,
            "multiple_sector":  m.get("sector"),
            "multiple_source":  m.get("source"),  # 'sector_universe' | 'fallback'
            "peers_n":          (m.get("n_ebit") if basis == "EV/EBIT" else m.get("n_sales")),
        })
    return enriched


def _compute_sotp_iv(segments: list[dict], mkt: dict) -> dict:
    """Sum segment EVs, deduct net debt, divide by shares → IV per share.
    Flags low coverage when segments couldn't be valued (so we never present a
    confident verdict built on a partial sum)."""
    total_ev    = sum(s["ev_cr"] for s in segments if s.get("ev_cr") is not None)
    net_debt    = mkt["net_debt_cr"]
    equity_val  = total_ev - net_debt
    shares_cr   = mkt["shares_cr"]

    # Coverage = share of total segment revenue that we were actually able to value
    val_rev = sum((s.get("revenue_cr") or 0) for s in segments if s.get("ev_cr") is not None)
    tot_rev = sum((s.get("revenue_cr") or 0) for s in segments)
    coverage = (val_rev / tot_rev) if tot_rev else 0.0
    bases   = sorted({s.get("ev_basis") for s in segments if s.get("ev_basis")})

    iv_per_share  = round(equity_val / shares_cr, 2) if shares_cr > 0 else None
    current_price = mkt["current_price"]
    upside_pct    = round((iv_per_share - current_price) / current_price * 100, 1) \
                    if (iv_per_share and current_price > 0) else None

    if upside_pct is None or coverage < 0.80:
        verdict = "Insufficient Data"     # don't render a verdict on a partial sum
    elif upside_pct > 20:
        verdict = "Undervalued"
    elif upside_pct > 5:
        verdict = "Moderately Undervalued"
    elif upside_pct >= -5:
        verdict = "Fairly Valued"
    elif upside_pct >= -20:
        verdict = "Moderately Overvalued"
    else:
        verdict = "Overvalued"

    return {
        "total_segment_ev_cr": round(total_ev, 2),
        "net_debt_cr":         round(net_debt, 2),
        "equity_value_cr":     round(equity_val, 2),
        "shares_cr":           shares_cr,
        "iv_per_share":        iv_per_share,
        "current_price":       current_price,
        "upside_pct":          upside_pct,
        "verdict":             verdict,
        "coverage_pct":        round(coverage * 100, 1),
        "valuation_basis":     "+".join(bases) if bases else None,
        "market_cap_cr":       mkt["market_cap_cr"],
    }


# ── Main route ────────────────────────────────────────────────────────────────

@router.get("/api/sotp-segments/{symbol}")
async def sotp_segments(symbol: str, year: Optional[int] = None, refresh: bool = False):
    """
    Segment-based SOTP valuation using annual report RAG extraction.

    For each reportable business segment, extracts revenue + EBIT from the
    ingested annual report, applies an industry EV/EBIT multiple, sums to
    get total enterprise value, deducts net debt → equity value per share.

    Query params:
        year (int, optional): fiscal year to use. Defaults to latest ingested.
    """
    symbol = symbol.upper()

    # 1. Check era_docs DB exists
    if not DOCS_DB_PATH.exists():
        return JSONResponse(
            {"error": "Annual report database not available on this server."},
            status_code=503,
        )

    docs_conn = _get_docs_db(read_only=True)
    if docs_conn is None:
        return JSONResponse({"error": "Could not open docs database."}, status_code=503)

    try:
        # 2. Find latest ingested annual report year
        fiscal_year = year or _latest_ingested_year(symbol, docs_conn)
        if fiscal_year is None:
            return JSONResponse({
                "error": (
                    f"No annual report found for {symbol} in the document database. "
                    f"Run ingest_company.py {symbol} to index the annual report first."
                ),
                "has_docs": False,
            }, status_code=404)

        # 3. Early bank rejection — check sector before touching cache or LLM
        if _is_banking_sector(symbol):
            return JSONResponse({
                "error": (
                    f"{symbol} is a banking company. EV/EBIT segment SOTP is not applicable "
                    f"for banks — use the Valuation Engine's DCF and P/B models instead."
                ),
                "is_bank": True,
                "has_docs": True,
                "fiscal_year": fiscal_year,
            }, status_code=404)

        # 3b. Single-business rejection (e.g. IT services) — its "segments" are
        #     industry verticals of ONE business, not separable parts.
        if _is_single_business_sector(symbol):
            return JSONResponse({
                "error": (
                    f"{symbol} is a single-business company (e.g. IT services). Its reported "
                    f"‘segments’ are industry verticals of one business, not separable "
                    f"businesses in different industries, so sum-of-the-parts does not apply. "
                    f"Use the DCF / EV-EBITDA / P-E models instead."
                ),
                "is_single_business": True,
                "has_docs": True,
                "fiscal_year": fiscal_year,
            }, status_code=404)

        # 4. Check cache (unless a refresh was explicitly requested)
        cached = None if refresh else _load_cache(symbol, fiscal_year, docs_conn)
        if cached:
            log.info("sotp_segments cache hit: %s FY%d", symbol, fiscal_year)
            return {**cached, "cached": True}

        # 4. Vector search for segment reporting chunks
        log.info("sotp_segments: extracting segments for %s FY%d", symbol, fiscal_year)
        query_emb = _embed(
            f"{symbol} segment reporting revenue EBIT results "
            f"power systems industrial systems business segment profit"
        )
        chunks = _sim_search(symbol, query_emb, fiscal_year, docs_conn)
        docs_conn.close()
        docs_conn = None

        if not chunks:
            return JSONResponse({
                "error": f"No relevant chunks found for {symbol} FY{fiscal_year}.",
                "has_docs": True,
                "fiscal_year": fiscal_year,
            }, status_code=404)

        # 5. LLM extraction
        extraction = _extract_segments(symbol, chunks, fiscal_year)
        if not extraction or not extraction.get("segments"):
            return JSONResponse({
                "error": (
                    f"Could not extract segment data for {symbol} FY{fiscal_year}. "
                    f"The annual report may not contain reportable segment disclosures."
                ),
                "has_docs": True,
                "fiscal_year": fiscal_year,
            }, status_code=422)

        # 5b. Detect if this is a banking-dominated company and reject early.
        #     EV/EBIT segment SOTP is fundamentally invalid for banks because:
        #     - Segment "results" use internal FTP-allocated NII, not consolidated P&L
        #     - EV/EBIT is not a valid bank valuation metric (P/B or P/E is)
        #     - Sum of segment results << actual net profit (provisions sit outside segments)
        banking_types = {"retail_banking", "wholesale_banking", "treasury", "banking"}
        segs = extraction.get("segments", [])
        banking_seg_count = sum(1 for s in segs if s.get("segment_type", "") in banking_types)
        is_bank_dominated = banking_seg_count >= 2 or (
            banking_seg_count >= 1 and len(segs) <= 3
        )

        if is_bank_dominated:
            return JSONResponse({
                "error": (
                    f"{symbol} is a banking company. EV/EBIT segment SOTP is not applicable "
                    f"for banks — segment P&L uses internal Funds Transfer Pricing (FTP) "
                    f"allocation, not consolidated profitability. Use the Valuation Engine's "
                    f"DCF and P/B models instead."
                ),
                "is_bank": True,
                "has_docs": True,
                "fiscal_year": fiscal_year,
            }, status_code=404)

        # 6. Apply multiples (EV/EBIT if segment EBITs reconcile to consolidated, else EV/Sales)
        segments_valued = _apply_multiples(extraction["segments"], _consolidated_ebit(symbol))

        # 7. Get market data + compute IV
        mkt    = _get_market_data(symbol)
        valuation = _compute_sotp_iv(segments_valued, mkt)

        # 8. Build response
        result = {
            "symbol":       symbol,
            "fiscal_year":  fiscal_year,
            "currency":     extraction.get("currency", "INR Crores"),
            "notes":        extraction.get("notes", ""),
            "segments":     segments_valued,
            "valuation":    valuation,
            "market_data":  mkt,
            "cached":       False,
            "methodology":  (
                "Each segment is valued on EV/EBIT when the report DISCLOSES that "
                "segment's profit/margin; otherwise on EV/Sales using disclosed segment "
                "revenue (so no margin is ever invented). Multiples are the MEDIAN across "
                "the full sector universe (companies.sector in india_market.duckdb, "
                "refreshed every 24h), not a hand-picked peer list. "
                "Equity Value = Σ Segment EVs − Net Debt;  IV/share = Equity ÷ Shares. "
                "Verdict is withheld if <80% of segment revenue could be valued."
            ),
        }

        # 9. Cache result (need write connection)
        _save_cache(symbol, fiscal_year, result)
        return result

    except Exception as e:
        log.exception("sotp_segments error for %s: %s", symbol, e)
        return JSONResponse({"error": str(e)}, status_code=500)
    finally:
        if docs_conn is not None:
            docs_conn.close()


# ── Initialise cache table on import ─────────────────────────────────────────
_ensure_cache_table()
