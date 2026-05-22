#!/usr/bin/env python3
"""
Ingest M&MFIN documents from NSE and display results.
Imports ingestion pipeline from ingest_company.py to fetch, download,
extract, chunk, embed, and store M&M annual reports, concalls, and corp announcements.
"""

import argparse
import hashlib
import json
import logging
import os
import re
import sys
import time
import zipfile
from datetime import datetime, timedelta
from urllib.parse import quote as url_quote
from pathlib import Path

import requests
import duckdb

# ── Dependency checks ─────────────────────────────────────────────────────────
missing = []
try:
    import tiktoken
    TOKENIZER = tiktoken.get_encoding("cl100k_base")
except ImportError:
    missing.append("tiktoken")
try:
    from pypdf import PdfReader
except ImportError:
    missing.append("pypdf")
try:
    from openai import OpenAI
except ImportError:
    missing.append("openai")

if missing:
    print(f"ERROR: Missing packages. Run:\n  pip install {' '.join(missing)}")
    sys.exit(1)

# ── Paths ─────────────────────────────────────────────────────────────────────
BASE_DIR = Path(__file__).parent
DOCS_DIR = BASE_DIR / "docs"
LOGS_DIR = BASE_DIR / "logs"
DB_PATH  = BASE_DIR / "era_docs.duckdb"

# ── NSE config ────────────────────────────────────────────────────────────────
NSE_BASE    = "https://www.nseindia.com"
NSE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept":          "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate, br",
    "Referer":         "https://www.nseindia.com/",
    "Connection":      "keep-alive",
}

# ── Embedding config ──────────────────────────────────────────────────────────
EMBED_MODEL   = "text-embedding-3-small"
EMBED_DIM     = 512
EMBED_PRICE   = 0.02 / 1_000_000   # $ per token
CHUNK_SIZE    = 800    # tokens per chunk
CHUNK_OVERLAP = 80     # token overlap between chunks
EMBED_BATCH   = 100    # chunks per OpenAI API call

CONCALL_KEYWORDS = [
    "concall", "con call", "conference call", "earnings call",
    "earnings conference", "transcript", "analysts call", "analyst call",
]
LOOKBACK_DAYS = 730   # 2 years
CONCALL_MAX   = 5
CORP_ANN_MAX  = 5

# ── Logging setup ─────────────────────────────────────────────────────────────
def setup_logging(symbol: str) -> logging.Logger:
    LOGS_DIR.mkdir(exist_ok=True)
    ts       = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_file = LOGS_DIR / f"ingest_{symbol}_{ts}.log"

    logger = logging.getLogger(f"ingest.{symbol}")
    logger.setLevel(logging.DEBUG)
    logger.handlers.clear()

    fh = logging.FileHandler(log_file, encoding="utf-8")
    fh.setLevel(logging.DEBUG)
    fh.setFormatter(logging.Formatter(
        "%(asctime)s  %(levelname)-8s  %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"
    ))

    ch = logging.StreamHandler(sys.stdout)
    ch.setLevel(logging.INFO)
    ch.setFormatter(logging.Formatter("%(message)s"))

    logger.addHandler(fh)
    logger.addHandler(ch)
    logger.info(f"{'='*60}")
    logger.info(f"  ERA document ingest  —  symbol: {symbol}")
    logger.info(f"  Log file: {log_file}")
    logger.info(f"{'='*60}")
    return logger

# ── NSE session ───────────────────────────────────────────────────────────────
def make_nse_session(log: logging.Logger) -> requests.Session:
    log.info("\n[NSE] Initialising session...")
    session = requests.Session()
    session.headers.update(NSE_HEADERS)
    try:
        r = session.get(NSE_BASE, timeout=15)
        log.debug(f"  Homepage: HTTP {r.status_code}")
        time.sleep(0.8)
        r2 = session.get(f"{NSE_BASE}/api/marketStatus", timeout=12)
        log.debug(f"  marketStatus: HTTP {r2.status_code}")
        time.sleep(0.4)
        log.info(f"  Session cookies: {list(session.cookies.keys())}")
    except Exception as e:
        log.warning(f"  Session init warning: {e}")
    return session

# ── URL helpers ───────────────────────────────────────────────────────────────
def _resolve_url(raw: str) -> str:
    raw = raw.strip()
    if raw.startswith("http"):
        return raw
    if raw.startswith("/"):
        return NSE_BASE + raw
    return NSE_BASE + "/" + raw

def _parse_nse_date(s: str) -> datetime:
    s = (s or "").strip()[:11].strip()
    for fmt in ("%d-%b-%Y", "%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return datetime.now()

# ── NSE URL discovery ─────────────────────────────────────────────────────────
def fetch_annual_report_urls(session: requests.Session, symbol: str,
                              log: logging.Logger) -> list[dict]:
    """Fetch annual report URLs for FY2024+."""
    url = f"{NSE_BASE}/api/annual-reports?index=equities&symbol={url_quote(symbol)}"
    log.info(f"\n[ANNUAL REPORTS] Fetching: {url}")
    docs = []
    try:
        r = session.get(url, timeout=15)
        log.debug(f"  HTTP {r.status_code}  ({len(r.content)} bytes)")
        if r.status_code != 200:
            log.warning(f"  Non-200 response: {r.status_code}")
            return docs
        data = r.json()
        items = data.get("data", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
        log.debug(f"  Total records returned: {len(items)}")

        for item in items:
            try:
                to_yr = int(item.get("toYr", 0))
            except (ValueError, TypeError):
                to_yr = 0
            if to_yr < 2024:
                continue

            pdf_url = None
            fn_val  = item.get("fileName", "").strip()
            if fn_val:
                pdf_url = _resolve_url(fn_val)
                log.debug(f"  FY{to_yr} fileName → {pdf_url}")

            if not pdf_url:
                log.warning(f"  FY{to_yr}: could not resolve PDF URL — skipping")
                continue

            docs.append({
                "doc_type":    "annual_report",
                "url":         pdf_url,
                "fiscal_year": to_yr,
                "doc_date":    None,
                "label":       f"Annual Report FY{to_yr}",
                "raw_meta":    json.dumps(item, default=str),
            })
            log.info(f"  ✓ Annual Report FY{to_yr}: {pdf_url}")

    except Exception as e:
        log.error(f"  Exception: {e}")
        log.debug("", exc_info=True)

    log.info(f"  → {len(docs)} annual report(s) found")
    return docs

def fetch_concall_urls(session: requests.Session, symbol: str,
                        log: logging.Logger) -> list[dict]:
    """Fetch top N concall PDFs from last 2 years."""
    url     = f"{NSE_BASE}/api/corporate-announcements?index=equities&symbol={url_quote(symbol)}"
    cutoff  = datetime.now() - timedelta(days=LOOKBACK_DAYS)
    log.info(f"\n[CONCALLS] Fetching top {CONCALL_MAX}: {url}")
    docs = []
    try:
        time.sleep(1.5)
        r = session.get(url, timeout=15)
        log.debug(f"  HTTP {r.status_code}  ({len(r.content)} bytes)")
        if r.status_code != 200:
            log.warning(f"  Non-200 response: {r.status_code}")
            return docs

        data = r.json()
        items = data.get("data", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
        log.debug(f"  Total records: {len(items)}")

        for item in items:
            if len(docs) >= CONCALL_MAX:
                break

            ann_text = (
                item.get("desc", "") + " " +
                item.get("attchmntText", "") + " " +
                item.get("subject", "") + " " +
                item.get("headline", "")
            ).lower()

            if not any(kw in ann_text for kw in CONCALL_KEYWORDS):
                continue

            att = item.get("attchmntFile", "")
            if not (isinstance(att, str) and att.strip()):
                continue
            if not (att.strip().lower().endswith(".pdf") or (".pdf" in att.lower() and "http" in att.lower())):
                continue

            url_str = _resolve_url(att.strip())
            ann_date = _parse_nse_date(item.get("exDt", ""))

            if ann_date < cutoff:
                log.debug(f"  Skipping concall from {ann_date.date()} (before cutoff)")
                continue

            label = item.get("headline", "Concall")[:80]
            docs.append({
                "doc_type":    "concall",
                "url":         url_str,
                "fiscal_year": ann_date.year,
                "doc_date":    ann_date.strftime("%Y-%m-%d"),
                "label":       label,
                "raw_meta":    json.dumps(item, default=str),
            })
            log.debug(f"  ✓ Concall [{ann_date.date()}]: {label[:60]}")

    except Exception as e:
        log.error(f"  Exception: {e}")
        log.debug("", exc_info=True)

    log.info(f"  → {len(docs)} concall(s) found")
    return docs

# ── Download ──────────────────────────────────────────────────────────────────
def _download_raw(session: requests.Session, url: str, dest: Path,
                   log: logging.Logger) -> bool:
    """Download URL to dest. Returns True on success."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        log.info(f"  [SKIP] Already on disk: {dest.name}")
        return True
    log.info(f"  [DOWN] {url}")
    log.info(f"         → {dest.name}")
    try:
        r = session.get(url, timeout=60, stream=True)
        log.debug(f"         HTTP {r.status_code}  Content-Type: {r.headers.get('content-type','?')}")
        if r.status_code != 200:
            log.warning(f"         Download failed: HTTP {r.status_code}")
            return False
        ct = r.headers.get("content-type", "")
        if "html" in ct.lower():
            log.warning(f"         Got HTML instead of file")
            return False
        with open(dest, "wb") as f:
            for chunk in r.iter_content(chunk_size=65536):
                f.write(chunk)
        size_kb = dest.stat().st_size / 1024
        log.info(f"         ✓ {size_kb:.1f} KB")
        return True
    except Exception as e:
        log.error(f"         Download exception: {e}")
        return False

def download_document(session: requests.Session, url: str, doc_id: str,
                       dest_dir: Path, log: logging.Logger) -> list[Path]:
    """Download PDF or ZIP and return list of PDF paths."""
    url_lower = url.lower().split("?")[0]

    if url_lower.endswith(".zip"):
        zip_dest = dest_dir / f"{doc_id}.zip"
        ok = _download_raw(session, url, zip_dest, log)
        if not ok:
            return []
        pdf_paths = []
        try:
            with zipfile.ZipFile(zip_dest, "r") as zf:
                members = [m for m in zf.namelist()
                           if m.lower().endswith(".pdf") and not m.startswith("__MACOSX")]
                log.info(f"  [ZIP] {len(members)} PDF(s) inside: {members}")
                for i, member in enumerate(members):
                    out_path = dest_dir / f"{doc_id}_p{i}.pdf"
                    if not out_path.exists():
                        with zf.open(member) as src, open(out_path, "wb") as dst:
                            dst.write(src.read())
                        log.debug(f"         Extracted: {out_path.name}")
                    pdf_paths.append(out_path)
        except zipfile.BadZipFile as e:
            log.error(f"  [ZIP] Bad zip file: {e}")
            return []
        return pdf_paths
    else:
        pdf_dest = dest_dir / f"{doc_id}.pdf"
        ok = _download_raw(session, url, pdf_dest, log)
        return [pdf_dest] if ok else []

# ── Text extraction ───────────────────────────────────────────────────────────
def extract_text(pdf_path: Path, log: logging.Logger) -> tuple[str, int]:
    """Extract text from PDF. Returns (text, page_count)."""
    log.debug(f"  [EXTRACT] {pdf_path.name}")
    try:
        reader = PdfReader(str(pdf_path))
        pages  = len(reader.pages)
        parts  = []
        for i, page in enumerate(reader.pages):
            try:
                t = page.extract_text() or ""
                parts.append(t)
            except Exception as pe:
                log.debug(f"    Page {i+1} extract error: {pe}")
                parts.append("")
        text = "\n".join(parts)
        text = re.sub(r"\n{3,}", "\n\n", text)
        text = re.sub(r"[ \t]{2,}", " ", text)
        text = text.strip()
        log.debug(f"    {pages} pages, {len(text):,} chars extracted")
        if len(text) < 100:
            log.warning(f"    Very little text extracted ({len(text)} chars)")
        return text, pages
    except Exception as e:
        log.error(f"    Extraction failed: {e}")
        return "", 0

def count_tokens(text: str) -> int:
    return len(TOKENIZER.encode(text, disallowed_special=()))

def chunk_text(text: str, doc_id: str, log: logging.Logger) -> list[dict]:
    """Split text into overlapping chunks."""
    if not text.strip():
        return []

    tokens     = TOKENIZER.encode(text, disallowed_special=())
    total_tok  = len(tokens)
    chunks     = []
    idx        = 0
    start      = 0

    while start < total_tok:
        end        = min(start + CHUNK_SIZE, total_tok)
        chunk_tok  = tokens[start:end]
        chunk_text = TOKENIZER.decode(chunk_tok)
        chunks.append({
            "chunk_idx": idx,
            "text":      chunk_text,
            "tokens":    len(chunk_tok),
        })
        idx  += 1
        start = end - CHUNK_OVERLAP
        if end == total_tok:
            break

    log.debug(f"    {total_tok:,} tokens → {len(chunks)} chunks")
    return chunks

# ── Embedding ─────────────────────────────────────────────────────────────────
def embed_chunks(chunks: list[dict], client: OpenAI,
                  log: logging.Logger) -> list[dict]:
    """Embed chunks in batches."""
    if not chunks:
        return chunks

    results   = []
    total_tok = 0
    n_batches = (len(chunks) + EMBED_BATCH - 1) // EMBED_BATCH

    for b in range(n_batches):
        batch     = chunks[b * EMBED_BATCH : (b + 1) * EMBED_BATCH]
        texts     = [c["text"] for c in batch]
        batch_tok = sum(c["tokens"] for c in batch)
        log.debug(f"    Batch {b+1}/{n_batches}: {len(batch)} chunks, {batch_tok:,} tokens")

        t0 = time.time()
        try:
            resp = client.embeddings.create(
                model      = EMBED_MODEL,
                input      = texts,
                dimensions = EMBED_DIM,
            )
            elapsed = time.time() - t0
            used_tok = resp.usage.total_tokens
            cost     = used_tok * EMBED_PRICE
            total_tok += used_tok
            log.debug(f"    → {used_tok:,} tokens used, ${cost:.5f}, {elapsed:.1f}s")

            for i, item in enumerate(resp.data):
                c = dict(batch[i])
                c["embedding"] = item.embedding
                results.append(c)

        except Exception as e:
            log.error(f"    Embedding batch {b+1} failed: {e}")
            for c in batch:
                c2 = dict(c)
                c2["embedding"] = [0.0] * EMBED_DIM
                results.append(c2)

    log.debug(f"    Total embedding tokens: {total_tok:,}  (${total_tok * EMBED_PRICE:.5f})")
    return results

# ── DuckDB storage ────────────────────────────────────────────────────────────
SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS doc_registry (
    doc_id       VARCHAR PRIMARY KEY,
    symbol       VARCHAR  NOT NULL,
    doc_type     VARCHAR  NOT NULL,
    fiscal_year  INTEGER,
    doc_date     VARCHAR,
    label        VARCHAR,
    url          VARCHAR,
    filename     VARCHAR,
    pages        INTEGER,
    raw_tokens   INTEGER,
    chunks       INTEGER,
    status       VARCHAR,
    error_msg    VARCHAR,
    ingested_at  TIMESTAMP
);

CREATE TABLE IF NOT EXISTS doc_chunks (
    chunk_id    VARCHAR PRIMARY KEY,
    doc_id      VARCHAR  NOT NULL,
    symbol      VARCHAR  NOT NULL,
    doc_type    VARCHAR  NOT NULL,
    chunk_idx   INTEGER  NOT NULL,
    text        VARCHAR  NOT NULL,
    tokens      INTEGER  NOT NULL,
    embedding   FLOAT[512],
    ingested_at TIMESTAMP
);
"""

def init_db(log: logging.Logger) -> duckdb.DuckDBPyConnection:
    log.info(f"\n[DB] Opening {DB_PATH}")
    conn = duckdb.connect(str(DB_PATH))
    conn.execute(SCHEMA_SQL)
    log.info("  Tables: doc_registry, doc_chunks — ready")
    return conn

def doc_already_ingested(conn, doc_id: str) -> bool:
    r = conn.execute(
        "SELECT status FROM doc_registry WHERE doc_id = ?", [doc_id]
    ).fetchone()
    return r is not None and r[0] == "ingested"

def store_document(conn, doc_id: str, symbol: str, doc_meta: dict,
                    pdf_path: Path, pages: int, raw_tokens: int,
                    chunks: list[dict], log: logging.Logger):
    """Upsert doc_registry and chunks into DB."""
    now = datetime.now()

    conn.execute("""
        INSERT OR REPLACE INTO doc_registry
            (doc_id, symbol, doc_type, fiscal_year, doc_date, label, url,
             filename, pages, raw_tokens, chunks, status, error_msg, ingested_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
    """, [
        doc_id, symbol, doc_meta["doc_type"], doc_meta.get("fiscal_year"),
        doc_meta.get("doc_date"), doc_meta.get("label"), doc_meta.get("url"),
        pdf_path.name, pages, raw_tokens, len(chunks), "ingested", None, now
    ])

    conn.execute("DELETE FROM doc_chunks WHERE doc_id = ?", [doc_id])

    rows = []
    for c in chunks:
        chunk_id = f"{doc_id}_{c['chunk_idx']:04d}"
        rows.append((
            chunk_id, doc_id, symbol, doc_meta["doc_type"],
            c["chunk_idx"], c["text"], c["tokens"],
            c.get("embedding"), now
        ))

    conn.executemany("""
        INSERT OR REPLACE INTO doc_chunks
            (chunk_id, doc_id, symbol, doc_type, chunk_idx, text, tokens, embedding, ingested_at)
        VALUES (?,?,?,?,?,?,?,?,?)
    """, rows)

    log.debug(f"  DB: wrote registry row + {len(chunks)} chunks for {doc_id}")

def mark_failed(conn, doc_id: str, symbol: str, doc_meta: dict,
                 pdf_path: Path, error: str, log: logging.Logger):
    conn.execute("""
        INSERT OR REPLACE INTO doc_registry
            (doc_id, symbol, doc_type, fiscal_year, doc_date, label, url,
             filename, pages, raw_tokens, chunks, status, error_msg, ingested_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
    """, [
        doc_id, symbol, doc_meta["doc_type"], doc_meta.get("fiscal_year"),
        doc_meta.get("doc_date"), doc_meta.get("label"), doc_meta.get("url"),
        pdf_path.name if pdf_path else None,
        0, 0, 0, "failed", error[:500], datetime.now()
    ])
    log.debug(f"  DB: marked {doc_id} as FAILED — {error[:80]}")

# ── Summary ────────────────────────────────────────────────────────────────────
def print_summary(symbol: str, results: list[dict], log: logging.Logger):
    log.info(f"\n{'='*60}")
    log.info(f"  INGESTION SUMMARY  —  {symbol}")
    log.info(f"{'='*60}")

    by_type = {}
    total_chunks = 0
    total_tokens = 0
    total_pages  = 0
    succeeded    = 0
    failed       = 0
    skipped      = 0

    for r in results:
        dt = r["doc_type"]
        by_type.setdefault(dt, {"docs": 0, "chunks": 0, "tokens": 0, "pages": 0, "failed": 0})
        if r["status"] == "ingested":
            by_type[dt]["docs"]   += 1
            by_type[dt]["chunks"] += r["chunks"]
            by_type[dt]["tokens"] += r["raw_tokens"]
            by_type[dt]["pages"]  += r["pages"]
            total_chunks += r["chunks"]
            total_tokens += r["raw_tokens"]
            total_pages  += r["pages"]
            succeeded    += 1
        elif r["status"] == "failed":
            by_type[dt]["failed"] += 1
            failed += 1
        else:
            skipped += 1

    log.info(f"\n  {'Doc type':<20}  {'Docs':>5}  {'Pages':>6}  {'Tokens':>8}  {'Chunks':>7}  {'Failed':>6}")
    log.info(f"  {'-'*20}  {'-'*5}  {'-'*6}  {'-'*8}  {'-'*7}  {'-'*6}")
    for dt, s in by_type.items():
        log.info(f"  {dt:<20}  {s['docs']:>5}  {s['pages']:>6}  {s['tokens']:>8,}  {s['chunks']:>7}  {s['failed']:>6}")
    log.info(f"  {'─'*20}  {'─'*5}  {'─'*6}  {'─'*8}  {'─'*7}  {'─'*6}")
    log.info(f"  {'TOTAL':<20}  {succeeded:>5}  {total_pages:>6}  {total_tokens:>8,}  {total_chunks:>7}")

    embed_cost = total_tokens * EMBED_PRICE
    log.info(f"\n  Embedding tokens:  ~{total_tokens:,}")
    log.info(f"  Embedding cost:    ~${embed_cost:.4f}")
    log.info(f"\n  Docs ingested:     {succeeded}")
    log.info(f"  Docs failed:       {failed}")
    log.info(f"  Docs skipped:      {skipped}")
    log.info(f"{'='*60}\n")

# ── Main ──────────────────────────────────────────────────────────────────────
def make_doc_id(symbol: str, doc_type: str, url: str) -> str:
    h = hashlib.md5(f"{symbol}|{doc_type}|{url}".encode()).hexdigest()[:10]
    return f"{symbol}_{doc_type}_{h}"

def get_openai_client(log: logging.Logger) -> OpenAI:
    key = os.environ.get("OPENAI_API_KEY", "")
    if not key:
        env_file = BASE_DIR.parent / ".env"
        if env_file.exists():
            for line in env_file.read_text().splitlines():
                if line.startswith("OPENAI_API_KEY="):
                    key = line.split("=", 1)[1].strip().strip('"').strip("'")
                    break
    if not key:
        log.error("OPENAI_API_KEY not set. Export it or add to parent/.env")
        sys.exit(1)
    log.info(f"  OpenAI key: ...{key[-6:]}")
    return OpenAI(api_key=key)

def show_errors():
    """Ingest M&MFIN documents from NSE."""
    symbol = "M&MFIN"
    log = setup_logging(symbol)
    client = get_openai_client(log)
    conn = init_db(log)

    # Session + discovery
    session = make_nse_session(log)
    time.sleep(0.5)

    log.info(f"\n{'─'*60}")
    log.info(f"  Discovering documents for {symbol}...")
    log.info(f"{'─'*60}")

    all_docs = []
    all_docs += fetch_annual_report_urls(session, symbol, log)
    time.sleep(0.5)
    all_docs += fetch_concall_urls(session, symbol, log)

    log.info(f"\n  Total documents discovered: {len(all_docs)}")
    log.info(f"  Breakdown:")
    for dt in ["annual_report", "concall", "corp_ann"]:
        n = sum(1 for d in all_docs if d["doc_type"] == dt)
        if n:
            log.info(f"    {dt:<20}: {n}")

    if not all_docs:
        log.info("\n  No documents found for M&MFIN.")
        conn.close()
        return

    # Process each document
    sym_dir  = DOCS_DIR / symbol
    sym_dir.mkdir(parents=True, exist_ok=True)
    results  = []
    start_ts = time.time()

    for i, doc in enumerate(all_docs, 1):
        doc_id = make_doc_id(symbol, doc["doc_type"], doc["url"])

        log.info(f"\n{'─'*60}")
        log.info(f"  [{i}/{len(all_docs)}] {doc['doc_type'].upper()}  |  {doc['label'][:60]}")
        log.info(f"  URL: {doc['url']}")
        log.info(f"  doc_id: {doc_id}")
        log.info(f"{'─'*60}")

        if doc_already_ingested(conn, doc_id):
            log.info("  Already ingested — skipping")
            results.append({"doc_type": doc["doc_type"], "status": "skipped",
                            "chunks": 0, "raw_tokens": 0, "pages": 0})
            continue

        # Download
        pdf_paths = download_document(session, doc["url"], doc_id, sym_dir, log)
        if not pdf_paths:
            log.warning("  FAILED: download — skipping")
            mark_failed(conn, doc_id, symbol, doc, None, "download failed", log)
            results.append({"doc_type": doc["doc_type"], "status": "failed",
                            "chunks": 0, "raw_tokens": 0, "pages": 0})
            time.sleep(1)
            continue

        # Extract
        combined_text  = []
        total_pages    = 0
        for pdf_path in pdf_paths:
            t, p = extract_text(pdf_path, log)
            combined_text.append(t)
            total_pages += p
        text       = "\n\n".join(combined_text)
        pages      = total_pages
        raw_tokens = count_tokens(text)
        log.info(f"  Text: {pages} pages, {raw_tokens:,} tokens, {len(text):,} chars")

        if not text.strip():
            log.warning("  FAILED: no text extracted")
            mark_failed(conn, doc_id, symbol, doc, pdf_paths[0],
                         "no text extracted", log)
            results.append({"doc_type": doc["doc_type"], "status": "failed",
                            "chunks": 0, "raw_tokens": raw_tokens, "pages": pages})
            continue

        # Chunk
        chunks = chunk_text(text, doc_id, log)
        log.info(f"  Chunks: {len(chunks)}")

        # Embed
        log.info(f"  Embedding {len(chunks)} chunks via {EMBED_MODEL}...")
        t0 = time.time()
        chunks = embed_chunks(chunks, client, log)
        embed_secs = time.time() - t0
        chunk_tokens = sum(c["tokens"] for c in chunks)
        embed_cost   = chunk_tokens * EMBED_PRICE
        log.info(f"  Embedded: {chunk_tokens:,} tokens  |  ${embed_cost:.5f}  |  {embed_secs:.1f}s")

        # Store
        store_document(conn, doc_id, symbol, doc, pdf_paths[0],
                        pages, raw_tokens, chunks, log)
        log.info(f"  ✓ Stored: {len(chunks)} chunks")

        results.append({
            "doc_type": doc["doc_type"], "status": "ingested",
            "chunks": len(chunks), "raw_tokens": raw_tokens, "pages": pages,
        })

        time.sleep(0.5)

    # Summary
    elapsed = time.time() - start_ts
    log.info(f"\n  Total wall time: {elapsed:.0f}s ({elapsed/60:.1f} min)")
    print_summary(symbol, results, log)

    # Show final results
    log.info(f"\n{'='*60}")
    log.info(f"  M&MFIN INGESTED DOCUMENTS")
    log.info(f"{'='*60}\n")

    query = """
        SELECT
            doc_id, doc_type, fiscal_year, label, pages, chunks, ingested_at
        FROM doc_registry
        WHERE symbol = 'M&MFIN' AND status = 'ingested'
        ORDER BY ingested_at DESC
    """

    try:
        results = conn.execute(query).fetchall()
        if results:
            for i, (doc_id, doc_type, fiscal_year, label, pages, chunks, ingested_at) in enumerate(results, 1):
                log.info(f"{i}. [{doc_type}] {label}")
                log.info(f"   FY: {fiscal_year} | Pages: {pages} | Chunks: {chunks}")
                log.info(f"   ID: {doc_id} | Ingested: {ingested_at}\n")
        else:
            log.info("No documents ingested.")
    except Exception as e:
        log.error(f"Query error: {e}")
    finally:
        conn.close()


if __name__ == "__main__":
    show_errors()
