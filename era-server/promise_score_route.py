"""
promise_score_route.py — Promise vs Delivery scoring for ERA.

Extracts management promises/targets from FY(promise_year) documents and scores
them against FY(delivery_year) documents to compute a delivery rate.

Endpoint:  GET /promise-score/{symbol}?promise_year=2024&delivery_year=2025
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from functools import partial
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

_SERVER_DIR = Path(__file__).parent
_AGENT_DIR  = _SERVER_DIR.parent
DB_PATH     = _AGENT_DIR / "era_docs.duckdb"

EMBED_MODEL   = "text-embedding-3-small"
EMBED_DIM     = 512
HAIKU_MODEL   = "claude-haiku-4-5-20251001"
TOP_K_ACTUAL  = 8
MAX_PROMISES  = 15          # cap to keep cost reasonable
PROMISE_BATCH_CHARS = 14_000  # ~3.5k tokens per extraction call

HAIKU_IN_PRICE  = 0.80  / 1_000_000
HAIKU_OUT_PRICE = 4.00  / 1_000_000
EMBED_PRICE     = 0.02  / 1_000_000

FWD_KEYWORDS = [
    "target", "aim", "guidance", "expect", "plan", "aspire", "goal", "objective",
    "outlook", "confident", "committed", "vision", "fy2", "crore", "growth",
    "next year", "going forward", "intend", "strategy", "milestone", "achieve",
    "revenue", "turnover", "order inflow", "margin", "capex", "expansion",
]


# ── helpers ──────────────────────────────────────────────────────────────────

def _get_db() -> Optional[duckdb.DuckDBPyConnection]:
    if not DB_PATH.exists():
        log.warning("era_docs.duckdb not found at %s", DB_PATH)
        return None
    return duckdb.connect(str(DB_PATH), read_only=True)


def _get_db_write() -> Optional[duckdb.DuckDBPyConnection]:
    if not DB_PATH.exists():
        return None
    return duckdb.connect(str(DB_PATH), read_only=False)


def _ensure_cache_table() -> None:
    conn = _get_db_write()
    if conn is None:
        return
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS promise_vs_delivery (
                symbol        TEXT,
                metric        TEXT,
                promise_year  INTEGER,
                delivery_year INTEGER,
                target        TEXT,
                actual        TEXT,
                promise_text  TEXT,
                delivery_text TEXT,
                status        TEXT,
                reasoning     TEXT,
                computed_at   TIMESTAMP,
                UNIQUE (symbol, metric, promise_year, delivery_year)
            )
        """)
        conn.commit()
    finally:
        conn.close()


def _load_cached(symbol: str, promise_year: int, delivery_year: int,
                 conn: duckdb.DuckDBPyConnection) -> list[dict]:
    try:
        rows = conn.execute("""
            SELECT metric, target, actual, promise_text, delivery_text, status, reasoning
            FROM   promise_vs_delivery
            WHERE  symbol = ? AND promise_year = ? AND delivery_year = ?
        """, [symbol, promise_year, delivery_year]).fetchall()
    except Exception:
        return []
    cols = ["metric", "target_value", "actual_value", "promise_text",
            "actual_text", "verdict", "reasoning"]
    return [dict(zip(cols, row)) for row in rows]


def _save_to_cache(symbol: str, promise_year: int, delivery_year: int,
                   breakdown: list[dict],
                   conn: Optional[duckdb.DuckDBPyConnection] = None) -> bool:
    from datetime import datetime, timezone
    owned = conn is None
    if owned:
        conn = _get_db_write()
        if conn is None:
            return False
    try:
        now = datetime.now(timezone.utc)
        for p in breakdown:
            conn.execute("""
                INSERT OR IGNORE INTO promise_vs_delivery
                    (symbol, metric, promise_year, delivery_year,
                     target, actual, promise_text, delivery_text,
                     status, reasoning, computed_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, [
                symbol,
                p.get("metric", ""),
                promise_year,
                delivery_year,
                p.get("target_value", ""),
                p.get("actual_value", ""),
                p.get("promise_text", ""),
                p.get("actual_text", ""),
                p.get("verdict", "UNMEASURED"),
                p.get("reasoning", ""),
                now,
            ])
        conn.commit()
        return True
    except Exception as exc:
        log.warning("Cache write failed: %s", exc)
        return False
    finally:
        if owned:
            conn.close()


def _get_anthropic() -> Anthropic:
    return Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])


def _get_openai() -> OpenAI:
    return OpenAI(api_key=os.environ["OPENAI_API_KEY"])


def _chunks_for_year(symbol: str, fiscal_year: int,
                     conn: duckdb.DuckDBPyConnection) -> list[dict]:
    rows = conn.execute("""
        SELECT c.chunk_id, c.doc_type, c.chunk_idx, c.text, c.embedding, r.label
        FROM   doc_chunks   c
        JOIN   doc_registry r ON r.doc_id = c.doc_id
        WHERE  r.symbol = ? AND TRY_CAST(r.fiscal_year AS INTEGER) = ?
        ORDER  BY c.doc_type, r.doc_id, c.chunk_idx
    """, [symbol, fiscal_year]).fetchall()
    cols = ["chunk_id", "doc_type", "chunk_idx", "text", "embedding", "label"]
    return [dict(zip(cols, row)) for row in rows]


def _fwd_chunks(chunks: list[dict]) -> list[dict]:
    """Return forward-looking chunks sorted by doc-type priority and keyword density."""
    priority = {"annual_report": 0, "concall": 1, "corp_ann": 2}
    scored: list[tuple] = []
    for c in chunks:
        text_lower = c["text"].lower()
        hits = sum(1 for kw in FWD_KEYWORDS if kw in text_lower)
        if hits:
            scored.append((priority.get(c["doc_type"], 3), -hits, c))
    scored.sort(key=lambda x: (x[0], x[1]))
    return [c for _, _, c in scored]


# ── promise extraction ────────────────────────────────────────────────────────

def _extract_promises(symbol: str, chunks: list[dict], promise_year: int) -> list[dict]:
    client = _get_anthropic()

    context_parts: list[str] = []
    budget = 0
    for c in chunks:
        part = f"[{c['doc_type'].upper()} | {c['label']}]\n{c['text']}"
        if budget + len(part) > PROMISE_BATCH_CHARS:
            break
        context_parts.append(part)
        budget += len(part)

    if not context_parts:
        return []

    context = "\n\n---\n\n".join(context_parts)
    prompt = (
        f"You are a financial analyst. Extract EVERY forward-looking promise, target or commitment "
        f"from {symbol}'s FY{promise_year} documents.\n\n"
        f"Return ONLY a JSON array. Each element:\n"
        f'  "metric"       : what is measured (e.g. "Revenue Growth", "Order Inflow")\n'
        f'  "target_value" : specific target  (e.g. "15% growth", "₹25,000 Cr")\n'
        f'  "time_horizon" : timeframe        (e.g. "FY{promise_year + 1}", "medium-term")\n'
        f'  "promise_text" : key quote ≤60 words\n'
        f'  "doc_type"     : source doc type\n'
        f'  "is_measurable": true if numeric target, false if aspirational\n\n'
        f"Rules: forward-looking only, no retrospective statements, no vague platitudes.\n"
        f"Return [] if nothing concrete found.\n\n"
        f"DOCUMENTS:\n{context}\n\nJSON array:"
    )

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
        result = json.loads(raw.strip())
        return result if isinstance(result, list) else []
    except json.JSONDecodeError:
        log.warning("Promise extraction JSON parse failed: %.200s", raw)
        return []


# ── embeddings + similarity search ───────────────────────────────────────────

def _batch_embed(texts: list[str]) -> list[list[float]]:
    resp = _get_openai().embeddings.create(
        model=EMBED_MODEL, input=texts, dimensions=EMBED_DIM
    )
    return [item.embedding for item in sorted(resp.data, key=lambda x: x.index)]


def _sim_search(symbol: str, emb: list[float], fiscal_year: int,
                conn: duckdb.DuckDBPyConnection, top_k: int = TOP_K_ACTUAL) -> list[dict]:
    emb_lit = "[" + ",".join(map(str, emb)) + "]"
    rows = conn.execute(f"""
        SELECT c.doc_type, c.chunk_idx, c.text,
               array_cosine_similarity(c.embedding, {emb_lit}::FLOAT[{EMBED_DIM}]) AS sim,
               r.label
        FROM   doc_chunks   c
        JOIN   doc_registry r ON r.doc_id = c.doc_id
        WHERE  c.symbol = ? AND TRY_CAST(r.fiscal_year AS INTEGER) = ?
        ORDER  BY sim DESC
        LIMIT  ?
    """, [symbol, fiscal_year, top_k]).fetchall()
    cols = ["doc_type", "chunk_idx", "text", "sim", "label"]
    return [dict(zip(cols, row)) for row in rows]


# ── per-promise scoring ───────────────────────────────────────────────────────

def _score_promise(symbol: str, promise: dict, actual_chunks: list[dict],
                   promise_year: int, delivery_year: int) -> dict:
    base = {**promise, "source_year": promise_year, "delivery_year": delivery_year}

    if not actual_chunks:
        return {**base, "verdict": "UNMEASURED",
                "actual_value": "No relevant data found", "actual_text": "",
                "reasoning": "No matching chunks found in delivery-year documents."}

    actuals_ctx = "\n\n---\n\n".join(
        f"[{c['doc_type'].upper()} | {c['label']} | sim={c.get('sim', 0):.2f}]\n{c['text']}"
        for c in actual_chunks
    )

    prompt = (
        f"Evaluate whether {symbol} delivered on its FY{promise_year} promise.\n\n"
        f"PROMISE (FY{promise_year}):\n"
        f"  Metric : {promise.get('metric', '?')}\n"
        f"  Target : {promise.get('target_value', '?')}\n"
        f"  Quote  : \"{promise.get('promise_text', '?')}\"\n\n"
        f"FY{delivery_year} DOCUMENTS:\n{actuals_ctx}\n\n"
        f"Return ONLY a JSON object:\n"
        f'  "verdict"     : "MET" | "MISSED" | "UNMEASURED"\n'
        f'  "actual_value": actual result found, or "Not found"\n'
        f'  "actual_text" : key quote ≤80 words, or ""\n'
        f'  "reasoning"   : 1-2 sentences explaining the verdict\n\n'
        f"Verdict guide:\n"
        f"  MET         = achieved ≥90 % of target, or clearly exceeded\n"
        f"  MISSED      = fell meaningfully short of target\n"
        f"  UNMEASURED  = target too vague, or no clear actual data in documents\n\nJSON:"
    )

    client = _get_anthropic()
    resp = client.messages.create(
        model=HAIKU_MODEL, max_tokens=600,
        messages=[{"role": "user", "content": prompt}],
    )
    raw = resp.content[0].text.strip()
    if "```" in raw:
        parts = raw.split("```")
        raw = parts[1] if len(parts) > 1 else raw
        if raw.startswith("json"):
            raw = raw[4:]
    try:
        scored = json.loads(raw.strip())
        return {**base, **scored}
    except json.JSONDecodeError:
        return {**base, "verdict": "UNMEASURED",
                "actual_value": "Parse error", "actual_text": "",
                "reasoning": "LLM response could not be parsed."}


# ── initialise cache table on import ─────────────────────────────────────────
_ensure_cache_table()

# ── main route ────────────────────────────────────────────────────────────────

@router.get("/promise-score/{symbol}")
async def promise_score(
    symbol: str,
    promise_year: int = 2024,
    delivery_year: int = 2025,
):
    """
    Extract management promises from FY{promise_year} docs and score delivery
    against FY{delivery_year} docs. Returns a structured breakdown + aggregate score.
    Auto-detects the best available year pair when requested years have no documents.
    """
    symbol = symbol.upper()
    conn = _get_db()
    if conn is None:
        return JSONResponse({"error": "era_docs.duckdb not found"}, status_code=503)

    try:
        def _year_coverage(p_yr: int, d_yr: int) -> dict:
            rows = conn.execute("""
                SELECT TRY_CAST(r.fiscal_year AS INTEGER) AS yr,
                       COUNT(DISTINCT r.doc_id)           AS docs,
                       COUNT(DISTINCT c.chunk_id)         AS chunks
                FROM   doc_registry r
                JOIN   doc_chunks   c ON c.doc_id = r.doc_id
                WHERE  r.symbol = ?
                  AND  TRY_CAST(r.fiscal_year AS INTEGER) IN (?, ?)
                GROUP  BY yr
            """, [symbol, p_yr, d_yr]).fetchall()
            return {row[0]: {"docs": row[1], "chunks": row[2]} for row in rows}

        by_year = _year_coverage(promise_year, delivery_year)
        missing = [y for y in (promise_year, delivery_year) if y not in by_year]

<<<<<<< HEAD
        # ── query db for pre-computed scores ─────────────────────────────────
        print(f"\n>>> QUERYING DB: {symbol} ({promise_year}→{delivery_year})")
        log.info(f"QUERYING DB: {symbol} ({promise_year}→{delivery_year})")
=======
        # ── auto-detect best available year pair when some years are missing ──
        if missing:
            avail_rows = conn.execute("""
                SELECT TRY_CAST(r.fiscal_year AS INTEGER) AS yr,
                       COUNT(DISTINCT c.chunk_id)         AS chunks
                FROM   doc_registry r
                JOIN   doc_chunks   c ON c.doc_id = r.doc_id
                WHERE  r.symbol = ?
                  AND  TRY_CAST(r.fiscal_year AS INTEGER) IS NOT NULL
                GROUP  BY yr
                HAVING COUNT(DISTINCT c.chunk_id) > 10
                ORDER  BY yr DESC
            """, [symbol]).fetchall()
            avail_years = [row[0] for row in avail_rows]

            if len(avail_years) >= 2:
                # Use the two most recent fully-indexed years
                delivery_year = avail_years[0]
                promise_year  = avail_years[1]
                by_year = _year_coverage(promise_year, delivery_year)
                missing = [y for y in (promise_year, delivery_year) if y not in by_year]
                log.info("Auto-fallback to years %d→%d for %s", promise_year, delivery_year, symbol)
            else:
                return JSONResponse({
                    "error": (
                        f"Not enough indexed documents for {symbol}. "
                        f"Found {len(avail_years)} year(s) with data — need at least 2. "
                        f"Upload the annual report(s) in the Documents tab first."
                    ),
                    "available_years": avail_years,
                }, status_code=404)

        # ── check cache for pre-computed scores ───────────────────────────────
        print(f"\n>>> QUERYING DB: {symbol} ({promise_year}→{delivery_year})")
        log.info("QUERYING DB: %s (%d→%d)", symbol, promise_year, delivery_year)
>>>>>>> main
        cached = _load_cached(symbol, promise_year, delivery_year, conn)
        if cached:
            print(f">>> DB CACHE HIT: Found {len(cached)} pre-computed scores")
            met        = sum(1 for p in cached if p.get("verdict") == "MET")
            missed     = sum(1 for p in cached if p.get("verdict") == "MISSED")
            unmeasured = sum(1 for p in cached if p.get("verdict") == "UNMEASURED")
            measurable = met + missed
            delivery_rate = round(met / measurable * 100, 1) if measurable else None
            label = (
                "Excellent"          if delivery_rate is not None and delivery_rate >= 80 else
                "Good"               if delivery_rate is not None and delivery_rate >= 60 else
                "Below Expectations" if delivery_rate is not None else
                "Insufficient Data"
            )
<<<<<<< HEAD
=======
            return {
                "symbol": symbol,
                "promise_year": promise_year,
                "delivery_year": delivery_year,
                "cached": True,
                "summary": {
                    "total_promises":    len(cached),
                    "met":               met,
                    "missed":            missed,
                    "unmeasured":        unmeasured,
                    "measurable":        measurable,
                    "delivery_rate_pct": delivery_rate,
                    "label":             label,
                },
                "breakdown": cached,
            }

        # ── LLM pipeline — compute on demand ─────────────────────────────────
        print(f">>> NO CACHE — running LLM pipeline for {symbol} ({promise_year}→{delivery_year})")
        log.info("Running LLM pipeline: %s (%d→%d)", symbol, promise_year, delivery_year)

        # Step 1: extract promises from promise_year
        all_chunks = _chunks_for_year(symbol, promise_year, conn)
        fwd        = _fwd_chunks(all_chunks)
        promises   = _extract_promises(symbol, fwd, promise_year)

        if not promises:
>>>>>>> main
            return {
                "symbol": symbol,
                "promise_year": promise_year,
                "delivery_year": delivery_year,
                "cached": True,
                "summary": {
                    "total_promises":    len(cached),
                    "met":               met,
                    "missed":            missed,
                    "unmeasured":        unmeasured,
                    "measurable":        measurable,
                    "delivery_rate_pct": delivery_rate,
                    "label":             label,
                },
                "breakdown": cached,
            }

<<<<<<< HEAD
        # ── no pre-computed scores found ──────────────────────────────────────
        return JSONResponse({
            "error": f"No pre-computed scores found for {symbol} ({promise_year}→{delivery_year}). "
                     f"Run batch_promise_score.py to compute scores.",
        }, status_code=404)

        # ── LLM pipeline (disabled — use batch_promise_score.py instead) ──────
        # # ── step 1: extract promises from promise_year ────────────────────────
        # all_chunks = _chunks_for_year(symbol, promise_year, conn)
        # fwd        = _fwd_chunks(all_chunks)
        # promises   = _extract_promises(symbol, fwd, promise_year)
        #
        # if not promises:
        #     return {
        #         "symbol": symbol, "promise_year": promise_year,
        #         "delivery_year": delivery_year,
        #         "message": "No concrete promises/targets found in documents.",
        #         "score": None, "breakdown": [],
        #     }
        #
        # # deduplicate by metric key, cap at MAX_PROMISES
        # seen: set[str] = set()
        # unique: list[dict] = []
        # for p in promises:
        #     key = p.get("metric", "").lower().strip()
        #     if key and key not in seen:
        #         seen.add(key)
        #         unique.append(p)
        # promises = unique[:MAX_PROMISES]
        #
        # # ── step 2: batch-embed all promise search texts ──────────────────────
        # search_texts = [
        #     f"{symbol} {p.get('metric', '')} {p.get('target_value', '')} result actual"
        #     for p in promises
        # ]
        # loop = asyncio.get_event_loop()
        # try:
        #     embeddings: list[list[float]] = await loop.run_in_executor(
        #         None, partial(_batch_embed, search_texts)
        #     )
        # except Exception as exc:
        #     log.warning("Batch embed failed: %s", exc)
        #     embeddings = [[] for _ in promises]
        #
        # # ── step 3: retrieve actual chunks + score each promise in parallel ───
        # def _score_one(idx: int) -> dict:
        #     promise = promises[idx]
        #     emb     = embeddings[idx]
        #     actual_chunks = _sim_search(symbol, emb, delivery_year, conn) if emb else []
        #     return _score_promise(symbol, promise, actual_chunks, promise_year, delivery_year)
        #
        # futures = [loop.run_in_executor(None, _score_one, i) for i in range(len(promises))]
        # breakdown: list[dict] = list(await asyncio.gather(*futures))
        #
        # # ── step 4: aggregate ─────────────────────────────────────────────────
        # met        = sum(1 for p in breakdown if p.get("verdict") == "MET")
        # missed     = sum(1 for p in breakdown if p.get("verdict") == "MISSED")
        # unmeasured = sum(1 for p in breakdown if p.get("verdict") == "UNMEASURED")
        # total      = len(breakdown)
        # measurable = met + missed
        #
        # delivery_rate = round(met / measurable * 100, 1) if measurable else None
        # label = (
        #     "Excellent"          if delivery_rate is not None and delivery_rate >= 80 else
        #     "Good"               if delivery_rate is not None and delivery_rate >= 60 else
        #     "Below Expectations" if delivery_rate is not None else
        #     "Insufficient Data"
        # )
        #
        # _save_to_cache(symbol, promise_year, delivery_year, breakdown)
        #
        # return {
        #     "symbol": symbol,
        #     "promise_year": promise_year,
        #     "delivery_year": delivery_year,
        #     "cached": False,
        #     "data_coverage": {
        #         f"fy{promise_year}_docs":    by_year[promise_year]["docs"],
        #         f"fy{promise_year}_chunks":  by_year[promise_year]["chunks"],
        #         f"fy{delivery_year}_docs":   by_year[delivery_year]["docs"],
        #         f"fy{delivery_year}_chunks": by_year[delivery_year]["chunks"],
        #     },
        #     "summary": {
        #         "total_promises":   total,
        #         "met":              met,
        #         "missed":           missed,
        #         "unmeasured":       unmeasured,
        #         "measurable":       measurable,
        #         "delivery_rate_pct": delivery_rate,
        #         "label":            label,
        #     },
        #     "breakdown": breakdown,
        # }
=======
        # Deduplicate by metric key, cap at MAX_PROMISES
        seen: set[str] = set()
        unique: list[dict] = []
        for p in promises:
            key = p.get("metric", "").lower().strip()
            if key and key not in seen:
                seen.add(key)
                unique.append(p)
        promises = unique[:MAX_PROMISES]

        # Step 2: batch-embed all promise search texts
        search_texts = [
            f"{symbol} {p.get('metric', '')} {p.get('target_value', '')} result actual"
            for p in promises
        ]
        loop = asyncio.get_event_loop()
        try:
            embeddings: list[list[float]] = await loop.run_in_executor(
                None, partial(_batch_embed, search_texts)
            )
        except Exception as exc:
            log.warning("Batch embed failed: %s", exc)
            embeddings = [[] for _ in promises]

        # Step 3: retrieve actual chunks + score each promise in parallel
        def _score_one(idx: int) -> dict:
            promise = promises[idx]
            emb     = embeddings[idx]
            actual_chunks = _sim_search(symbol, emb, delivery_year, conn) if emb else []
            return _score_promise(symbol, promise, actual_chunks, promise_year, delivery_year)

        futures = [loop.run_in_executor(None, _score_one, i) for i in range(len(promises))]
        breakdown: list[dict] = list(await asyncio.gather(*futures))

        # Step 4: aggregate
        met        = sum(1 for p in breakdown if p.get("verdict") == "MET")
        missed     = sum(1 for p in breakdown if p.get("verdict") == "MISSED")
        unmeasured = sum(1 for p in breakdown if p.get("verdict") == "UNMEASURED")
        total      = len(breakdown)
        measurable = met + missed

        delivery_rate = round(met / measurable * 100, 1) if measurable else None
        label = (
            "Excellent"          if delivery_rate is not None and delivery_rate >= 80 else
            "Good"               if delivery_rate is not None and delivery_rate >= 60 else
            "Below Expectations" if delivery_rate is not None else
            "Insufficient Data"
        )

        _save_to_cache(symbol, promise_year, delivery_year, breakdown)

        return {
            "symbol": symbol,
            "promise_year": promise_year,
            "delivery_year": delivery_year,
            "cached": False,
            "data_coverage": {
                f"fy{promise_year}_docs":    by_year.get(promise_year, {}).get("docs", 0),
                f"fy{promise_year}_chunks":  by_year.get(promise_year, {}).get("chunks", 0),
                f"fy{delivery_year}_docs":   by_year.get(delivery_year, {}).get("docs", 0),
                f"fy{delivery_year}_chunks": by_year.get(delivery_year, {}).get("chunks", 0),
            },
            "summary": {
                "total_promises":    total,
                "met":               met,
                "missed":            missed,
                "unmeasured":        unmeasured,
                "measurable":        measurable,
                "delivery_rate_pct": delivery_rate,
                "label":             label,
            },
            "breakdown": breakdown,
        }
>>>>>>> main

    except Exception as exc:
        log.exception("Promise score error for %s: %s", symbol, exc)
        return JSONResponse({"error": str(exc)}, status_code=500)
    finally:
        conn.close()
