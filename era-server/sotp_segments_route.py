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
DOCS_DB_PATH = _AGENT_DIR / "era_docs.duckdb"

HAIKU_MODEL = "claude-haiku-4-5-20251001"
EMBED_MODEL = "text-embedding-3-small"
EMBED_DIM   = 512
CACHE_TTL_H = 24   # hours before re-extracting

# ── EV/EBIT multiples by segment type (India market, May 2026) ────────────────
# NOTE: These are approximate multiples based on Claude's training knowledge of Indian
# market historical trading ranges as of ~2024-2025. They are NOT computed from live
# NSE data or pulled directly from the Damodaran dataset at runtime. For production use,
# validate and update these against the Damodaran India dataset (freely available at
# pages.stern.nyu.edu/~adamodar/) or compute from india_market.duckdb price×EPS joins.
SEGMENT_MULTIPLES: dict[str, float] = {
    # Banking
    "retail_banking":       22.0,   # retail / consumer banking franchise
    "wholesale_banking":    18.0,   # corporate / institutional banking
    "treasury":             15.0,   # treasury / investments / ALM
    "banking":              20.0,   # generic banking (use when not further split)
    # Insurance
    "life_insurance":       28.0,   # life insurance (India: HDFC Life, SBI Life trade at ~28-35x)
    "general_insurance":    22.0,   # non-life / P&C insurance
    "insurance":            25.0,   # generic insurance
    # Capital goods / power equipment
    "capital_goods":        28.0,   # transformers, switchgear, T&D equipment
    "defence":              35.0,   # defence electronics, systems
    "industrial_machinery": 22.0,   # motors, pumps, compressors, drives
    "semiconductors":       40.0,   # OSAT, fabs, chip design
    "electronics_mfg":      25.0,   # EMS, PCB, consumer electronics
    # Consumer
    "fmcg":                 45.0,   # consumer staples (soaps, foods, cigarettes)
    "consumer_durables":    30.0,   # ACs, washing machines, appliances
    "retail":               22.0,   # modern retail / supermarkets (NOT retail banking)
    # Infrastructure / utilities
    "ports":                20.0,   # port operations
    "airports":             25.0,   # airport concessions
    "power_generation":     14.0,   # thermal, hydro generation
    "renewables":           20.0,   # solar, wind, green energy
    "oil_gas":              10.0,   # upstream E&P, refining
    "petrochemicals":       12.0,   # specialty chemicals, polymers
    # Services
    "telecom":              10.0,   # wireless/wireline telco
    "it_services":          20.0,   # IT outsourcing, software services
    "financial_services":   18.0,   # NBFC, asset mgmt, wealth mgmt
    "real_estate":          15.0,   # residential/commercial developers
    "hospitality":          18.0,   # hotels, resorts
    "agribusiness":         15.0,   # agri inputs, food processing
    "media":                16.0,   # broadcasting, OTT, print
    "pharma":               25.0,   # generics, API, formulations
    "cement":               14.0,   # cement, building materials
    "steel":                 8.0,   # steel, metals
    "logistics":            18.0,   # 3PL, freight, express
    # Catch-all
    "others":               15.0,
    "default":              18.0,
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
    if not DOCS_DB_PATH.exists():
        return
    conn = duckdb.connect(str(DOCS_DB_PATH), read_only=False)
    try:
        conn.execute(_CACHE_SCHEMA)
        conn.commit()
    finally:
        conn.close()


# ── Helpers ───────────────────────────────────────────────────────────────────

def _get_docs_db(read_only: bool = True) -> Optional[duckdb.DuckDBPyConnection]:
    if not DOCS_DB_PATH.exists():
        return None
    return duckdb.connect(str(DOCS_DB_PATH), read_only=read_only)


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


# ── Net debt + shares from india_market.duckdb ────────────────────────────────

def _get_market_data(symbol: str) -> dict:
    """Fetch latest price, net debt, shares outstanding from india_market.duckdb."""
    try:
        import db_config
        con = db_config.connect(read_only=True)
        try:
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

            # Shares from shareholding if missing
            shares_row = con.execute("""
                SELECT total_shares FROM shareholding
                WHERE  symbol = ?
                ORDER  BY quarter_end DESC LIMIT 1
            """, [symbol]).fetchone()

        finally:
            con.close()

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
semiconductors | electronics_mfg | fmcg | consumer_durables | retail | ports | \
airports | power_generation | renewables | oil_gas | petrochemicals | telecom | \
it_services | financial_services | real_estate | hospitality | agribusiness | \
media | pharma | cement | steel | logistics | others>",
      "revenue_cr": <number or null>,
      "ebit_cr": <number or null>,
      "ebit_margin_pct": <number or null>
    }}
  ],
  "total_revenue_cr": <sum of segment revenues or null>,
  "notes": "<any important caveats, e.g. discontinued ops excluded>"
}}

Rules:
- Include ONLY reportable business segments (not geographic segments).
- Skip "Eliminations", "Unallocable", "Discontinued operations" — do not list them \
  as segments but note them in "notes".
- If EBIT is not directly stated but segment revenue and margin are given, compute it.
- If a value is genuinely absent, use null (not 0).
- segment_type must be one of the listed options — pick the closest match.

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

def _apply_multiples(segments: list[dict]) -> list[dict]:
    """Add ev_cr and multiple to each segment dict."""
    enriched = []
    for seg in segments:
        stype    = seg.get("segment_type", "default")
        multiple = SEGMENT_MULTIPLES.get(stype, SEGMENT_MULTIPLES["default"])
        ebit     = seg.get("ebit_cr")
        if ebit is not None and ebit > 0:
            ev_cr = round(ebit * multiple, 2)
        else:
            ev_cr = None
        enriched.append({**seg, "ev_multiple": multiple, "ev_cr": ev_cr})
    return enriched


def _compute_sotp_iv(segments: list[dict], mkt: dict) -> dict:
    """Sum segment EVs, deduct net debt, divide by shares → IV per share."""
    total_ev    = sum(s["ev_cr"] for s in segments if s.get("ev_cr") is not None)
    net_debt    = mkt["net_debt_cr"]
    equity_val  = total_ev - net_debt
    shares_cr   = mkt["shares_cr"]

    iv_per_share  = round(equity_val / shares_cr, 2) if shares_cr > 0 else None
    current_price = mkt["current_price"]
    upside_pct    = round((iv_per_share - current_price) / current_price * 100, 1) \
                    if (iv_per_share and current_price > 0) else None

    if upside_pct is not None:
        if upside_pct > 20:
            verdict = "Undervalued"
        elif upside_pct > 5:
            verdict = "Moderately Undervalued"
        elif upside_pct >= -5:
            verdict = "Fairly Valued"
        elif upside_pct >= -20:
            verdict = "Moderately Overvalued"
        else:
            verdict = "Overvalued"
    else:
        verdict = "Insufficient Data"

    return {
        "total_segment_ev_cr": round(total_ev, 2),
        "net_debt_cr":         round(net_debt, 2),
        "equity_value_cr":     round(equity_val, 2),
        "shares_cr":           shares_cr,
        "iv_per_share":        iv_per_share,
        "current_price":       current_price,
        "upside_pct":          upside_pct,
        "verdict":             verdict,
        "market_cap_cr":       mkt["market_cap_cr"],
    }


# ── Main route ────────────────────────────────────────────────────────────────

@router.get("/api/sotp-segments/{symbol}")
async def sotp_segments(symbol: str, year: Optional[int] = None):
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

        # 3. Check cache
        cached = _load_cache(symbol, fiscal_year, docs_conn)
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

        # 6. Apply multiples
        segments_valued = _apply_multiples(extraction["segments"])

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
                "Segment EV = Segment EBIT × Industry EV/EBIT multiple. "
                "Equity Value = Σ Segment EVs − Net Debt. "
                "IV/share = Equity Value ÷ Shares Outstanding. "
                "Multiples are approximate estimates based on Indian market historical "
                "trading ranges; validate against Damodaran India dataset before use."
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
