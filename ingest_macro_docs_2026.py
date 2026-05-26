"""
ingest_macro_docs_2026.py — Macro & Sector Document Ingester (2026 only)
========================================================================

Sources:
  Free / Public:
    IBEF Sector Reports         — ibef.org/industry
    Invest India Sector Reports — investindia.gov.in/sector
    NITI Aayog Reports          — niti.gov.in/reports-publications
    Economic Survey of India    — indiabudget.gov.in/economicsurvey
    RBI Bulletins & MPC         — rbi.org.in
    Ministry of Finance Budget  — indiabudget.gov.in
    IMF India Article IV        — imf.org/en/countries/IND
    World Bank India Outlook    — worldbank.org/en/country/india
    OECD India Economic Outlook — oecd.org/countries/india

  Public summaries only (full reports require subscription):
    CRISIL Research             — crisil.com/en/home/newsroom
    ICRA Research               — icra.in/Media/MediaRelease
    CARE Ratings                — careratings.com/Media

Pipeline per document:
  1. Discover 2026 PDF links from each source's listing page
  2. Download PDF to macro_pdfs/<source>/
  3. Extract text via PyMuPDF
  4. Chunk into ~400-token pieces with 50-token overlap
  5. Embed with OpenAI text-embedding-3-small (512 dimensions)
  6. Upsert into era_docs.duckdb: macro_doc_registry + macro_doc_chunks

Run modes:
  python ingest_macro_docs_2026.py                    # all sources
  python ingest_macro_docs_2026.py --source ibef      # one source
  python ingest_macro_docs_2026.py --status           # show DB stats
  python ingest_macro_docs_2026.py --dry-run          # discover only, no download/embed

Sector tags used:
  MACRO = cross-sector (Economic Survey, Budget, IMF, World Bank, OECD)
  Sector names match era-agentic canonical sectors (Information Technology,
  Financial Services, Pharmaceuticals, etc.)
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from urllib.parse import urljoin, urlparse

import duckdb
import fitz          # PyMuPDF
import requests
import tiktoken
from bs4 import BeautifulSoup
from dotenv import load_dotenv
from openai import OpenAI

# Load .env from project root (parent directory)
load_dotenv(Path(__file__).parent.parent / ".env", override=False)

# Safe print for Windows terminals with cp1252 encoding
def _print(*args, **kwargs):
    text = " ".join(str(a) for a in args)
    try:
        print(text, **kwargs)
    except UnicodeEncodeError:
        print(text.encode("ascii", "replace").decode("ascii"), **kwargs)

# ─────────────────────────────────────────────────────────────────────────────
#  CONFIG
# ─────────────────────────────────────────────────────────────────────────────
_HERE       = Path(__file__).parent
DB_PATH     = _HERE / "era_docs.duckdb"
PDF_DIR     = _HERE / "macro_pdfs"
TARGET_YEAR = 2026  # fiscal year start; covers FY2026-27

EMBED_MODEL = "text-embedding-3-small"
EMBED_DIMS  = 512          # matches existing FLOAT[512] in doc_chunks
CHUNK_TOKENS   = 400
CHUNK_OVERLAP  = 50
BATCH_EMBED    = 20        # docs per OpenAI embedding batch

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,*/*;q=0.9",
    "Accept-Language": "en-IN,en;q=0.9",
}

# ─────────────────────────────────────────────────────────────────────────────
#  SECTOR TAXONOMY  (canonical names from normalise_sectors.py)
# ─────────────────────────────────────────────────────────────────────────────
ALL_SECTORS = [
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
    "MACRO",   # cross-sector / economy-wide
]

# Keywords to infer sector from a document title
_SECTOR_KEYWORDS: list[tuple[re.Pattern, str]] = [
    (re.compile(r'\bIT\b|software|technology|tech\b|digital|semiconductor|BPO|SaaS|cloud\b', re.I), "Information Technology"),
    (re.compile(r'bank|fintech|insurance|NBFC|capital market|mutual fund|microfinance|payment', re.I), "Financial Services"),
    (re.compile(r'pharma|drug|biotech|API\b|medicine|healthcare\b|hospital|diagnostic', re.I), "Pharmaceuticals"),
    (re.compile(r'hospital|health service|clinic|medical device', re.I), "Healthcare Services"),
    (re.compile(r'FMCG|consumer good|food.*beverage|beverage|dairy|personal care|tobacco', re.I), "Fast Moving Consumer Goods"),
    (re.compile(r'automobile|auto\b|vehicle|EV\b|electric vehicle|two.?wheeler|passenger car', re.I), "Automobile"),
    (re.compile(r'auto component|tyre|battery.*auto|wiring harness', re.I), "Auto Components"),
    (re.compile(r'oil|gas|petroleum|refin|LPG|CNG|crude|hydrocarbon', re.I), "Oil & Gas"),
    (re.compile(r'\bpower\b|electricity|renewable|solar|wind.*energy|hydro|coal.*power', re.I), "Power"),
    (re.compile(r'capital good|engineer|construction|defence.*sector|aerospace|industrial', re.I), "Capital Goods"),
    (re.compile(r'steel|aluminium|aluminum|metal|mining|coal\b|copper|zinc|iron ore', re.I), "Metals & Mining"),
    (re.compile(r'cement', re.I), "Cement"),
    (re.compile(r'chemical|fertilizer|agrochemi|specialty chem|fluorochem|adhesive', re.I), "Chemicals"),
    (re.compile(r'consumer durable|jewellery|air condition|appliance|footwear|tile', re.I), "Consumer Durables"),
    (re.compile(r'hotel|hospitality|airline|aviation|food delivery|e-commerce.*retail|tourism', re.I), "Consumer Services"),
    (re.compile(r'media|entertainment|broadcast|OTT|print media|cable|film', re.I), "Media & Entertainment"),
    (re.compile(r'telecom|telecommunication|mobile.*network|5G|spectrum', re.I), "Telecommunication"),
    (re.compile(r'real estate|realty|housing|REIT|property market', re.I), "Realty"),
    (re.compile(r'retail\b|supermarket|e-commerce.*brand|apparel retail', re.I), "Retailing"),
    (re.compile(r'textile|apparel|garment|fashion|yarn|fabric', re.I), "Textiles"),
    (re.compile(r'infrastructure|port|logistics|road|highway|airport|railway|urban', re.I), "Infrastructure"),
]


def infer_sector(title: str) -> str:
    for pattern, sector in _SECTOR_KEYWORDS:
        if pattern.search(title):
            return sector
    return "MACRO"


# ─────────────────────────────────────────────────────────────────────────────
#  DATABASE
# ─────────────────────────────────────────────────────────────────────────────
def get_db() -> duckdb.DuckDBPyConnection:
    return duckdb.connect(str(DB_PATH))


def init_db():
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
    # Index for fast sector + year lookups
    try:
        con.execute("CREATE INDEX IF NOT EXISTS idx_mdc_sector ON macro_doc_chunks (sector)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_mdc_source ON macro_doc_chunks (source_name)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_mdr_sector ON macro_doc_registry (sector, source_name)")
    except Exception:
        pass
    con.commit()
    con.close()
    print("[db] Tables ready.", flush=True)


def doc_exists(doc_id: str) -> bool:
    con = get_db()
    row = con.execute(
        "SELECT status FROM macro_doc_registry WHERE doc_id=?", [doc_id]
    ).fetchone()
    con.close()
    return row is not None and row[0] == "done"


def register_doc(doc_id: str, sector: str, source_name: str, doc_type: str,
                 doc_year: int, doc_date: str, title: str, url: str,
                 filename: str, status: str = "pending", error_msg: str = None):
    con = get_db()
    con.execute("""
        INSERT OR REPLACE INTO macro_doc_registry
            (doc_id, sector, source_name, doc_type, doc_year, doc_date,
             title, url, filename, status, error_msg, ingested_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
    """, [doc_id, sector, source_name, doc_type, doc_year, doc_date,
          title, url, filename, status, error_msg,
          datetime.now(timezone.utc)])
    con.commit()
    con.close()


def update_doc_status(doc_id: str, status: str, pages: int = None,
                      raw_tokens: int = None, chunks: int = None,
                      error_msg: str = None):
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
def download_pdf(url: str, dest: Path, timeout: int = 60) -> bool:
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists() and dest.stat().st_size > 5000:
            return True
        r = requests.get(url, headers=HEADERS, timeout=timeout, stream=True)
        if r.status_code != 200:
            print(f"  [dl] HTTP {r.status_code} for {url}", flush=True)
            return False
        content_type = r.headers.get("Content-Type", "")
        if "pdf" not in content_type.lower() and not url.lower().endswith(".pdf"):
            # Try to check first bytes
            first = b""
            for chunk in r.iter_content(1024):
                first = chunk
                break
            if not first.startswith(b"%PDF"):
                print(f"  [dl] Not a PDF: {url}", flush=True)
                return False
            with open(dest, "wb") as f:
                f.write(first)
                for chunk in r.iter_content(8192):
                    f.write(chunk)
        else:
            with open(dest, "wb") as f:
                for chunk in r.iter_content(8192):
                    f.write(chunk)
        size = dest.stat().st_size
        print(f"  [dl] {dest.name} ({size//1024} KB)", flush=True)
        return size > 1000
    except Exception as e:
        print(f"  [dl] Error downloading {url}: {e}", flush=True)
        return False


def extract_text(pdf_path: Path) -> tuple[str, int]:
    """Returns (full_text, page_count)."""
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
        print(f"  [pdf] Extract error {pdf_path.name}: {e}", flush=True)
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
    """Returns list of (chunk_text, token_count)."""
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
            raise RuntimeError("OPENAI_API_KEY environment variable not set")
        _oai = OpenAI(api_key=api_key)
    return _oai


def embed_texts(texts: list[str]) -> list[list[float]]:
    """Embed a batch of texts, returns list of 512-dim vectors."""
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
def make_doc_id(source_name: str, url: str) -> str:
    h = hashlib.sha1(f"{source_name}|{url}".encode()).hexdigest()[:12]
    return f"{source_name.lower().replace(' ', '_')}_{h}"


def process_document(
    url: str,
    title: str,
    sector: str,
    source_name: str,
    doc_type: str,
    doc_year: int,
    doc_date: str,
    dry_run: bool = False,
) -> bool:
    doc_id = make_doc_id(source_name, url)

    if doc_exists(doc_id):
        print(f"  [skip] Already ingested: {title[:70]}", flush=True)
        return True

    print(f"  [proc] {source_name} | {sector} | {title[:70]}", flush=True)
    register_doc(doc_id, sector, source_name, doc_type, doc_year, doc_date,
                 title, url, "", status="pending")

    if dry_run:
        print(f"         dry-run: would download {url}", flush=True)
        update_doc_status(doc_id, "dry_run")
        return True

    # Determine filename
    parsed = urlparse(url)
    raw_name = Path(parsed.path).name
    # Use doc_id for non-descriptive filenames (e.g. ICRA's OpenMediaS3?Key=UUID)
    if not raw_name or raw_name in ("OpenMediaS3",) or len(raw_name) < 4:
        fname = f"{doc_id}.pdf"
    else:
        fname = raw_name
    if not fname.endswith(".pdf"):
        fname += ".pdf"
    pdf_path = PDF_DIR / source_name.lower().replace(" ", "_") / fname

    # Download
    ok = download_pdf(url, pdf_path)
    if not ok:
        update_doc_status(doc_id, "download_failed",
                          error_msg=f"Failed to download {url}")
        return False

    # Extract text
    text, pages = extract_text(pdf_path)
    if not text.strip():
        update_doc_status(doc_id, "extract_failed", pages=pages,
                          error_msg="No text extracted from PDF")
        return False

    # Update registry with filename
    con = get_db()
    con.execute("UPDATE macro_doc_registry SET filename=? WHERE doc_id=?",
                [fname, doc_id])
    con.commit()
    con.close()

    # Chunk
    chunks = chunk_text(text)
    if not chunks:
        update_doc_status(doc_id, "chunk_failed", pages=pages,
                          error_msg="No chunks produced")
        return False

    total_tokens = sum(t for _, t in chunks)
    print(f"         {pages} pages → {len(chunks)} chunks / {total_tokens} tokens",
          flush=True)

    # Embed in batches
    chunk_rows = []
    for batch_start in range(0, len(chunks), BATCH_EMBED):
        batch = chunks[batch_start: batch_start + BATCH_EMBED]
        texts_batch = [c[0] for c in batch]
        try:
            embeddings = embed_texts(texts_batch)
        except Exception as e:
            print(f"  [embed] Error: {e}", flush=True)
            update_doc_status(doc_id, "embed_failed", pages=pages,
                              raw_tokens=total_tokens,
                              error_msg=str(e))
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
        time.sleep(0.2)  # respect rate limits

    insert_chunks(chunk_rows)
    update_doc_status(doc_id, "done", pages=pages,
                      raw_tokens=total_tokens, chunks=len(chunk_rows))
    print(f"  [done] {title[:60]} — {len(chunk_rows)} chunks stored", flush=True)
    return True


# ─────────────────────────────────────────────────────────────────────────────
#  YEAR DETECTION HELPERS
# ─────────────────────────────────────────────────────────────────────────────
# Matches: 2026, 2027, 2025-26, 2026-27, 2025/26, 2026/27, FY26, FY27, FY2026, FY2027
_YEAR_RE = re.compile(r'\b(2026|2027)\b')
_YEAR_RANGE_RE = re.compile(
    r'\b2025[-–/]2?0?26\b'   # 2025-26
    r'|\b2026[-–/]2?0?27\b'  # 2026-27
    r'|\bFY\s*2?0?26\b'      # FY26, FY2026
    r'|\bFY\s*2?0?27\b',     # FY27, FY2027
    re.I
)


def has_target_year(text: str) -> bool:
    """True if text references FY2026 or FY2027 (i.e. the 2026-27 fiscal year range)."""
    return bool(_YEAR_RE.search(text) or _YEAR_RANGE_RE.search(text))


def fetch_html(url: str, timeout: int = 30) -> Optional[BeautifulSoup]:
    try:
        r = requests.get(url, headers=HEADERS, timeout=timeout)
        if r.status_code != 200:
            print(f"[fetch] HTTP {r.status_code}: {url}", flush=True)
            return None
        return BeautifulSoup(r.text, "lxml")
    except Exception as e:
        print(f"[fetch] Error {url}: {e}", flush=True)
        return None


def find_pdf_links(soup: BeautifulSoup, base_url: str,
                   year_filter: bool = True) -> list[tuple[str, str]]:
    """Returns list of (absolute_url, link_text) for PDF links."""
    results = []
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        text = a.get_text(" ", strip=True)
        if not href.lower().endswith(".pdf") and "pdf" not in href.lower():
            continue
        abs_url = urljoin(base_url, href)
        if year_filter and not has_target_year(text + " " + abs_url):
            continue
        results.append((abs_url, text))
    return results


def process_html_document(
    url: str,
    title: str,
    sector: str,
    source_name: str,
    doc_type: str,
    doc_year: int,
    doc_date: str,
    dry_run: bool = False,
) -> bool:
    """Ingest an HTML page as a document — extract visible text, chunk, embed."""
    doc_id = make_doc_id(source_name, url)

    if doc_exists(doc_id):
        _print(f"  [skip] Already ingested: {title[:70]}")
        return True

    _print(f"  [proc] {source_name} | {sector} | {title[:70]}")
    register_doc(doc_id, sector, source_name, doc_type, doc_year, doc_date,
                 title, url, "", status="pending")

    if dry_run:
        _print(f"         dry-run: would scrape HTML {url}")
        update_doc_status(doc_id, "dry_run")
        return True

    soup = fetch_html(url)
    if not soup:
        update_doc_status(doc_id, "download_failed", error_msg=f"Failed to fetch {url}")
        return False

    # Remove nav/footer/script noise
    for tag in soup(["script", "style", "nav", "footer", "header", "aside"]):
        tag.decompose()

    text = soup.get_text(" ", strip=True)
    if not text.strip():
        update_doc_status(doc_id, "extract_failed", error_msg="No text from HTML")
        return False

    chunks = chunk_text(text)
    if not chunks:
        update_doc_status(doc_id, "chunk_failed", error_msg="No chunks produced")
        return False

    total_tokens = sum(t for _, t in chunks)
    _print(f"         HTML → {len(chunks)} chunks / {total_tokens} tokens")

    chunk_rows = []
    for batch_start in range(0, len(chunks), BATCH_EMBED):
        batch = chunks[batch_start: batch_start + BATCH_EMBED]
        try:
            embeddings = embed_texts([c[0] for c in batch])
        except Exception as e:
            _print(f"  [embed] Error: {e}")
            update_doc_status(doc_id, "embed_failed", raw_tokens=total_tokens, error_msg=str(e))
            return False
        for i, ((chunk_text_str, n_tokens), embedding) in enumerate(zip(batch, embeddings)):
            idx = batch_start + i
            chunk_rows.append({
                "chunk_id":    f"{doc_id}_c{idx:04d}",
                "doc_id":      doc_id,
                "sector":      sector,
                "source_name": source_name,
                "doc_type":    doc_type,
                "doc_year":    doc_year,
                "chunk_idx":   idx,
                "text":        chunk_text_str,
                "tokens":      n_tokens,
                "embedding":   embedding,
            })
        time.sleep(0.2)

    insert_chunks(chunk_rows)
    update_doc_status(doc_id, "done", pages=1, raw_tokens=total_tokens, chunks=len(chunk_rows))
    _print(f"  [done] {title[:60]} — {len(chunk_rows)} chunks stored")
    return True


# ─────────────────────────────────────────────────────────────────────────────
#  SOURCE SCRAPERS
# ─────────────────────────────────────────────────────────────────────────────

def scrape_ibef(dry_run: bool = False) -> int:
    """IBEF sector reports — ibef.org/industry
    Sector pages are HTML with inline stats/data (no downloadable PDFs).
    We ingest each sector page as an HTML document if it mentions 2026/2027.
    """
    _print("\n[IBEF] Scraping sector pages…")
    base = "https://www.ibef.org"
    listing_url = f"{base}/industry"
    soup = fetch_html(listing_url)
    if not soup:
        return 0

    sector_links: list[tuple[str, str]] = []
    seen: set = set()
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if "/industry/" in href and not href.rstrip("/").endswith("/industry"):
            abs_href = urljoin(base, href)
            if abs_href not in seen:
                seen.add(abs_href)
                sector_links.append((abs_href, a.get_text(strip=True)))

    count = 0
    for sec_url, sec_name in sector_links[:50]:
        time.sleep(1.0)
        sec_soup = fetch_html(sec_url)
        if not sec_soup:
            continue
        sector = infer_sector(sec_name)
        # Try PDFs first
        pdf_links = find_pdf_links(sec_soup, sec_url, year_filter=True)
        for url, title in pdf_links:
            ok = process_document(
                url=url, title=title or f"IBEF {sec_name} Report 2026",
                sector=sector, source_name="IBEF", doc_type="sector_report",
                doc_year=TARGET_YEAR, doc_date="2026", dry_run=dry_run,
            )
            if ok:
                count += 1
            time.sleep(0.5)
        # Fall back to HTML page if no PDFs but page mentions 2026/2027
        if not pdf_links:
            page_text = sec_soup.get_text(" ", strip=True)
            if has_target_year(page_text):
                title = sec_name.strip() or f"IBEF {sector} Sector Overview"
                ok = process_html_document(
                    url=sec_url, title=title,
                    sector=sector, source_name="IBEF", doc_type="sector_report",
                    doc_year=TARGET_YEAR, doc_date="2026", dry_run=dry_run,
                )
                if ok:
                    count += 1
    _print(f"[IBEF] Processed {count} documents.")
    return count


def scrape_invest_india(dry_run: bool = False) -> int:
    """Invest India sector pages — investindia.gov.in/sectors/list
    Pages are HTML with sector data. Ingest as HTML docs if they mention 2026/2027.
    """
    _print("\n[InvestIndia] Scraping sector pages…")
    base = "https://www.investindia.gov.in"
    listing_url = f"{base}/sectors/list"
    soup = fetch_html(listing_url)
    if not soup:
        return 0

    sector_links: list[tuple[str, str]] = []
    seen: set = set()
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if "/sector/" in href:
            abs_href = urljoin(base, href)
            if abs_href not in seen:
                seen.add(abs_href)
                sector_links.append((abs_href, a.get_text(strip=True)))

    count = 0
    for sec_url, sec_name in sector_links[:50]:
        time.sleep(1.2)
        sec_soup = fetch_html(sec_url)
        if not sec_soup:
            continue
        sector = infer_sector(sec_name)
        # Try PDFs first
        pdf_links = find_pdf_links(sec_soup, sec_url, year_filter=True)
        for url, title in pdf_links:
            ok = process_document(
                url=url, title=title or f"{sec_name} — Invest India 2026-27",
                sector=sector, source_name="Invest India", doc_type="sector_report",
                doc_year=TARGET_YEAR, doc_date="2026", dry_run=dry_run,
            )
            if ok:
                count += 1
            time.sleep(0.5)
        # Fall back to HTML page
        if not pdf_links:
            page_text = sec_soup.get_text(" ", strip=True)
            if has_target_year(page_text):
                title = sec_name.strip() or f"Invest India {sector} Sector"
                ok = process_html_document(
                    url=sec_url, title=title,
                    sector=sector, source_name="Invest India", doc_type="sector_report",
                    doc_year=TARGET_YEAR, doc_date="2026", dry_run=dry_run,
                )
                if ok:
                    count += 1
    _print(f"[InvestIndia] Processed {count} documents.")
    return count


def scrape_niti_aayog(dry_run: bool = False) -> int:
    """NITI Aayog reports — niti.gov.in
    PDFs live at /sites/default/files/YYYY-MM/filename.pdf
    Publications sub-pages at /publications/...
    """
    print("\n[NITI Aayog] Scraping reports…", flush=True)
    base = "https://www.niti.gov.in"
    # Home page + known publications sub-sections
    pages = [
        f"{base}/",
        f"{base}/publications/annual-report",
        f"{base}/publications/policy-and-research/policy-paper",
        f"{base}/publications/research-paper",
        f"{base}/publications/working-papers",
    ]
    count = 0
    seen = set()
    for listing_url in pages:
        time.sleep(1.0)
        soup = fetch_html(listing_url)
        if not soup:
            continue
        for a in soup.find_all("a", href=True):
            href = a["href"].strip()
            link_text = a.get_text(strip=True)
            # Accept PDFs in 2026 dated folders or with year in text/url
            is_2026_path = "/2026-" in href or "/2027-" in href
            if not (is_2026_path or has_target_year(link_text + " " + href)):
                continue
            if not (href.lower().endswith(".pdf") or "pdf" in href.lower()):
                continue
            # Normalise protocol-relative URLs like //niti.gov.in/sites/...
            if href.startswith("//"):
                href = "https:" + href
            abs_href = urljoin(base, href).strip()
            if abs_href in seen:
                continue
            seen.add(abs_href)
            sector = infer_sector(link_text)
            ok = process_document(
                url=abs_href, title=link_text or "NITI Aayog Report 2026-27",
                sector=sector, source_name="NITI Aayog",
                doc_type="policy_report", doc_year=TARGET_YEAR,
                doc_date="2026", dry_run=dry_run,
            )
            if ok:
                count += 1
            time.sleep(0.5)
    print(f"[NITI Aayog] Processed {count} documents.", flush=True)
    return count


def _fix_es_url(url: str) -> str:
    """Economic Survey links are root-relative (/doc/...) but live under /economicsurvey/doc/."""
    prefix = "https://www.indiabudget.gov.in/doc/"
    fixed  = "https://www.indiabudget.gov.in/economicsurvey/doc/"
    return url.replace(prefix, fixed) if url.startswith(prefix) else url


def scrape_economic_survey(dry_run: bool = False) -> int:
    """Economic Survey of India 2025-26 — indiabudget.gov.in"""
    print("\n[Economic Survey] Scraping 2025-26…", flush=True)
    base = "https://www.indiabudget.gov.in"
    listing_url = f"{base}/economicsurvey/"
    soup = fetch_html(listing_url)
    if not soup:
        return 0

    count = 0
    seen = set()
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        text = a.get_text(strip=True)
        if not href.lower().endswith(".pdf"):
            continue
        abs_url = _fix_es_url(urljoin(base, href))
        if abs_url in seen:
            continue
        # Economic Survey 2025-26 published Jan/Feb 2026 — accept without year filter
        # since the page itself is the 2026 landing
        seen.add(abs_url)
        sector = infer_sector(text) if text else "MACRO"
        title = text or f"Economic Survey 2025-26 — {Path(href).stem}"
        ok = process_document(
            url=abs_url, title=title, sector=sector,
            source_name="Economic Survey", doc_type="annual_survey",
            doc_year=TARGET_YEAR, doc_date="2026-02",
            dry_run=dry_run,
        )
        if ok:
            count += 1
        time.sleep(0.5)
    print(f"[Economic Survey] Processed {count} documents.", flush=True)
    return count


def scrape_rbi(dry_run: bool = False) -> int:
    """RBI Bulletins & Monetary Policy — rbi.org.in"""
    print("\n[RBI] Scraping bulletins & MPC reports…", flush=True)
    base = "https://www.rbi.org.in"
    sources = [
        (f"{base}/Scripts/BS_ViewBulletin.aspx", "RBI Monthly Bulletin", "bulletin"),
        (f"{base}/Scripts/PublicationsView.aspx?id=22160", "RBI Monetary Policy", "policy"),
        (f"{base}/Scripts/AnnualPublications.aspx?head=RBI%20Annual%20Report", "RBI Annual Report", "annual_report"),
    ]
    count = 0
    for url, label, doc_type in sources:
        time.sleep(1.0)
        soup = fetch_html(url)
        if not soup:
            continue
        pdf_links = find_pdf_links(soup, url, year_filter=True)
        # If no 2026 filter matched, try without year filter for MPC (always relevant)
        if not pdf_links and doc_type == "policy":
            pdf_links = find_pdf_links(soup, url, year_filter=False)[:5]
        for pdf_url, title in pdf_links:
            if not title:
                title = f"{label} 2026"
            ok = process_document(
                url=pdf_url, title=title, sector="Financial Services",
                source_name="RBI", doc_type=doc_type,
                doc_year=TARGET_YEAR, doc_date="2026",
                dry_run=dry_run,
            )
            if ok:
                count += 1
            time.sleep(0.5)
    print(f"[RBI] Processed {count} documents.", flush=True)
    return count


def scrape_mof_budget(dry_run: bool = False) -> int:
    """Ministry of Finance — Union Budget 2026-27"""
    print("\n[MoF Budget] Scraping Union Budget 2026-27…", flush=True)
    base = "https://www.indiabudget.gov.in"
    # Budget 2026-27 presented Feb 2026
    pages = [base + "/", base + "/doc/Budget_at_Glance/bag.pdf"]
    count = 0
    soup = fetch_html(base + "/")
    if soup:
        pdf_links = find_pdf_links(soup, base + "/", year_filter=False)
        # Budget PDFs won't have "2026" in URL but the page is the 2026 budget
        for pdf_url, title in pdf_links[:20]:
            if not title:
                title = "Union Budget 2026-27 — " + Path(urlparse(pdf_url).path).stem
            ok = process_document(
                url=pdf_url, title=title, sector="MACRO",
                source_name="Ministry of Finance", doc_type="budget",
                doc_year=TARGET_YEAR, doc_date="2026-02",
                dry_run=dry_run,
            )
            if ok:
                count += 1
            time.sleep(0.5)
    print(f"[MoF Budget] Processed {count} documents.", flush=True)
    return count


def scrape_imf(dry_run: bool = False) -> int:
    """IMF India reports — imf.org blocks all scraping (403).
    Use hardcoded known direct PDF URLs for India Article IV and WEO.
    Update these URLs annually when IMF publishes new reports.
    """
    print("\n[IMF] Using known direct PDF URLs (site blocks scrapers)…", flush=True)

    # Known India-relevant IMF PDFs for 2025-26 cycle
    # Article IV consultation reports follow pattern: /Publications/CR/Issues/YYYY/...
    known_docs = [
        (
            "https://www.imf.org/en/Publications/WEO/Issues/2025/04/22/world-economic-outlook-april-2025",
            "IMF World Economic Outlook April 2025",
            "MACRO", "weo",
        ),
        (
            "https://www.imf.org/en/Publications/WEO/Issues/2024/10/22/world-economic-outlook-october-2024",
            "IMF World Economic Outlook October 2024",
            "MACRO", "weo",
        ),
        (
            "https://www.imf.org/en/Publications/CR/Issues/2024/12/16/India-2024-Article-IV-Consultation-559037",
            "India 2024 Article IV Consultation",
            "MACRO", "country_report",
        ),
    ]

    count = 0
    for page_url, title, sector, doc_type in known_docs:
        time.sleep(1.0)
        # Try to get the PDF directly from the publication page
        soup = fetch_html(page_url)
        if soup:
            pdf_links = find_pdf_links(soup, page_url, year_filter=False)
            for purl, ptitle in pdf_links[:2]:
                ok = process_document(
                    url=purl, title=ptitle or title,
                    sector=sector, source_name="IMF",
                    doc_type=doc_type, doc_year=TARGET_YEAR,
                    doc_date="2026", dry_run=dry_run,
                )
                if ok:
                    count += 1
                time.sleep(0.5)
        else:
            print(f"  [IMF] Could not fetch {page_url}", flush=True)

    print(f"[IMF] Processed {count} documents.", flush=True)
    return count


def scrape_world_bank(dry_run: bool = False) -> int:
    """World Bank India Outlook — worldbank.org
    /en/country/india/overview works (200). Specific publication pages are 404.
    Use openknowledge.worldbank.org as the discovery source.
    """
    print("\n[World Bank] Scraping India reports…", flush=True)
    pages = [
        "https://www.worldbank.org/en/country/india/overview",
        "https://openknowledge.worldbank.org/search?query=india+2026&rpp=20&sort_by=score&order=desc",
        "https://openknowledge.worldbank.org/search?query=india+2027&rpp=10&sort_by=score&order=desc",
    ]
    count = 0
    seen = set()
    for listing_url in pages:
        time.sleep(1.0)
        soup = fetch_html(listing_url)
        if not soup:
            continue
        for a in soup.find_all("a", href=True):
            href = a["href"]
            text = a.get_text(strip=True)
            if not has_target_year(text + " " + href):
                continue
            abs_url = urljoin(listing_url, href)
            if abs_url in seen:
                continue
            seen.add(abs_url)
            if href.lower().endswith(".pdf"):
                ok = process_document(
                    url=abs_url, title=text or "World Bank India Report 2026-27",
                    sector="MACRO", source_name="World Bank",
                    doc_type="country_outlook", doc_year=TARGET_YEAR,
                    doc_date="2026", dry_run=dry_run,
                )
                if ok:
                    count += 1
                time.sleep(0.5)
            elif "/handle/" in href or "/publication/" in href or "/bitstream/" in href:
                sub_soup = fetch_html(abs_url)
                time.sleep(0.8)
                if sub_soup:
                    pdf_links = find_pdf_links(sub_soup, abs_url, year_filter=False)
                    for purl, ptitle in pdf_links[:2]:
                        if purl in seen:
                            continue
                        seen.add(purl)
                        ok = process_document(
                            url=purl,
                            title=ptitle or text or "World Bank India Report 2026-27",
                            sector="MACRO", source_name="World Bank",
                            doc_type="country_outlook", doc_year=TARGET_YEAR,
                            doc_date="2026", dry_run=dry_run,
                        )
                        if ok:
                            count += 1
                        time.sleep(0.5)
    print(f"[World Bank] Processed {count} documents.", flush=True)
    return count


def scrape_oecd(_dry_run: bool = False) -> int:
    """OECD — entire oecd.org and oecd-ilibrary.org block automated access with 403.
    Manual download required: https://www.oecd.org/en/publications/oecd-economic-surveys-india-2024_3e69c7d8-en.html
    Place downloaded PDFs in macro_pdfs/oecd/ and they will be picked up automatically
    if registered manually, or use --source oecd with a local file path in future.
    """
    _print("\n[OECD] Skipped — oecd.org blocks all automated access (403 on every URL).")
    _print("       Manual download: https://www.oecd.org/en/publications/oecd-economic-surveys-india-2024_3e69c7d8-en.html")
    return 0


def scrape_crisil(dry_run: bool = False) -> int:
    """CRISIL — research HTML article pages.
    Reports live at /content/.../2026/MM/topic.html — no direct PDFs on public pages.
    We scrape the newsroom listing for 2026 article links and ingest each as HTML.
    """
    _print("\n[CRISIL] Scraping research article pages…")
    base = "https://www.crisil.com"
    # /press-release.html has 2026 article links; newsroom.html does not
    listing_url = f"{base}/content/crisilcom/en/home/press-release.html"
    soup = fetch_html(listing_url)
    if not soup:
        return 0

    count = 0
    seen: set = set()

    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        text = a.get_text(strip=True)
        # CRISIL article URLs contain /2026/ in path
        if "/2026/" not in href and not has_target_year(text):
            continue
        abs_url = urljoin(base, href)
        if abs_url in seen or not abs_url.startswith(base):
            continue
        seen.add(abs_url)
        if href.lower().endswith(".pdf"):
            sector = infer_sector(text)
            ok = process_document(
                url=abs_url, title=text or "CRISIL Research 2026",
                sector=sector, source_name="CRISIL", doc_type="research_note",
                doc_year=TARGET_YEAR, doc_date="2026", dry_run=dry_run,
            )
        else:
            sector = infer_sector(text)
            ok = process_html_document(
                url=abs_url, title=text or "CRISIL Research 2026",
                sector=sector, source_name="CRISIL", doc_type="research_note",
                doc_year=TARGET_YEAR, doc_date="2026", dry_run=dry_run,
            )
        if ok:
            count += 1
        time.sleep(0.5)

    _print(f"[CRISIL] Processed {count} documents.")
    return count


def scrape_icra(dry_run: bool = False) -> int:
    """ICRA — media releases at icra.in/Media/MediaRelease
    PDF links use /CommonService/OpenMediaS3?Key=UUID pattern (not .pdf extension).
    We download those directly and also ingest HTML pages for 2026 releases.
    """
    _print("\n[ICRA] Scraping media releases…")
    base = "https://www.icra.in"
    listing_url = f"{base}/Media/MediaRelease"
    soup = fetch_html(listing_url)
    if not soup:
        return 0

    count = 0
    seen: set = set()

    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        text = a.get_text(strip=True)
        combined = text + " " + href
        if not has_target_year(combined):
            continue
        abs_url = urljoin(base, href) if not href.startswith("http") else href
        if abs_url in seen:
            continue
        seen.add(abs_url)
        sector = infer_sector(text)
        # ICRA PDFs served via /CommonService/OpenMediaS3?Key=UUID
        if "OpenMediaS3" in href or href.lower().endswith(".pdf"):
            ok = process_document(
                url=abs_url, title=text or "ICRA Research 2026",
                sector=sector, source_name="ICRA", doc_type="research_note",
                doc_year=TARGET_YEAR, doc_date="2026", dry_run=dry_run,
            )
        elif abs_url.startswith(base):
            ok = process_html_document(
                url=abs_url, title=text or "ICRA Research 2026",
                sector=sector, source_name="ICRA", doc_type="research_note",
                doc_year=TARGET_YEAR, doc_date="2026", dry_run=dry_run,
            )
        else:
            continue
        if ok:
            count += 1
        time.sleep(0.5)

    _print(f"[ICRA] Processed {count} documents.")
    return count


def scrape_care(dry_run: bool = False) -> int:
    """CARE Ratings (CareEdge) — economy-updates and morning_brief pages.
    All industry research content is JS-rendered (not scrapeable via requests).
    economy-updates and morning_brief pages contain static HTML with macro analysis.
    """
    _print("\n[CARE] Scraping economy updates and morning briefs…")
    base = "https://www.careratings.com"
    # Only these pages have static HTML content — all industry research is JS-rendered
    seed_urls = [
        f"{base}/economy-updates",
        f"{base}/morning_brief",
    ]
    count = 0
    seen: set = set()

    for listing_url in seed_urls:
        time.sleep(1.0)
        soup = fetch_html(listing_url)
        if not soup:
            continue
        # Collect links to individual report/update pages within the same domain
        for a in soup.find_all("a", href=True):
            href = a["href"].strip()
            text = a.get_text(strip=True)
            combined = text + " " + href
            if not has_target_year(combined):
                continue
            if not href.startswith(base) and not href.startswith("/"):
                continue
            abs_url = urljoin(base, href) if not href.startswith("http") else href
            if abs_url in seen or not abs_url.startswith(base):
                continue
            seen.add(abs_url)
            sector = infer_sector(text)
            if href.lower().endswith(".pdf"):
                ok = process_document(
                    url=abs_url, title=text or "CARE Ratings Report 2026",
                    sector=sector, source_name="CARE Ratings", doc_type="research_note",
                    doc_year=TARGET_YEAR, doc_date="2026", dry_run=dry_run,
                )
            else:
                ok = process_html_document(
                    url=abs_url, title=text or "CARE Ratings Economy Update 2026",
                    sector=sector, source_name="CARE Ratings", doc_type="economy_update",
                    doc_year=TARGET_YEAR, doc_date="2026", dry_run=dry_run,
                )
            if ok:
                count += 1
            time.sleep(0.5)
        # Also ingest the listing page itself if it has 2026 content
        page_text = soup.get_text(" ", strip=True)
        if has_target_year(page_text) and listing_url not in seen:
            seen.add(listing_url)
            page_name = listing_url.rstrip("/").split("/")[-1].replace("_", " ").title()
            ok = process_html_document(
                url=listing_url, title=f"CARE Ratings {page_name} 2026",
                sector="MACRO", source_name="CARE Ratings", doc_type="economy_update",
                doc_year=TARGET_YEAR, doc_date="2026", dry_run=dry_run,
            )
            if ok:
                count += 1

    _print(f"[CARE] Processed {count} documents.")
    return count


# ─────────────────────────────────────────────────────────────────────────────
#  SOURCE REGISTRY
# ─────────────────────────────────────────────────────────────────────────────
SCRAPERS: dict[str, callable] = {
    "ibef":          scrape_ibef,
    "invest_india":  scrape_invest_india,
    "niti_aayog":    scrape_niti_aayog,
    "economic_survey": scrape_economic_survey,
    "rbi":           scrape_rbi,
    "mof_budget":    scrape_mof_budget,
    "imf":           scrape_imf,
    "world_bank":    scrape_world_bank,
    "oecd":          scrape_oecd,
    "crisil":        scrape_crisil,
    "icra":          scrape_icra,
    "care":          scrape_care,
}


# ─────────────────────────────────────────────────────────────────────────────
#  STATUS / REPORTING
# ─────────────────────────────────────────────────────────────────────────────
def show_status():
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
        print("No macro_doc_registry table yet. Run ingestion first.")
        con.close()
        return

    print(f"\n{'='*80}")
    print(f"{'Source':<20} {'Sector':<28} {'Docs':>5} {'Done':>5} {'Chunks':>8}  Last Run")
    print(f"{'='*80}")
    for r in rows:
        print(f"{str(r[0]):<20} {str(r[1]):<28} {r[2]:>5} {r[4]:>5} "
              f"{str(r[3] or 0):>8}  {str(r[5])[:19] if r[5] else 'never'}")

    total_docs, total_chunks = con.execute(
        "SELECT COUNT(*), SUM(chunks) FROM macro_doc_registry WHERE status='done'"
    ).fetchone()
    print(f"{'='*80}")
    print(f"Total: {total_docs} docs done, {total_chunks or 0} chunks indexed\n")
    con.close()


# ─────────────────────────────────────────────────────────────────────────────
#  CLI
# ─────────────────────────────────────────────────────────────────────────────
def main():
    parser = argparse.ArgumentParser(
        description="Ingest 2026 macro/sector docs into era_docs.duckdb"
    )
    parser.add_argument(
        "--source", type=str, default=None,
        help=f"Single source to run: {', '.join(SCRAPERS.keys())}"
    )
    parser.add_argument(
        "--status", action="store_true",
        help="Show ingestion status from DB"
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Discover docs only — no download or embedding"
    )
    parser.add_argument(
        "--force", action="store_true",
        help="Re-ingest docs already marked done"
    )
    args = parser.parse_args()

    init_db()

    if args.status:
        show_status()
        return

    if not os.getenv("OPENAI_API_KEY") and not args.dry_run:
        print("ERROR: OPENAI_API_KEY not set. Use --dry-run to discover without embedding.")
        sys.exit(1)

    targets = [args.source] if args.source else list(SCRAPERS.keys())
    total = 0
    for key in targets:
        if key not in SCRAPERS:
            print(f"Unknown source '{key}'. Available: {', '.join(SCRAPERS.keys())}")
            continue
        n = SCRAPERS[key](dry_run=args.dry_run)
        total += n
        time.sleep(2.0)

    print(f"\n[done] Total documents processed this run: {total}")
    show_status()


if __name__ == "__main__":
    main()
