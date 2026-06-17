"""
doc_chat_route.py
=================
POST /api/doc-chat              — RAG Q&A over era_docs.duckdb
GET  /api/doc-chat/status       — Check if a symbol has indexed docs
GET  /api/doc-chat/documents    — List all indexed docs for a symbol
POST /api/doc-chat/upload       — Upload + index a PDF, audio, or video file

Upload pipeline for audio/video:
  OpenAI Whisper → transcript text → same chunk/embed/store as PDF

Anti-hallucination: every factual sentence MUST cite [Source N].
If information is absent from the indexed docs, Claude says so.
"""

import hashlib
import io
import os
import re
import tempfile
import time
import logging
from pathlib import Path
from typing import Optional

import duckdb
import anthropic
import tiktoken
from dotenv import load_dotenv
from fastapi import APIRouter, File, Form, UploadFile, HTTPException, Depends
from fastapi.responses import JSONResponse
from user_auth_route import require_admin
from pydantic import BaseModel
from openai import OpenAI

try:
    import pypdf
    _PYPDF_OK = True
except ImportError:
    _PYPDF_OK = False

router = APIRouter()
log    = logging.getLogger("doc_chat")

# ── Paths ─────────────────────────────────────────────────────────────────────
_SERVER_DIR = Path(__file__).parent
_AGENT_DIR  = _SERVER_DIR.parent
# DB_PATH = the corpus we READ (shared era_docs.duckdb, both envs); DB_PATH_WRITE =
# the corpus we WRITE (admin upload/ingest): prod → shared, dev → isolated test DB.
# Routed through the single resolver so we don't depend on the checkout symlink.
try:
    import sys as _sys
    _sys.path.insert(0, str(_AGENT_DIR))
    import db_config as _dbc
    DB_PATH       = Path(_dbc.resolve_docs_db())                 # read → shared
    DB_PATH_WRITE = Path(_dbc.resolve_docs_db(for_write=True))   # write → role-aware
except Exception:
    DB_PATH = DB_PATH_WRITE = _AGENT_DIR / "era_docs.duckdb"     # fallback: checkout symlink

# ── Load .env — search era-server/, era-agentic/, ERA/ ────────────────────────
# Load ALL .env files found (closest first, override=False so the nearest wins).
# This is required because OPENAI_API_KEY lives in ERA/.env while other keys
# live in era-server/.env — we need both.
for _env in [_SERVER_DIR/".env", _AGENT_DIR/".env", _AGENT_DIR.parent/".env"]:
    if _env.exists():
        load_dotenv(_env, override=False)  # do NOT break — load all levels


# ── Model config ──────────────────────────────────────────────────────────────
EMBED_MODEL        = "text-embedding-3-small"
EMBED_DIM          = 512
EMBED_PRICE        = 0.02  / 1_000_000   # $ per token

HAIKU_MODEL        = "claude-haiku-4-5-20251001"
HAIKU_INPUT_PRICE  = 0.80  / 1_000_000
HAIKU_OUTPUT_PRICE = 4.00  / 1_000_000
TOP_K              = 6     # chunks retrieved per query
MAX_TOKENS_OUT     = 800   # Claude output cap
CHUNK_SIZE         = 800   # tokens per chunk
CHUNK_OVERLAP      = 80    # token overlap between chunks
EMBED_BATCH        = 100   # embeddings per API call

AUDIO_EXTENSIONS   = {".mp3", ".mp4", ".mpeg", ".mpga", ".m4a", ".wav", ".webm", ".ogg"}
PDF_EXTENSIONS     = {".pdf"}
WHISPER_MODEL      = "whisper-1"
WHISPER_PRICE      = 0.006 / 60  # $ per second (≈$0.006/min)

# yt-dlp is used for non-YouTube URL ingestion (Loom, Twitter/X, earnings webcasts, etc.)
# For YouTube, we use youtube-transcript-api (no auth, no bot detection).
# Install with: pip install yt-dlp youtube-transcript-api
try:
    import yt_dlp  # type: ignore
    _YTDLP_OK = True
except ImportError:
    _YTDLP_OK = False

try:
    from youtube_transcript_api import YouTubeTranscriptApi  # type: ignore
    try:
        from youtube_transcript_api import NoTranscriptFound, TranscriptsDisabled  # type: ignore
    except ImportError:
        # v0.6.0+ moved exceptions
        from youtube_transcript_api._errors import NoTranscriptFound, TranscriptsDisabled  # type: ignore
    _YT_TRANSCRIPT_OK = True
except ImportError:
    _YT_TRANSCRIPT_OK = False

import re as _re

def _extract_yt_video_id(url: str) -> str | None:
    """Return YouTube video ID from any YouTube URL, or None if not a YouTube URL."""
    patterns = [
        r"(?:youtube\.com/watch\?.*v=|youtu\.be/)([A-Za-z0-9_-]{11})",
        r"youtube\.com/embed/([A-Za-z0-9_-]{11})",
        r"youtube\.com/shorts/([A-Za-z0-9_-]{11})",
    ]
    for pat in patterns:
        m = _re.search(pat, url)
        if m:
            return m.group(1)
    return None

def _fetch_yt_transcript(video_id: str) -> tuple[str, str]:
    """
    Fetch YouTube transcript via Supadata API (handles AWS IP blocks transparently).
    Falls back to a clear error if SUPADATA_API_KEY is not set.
    Returns (transcript_text, video_title).
    """
    import requests as _requests

    # Get video title via YouTube oEmbed (no auth required, works from AWS)
    title = video_id
    try:
        r = _requests.get(
            "https://www.youtube.com/oembed",
            params={"url": f"https://www.youtube.com/watch?v={video_id}", "format": "json"},
            timeout=5,
        )
        title = r.json().get("title", video_id)
    except Exception:
        pass

    api_key = os.getenv("SUPADATA_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError(
            "SUPADATA_API_KEY not set. Get a free key at supadata.ai and add it to your .env file."
        )

    import requests as _requests
    resp = _requests.get(
        "https://api.supadata.ai/v1/youtube/transcript",
        params={"videoId": video_id},
        headers={"x-api-key": api_key},
        timeout=30,
    )
    if resp.status_code == 403:
        raise RuntimeError(f"Supadata API key rejected (403). Key in use: {api_key[:8]}...")
    resp.raise_for_status()
    data = resp.json()

    # Supadata returns {"content": [...], "lang": "en", ...}
    content = data.get("content", [])
    if isinstance(content, list):
        text = " ".join(s.get("text", "") for s in content).strip()
    else:
        text = str(content).strip()

    if not text:
        raise RuntimeError("Supadata returned an empty transcript for this video.")

    return text, title

# ── System prompt — zero hallucination ───────────────────────────────────────
SYSTEM_PROMPT = """You are a financial document analyst for Indian-listed companies.

STRICT GROUNDING RULES — follow without exception:
1. Answer ONLY using information from the <sources> provided below.
2. Every factual claim MUST include an inline citation like [Source 1] or [Source 2].
3. If the question cannot be answered from the provided sources, respond ONLY with:
   "This information is not available in the indexed documents for {symbol}."
4. Do NOT use general knowledge, training data, or assumptions about the company.
5. Do NOT infer or extrapolate beyond what is explicitly stated in the sources.

RESPONSE FORMAT — mandatory:
- Maximum 2 sentences. 3 only if genuinely unavoidable.
- No headers, no bullet points, no lists. Plain prose only.
- Cite every fact inline: [Source N].
- Be direct. Lead with the answer, not context."""


# ── DB helpers ────────────────────────────────────────────────────────────────

def _get_db() -> Optional[duckdb.DuckDBPyConnection]:
    if not DB_PATH.exists():
        log.warning(f"era_docs.duckdb not found at {DB_PATH}")
        return None
    return duckdb.connect(str(DB_PATH), read_only=True)


def _ensure_query_log():
    """Create query_log table if it doesn't exist."""
    if not DB_PATH_WRITE.exists():
        return
    conn = duckdb.connect(str(DB_PATH_WRITE))
    conn.execute("""
        CREATE TABLE IF NOT EXISTS query_log (
            id            INTEGER PRIMARY KEY,
            queried_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            symbol        VARCHAR NOT NULL,
            question      VARCHAR NOT NULL,
            answer        VARCHAR,
            embed_tokens  INTEGER DEFAULT 0,
            input_tokens  INTEGER DEFAULT 0,
            output_tokens INTEGER DEFAULT 0,
            total_tokens  INTEGER DEFAULT 0,
            embed_cost    DOUBLE  DEFAULT 0,
            haiku_cost    DOUBLE  DEFAULT 0,
            total_cost    DOUBLE  DEFAULT 0,
            latency_ms    INTEGER DEFAULT 0,
            model         VARCHAR
        )
    """)
    # DuckDB doesn't auto-increment easily; use a sequence
    try:
        conn.execute("CREATE SEQUENCE IF NOT EXISTS query_log_seq START 1")
    except Exception:
        pass
    conn.close()


def _log_query(
    symbol: str,
    question: str,
    answer: str,
    embed_tokens: int,
    input_tokens: int,
    output_tokens: int,
    total_tokens: int,
    embed_cost: float,
    haiku_cost: float,
    total_cost: float,
    latency_ms: int,
    model: str,
):
    """Persist a completed query to query_log."""
    try:
        conn = duckdb.connect(str(DB_PATH_WRITE))
        conn.execute("""
            INSERT INTO query_log
                (id, symbol, question, answer,
                 embed_tokens, input_tokens, output_tokens, total_tokens,
                 embed_cost, haiku_cost, total_cost, latency_ms, model)
            VALUES (nextval('query_log_seq'), ?, ?, ?,
                    ?, ?, ?, ?,
                    ?, ?, ?, ?, ?)
        """, [
            symbol, question, answer,
            embed_tokens, input_tokens, output_tokens, total_tokens,
            embed_cost, haiku_cost, total_cost, latency_ms, model,
        ])
        conn.close()
    except Exception as e:
        log.warning(f"query_log insert failed (non-fatal): {e}")


# Ensure the table exists at import time
_ensure_query_log()


def _symbol_has_docs(symbol: str) -> dict:
    conn = _get_db()
    if not conn:
        return {"has_docs": False, "doc_count": 0, "chunk_count": 0}
    try:
        row = conn.execute("""
            SELECT
                COUNT(DISTINCT doc_id) AS doc_count,
                SUM(chunks)            AS chunk_count
            FROM doc_registry
            WHERE symbol = ? AND status = 'ingested'
        """, [symbol.upper()]).fetchone()
        doc_count   = row[0] or 0
        chunk_count = int(row[1] or 0)
        return {
            "has_docs":    doc_count > 0,
            "doc_count":   doc_count,
            "chunk_count": chunk_count,
        }
    finally:
        conn.close()


_PAGE_RE = re.compile(r'\bpage\s+(\d+)\b', re.IGNORECASE)


def _parse_page(text: str) -> Optional[int]:
    """
    Try to extract a page number from chunk text.
    Looks for patterns like "Page 340", "page 12", etc.
    Returns the first match found, or None.
    """
    m = _PAGE_RE.search(text)
    if m:
        return int(m.group(1))
    return None


USER_DOC_TYPES = {"user_upload", "concall_upload"}   # doc_types set on user-provided content

# Slots reserved for each pool when both exist
USER_POOL_SLOTS  = 3
AUTO_POOL_SLOTS  = 3


def _run_search(
    conn,
    symbol: str,
    embedding: list[float],
    limit: int,
    user_only: bool,
) -> list[dict]:
    """
    Run cosine similarity search for one pool.
    user_only=True  → only doc_ids that start with '{symbol}_upload_'
    user_only=False → only doc_ids that do NOT start with '{symbol}_upload_'
    """
    prefix = f"{symbol}_upload_"
    if user_only:
        id_filter = "AND dr.doc_id LIKE ?"
        params = [embedding, symbol, f"{prefix}%", limit]
    else:
        id_filter = "AND dr.doc_id NOT LIKE ?"
        params = [embedding, symbol, f"{prefix}%", limit]

    rows = conn.execute(f"""
        SELECT
            dc.chunk_id,
            dc.doc_type,
            dc.chunk_idx,
            dc.text,
            dc.tokens,
            dr.label,
            dr.fiscal_year,
            dr.doc_date,
            dr.url,
            array_cosine_similarity(
                dc.embedding::FLOAT[512],
                ?::FLOAT[512]
            ) AS score
        FROM doc_chunks dc
        JOIN doc_registry dr ON dc.doc_id = dr.doc_id
        WHERE dc.symbol = ?
          AND dr.status  = 'ingested'
          {id_filter}
        ORDER BY score DESC
        LIMIT ?
    """, params).fetchall()

    pool = "user" if user_only else "auto"
    return [
        {
            "chunk_id":    r[0],
            "doc_type":    r[1],
            "chunk_idx":   r[2],
            "text":        r[3],
            "tokens":      r[4],
            "label":       r[5],
            "fiscal_year": r[6],
            "doc_date":    r[7],
            "url":         r[8],
            "score":       round(float(r[9]), 4),
            "page":        _parse_page(r[3]),
            "pool":        pool,
        }
        for r in rows
    ]


def _similarity_search(symbol: str, embedding: list[float], top_k: int) -> list[dict]:
    """
    Two-pool retrieval:
      Pool A — user-provided docs (uploads + URL ingests): always searched first,
               up to USER_POOL_SLOTS slots guaranteed if content exists.
      Pool B — auto-indexed docs (annual reports, concalls from NSE):
               fills remaining slots.

    This guarantees user content always appears in context regardless of whether
    the question semantically mentions 'the video' or 'the document'.
    """
    conn = _get_db()
    if not conn:
        return []
    try:
        symbol_upper = symbol.upper()

        # Check whether any user-uploaded docs exist for this symbol
        has_user = conn.execute(
            "SELECT 1 FROM doc_registry WHERE symbol=? AND doc_id LIKE ? AND status='ingested' LIMIT 1",
            [symbol_upper, f"{symbol_upper}_upload_%"]
        ).fetchone() is not None

        if has_user:
            user_chunks = _run_search(conn, symbol_upper, embedding, USER_POOL_SLOTS, user_only=True)
            auto_slots  = max(top_k - len(user_chunks), AUTO_POOL_SLOTS)
            auto_chunks = _run_search(conn, symbol_upper, embedding, auto_slots, user_only=False)
            # User docs first so Claude sees them prominently
            return user_chunks + auto_chunks
        else:
            return _run_search(conn, symbol_upper, embedding, top_k, user_only=False)
    finally:
        conn.close()


# ── Embed ─────────────────────────────────────────────────────────────────────

def _get_openai() -> OpenAI:
    key = os.environ.get("OPENAI_API_KEY") or None  # None → library reads env var
    return OpenAI(api_key=key, timeout=30.0, max_retries=1)


def _get_openai_audio() -> OpenAI:
    """OpenAI client with extended timeout for Whisper transcription (up to 5 min)."""
    key = os.environ.get("OPENAI_API_KEY") or None
    return OpenAI(api_key=key, timeout=300.0, max_retries=2)


def _get_anthropic() -> anthropic.Anthropic:
    key = os.environ.get("ANTHROPIC_API_KEY") or None
    return anthropic.Anthropic(api_key=key, timeout=60.0)


def _embed_question(question: str) -> tuple[list[float], int]:
    client = _get_openai()
    resp   = client.embeddings.create(
        model      = EMBED_MODEL,
        input      = [question],
        dimensions = EMBED_DIM,
    )
    return resp.data[0].embedding, resp.usage.total_tokens


# ── Build context block ───────────────────────────────────────────────────────

def _build_context(chunks: list[dict], symbol: str) -> str:
    """
    Build the <sources> block for Claude.
    User-provided sources (pool='user') are listed first under a
    USER-PROVIDED header so Claude knows to prioritise them when
    the question is about uploaded content.
    Also includes an AVAILABLE DOCUMENTS section listing all ingested docs for the symbol.
    """
    lines = ["<sources>"]

    # ── List all available ingested documents for this symbol ──────────────────
    try:
        conn = _get_db()
        if conn:
            all_docs = conn.execute("""
                SELECT DISTINCT
                    dr.doc_id,
                    dr.label,
                    dr.doc_type,
                    dr.doc_date,
                    dr.fiscal_year
                FROM doc_registry dr
                WHERE dr.symbol = ? AND dr.status = 'ingested'
                ORDER BY dr.doc_date DESC
            """, [symbol.upper()]).fetchall()
            
            if all_docs:
                lines.append("<!-- AVAILABLE DOCUMENTS FOR THIS STOCK -->")
                lines.append("[REFERENCE] The following documents have been ingested for " + symbol + ":")
                for doc_id, label, doc_type, doc_date, fiscal_year in all_docs:
                    if doc_type == "audio":
                        doc_type_str = "📹 VIDEO"
                    elif doc_type == "pdf":
                        doc_type_str = "📄 DOCUMENT"
                    else:
                        doc_type_str = doc_type.upper()
                    
                    date_str = f"({doc_date})" if doc_date else f"(FY{fiscal_year})" if fiscal_year else ""
                    lines.append(f"  • {doc_type_str}: {label} {date_str}")
                lines.append("")
            conn.close()
    except Exception as e:
        pass  # Non-fatal: if listing fails, just proceed without the available docs section

    user_chunks = [c for c in chunks if c.get("pool") == "user"]
    auto_chunks = [c for c in chunks if c.get("pool") != "user"]

    source_idx = 1

    if user_chunks:
        lines.append("<!-- USER-PROVIDED SOURCES (uploads / ingested URLs) -->")
        for c in user_chunks:
            meta = f"[Source {source_idx}] [USER-PROVIDED] {c['label'] or c['doc_type']}"
            meta += f"  |  similarity: {c['score']:.2%}"
            lines.append(meta)
            lines.append(c["text"].strip())
            lines.append("")
            source_idx += 1

    if auto_chunks:
        if user_chunks:
            lines.append("<!-- AUTO-INDEXED SOURCES (annual reports / NSE filings) -->")
        for c in auto_chunks:
            meta = f"[Source {source_idx}] "
            if c["doc_type"] == "annual_report":
                meta += f"Annual Report FY{c['fiscal_year']}"
            elif c["doc_type"] == "concall":
                meta += f"Concall / Analyst Meet  ({c['doc_date']})"
            elif c["doc_type"] == "corp_ann":
                meta += f"Corporate Announcement  ({c['doc_date']})"
            else:
                meta += c["label"] or c["doc_type"]
            meta += f"  |  similarity: {c['score']:.2%}"
            lines.append(meta)
            lines.append(c["text"].strip())
            lines.append("")
            source_idx += 1

    lines.append("</sources>")
    return "\n".join(lines)


# ── Answer via Claude Haiku ───────────────────────────────────────────────────

def _generate_answer(
    question: str, context: str, symbol: str
) -> tuple[str, int, int]:
    """Returns (answer_text, input_tokens, output_tokens)."""
    client  = _get_anthropic()
    system  = SYSTEM_PROMPT.replace("{symbol}", symbol)
    user_msg = (
        f"{context}\n\n"
        f"Question: {question}\n\n"
        "Answer (cite every claim with [Source N]):"
    )
    resp = client.messages.create(
        model      = HAIKU_MODEL,
        max_tokens = MAX_TOKENS_OUT,
        system     = system,
        messages   = [{"role": "user", "content": user_msg}],
    )
    answer   = resp.content[0].text.strip()
    in_tok   = resp.usage.input_tokens
    out_tok  = resp.usage.output_tokens
    return answer, in_tok, out_tok


# ── API models ────────────────────────────────────────────────────────────────

class DocChatRequest(BaseModel):
    symbol:   str
    question: str
    top_k:    int = TOP_K


# ── Routes ────────────────────────────────────────────────────────────────────

@router.get("/api/doc-chat/status")
def doc_chat_status(symbol: str):
    """Check whether a symbol has been ingested into era_docs.duckdb."""
    symbol = symbol.strip().upper()
    info   = _symbol_has_docs(symbol)
    return {
        "symbol":      symbol,
        "has_docs":    info["has_docs"],
        "doc_count":   info["doc_count"],
        "chunk_count": info["chunk_count"],
        "db_exists":   DB_PATH.exists(),
    }


@router.post("/api/doc-chat")
def doc_chat(req: DocChatRequest):
    """
    RAG Q&A over era_docs.duckdb.
    Strictly grounded — every claim must cite a source chunk.
    Sync handler so FastAPI runs it in a threadpool (keeps event loop free).
    """
    t0     = time.time()
    symbol = req.symbol.strip().upper()
    q      = req.question.strip()

    if not q:
        return JSONResponse({"error": "question is required"}, status_code=400)

    # 1. Check docs exist
    info = _symbol_has_docs(symbol)
    if not info["has_docs"]:
        return {
            "symbol":      symbol,
            "question":    q,
            "answer":      f"No documents have been indexed for {symbol} yet. Please run: python3 ingest_company.py {symbol}",
            "sources":     [],
            "has_docs":    False,
            "tokens_used": 0,
            "cost_usd":    0.0,
            "latency_ms":  int((time.time() - t0) * 1000),
        }

    # 2. Embed question
    try:
        q_emb, embed_tok = _embed_question(q)
        embed_cost = embed_tok * EMBED_PRICE
    except Exception as e:
        log.error(f"Embedding failed: {e}")
        return JSONResponse({"error": f"Embedding error: {e}"}, status_code=500)

    # 3. Retrieve top-K chunks
    chunks = _similarity_search(symbol, q_emb, req.top_k)
    if not chunks:
        return {
            "symbol":      symbol,
            "question":    q,
            "answer":      f"No relevant passages found for this question in the indexed documents for {symbol}.",
            "sources":     [],
            "has_docs":    True,
            "tokens_used": embed_tok,
            "cost_usd":    round(embed_cost, 6),
            "latency_ms":  int((time.time() - t0) * 1000),
        }

    log.info(f"[{symbol}] Retrieved {len(chunks)} chunks "
             f"(top score: {chunks[0]['score']:.3f})")

    # 4. Build context and call Haiku
    context = _build_context(chunks, symbol)
    try:
        answer, in_tok, out_tok = _generate_answer(q, context, symbol)
    except Exception as e:
        log.error(f"Haiku call failed: {e}")
        return JSONResponse({"error": f"LLM error: {e}"}, status_code=500)

    # 5. Cost accounting
    haiku_cost   = in_tok * HAIKU_INPUT_PRICE + out_tok * HAIKU_OUTPUT_PRICE
    total_cost   = embed_cost + haiku_cost
    total_tokens = embed_tok + in_tok + out_tok
    latency_ms   = int((time.time() - t0) * 1000)

    log.info(
        f"[{symbol}] answered in {latency_ms}ms | "
        f"tokens: embed={embed_tok} in={in_tok} out={out_tok} | "
        f"cost: ${total_cost:.5f}"
    )

    # 5b. Persist to query_log (non-blocking, errors are swallowed)
    _log_query(
        symbol=symbol,
        question=q,
        answer=answer,
        embed_tokens=embed_tok,
        input_tokens=in_tok,
        output_tokens=out_tok,
        total_tokens=total_tokens,
        embed_cost=embed_cost,
        haiku_cost=haiku_cost,
        total_cost=total_cost,
        latency_ms=latency_ms,
        model=HAIKU_MODEL,
    )

    # 6. Build source list for frontend
    sources = [
        {
            "id":          i + 1,
            "doc_type":    c["doc_type"],
            "label":       c["label"],
            "fiscal_year": c["fiscal_year"],
            "doc_date":    c["doc_date"],
            "chunk_idx":   c["chunk_idx"],
            "score":       c["score"],
            "excerpt":     c["text"].strip(),
            "url":         c.get("url"),    # NSE filing URL (None for user uploads)
            "page":        c.get("page"),   # parsed from chunk text ("Page N" patterns)
            "pool":        c.get("pool", "auto"),  # 'user' | 'auto'
        }
        for i, c in enumerate(chunks)
    ]

    return {
        "symbol":      symbol,
        "question":    q,
        "answer":      answer,
        "sources":     sources,
        "has_docs":    True,
        "tokens": {
            "embed":  embed_tok,
            "input":  in_tok,
            "output": out_tok,
            "total":  total_tokens,
        },
        "cost_usd":   round(total_cost, 6),
        "latency_ms": latency_ms,
        "model":      HAIKU_MODEL,
    }


# ══════════════════════════════════════════════════════════════════════════════
#  NEW: Documents list + file upload
# ══════════════════════════════════════════════════════════════════════════════

# ── Chunking helpers (mirrors ingest_company.py) ──────────────────────────────

def _chunk_text(text: str) -> list[str]:
    """Split text into CHUNK_SIZE-token chunks with CHUNK_OVERLAP overlap."""
    enc    = tiktoken.get_encoding("cl100k_base")
    tokens = enc.encode(text)
    chunks = []
    start  = 0
    while start < len(tokens):
        end = start + CHUNK_SIZE
        chunks.append(enc.decode(tokens[start:end]))
        start += CHUNK_SIZE - CHUNK_OVERLAP
    return chunks


def _embed_texts(texts: list[str], openai_client: OpenAI) -> tuple[list[list[float]], int]:
    """Batch-embed a list of text strings. Returns (embeddings, total_tokens)."""
    all_embs:   list[list[float]] = []
    total_tok = 0
    for i in range(0, len(texts), EMBED_BATCH):
        batch = texts[i : i + EMBED_BATCH]
        resp  = openai_client.embeddings.create(
            model=EMBED_MODEL, input=batch, dimensions=EMBED_DIM
        )
        all_embs.extend([d.embedding for d in resp.data])
        total_tok += resp.usage.total_tokens
    return all_embs, total_tok


def _store_uploaded_doc(
    symbol: str,
    doc_type: str,
    label: str,
    filename: str,
    text: str,
    pages: int,
) -> dict:
    """Chunk, embed, and upsert an uploaded document into era_docs.duckdb."""
    oai   = _get_openai()
    conn  = duckdb.connect(str(DB_PATH_WRITE))

    # Ensure tables exist (same DDL as ingest_company.py)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS doc_registry (
            doc_id      VARCHAR PRIMARY KEY,
            symbol      VARCHAR NOT NULL,
            doc_type    VARCHAR NOT NULL,
            fiscal_year INTEGER,
            doc_date    VARCHAR,
            label       VARCHAR,
            url         VARCHAR,
            filename    VARCHAR,
            pages       INTEGER DEFAULT 0,
            raw_tokens  INTEGER DEFAULT 0,
            chunks      INTEGER DEFAULT 0,
            status      VARCHAR DEFAULT 'ingested',
            error_msg   VARCHAR,
            ingested_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS doc_chunks (
            chunk_id    VARCHAR PRIMARY KEY,
            doc_id      VARCHAR NOT NULL,
            symbol      VARCHAR NOT NULL,
            doc_type    VARCHAR NOT NULL,
            chunk_idx   INTEGER NOT NULL,
            text        VARCHAR NOT NULL,
            tokens      INTEGER NOT NULL,
            embedding   FLOAT[512],
            ingested_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # Stable doc_id from symbol + filename
    h      = hashlib.md5(f"{symbol}|{filename}".encode()).hexdigest()[:10]
    doc_id = f"{symbol}_upload_{h}"

    # Delete any prior version of this doc
    conn.execute("DELETE FROM doc_chunks WHERE doc_id = ?",  [doc_id])
    conn.execute("DELETE FROM doc_registry WHERE doc_id = ?", [doc_id])

    text_chunks = _chunk_text(text)
    enc         = tiktoken.get_encoding("cl100k_base")
    raw_tokens  = len(enc.encode(text))

    embeddings, embed_tok = _embed_texts(text_chunks, oai)
    embed_cost = embed_tok * EMBED_PRICE

    # Insert registry row
    conn.execute("""
        INSERT INTO doc_registry
            (doc_id, symbol, doc_type, label, filename, pages, raw_tokens, chunks, status)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'ingested')
    """, [doc_id, symbol.upper(), doc_type, label, filename, pages, raw_tokens, len(text_chunks)])

    # Insert chunks
    for idx, (chunk_text, emb) in enumerate(zip(text_chunks, embeddings)):
        chunk_id = f"{doc_id}_c{idx}"
        tok_count = len(enc.encode(chunk_text))
        conn.execute("""
            INSERT INTO doc_chunks
                (chunk_id, doc_id, symbol, doc_type, chunk_idx, text, tokens, embedding)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, [chunk_id, doc_id, symbol.upper(), doc_type, idx,
              chunk_text, tok_count, emb])

    conn.close()

    return {
        "doc_id":      doc_id,
        "chunks":      len(text_chunks),
        "raw_tokens":  raw_tokens,
        "embed_tokens": embed_tok,
        "embed_cost":  round(embed_cost, 6),
    }


# ── GET /api/doc-chat/documents ───────────────────────────────────────────────

@router.get("/api/doc-chat/documents")
def list_documents(symbol: str):
    """Return all indexed docs for a symbol from era_docs.duckdb."""
    symbol = symbol.strip().upper()
    conn = _get_db()
    if not conn:
        return {"symbol": symbol, "documents": [], "db_exists": False}
    try:
        rows = conn.execute("""
            SELECT doc_id, doc_type, fiscal_year, doc_date, label,
                   filename, pages, raw_tokens, chunks, status, ingested_at
            FROM doc_registry
            WHERE symbol = ?
            ORDER BY
                CASE doc_type
                    WHEN 'annual_report' THEN 1
                    WHEN 'concall'       THEN 2
                    WHEN 'corp_ann'      THEN 3
                    ELSE 4
                END,
                COALESCE(fiscal_year, 0) DESC,
                COALESCE(doc_date, '') DESC
        """, [symbol]).fetchall()

        documents = [
            {
                "doc_id":      r[0],
                "doc_type":    r[1],
                "fiscal_year": r[2],
                "doc_date":    r[3],
                "label":       r[4],
                "filename":    r[5],
                "pages":       r[6],
                "raw_tokens":  r[7],
                "chunks":      r[8],
                "status":      r[9],
                "ingested_at": str(r[10]) if r[10] else None,
            }
            for r in rows
        ]
        return {
            "symbol":      symbol,
            "documents":   documents,
            "doc_count":   len(documents),
            "db_exists":   True,
        }
    finally:
        conn.close()


# ── POST /api/doc-chat/upload ─────────────────────────────────────────────────

@router.post("/api/doc-chat/upload")
async def upload_document(  # async is fine here — heavy work happens in _store_uploaded_doc
    symbol:   str        = Form(...),
    doc_type: str        = Form(default="user_upload"),
    label:    str        = Form(default=""),
    file:     UploadFile = File(...),
    _admin:   dict       = Depends(require_admin),   # admin-only feature
):
    """
    Upload a PDF, audio, or video file and index it into era_docs.duckdb.

    - PDF  → pypdf text extraction → chunk → embed
    - Audio/Video → OpenAI Whisper transcription → chunk → embed
    """
    symbol   = symbol.strip().upper()
    filename = file.filename or "upload"
    suffix   = Path(filename).suffix.lower()

    # Read file bytes
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="Empty file")

    text  = ""
    pages = 0

    # ── PDF ───────────────────────────────────────────────────────────────────
    if suffix in PDF_EXTENSIONS:
        if not _PYPDF_OK:
            raise HTTPException(status_code=500, detail="pypdf not installed on server")
        try:
            reader = pypdf.PdfReader(io.BytesIO(data))
            pages  = len(reader.pages)
            text   = "\n\n".join(
                p.extract_text() or "" for p in reader.pages
            ).strip()
        except Exception as e:
            raise HTTPException(status_code=422, detail=f"PDF extraction failed: {e}")

    # ── Audio / Video → Whisper ───────────────────────────────────────────────
    elif suffix in AUDIO_EXTENSIONS:
        oai = _get_openai_audio()
        # Write to temp file — Whisper API needs a named file with correct extension
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
            tmp.write(data)
            tmp_path = tmp.name
        try:
            with open(tmp_path, "rb") as f:
                result = oai.audio.transcriptions.create(
                    model=WHISPER_MODEL,
                    file=f,
                    response_format="text",
                )
            text  = str(result).strip()
            pages = 1   # transcripts don't have pages
        except Exception as e:
            raise HTTPException(status_code=422, detail=f"Whisper transcription failed: {e}")
        finally:
            Path(tmp_path).unlink(missing_ok=True)

    else:
        raise HTTPException(
            status_code=415,
            detail=f"Unsupported file type '{suffix}'. Accepted: PDF, MP3, MP4, M4A, WAV, WEBM, OGG"
        )

    if not text:
        raise HTTPException(status_code=422, detail="No text could be extracted from the file")

    # Auto-label if not provided
    effective_label = label.strip() or Path(filename).stem.replace("_", " ").replace("-", " ").title()

    try:
        result = _store_uploaded_doc(
            symbol=symbol,
            doc_type=doc_type,
            label=effective_label,
            filename=filename,
            text=text,
            pages=pages,
        )
    except Exception as e:
        log.error(f"[{symbol}] Upload store failed: {e}")
        raise HTTPException(status_code=500, detail=f"Indexing failed: {e}")

    log.info(
        f"[{symbol}] Uploaded '{filename}' → {result['chunks']} chunks, "
        f"${result['embed_cost']:.5f} embed cost"
    )

    return {
        "symbol":       symbol,
        "filename":     filename,
        "doc_type":     doc_type,
        "label":        effective_label,
        "pages":        pages,
        "chunks":       result["chunks"],
        "raw_tokens":   result["raw_tokens"],
        "embed_cost":   result["embed_cost"],
        "doc_id":       result["doc_id"],
    }


# ── POST /api/doc-chat/ingest-url ─────────────────────────────────────────────

class IngestUrlRequest(BaseModel):
    symbol:   str
    url:      str
    # Default to user_upload: a manually-pasted URL is user-provided content and
    # should not impersonate an official scraped concall. Real concalls are tagged
    # by the auto-scrape pipeline, not this manual endpoint.
    doc_type: str = "user_upload"
    label:    str = ""


@router.post("/api/doc-chat/ingest-url")
def ingest_url(req: IngestUrlRequest, _admin: dict = Depends(require_admin)):  # admin-only
    """
    Ingest a video/audio URL into era_docs.duckdb.

    YouTube URLs  → youtube-transcript-api (free, no auth, no bot detection)
    Other URLs    → yt-dlp download + OpenAI Whisper transcription
    """
    symbol  = req.symbol.strip().upper()
    url     = req.url.strip()

    if not url:
        return JSONResponse({"error": "url is required"}, status_code=400)

    transcript   = ""
    video_title  = url  # fallback label

    # ── Path A: YouTube — use Supadata transcript API (works from AWS) ────────
    yt_video_id = _extract_yt_video_id(url)
    if yt_video_id:
        try:
            transcript, video_title = _fetch_yt_transcript(yt_video_id)
        except RuntimeError as e:
            return JSONResponse({"error": str(e)}, status_code=422)
        except Exception as e:
            return JSONResponse({"error": f"YouTube transcript fetch failed: {e}"}, status_code=422)

        log.info(f"[{symbol}] Fetched YouTube transcript '{video_title}' ({len(transcript)} chars)")

    # ── Path B: Non-YouTube — yt-dlp + Whisper ────────────────────────────────
    else:
        if not _YTDLP_OK:
            return JSONResponse(
                {"error": "yt-dlp is not installed on the server. Run: pip install yt-dlp"},
                status_code=501,
            )

        tmpdir = tempfile.mkdtemp(prefix="era_url_")
        tmp_audio = os.path.join(tmpdir, "audio.m4a")

        try:
            ydl_opts = {
                "format":            "bestaudio/best",
                "outtmpl":           tmp_audio,
                "quiet":             True,
                "no_warnings":       True,
                "postprocessors": [{
                    "key":            "FFmpegExtractAudio",
                    "preferredcodec": "m4a",
                }],
            }
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=True)
                video_title = info.get("title") or info.get("id") or url

            actual_path = tmp_audio if os.path.exists(tmp_audio) else tmp_audio + ".m4a"
            if not os.path.exists(actual_path):
                candidates = [
                    os.path.join(tmpdir, f)
                    for f in os.listdir(tmpdir)
                    if os.path.isfile(os.path.join(tmpdir, f))
                ]
                if not candidates:
                    return JSONResponse(
                        {"error": "Download produced no output file. The URL may be private or unsupported."},
                        status_code=422,
                    )
                actual_path = candidates[0]

            file_size_mb = os.path.getsize(actual_path) / (1024 * 1024)
            log.info(f"[{symbol}] Downloaded '{video_title}' ({file_size_mb:.1f} MB) from {url}")

        except yt_dlp.utils.DownloadError as e:
            return JSONResponse({"error": f"Download failed: {e}"}, status_code=422)
        except Exception as e:
            return JSONResponse({"error": f"Download error: {e}"}, status_code=500)

        # Whisper transcription
        try:
            oai = _get_openai_audio()
            with open(actual_path, "rb") as f:
                result = oai.audio.transcriptions.create(
                    model=WHISPER_MODEL,
                    file=f,
                    response_format="text",
                )
            transcript = str(result).strip()
        except Exception as e:
            return JSONResponse({"error": f"Whisper transcription failed: {e}"}, status_code=500)
        finally:
            try:
                import shutil
                shutil.rmtree(tmpdir, ignore_errors=True)
            except Exception:
                pass

    if not transcript:
        return JSONResponse({"error": "No transcript content could be extracted."}, status_code=422)

    # ── Step 3: chunk / embed / store ─────────────────────────────────────────
    effective_label = req.label.strip() or video_title

    try:
        store_result = _store_uploaded_doc(
            symbol=symbol,
            doc_type=req.doc_type,
            label=effective_label,
            filename=video_title[:200],   # truncate very long titles
            text=transcript,
            pages=1,
        )
        # Backfill the source URL into doc_registry
        conn = duckdb.connect(str(DB_PATH_WRITE))
        conn.execute(
            "UPDATE doc_registry SET url = ? WHERE doc_id = ?",
            [url, store_result["doc_id"]],
        )
        conn.close()
    except Exception as e:
        log.error(f"[{symbol}] URL ingest store failed: {e}")
        return JSONResponse({"error": f"Indexing failed: {e}"}, status_code=500)

    log.info(
        f"[{symbol}] Ingested URL '{video_title}' → "
        f"{store_result['chunks']} chunks, ${store_result['embed_cost']:.5f} embed cost"
    )

    return {
        "symbol":      symbol,
        "url":         url,
        "title":       video_title,
        "label":       effective_label,
        "doc_type":    req.doc_type,
        "chunks":      store_result["chunks"],
        "raw_tokens":  store_result["raw_tokens"],
        "embed_cost":  store_result["embed_cost"],
        "doc_id":      store_result["doc_id"],
    }


# ── GET /api/doc-chat/cost-summary ────────────────────────────────────────────

@router.get("/api/doc-chat/cost-summary")
def cost_summary(symbol: Optional[str] = None):
    """
    Return cumulative query cost and usage stats from query_log.
    Pass ?symbol=TCS to filter by company, or omit for all-time totals.
    """
    conn = _get_db()
    if not conn:
        return {"error": "era_docs.duckdb not found", "db_exists": False}
    try:
        where = "WHERE symbol = ?" if symbol else ""
        params = [symbol.upper()] if symbol else []

        row = conn.execute(f"""
            SELECT
                COUNT(*)                       AS query_count,
                SUM(total_cost)                AS total_cost_usd,
                SUM(embed_cost)                AS embed_cost_usd,
                SUM(haiku_cost)                AS haiku_cost_usd,
                SUM(total_tokens)              AS total_tokens,
                AVG(latency_ms)                AS avg_latency_ms,
                MIN(queried_at)                AS first_query,
                MAX(queried_at)                AS last_query
            FROM query_log
            {where}
        """, params).fetchone()

        # Per-symbol breakdown
        per_symbol = conn.execute("""
            SELECT symbol,
                   COUNT(*)        AS queries,
                   SUM(total_cost) AS cost_usd
            FROM query_log
            GROUP BY symbol
            ORDER BY cost_usd DESC
        """).fetchall()

        # Last 10 queries
        recent = conn.execute("""
            SELECT queried_at, symbol, question, total_cost, latency_ms
            FROM query_log
            ORDER BY queried_at DESC
            LIMIT 10
        """).fetchall()

        return {
            "filter_symbol": symbol.upper() if symbol else None,
            "totals": {
                "query_count":    int(row[0] or 0),
                "total_cost_usd": round(float(row[1] or 0), 6),
                "embed_cost_usd": round(float(row[2] or 0), 6),
                "haiku_cost_usd": round(float(row[3] or 0), 6),
                "total_tokens":   int(row[4] or 0),
                "avg_latency_ms": round(float(row[5] or 0), 0),
                "first_query":    str(row[6]) if row[6] else None,
                "last_query":     str(row[7]) if row[7] else None,
            },
            "per_symbol": [
                {"symbol": r[0], "queries": r[1], "cost_usd": round(float(r[2] or 0), 6)}
                for r in per_symbol
            ],
            "recent_queries": [
                {
                    "queried_at": str(r[0]),
                    "symbol":     r[1],
                    "question":   r[2],
                    "cost_usd":   round(float(r[3] or 0), 6),
                    "latency_ms": r[4],
                }
                for r in recent
            ],
        }
    finally:
        conn.close()
