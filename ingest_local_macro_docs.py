"""
ingest_local_macro_docs.py — Ingest local PDFs into macro_doc_registry + macro_doc_chunks
========================================================================================

FILE-BASED CONFIGURATION: Edit the settings directly in this file (no terminal input).

How to use:
  1. Open this file in an editor
  2. Scroll down to "⚙️ EDIT THESE SETTINGS IN THE FILE" section
  3. Set FILE_OR_DIR_PATH, SOURCE_NAME, SECTOR (and optional parameters)
  4. Save the file
  5. Run: python ingest_local_macro_docs.py

Configuration variables:
  FILE_OR_DIR_PATH  → Path to PDF file or directory (e.g., "./my_pdfs" or "./report.pdf")
  SOURCE_NAME       → Source name (e.g., "MyBank", "Research Team")
  SECTOR            → Sector (from the SECTOR_LIST, e.g., "Power", "Financial Services", "MACRO")
  DOC_TYPE          → Document type (default: "research_report")
  DOC_YEAR          → Publication year (default: 2026)
  DOC_DATE          → Publication date (default: "2026-01-01")
  DRY_RUN           → True to preview without embedding, False to ingest (default: False)
  FORCE             → True to re-ingest already processed docs, False to skip (default: False)

Examples of configuration:
  # Single PDF file ingest
  FILE_OR_DIR_PATH = "./my_pdfs/annual_report.pdf"
  SOURCE_NAME = "ClientBank"
  SECTOR = "Financial Services"

  # Bulk ingest directory
  FILE_OR_DIR_PATH = "./Q4_reports"
  SOURCE_NAME = "Analytics"
  SECTOR = "Automobile"
  DRY_RUN = False

  # Preview without cost
  FILE_OR_DIR_PATH = "./my_pdfs"
  SOURCE_NAME = "MyBank"
  SECTOR = "Power"
  DRY_RUN = True  # No embedding calls
"""

from __future__ import annotations

import hashlib
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import duckdb
import fitz
import tiktoken
from dotenv import load_dotenv
from openai import OpenAI

# Load .env from project root
load_dotenv(Path(__file__).parent.parent / ".env", override=False)

# ─────────────────────────────────────────────────────────────────────────────
#  CONFIG
# ─────────────────────────────────────────────────────────────────────────────
_HERE = Path(__file__).parent
DB_PATH = _HERE / "era_docs.duckdb"

EMBED_MODEL = "text-embedding-3-small"
EMBED_DIMS = 512
CHUNK_TOKENS = 400
CHUNK_OVERLAP = 50
BATCH_EMBED = 20

SECTOR_LIST = [
    "Information Technology",
    "Financial Services",
    "Pharmaceuticals",
    "Healthcare Services",
    "Fast Moving Consumer Goods",
    "Automobile",
    "Auto Components",
    "Oil & Gas",
    "Power",
    "Capital Goods",
    "Metals & Mining",
    "Cement",
    "Chemicals",
    "Consumer Durables",
    "Consumer Services",
    "Media & Entertainment",
    "Telecommunication",
    "Realty",
    "Retailing",
    "Textiles",
    "Infrastructure",
    "MACRO",
]

# ═════════════════════════════════════════════════════════════════════════════
#  ⚙️  EDIT THESE SETTINGS IN THE FILE (no terminal input needed)
# ═════════════════════════════════════════════════════════════════════════════

# File path or directory path (e.g., "./my_pdfs/report.pdf" or "./my_pdfs")
FILE_OR_DIR_PATH = r"C:\Users\Keerti A M\Downloads\SH Outlook 26-3-2026.pdf"

# Source name (e.g., "MyBank", "Research Team")
SOURCE_NAME = "ICRA"

# Sector (choose from SECTOR_LIST above, e.g., "Power", "Financial Services", "MACRO")
SECTOR = "MACRO"

# Optional: Document type (default: "research_report")
DOC_TYPE = "research_report"

# Optional: Publication year (default: 2026)
DOC_YEAR = 2026

# Optional: Publication date (default: "2026-01-01")
DOC_DATE = "2026-01-01"

# Optional: Dry run (True = preview only, no embedding cost; False = full ingest)
DRY_RUN = False

# Optional: Force re-ingest already processed docs (True/False)
FORCE = False

# ═════════════════════════════════════════════════════════════════════════════


def _print(*args, **kwargs):
    """Safe print for Windows terminals."""
    text = " ".join(str(a) for a in args)
    try:
        print(text, **kwargs)
    except UnicodeEncodeError:
        print(text.encode("ascii", "replace").decode("ascii"), **kwargs)


# ─────────────────────────────────────────────────────────────────────────────
#  DATABASE
# ─────────────────────────────────────────────────────────────────────────────
def get_db() -> duckdb.DuckDBPyConnection:
    return duckdb.connect(str(DB_PATH))


def init_db():
    """Ensure tables exist."""
    con = get_db()
    con.execute("""
        CREATE TABLE IF NOT EXISTS macro_doc_registry (
            doc_id       VARCHAR PRIMARY KEY,
            sector       VARCHAR NOT NULL,
            source_name  VARCHAR NOT NULL,
            doc_type     VARCHAR,
            doc_year     INTEGER,
            doc_date     VARCHAR,
            title        VARCHAR,
            url          VARCHAR,
            filename     VARCHAR,
            pages        INTEGER,
            raw_tokens   INTEGER,
            chunks       INTEGER,
            status       VARCHAR DEFAULT 'pending',
            error_msg    VARCHAR,
            ingested_at  TIMESTAMP
        )
    """)
    con.execute("""
        CREATE TABLE IF NOT EXISTS macro_doc_chunks (
            chunk_id     VARCHAR PRIMARY KEY,
            doc_id       VARCHAR NOT NULL,
            sector       VARCHAR NOT NULL,
            source_name  VARCHAR NOT NULL,
            doc_type     VARCHAR,
            doc_year     INTEGER,
            chunk_idx    INTEGER NOT NULL,
            text         VARCHAR NOT NULL,
            tokens       INTEGER,
            embedding    FLOAT[512],
            ingested_at  TIMESTAMP
        )
    """)
    try:
        con.execute("CREATE INDEX IF NOT EXISTS idx_mdc_sector ON macro_doc_chunks (sector)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_mdc_source ON macro_doc_chunks (source_name)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_mdr_sector ON macro_doc_registry (sector, source_name)")
    except Exception:
        pass
    con.commit()
    con.close()
    _print("[db] Tables ready.")


def doc_exists(doc_id: str) -> bool:
    """Check if document already ingested."""
    con = get_db()
    row = con.execute(
        "SELECT status FROM macro_doc_registry WHERE doc_id=?", [doc_id]
    ).fetchone()
    con.close()
    return row is not None and row[0] == "done"


def register_doc(doc_id: str, sector: str, source_name: str, doc_type: str,
                 doc_year: int, doc_date: str, title: str, filename: str,
                 status: str = "pending", error_msg: str = None):
    """Register document in registry."""
    con = get_db()
    con.execute("""
        INSERT OR REPLACE INTO macro_doc_registry
            (doc_id, sector, source_name, doc_type, doc_year, doc_date,
             title, url, filename, status, error_msg, ingested_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
    """, [doc_id, sector, source_name, doc_type, doc_year, doc_date,
          title, "", filename, status, error_msg,
          datetime.now(timezone.utc)])
    con.commit()
    con.close()


def update_doc_status(doc_id: str, status: str, pages: int = None,
                      raw_tokens: int = None, chunks: int = None,
                      error_msg: str = None):
    """Update document status after processing."""
    con = get_db()
    con.execute("""
        UPDATE macro_doc_registry
        SET status=?, pages=?, raw_tokens=?, chunks=?, error_msg=?, ingested_at=?
        WHERE doc_id=?
    """, [status, pages, raw_tokens, chunks, error_msg,
          datetime.now(timezone.utc), doc_id])
    con.commit()
    con.close()


def insert_chunks(rows: list[dict]):
    """Insert chunks into DB."""
    if not rows:
        return
    con = get_db()
    con.executemany("""
        INSERT OR REPLACE INTO macro_doc_chunks
            (chunk_id, doc_id, sector, source_name, doc_type, doc_year,
             chunk_idx, text, tokens, embedding, ingested_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?)
    """, [
        [r["chunk_id"], r["doc_id"], r["sector"], r["source_name"],
         r["doc_type"], r["doc_year"], r["chunk_idx"], r["text"],
         r["tokens"], r["embedding"], datetime.now(timezone.utc)]
        for r in rows
    ])
    con.commit()
    con.close()


# ─────────────────────────────────────────────────────────────────────────────
#  PDF UTILITIES
# ─────────────────────────────────────────────────────────────────────────────
def extract_text(pdf_path: Path) -> tuple[str, int]:
    """Extract text from PDF. Returns (text, page_count)."""
    try:
        doc = fitz.open(str(pdf_path))
        pages = len(doc)
        parts = []
        for page in doc:
            text = page.get_text("text")
            if text.strip():
                parts.append(text)
        doc.close()
        return "\n".join(parts), pages
    except Exception as e:
        _print(f"  [pdf] Extract error {pdf_path.name}: {e}")
        return "", 0


# ─────────────────────────────────────────────────────────────────────────────
#  CHUNKING
# ─────────────────────────────────────────────────────────────────────────────
_enc = tiktoken.get_encoding("cl100k_base")


def _tokenize(text: str) -> list[int]:
    return _enc.encode(text, disallowed_special=())


def _detokenize(tokens: list[int]) -> str:
    return _enc.decode(tokens)


def chunk_text(text: str, chunk_size: int = CHUNK_TOKENS,
               overlap: int = CHUNK_OVERLAP) -> list[tuple[str, int]]:
    """Chunk text by tokens. Returns [(chunk_text, token_count), ...]."""
    tokens = _tokenize(text)
    if not tokens:
        return []
    chunks = []
    start = 0
    while start < len(tokens):
        end = min(start + chunk_size, len(tokens))
        chunk_tokens = tokens[start:end]
        chunk_text = _detokenize(chunk_tokens)
        if chunk_text.strip():
            chunks.append((chunk_text, len(chunk_tokens)))
        if end == len(tokens):
            break
        start = end - overlap
    return chunks


# ─────────────────────────────────────────────────────────────────────────────
#  EMBEDDINGS
# ─────────────────────────────────────────────────────────────────────────────
_oai: Optional[OpenAI] = None


def get_oai() -> OpenAI:
    global _oai
    if _oai is None:
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            raise RuntimeError("OPENAI_API_KEY not set in .env or environment")
        _oai = OpenAI(api_key=api_key)
    return _oai


def embed_texts(texts: list[str]) -> list[list[float]]:
    """Embed batch of texts. Returns list of 512-dim vectors."""
    client = get_oai()
    resp = client.embeddings.create(
        model=EMBED_MODEL,
        input=texts,
        dimensions=EMBED_DIMS,
    )
    return [item.embedding for item in resp.data]


# ─────────────────────────────────────────────────────────────────────────────
#  CORE PIPELINE
# ─────────────────────────────────────────────────────────────────────────────
def make_doc_id(source_name: str, filename: str) -> str:
    """Generate unique doc_id from source + filename."""
    h = hashlib.sha1(f"{source_name}|{filename}".encode()).hexdigest()[:12]
    return f"{source_name.lower().replace(' ', '_')}_{h}"


def process_pdf(
    pdf_path: Path,
    title: str,
    sector: str,
    source_name: str,
    doc_type: str,
    doc_year: int,
    doc_date: str,
    dry_run: bool = False,
    force: bool = False,
) -> bool:
    """Ingest a single PDF file."""
    doc_id = make_doc_id(source_name, pdf_path.name)

    if not force and doc_exists(doc_id):
        _print(f"  [skip] Already ingested: {title[:70]}")
        return True

    _print(f"  [proc] {source_name} | {sector} | {title[:70]}")
    register_doc(doc_id, sector, source_name, doc_type, doc_year, doc_date,
                 title, pdf_path.name, status="pending")

    if dry_run:
        _print(f"         dry-run: would process {pdf_path.name}")
        update_doc_status(doc_id, "dry_run")
        return True

    # Extract text
    text, pages = extract_text(pdf_path)
    if not text.strip():
        update_doc_status(doc_id, "extract_failed", pages=pages,
                          error_msg="No text extracted")
        return False

    # Chunk
    chunks = chunk_text(text)
    if not chunks:
        update_doc_status(doc_id, "chunk_failed", pages=pages,
                          error_msg="No chunks produced")
        return False

    total_tokens = sum(t for _, t in chunks)
    _print(f"         {pages} pages → {len(chunks)} chunks / {total_tokens} tokens")

    # Embed in batches
    chunk_rows = []
    for batch_start in range(0, len(chunks), BATCH_EMBED):
        batch = chunks[batch_start: batch_start + BATCH_EMBED]
        texts_batch = [c[0] for c in batch]
        try:
            embeddings = embed_texts(texts_batch)
        except Exception as e:
            _print(f"  [embed] Error: {e}")
            update_doc_status(doc_id, "embed_failed", pages=pages,
                              raw_tokens=total_tokens, error_msg=str(e))
            return False

        for i, ((chunk_text_str, n_tokens), embedding) in enumerate(
            zip(batch, embeddings)
        ):
            idx = batch_start + i
            chunk_rows.append({
                "chunk_id":   f"{doc_id}_c{idx:04d}",
                "doc_id":     doc_id,
                "sector":     sector,
                "source_name": source_name,
                "doc_type":   doc_type,
                "doc_year":   doc_year,
                "chunk_idx":  idx,
                "text":       chunk_text_str,
                "tokens":     n_tokens,
                "embedding":  embedding,
            })
        time.sleep(0.2)  # rate limit

    insert_chunks(chunk_rows)
    update_doc_status(doc_id, "done", pages=pages,
                      raw_tokens=total_tokens, chunks=len(chunk_rows))
    _print(f"  [done] {title[:60]} → {len(chunk_rows)} chunks stored")
    return True


# ─────────────────────────────────────────────────────────────────────────────
#  REPORTING
# ─────────────────────────────────────────────────────────────────────────────
def show_status():
    """Show overall ingestion stats."""
    con = get_db()
    try:
        rows = con.execute("""
            SELECT source_name, sector, COUNT(*) as docs,
                   SUM(chunks) as total_chunks,
                   SUM(CASE WHEN status='done' THEN 1 ELSE 0 END) as done,
                   MAX(ingested_at) as last_run
            FROM macro_doc_registry
            GROUP BY source_name, sector
            ORDER BY source_name, sector
        """).fetchall()
    except Exception:
        _print("No macro_doc_registry table yet.")
        con.close()
        return

    _print(f"\n{'='*80}")
    _print(f"{'Source':<20} {'Sector':<28} {'Docs':>5} {'Done':>5} {'Chunks':>8}  Last Run")
    _print(f"{'='*80}")
    for r in rows:
        _print(f"{str(r[0]):<20} {str(r[1]):<28} {r[2]:>5} {r[4]:>5} "
               f"{str(r[3] or 0):>8}  {str(r[5])[:19] if r[5] else 'never'}")

    total_docs, total_chunks = con.execute(
        "SELECT COUNT(*), SUM(chunks) FROM macro_doc_registry WHERE status='done'"
    ).fetchone()
    _print(f"{'='*80}")
    _print(f"Total: {total_docs} docs done, {total_chunks or 0} chunks indexed\n")
    con.close()


# ─────────────────────────────────────────────────────────────────────────────
#  CLI
# ─────────────────────────────────────────────────────────────────────────────
def main():
    """Main function - uses FILE_OR_DIR_PATH and SOURCE_NAME from config above."""
    init_db()

    # Validate configuration
    if not FILE_OR_DIR_PATH or not SOURCE_NAME or not SECTOR:
        _print("\n❌ ERROR: Edit the configuration at the top of this file:")
        _print("  - FILE_OR_DIR_PATH: path to PDF file or directory")
        _print("  - SOURCE_NAME: source name (e.g., 'MyBank')")
        _print("  - SECTOR: sector name (from SECTOR_LIST)")
        sys.exit(1)

    if SECTOR not in SECTOR_LIST:
        _print(f"\n❌ ERROR: Invalid SECTOR '{SECTOR}'")
        _print(f"Available sectors: {', '.join(SECTOR_LIST)}")
        sys.exit(1)

    # Validate API key if not dry-run
    if not DRY_RUN and not os.getenv("OPENAI_API_KEY"):
        _print("\n❌ OPENAI_API_KEY not set. Set DRY_RUN=True to test without embedding.")
        sys.exit(1)

    path = Path(FILE_OR_DIR_PATH).resolve()

    # Process single file
    if path.is_file():
        if path.suffix.lower() != ".pdf":
            _print(f"\n❌ Not a PDF file: {path}")
            sys.exit(1)

        _print(f"\n[ingest] Single file mode")
        _print(f"  File: {path.name}")
        _print(f"  Source: {SOURCE_NAME}")
        _print(f"  Sector: {SECTOR}")
        _print(f"  Type: {DOC_TYPE}")
        _print(f"  Year: {DOC_YEAR}, Date: {DOC_DATE}")
        if DRY_RUN:
            _print(f"  Mode: DRY-RUN (no embedding)")
        _print()

        title = path.stem
        ok = process_pdf(
            pdf_path=path,
            title=title,
            sector=SECTOR,
            source_name=SOURCE_NAME,
            doc_type=DOC_TYPE,
            doc_year=DOC_YEAR,
            doc_date=DOC_DATE,
            dry_run=DRY_RUN,
            force=FORCE,
        )

        _print(f"\n[done] {'✓ Successfully processed' if ok else '✗ Failed to process'} {path.name}")
        show_status()
        return

    # Process directory
    if not path.is_dir():
        _print(f"\n❌ Path not found: {path}")
        _print("\nEdit FILE_OR_DIR_PATH at the top of this file to a valid PDF file or directory")
        sys.exit(1)

    # Collect PDFs
    pdfs = sorted(path.glob("**/*.pdf"))
    if not pdfs:
        _print(f"\n❌ No PDFs found in {path}")
        sys.exit(1)

    _print(f"\n[ingest] Bulk directory mode")
    _print(f"  Found {len(pdfs)} PDFs in {path}")
    _print(f"  Source: {SOURCE_NAME}")
    _print(f"  Sector: {SECTOR}")
    _print(f"  Type: {DOC_TYPE}")
    _print(f"  Year: {DOC_YEAR}, Date: {DOC_DATE}")
    if DRY_RUN:
        _print(f"  Mode: DRY-RUN (no embedding)")
    _print()

    count = 0
    for pdf_path in pdfs:
        title = pdf_path.stem
        ok = process_pdf(
            pdf_path=pdf_path,
            title=title,
            sector=SECTOR,
            source_name=SOURCE_NAME,
            doc_type=DOC_TYPE,
            doc_year=DOC_YEAR,
            doc_date=DOC_DATE,
            dry_run=DRY_RUN,
            force=FORCE,
        )
        if ok:
            count += 1
        time.sleep(0.5)

    _print(f"\n[done] Processed {count} / {len(pdfs)} PDFs")
    show_status()


if __name__ == "__main__":
    main()
