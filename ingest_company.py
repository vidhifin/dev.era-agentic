#!/usr/bin/env python3
"""
ingest_company.py
=================
One-shot document ingestion for a single NSE-listed company into a
local DuckDB vector store for RAG-based chat.

Pipeline:
  1. Fetch document URLs from NSE API (annual reports, concalls, corp anns)
  2. Download PDFs  →  docs/{SYMBOL}/
  3. Extract text + count pages & tokens (tiktoken cl100k_base)
  4. Chunk text  (800 tokens / 80-token overlap)
  5. Embed via OpenAI text-embedding-3-small (512-dim, batched 100 at a time)
  6. Upsert into era_docs.duckdb  (doc_registry + doc_chunks tables)
  7. Log everything — per-file token counts, cost, timing, errors

Usage:
    python3 ingest_company.py TCS
    python3 ingest_company.py TCS --dry-run     # discover URLs only, no download/embed
    python3 ingest_company.py TCS --force       # re-ingest even if already in DB

Dependencies:
    pip install openai tiktoken pypdf requests duckdb

Logs written to:
    era-agentic/logs/ingest_TCS_YYYYMMDD_HHMMSS.log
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

# ── Dependency checks ─────────────────────────────────────────────────────────
missing = []
try:
    import duckdb
except ImportError:
    missing.append("duckdb")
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
    # NOT 'br' (brotli): requests can't decode brotli without the brotli package
    # (absent in the venv), so NSE's br-compressed JSON arrived as raw bytes →
    # r.json() failed with "Expecting value: line 1 column 1". gzip/deflate are
    # decoded natively. (Confirmed: dropping br → valid JSON from NSE.)
    "Accept-Encoding": "gzip, deflate",
    "Referer":         "https://www.nseindia.com/",
    "Connection":      "keep-alive",
}

CONCALL_KEYWORDS = [
    "concall", "con call", "conference call", "earnings call",
    "earnings conference", "transcript", "analysts call", "analyst call",
    "investors call", "investor call", "post result", "post-result",
    "audio recording", "audio transcript", "proceedings of",
    "analyst meet", "analyst conference", "investor meet",
    "copy of presentation", "copy of transcript",
    "outcome of analyst", "outcome of investor",
    "earning call", "earning conference",
    "q1 call", "q2 call", "q3 call", "q4 call",
]
# Investor / analyst presentations — filed on NSE as corporate announcements but
# crowded out by the generic top-N grab, so they get their own keyword filter.
# These decks carry the management-stated TAM, segment growth %, capacity and
# order-book-duration slides that financial filings omit — the single highest-value
# source for explaining the residual between DCF intrinsic value and market price.
PRESENTATION_KEYWORDS = [
    "investor presentation", "analyst presentation", "investor/analyst presentation",
    "investor & analyst presentation", "investor and analyst presentation",
    "earnings presentation", "results presentation", "quarterly presentation",
    "corporate presentation", "investor deck", "earnings deck",
    "presentation to investors", "presentation to analysts",
    "presentation made to", "presentation to be made",
    "investor update presentation", "company presentation",
]

LOOKBACK_DAYS      = 730  # 2 years
ANNUAL_REPORT_MAX  = 2    # latest N annual reports only
CONCALL_MAX        = 5    # top N most recent concall PDFs
CORP_ANN_MAX       = 5    # top N most recent corp announcements
INVESTOR_PRES_MAX  = 6    # top N most recent investor/analyst presentation PDFs

# ── Embedding config ──────────────────────────────────────────────────────────
EMBED_MODEL   = "text-embedding-3-small"
EMBED_DIM     = 512
EMBED_PRICE   = 0.02 / 1_000_000   # $ per token
CHUNK_SIZE    = 800    # tokens per chunk
CHUNK_OVERLAP = 80     # token overlap between chunks
EMBED_BATCH   = 100    # chunks per OpenAI API call
EMBED_MAX_RETRIES = 4   # per-batch embedding attempts before giving up
EMBED_RETRY_BASE  = 2.0 # exponential backoff base seconds (2,4,8…) for OpenAI 429/5xx
PIPELINE_VERSION  = "2026.06-bse-docs"   # ingest code version marker (provenance)

# ── Logging setup ─────────────────────────────────────────────────────────────

def setup_logging(symbol: str) -> logging.Logger:
    LOGS_DIR.mkdir(exist_ok=True)
    ts       = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_file = LOGS_DIR / f"ingest_{symbol}_{ts}.log"

    logger = logging.getLogger(f"ingest.{symbol}")
    logger.setLevel(logging.DEBUG)
    logger.handlers.clear()

    # File handler — DEBUG (everything)
    fh = logging.FileHandler(log_file, encoding="utf-8")
    fh.setLevel(logging.DEBUG)
    fh.setFormatter(logging.Formatter(
        "%(asctime)s  %(levelname)-8s  %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"
    ))

    # Console handler — INFO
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


# ── NSE URL discovery ─────────────────────────────────────────────────────────

def _resolve_url(raw: str) -> str:
    """Convert relative NSE path to absolute URL."""
    raw = raw.strip()
    if raw.startswith("http"):
        return raw
    if raw.startswith("/"):
        return NSE_BASE + raw
    return NSE_BASE + "/" + raw


def _ann_has_pdf(row: dict) -> bool:
    att = row.get("attchmntFile", "")
    if isinstance(att, str) and att.strip():
        v = att.strip().lower()
        if v.endswith(".pdf") or (v.startswith("http") and ".pdf" in v):
            return True
    # fallback scan
    for val in row.values():
        if isinstance(val, str):
            v = val.strip().lower()
            if v.endswith(".pdf") or (v.startswith("http") and ".pdf" in v):
                return True
    return False


def _ann_text(row: dict) -> str:
    return (
        row.get("desc", "") + " " +
        row.get("attchmntText", "") + " " +
        row.get("subject", "") + " " +
        row.get("headline", "")
    ).lower()


def _ann_filename_norm(row: dict) -> str:
    """Lowercased attachment filename with separators normalised to spaces.

    NSE often files the investor-presentation DECK under a generic subject
    ("Analysts/Institutional Investor Meet/Con. Call Updates"), so the only
    signal that a row is a presentation is the attachment filename, e.g.
    'CGPOWER_..._Investor_Presentation.pdf'. Underscores/hyphens are turned
    into spaces so phrase keywords ('investor presentation') match.
    """
    att = row.get("attchmntFile", "") or ""
    name = att.split("/")[-1].split("?")[0]
    return re.sub(r"[_\-.]+", " ", name).lower()


def _parse_nse_date(s: str) -> datetime:
    s = (s or "").strip()[:11].strip()
    for fmt in ("%d-%b-%Y", "%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return datetime.now()


def fetch_annual_report_urls(session: requests.Session, symbol: str,
                              log: logging.Logger) -> list[dict]:
    """Returns list of {url, doc_type, fiscal_year, label} for FY2024+."""
    url = f"{NSE_BASE}/api/annual-reports?index=equities&symbol={url_quote(symbol)}"
    log.info(f"\n[ANNUAL REPORTS] Fetching: {url}")
    docs = []
    try:
        r = session.get(url, timeout=15)
        log.debug(f"  HTTP {r.status_code}  ({len(r.content)} bytes)")
        log.debug(f"  Content-Type: {r.headers.get('content-type', '?')}")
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
                log.debug(f"  Skipping toYr={to_yr} (before FY2024)")
                continue

            log.debug(f"  FY{to_yr} raw record: { {k: str(v)[:80] for k, v in item.items()} }")

            # Strategy 1: use 'fileName' directly — for annual reports this IS the PDF
            # regardless of extension format (.pdf / .PDF / redirect URL)
            pdf_url = None
            fn_val  = item.get("fileName", "").strip()
            if fn_val:
                pdf_url = _resolve_url(fn_val)
                log.debug(f"  FY{to_yr} fileName='{fn_val}' → {pdf_url}")
            else:
                # Strategy 2: fallback scan of all string fields for anything PDF-like
                for field, val in item.items():
                    if field in ("toYr", "fromYr", "timeTaken", "attFileSize"):
                        continue
                    if isinstance(val, str) and val.strip():
                        v = val.strip().lower()
                        if v.endswith(".pdf") or ((".pdf" in v) and ("http" in v or v.startswith("/"))):
                            pdf_url = _resolve_url(val.strip())
                            log.debug(f"  FY{to_yr} PDF found via fallback field '{field}': {pdf_url}")
                            break

            if not pdf_url:
                log.warning(
                    f"  FY{to_yr}: could not resolve a PDF URL. "
                    f"fileName='{fn_val or '<empty>'}' — skipping"
                )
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
        log.error(f"  Exception fetching annual reports: {e}")
        if 'r' in locals():
            resp_text = r.text[:500] if r.text else "<empty response>"
            log.error(f"  Response preview: {resp_text}")
        log.debug("", exc_info=True)

    # Keep only the 2 most recent — sort descending by fiscal_year, then slice
    docs.sort(key=lambda d: d["fiscal_year"], reverse=True)
    docs = docs[:ANNUAL_REPORT_MAX]
    log.info(f"  → {len(docs)} annual report(s) selected (cap={ANNUAL_REPORT_MAX}): "
             f"{[d['fiscal_year'] for d in docs]}")
    return docs


def fetch_concall_urls(session: requests.Session, symbol: str,
                        log: logging.Logger) -> list[dict]:
    """Returns the CONCALL_MAX most recent concall PDFs within last 2 years.
    NSE returns announcements newest-first, so we just take the first N matches.
    """
    url     = f"{NSE_BASE}/api/corporate-announcements?index=equities&symbol={url_quote(symbol)}"
    cutoff  = datetime.now() - timedelta(days=LOOKBACK_DAYS)
    log.info(f"\n[CONCALLS] Fetching top {CONCALL_MAX}: {url}")
    docs = []
    try:
        time.sleep(1.5)  # Add delay to avoid rate limiting
        r = session.get(url, timeout=15)
        log.debug(f"  HTTP {r.status_code}  ({len(r.content)} bytes)")
        log.debug(f"  Content-Type: {r.headers.get('content-type', '?')}")
        if r.status_code != 200:
            log.warning(f"  Non-200 response: {r.status_code}")
            return docs
        data  = r.json()
        rows  = data if isinstance(data, list) else data.get("data", [])
        log.debug(f"  Total announcement records: {len(rows)}")

        passed_date = 0
        passed_kw   = 0
        passed_pdf  = 0

        for row in rows:
            if len(docs) >= CONCALL_MAX:
                break

            ann_date = _parse_nse_date(row.get("an_dt", "") or row.get("sort_date", ""))
            if ann_date < cutoff:
                continue
            passed_date += 1

            text = _ann_text(row)
            if not any(kw in text for kw in CONCALL_KEYWORDS):
                continue
            passed_kw += 1

            if not _ann_has_pdf(row):
                log.debug(f"  Keyword match but no PDF: {row.get('desc','')[:80]}")
                continue
            passed_pdf += 1

            att  = row.get("attchmntFile", "")
            purl = _resolve_url(att) if att else None
            if not purl:
                continue

            label = (row.get("desc", "") or row.get("subject", ""))[:100]
            docs.append({
                "doc_type":    "concall",
                "url":         purl,
                "fiscal_year": None,
                "doc_date":    ann_date.strftime("%Y-%m-%d"),
                "label":       label,
                "raw_meta":    json.dumps(row, default=str),
            })
            log.info(f"  ✓ Concall [{ann_date.date()}]: {label[:60]}")

        log.debug(f"  Funnel: {len(rows)} total → {passed_date} in 2yr → "
                  f"{passed_kw} keyword match → {passed_pdf} have PDF → "
                  f"{len(docs)} kept (cap={CONCALL_MAX})")

    except Exception as e:
        log.error(f"  Exception fetching concalls: {e}")
        if 'r' in locals():
            resp_text = r.text[:500] if r.text else "<empty response>"
            log.error(f"  Response preview: {resp_text}")
        log.debug("", exc_info=True)

    log.info(f"  → {len(docs)} concall PDF(s) found (capped at {CONCALL_MAX})")
    return docs


def fetch_investor_presentation_urls(session: requests.Session, symbol: str,
                                      log: logging.Logger) -> list[dict]:
    """Returns the INVESTOR_PRES_MAX most recent investor/analyst presentation PDFs
    within the lookback window. Same corporate-announcements feed as concalls, but
    filtered on PRESENTATION_KEYWORDS so the TAM/segment-growth decks aren't crowded
    out by the generic top-N corp-announcement grab.
    """
    url    = f"{NSE_BASE}/api/corporate-announcements?index=equities&symbol={url_quote(symbol)}"
    cutoff = datetime.now() - timedelta(days=LOOKBACK_DAYS)
    log.info(f"\n[INVESTOR PRESENTATIONS] Fetching top {INVESTOR_PRES_MAX}: {url}")
    docs = []
    try:
        time.sleep(1.5)  # Add delay to avoid rate limiting
        r = session.get(url, timeout=15)
        log.debug(f"  HTTP {r.status_code}  ({len(r.content)} bytes)")
        if r.status_code != 200:
            log.warning(f"  Non-200 response: {r.status_code}")
            return docs
        data = r.json()
        rows = data if isinstance(data, list) else data.get("data", [])
        log.debug(f"  Total announcement records: {len(rows)}")

        passed_date = 0
        passed_kw   = 0
        passed_pdf  = 0

        for row in rows:
            if len(docs) >= INVESTOR_PRES_MAX:
                break

            ann_date = _parse_nse_date(row.get("an_dt", "") or row.get("sort_date", ""))
            if ann_date < cutoff:
                continue
            passed_date += 1

            # Scan BOTH the announcement text and the (separator-normalised)
            # attachment filename — the deck is often filed under a generic
            # subject with the only signal in the PDF filename itself.
            text = _ann_text(row) + " " + _ann_filename_norm(row)
            if not any(kw in text for kw in PRESENTATION_KEYWORDS):
                continue
            passed_kw += 1

            if not _ann_has_pdf(row):
                log.debug(f"  Keyword match but no PDF: {row.get('desc','')[:80]}")
                continue
            passed_pdf += 1

            att  = row.get("attchmntFile", "")
            purl = _resolve_url(att) if att else None
            if not purl:
                continue

            label = (row.get("desc", "") or row.get("subject", ""))[:100]
            docs.append({
                "doc_type":    "investor_presentation",
                "url":         purl,
                "fiscal_year": None,
                "doc_date":    ann_date.strftime("%Y-%m-%d"),
                "label":       label,
                "raw_meta":    json.dumps(row, default=str),
            })
            log.info(f"  ✓ Investor presentation [{ann_date.date()}]: {label[:60]}")

        log.debug(f"  Funnel: {len(rows)} total → {passed_date} in 2yr → "
                  f"{passed_kw} keyword match → {passed_pdf} have PDF → "
                  f"{len(docs)} kept (cap={INVESTOR_PRES_MAX})")

    except Exception as e:
        log.error(f"  Exception fetching investor presentations: {e}")
        if 'r' in locals():
            resp_text = r.text[:500] if r.text else "<empty response>"
            log.error(f"  Response preview: {resp_text}")
        log.debug("", exc_info=True)

    log.info(f"  → {len(docs)} investor presentation PDF(s) found (capped at {INVESTOR_PRES_MAX})")
    return docs


def fetch_corp_ann_urls(session: requests.Session, symbol: str,
                         log: logging.Logger) -> list[dict]:
    """Returns up to CORP_ANN_MAX most recent corporate announcement PDFs (2yr)."""
    url    = f"{NSE_BASE}/api/corporate-announcements?index=equities&symbol={url_quote(symbol)}"
    cutoff = datetime.now() - timedelta(days=LOOKBACK_DAYS)
    log.info(f"\n[CORP ANNOUNCEMENTS] Fetching top {CORP_ANN_MAX}: {url}")
    docs = []
    try:
        time.sleep(1.5)  # Add delay to avoid rate limiting
        r = session.get(url, timeout=15)
        log.debug(f"  HTTP {r.status_code}  ({len(r.content)} bytes)")
        log.debug(f"  Content-Type: {r.headers.get('content-type', '?')}")
        if r.status_code != 200:
            log.warning(f"  Non-200 response: {r.status_code}")
            return docs
        data = r.json()
        rows = data if isinstance(data, list) else data.get("data", [])
        log.debug(f"  Total announcement records: {len(rows)}")

        for row in rows:
            if len(docs) >= CORP_ANN_MAX:
                break
            ann_date = _parse_nse_date(row.get("an_dt", "") or row.get("sort_date", ""))
            if ann_date < cutoff:
                continue
            if not _ann_has_pdf(row):
                continue

            att  = row.get("attchmntFile", "")
            purl = _resolve_url(att) if att else None
            if not purl:
                continue

            label = (row.get("desc", "") or row.get("subject", ""))[:100]
            docs.append({
                "doc_type":    "corp_ann",
                "url":         purl,
                "fiscal_year": None,
                "doc_date":    ann_date.strftime("%Y-%m-%d"),
                "label":       label,
                "raw_meta":    json.dumps(row, default=str),
            })
            log.debug(f"  ✓ Corp ann [{ann_date.date()}]: {label[:60]}")

    except Exception as e:
        log.error(f"  Exception fetching corp announcements: {e}")
        if 'r' in locals():
            resp_text = r.text[:500] if r.text else "<empty response>"
            log.error(f"  Response preview: {resp_text}")
        log.debug("", exc_info=True)

    log.info(f"  → {len(docs)} corp announcement PDF(s) found (capped at {CORP_ANN_MAX})")
    return docs


# ── Download (PDF or ZIP) ─────────────────────────────────────────────────────

def _download_raw(session: requests.Session, url: str, dest: Path,
                   log: logging.Logger) -> bool:
    """Download any URL to dest (PDF or ZIP). Returns True on success."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        log.info(f"  [SKIP] Already on disk: {dest.name}")
        return True
    log.info(f"  [DOWN] {url}")
    log.info(f"         → {dest.name}")
    try:
        r = session.get(url, timeout=60, stream=True)
        log.debug(f"         HTTP {r.status_code}  "
                  f"Content-Type: {r.headers.get('content-type','?')}")
        if r.status_code != 200:
            log.warning(f"         Download failed: HTTP {r.status_code}")
            return False
        ct = r.headers.get("content-type", "")
        if "html" in ct.lower():
            log.warning(f"         Got HTML instead of file (session expired?)")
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


# ── BSE doc discovery (P3) ──────────────────────────────────────────────────────
# BSE-listed companies (keyed by numeric bse_code) — the NSE APIs don't cover them.
# Announcements come from api.bseindia.com AnnSubCategoryGetData (browser headers,
# no session cookies); the PDF lives at xml-data/corpfiling/AttachLive|AttachHis/<file>.
BSE_API_BASE   = "https://api.bseindia.com/BseIndiaAPI/api"
BSE_ATTACH     = "https://www.bseindia.com/xml-data/corpfiling/AttachLive/"
BSE_ATTACH_HIS = "https://www.bseindia.com/xml-data/corpfiling/AttachHis/"
BSE_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"),
    "Accept":          "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate",   # NOT br (see NSE_HEADERS note)
    "Referer":         "https://www.bseindia.com/",
    "Origin":          "https://www.bseindia.com",
}


def make_bse_session(log: logging.Logger) -> requests.Session:
    log.info("\n[BSE] Initialising session...")
    session = requests.Session()
    session.headers.update(BSE_HEADERS)
    try:
        session.get("https://www.bseindia.com/", timeout=15)   # warm cookies (best-effort)
        time.sleep(0.4)
    except Exception as e:
        log.warning(f"  BSE session warm warning: {e}")
    return session


def fetch_bse_document_urls(session: requests.Session, bse_code: str, symbol: str,
                            log: logging.Logger) -> list[dict]:
    """Discover BSE announcement PDFs (annual reports / concalls / investor ppts /
    corporate announcements) for a scrip, newest-first, within LOOKBACK_DAYS.
    Returns the same doc-dict shape the NSE fetchers + the pipeline use."""
    cutoff = datetime.now() - timedelta(days=LOOKBACK_DAYS)
    to_d   = datetime.now().strftime("%Y%m%d")
    from_d = cutoff.strftime("%Y%m%d")
    caps   = {"annual_report": ANNUAL_REPORT_MAX, "concall": CONCALL_MAX,
              "investor_ppt": 3, "corp_ann": CORP_ANN_MAX}
    picked: dict[str, list] = {k: [] for k in caps}
    log.info(f"\n[BSE] Discovering docs for {symbol} (scrip {bse_code}) {from_d}→{to_d}")

    def _classify(rec) -> str:
        txt = f"{rec.get('NEWSSUB','')} {rec.get('HEADLINE','')} " \
              f"{rec.get('CATEGORYNAME','')} {rec.get('SUBCATNAME','')}".lower()
        if "annual report" in txt:
            return "annual_report"
        if str(rec.get("Investor_Presentation", "")).strip() not in ("", "0", "None") \
                or "investor presentation" in txt or "analyst meet" in txt:
            return "investor_ppt"
        if any(kw in txt for kw in CONCALL_KEYWORDS):
            return "concall"
        return "corp_ann"

    try:
        for page in range(1, 5):
            if all(len(picked[k]) >= caps[k] for k in caps):
                break
            url = (f"{BSE_API_BASE}/AnnSubCategoryGetData/w?pageno={page}&strCat=-1"
                   f"&subcategory=&strPrevDate={from_d}&strToDate={to_d}"
                   f"&strSearch=P&strscrip={bse_code}&strType=C")
            time.sleep(1.2)
            r = session.get(url, timeout=20)
            if r.status_code != 200:
                log.warning(f"  BSE page {page}: HTTP {r.status_code}"); break
            rows = (r.json() or {}).get("Table", [])
            if not rows:
                break
            for rec in rows:
                att = (rec.get("ATTACHMENTNAME") or "").strip()
                if not att:
                    continue
                try:
                    dt = datetime.fromisoformat(str(rec.get("NEWS_DT", ""))[:19])
                except Exception:
                    dt = datetime.now()
                if dt < cutoff:
                    continue
                dtype = _classify(rec)
                if len(picked[dtype]) >= caps[dtype]:
                    continue
                fy = dt.year if dt.month >= 4 else dt.year - 1
                picked[dtype].append({
                    "doc_type":    dtype,
                    "url":         BSE_ATTACH + att,
                    "fiscal_year": fy if dtype == "annual_report" else None,
                    "doc_date":    dt.strftime("%Y-%m-%d"),
                    "label":       (rec.get("HEADLINE") or rec.get("NEWSSUB") or dtype)[:160],
                    "raw_meta":    json.dumps(rec, default=str),
                })
    except Exception as e:
        log.error(f"  Exception fetching BSE docs: {e}")
        log.debug("", exc_info=True)

    docs = [d for lst in picked.values() for d in lst]
    log.info(f"  → BSE {symbol}: " + ", ".join(f"{k}={len(v)}" for k, v in picked.items()))
    return docs


def download_document(session: requests.Session, url: str, doc_id: str,
                      dest_dir: Path, log: logging.Logger) -> list[Path]:
    """
    Download a document (PDF or ZIP) and return a list of usable PDF paths.
    BSE serves recent filings under .../AttachLive/ but rolls older ones to
    .../AttachHis/ (AttachLive then 404s), so on a miss we retry the History path.
    """
    candidates = [url]
    if "/AttachLive/" in url:
        candidates.append(url.replace("/AttachLive/", "/AttachHis/"))
    for cand in candidates:
        paths = _download_one(session, cand, doc_id, dest_dir, log)
        if paths:
            return paths
    return []


def _download_one(session: requests.Session, url: str, doc_id: str,
                  dest_dir: Path, log: logging.Logger) -> list[Path]:
    """
    Download a single document URL (PDF or ZIP) and return usable PDF paths.
    - PDF  → [dest_dir/{doc_id}.pdf]
    - ZIP  → extract all PDFs inside → [dest_dir/{doc_id}_p0.pdf, ...]
    Returns empty list on failure.
    """
    url_lower = url.lower().split("?")[0]

    if url_lower.endswith(".zip"):
        zip_dest = dest_dir / f"{doc_id}.zip"
        ok = _download_raw(session, url, zip_dest, log)
        if not ok:
            return []
        # Extract PDFs from zip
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
        if not pdf_paths:
            log.warning(f"  [ZIP] No PDFs found inside the archive")
        return pdf_paths

    else:
        # Treat as direct PDF
        pdf_dest = dest_dir / f"{doc_id}.pdf"
        ok = _download_raw(session, url, pdf_dest, log)
        return [pdf_dest] if ok else []


# ── Text extraction ───────────────────────────────────────────────────────────

def _extract_pdf_worker(path_str: str) -> tuple[str, int]:
    """Picklable, log-free PDF text extraction — the CPU-bound stage, runnable in a
    ProcessPoolExecutor (breaks the GIL wall) or a Lambda. Returns (text, pages);
    ('', 0) on failure."""
    try:
        reader = PdfReader(path_str)
        pages  = len(reader.pages)
        parts  = []
        for page in reader.pages:
            try:
                parts.append(page.extract_text() or "")
            except Exception:  # noqa: BLE001 — one bad page shouldn't fail the doc
                parts.append("")
        text = re.sub(r"[ \t]{2,}", " ", re.sub(r"\n{3,}", "\n\n", "\n".join(parts))).strip()
        return text, pages
    except Exception:  # noqa: BLE001
        return "", 0


def extract_text(pdf_path: Path, log: logging.Logger) -> tuple[str, int]:
    """Extract text from PDF. Returns (text, page_count)."""
    log.debug(f"  [EXTRACT] {pdf_path.name}")
    text, pages = _extract_pdf_worker(str(pdf_path))
    if pages == 0:
        log.error(f"    Extraction failed for {pdf_path.name}")
    elif len(text) < 100:
        log.warning(f"    Very little text extracted ({len(text)} chars) — may be scanned PDF")
    else:
        log.debug(f"    {pages} pages, {len(text):,} chars extracted")
    return text, pages


def count_tokens(text: str) -> int:
    return len(TOKENIZER.encode(text, disallowed_special=()))


def chunk_text(text: str, doc_id: str, log: logging.Logger) -> list[dict]:
    """
    Split text into overlapping chunks of CHUNK_SIZE tokens.
    Returns list of {chunk_idx, text, tokens}.
    """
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

    log.debug(f"    {total_tok:,} tokens → {len(chunks)} chunks "
              f"(size={CHUNK_SIZE}, overlap={CHUNK_OVERLAP})")
    return chunks


# ── Embedding ─────────────────────────────────────────────────────────────────

def embed_chunks(chunks: list[dict], client: OpenAI,
                  log: logging.Logger) -> list[dict]:
    """
    Embed all chunks in batches of EMBED_BATCH.
    Attaches embedding vector + logs token count and cost per batch.
    Returns same list with 'embedding' key added.
    """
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

        # Retry with exponential backoff (OpenAI 429/5xx are transient). On total
        # failure we RAISE rather than store a zero vector — a zero-vector chunk is
        # silent retrieval corruption (matches nothing / matches degenerately). The
        # caller marks the doc failed (no chunks written) so it's excluded from
        # retrieval and picked up by the retry-failed job.
        resp = None
        last_err = None
        for attempt in range(EMBED_MAX_RETRIES):
            try:
                t0 = time.time()
                resp = client.embeddings.create(
                    model      = EMBED_MODEL,
                    input      = texts,
                    dimensions = EMBED_DIM,
                )
                elapsed = time.time() - t0
                break
            except Exception as e:               # noqa: BLE001 — retry transient API errors
                last_err = e
                if attempt < EMBED_MAX_RETRIES - 1:
                    delay = EMBED_RETRY_BASE * (2 ** attempt)
                    log.warning(f"    Embed batch {b+1}/{n_batches} attempt {attempt+1} "
                                f"failed: {e} — retrying in {delay:.0f}s")
                    time.sleep(delay)
        if resp is None:
            raise RuntimeError(
                f"embedding batch {b+1}/{n_batches} failed after {EMBED_MAX_RETRIES} "
                f"attempts: {last_err}")

        used_tok = resp.usage.total_tokens
        cost     = used_tok * EMBED_PRICE
        total_tok += used_tok
        log.debug(f"    → {used_tok:,} tokens used, ${cost:.5f}, {elapsed:.1f}s")
        for i, item in enumerate(resp.data):
            c = dict(batch[i])
            c["embedding"] = item.embedding
            results.append(c)

    log.debug(f"    Total embedding tokens used: {total_tok:,}  "
              f"(${total_tok * EMBED_PRICE:.5f})")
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
    ingested_at  TIMESTAMP,
    -- P1 additions (also ALTER-added below for pre-existing DBs):
    exchange     VARCHAR,   -- NSE | BSE (source exchange)
    source       VARCHAR,   -- 'nse' | 'bse' | 'upload' | 'url'
    doc_s3_path  VARCHAR,   -- s3://<bucket>/docs/<exchange>/<symbol>/<doc_id>.pdf (original PDF)
    doc_bytes    BIGINT,    -- original PDF size in bytes (for the S3 skip/size-match dedup)
    -- Provenance (where/when/how each datum came from):
    fetched_at        TIMESTAMP,  -- when the source doc was downloaded
    content_sha256    VARCHAR,    -- sha256 of the original PDF bytes (integrity/dedup)
    extractor         VARCHAR,    -- text extractor used (e.g. 'pypdf')
    extractor_version VARCHAR,
    embed_model       VARCHAR,    -- embedding model + dims at ingest time
    embed_dim         INTEGER,
    embedded_at       TIMESTAMP,
    run_id            VARCHAR,    -- the data_runs job that produced this row
    pipeline_version  VARCHAR,    -- ingest code version marker
    quality_flag      VARCHAR     -- 'ok' | 'low_text' | … (retrieval-quality marker)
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

-- Idempotent migration for DBs created before the P1 columns existed.
ALTER TABLE doc_registry ADD COLUMN IF NOT EXISTS exchange    VARCHAR;
ALTER TABLE doc_registry ADD COLUMN IF NOT EXISTS source      VARCHAR;
ALTER TABLE doc_registry ADD COLUMN IF NOT EXISTS doc_s3_path VARCHAR;
ALTER TABLE doc_registry ADD COLUMN IF NOT EXISTS doc_bytes   BIGINT;
ALTER TABLE doc_registry ADD COLUMN IF NOT EXISTS fetched_at        TIMESTAMP;
ALTER TABLE doc_registry ADD COLUMN IF NOT EXISTS content_sha256    VARCHAR;
ALTER TABLE doc_registry ADD COLUMN IF NOT EXISTS extractor         VARCHAR;
ALTER TABLE doc_registry ADD COLUMN IF NOT EXISTS extractor_version VARCHAR;
ALTER TABLE doc_registry ADD COLUMN IF NOT EXISTS embed_model       VARCHAR;
ALTER TABLE doc_registry ADD COLUMN IF NOT EXISTS embed_dim         INTEGER;
ALTER TABLE doc_registry ADD COLUMN IF NOT EXISTS embedded_at       TIMESTAMP;
ALTER TABLE doc_registry ADD COLUMN IF NOT EXISTS run_id            VARCHAR;
ALTER TABLE doc_registry ADD COLUMN IF NOT EXISTS pipeline_version  VARCHAR;
ALTER TABLE doc_registry ADD COLUMN IF NOT EXISTS quality_flag      VARCHAR;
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


def process_doc(session, source: str, symbol: str, doc: dict, *,
                governor=None, client=None, dest_dir: Path, log: logging.Logger,
                extract_executor=None, lambda_extract=None) -> dict:
    """The composable per-document pipeline — identical on-box or inside the Lambda:
        acquire rate token → download → extract → chunk → embed → return a BUNDLE.

    It does NOT touch any DB (so it can run anywhere). The caller persists the bundle
    (an on-box DB insert via store_document, or an S3 result object for the Lambda
    dispatcher) and owns PDF archival + cleanup. A per-doc failure returns
    {"status": "failed", "error": ...} rather than raising, so one bad doc never
    aborts the batch. `source` ("nse"|"bse"|…) selects the rate-governor bucket;
    `session` is the source-appropriate requests.Session the caller created.
    """
    doc_id = make_doc_id(symbol, doc["doc_type"], doc["url"])
    bundle: dict = {"doc_id": doc_id, "symbol": symbol, "doc_meta": doc, "source": source}

    # 1) governed fetch — every request to the source goes through the token bucket
    if governor is not None and not governor.acquire(source):
        bundle.update(status="failed", error="rate-governor acquire timeout")
        return bundle
    pdf_paths = download_document(session, doc["url"], doc_id, dest_dir, log)
    if not pdf_paths:
        bundle.update(status="failed", error="download failed")
        return bundle
    bundle["pdf_paths"] = [str(p) for p in pdf_paths]
    fetched_at = datetime.now()                  # provenance: when we pulled it
    try:
        content_sha256 = hashlib.sha256(pdf_paths[0].read_bytes()).hexdigest()
    except Exception:  # noqa: BLE001
        content_sha256 = None

    # 2-4 ALT) off-box extract+embed via Lambda. The dispatcher's callback uploads the
    #    PDF to S3, invokes the era-docs-extract Lambda (which runs the SAME
    #    extract→chunk→embed code), and returns the embedded chunks. The on-box box
    #    thus only fetches (governed, single egress) — the CPU/embedding work is off-box.
    if lambda_extract is not None:
        res = lambda_extract(pdf_paths, doc_id, doc, content_sha256)
        if not res.get("ok"):
            bundle.update(status="failed", error=f"lambda: {res.get('error')}")
            return bundle
        chunks = res.get("chunks") or []
        bundle["pages"] = res.get("pages", 0)
        bundle["raw_tokens"] = res.get("raw_tokens", sum(c.get("tokens", 0) for c in chunks))
        if not chunks:
            bundle.update(status="failed", error="lambda: no chunks")
            return bundle
        import pypdf
        bundle["prov"] = {
            "fetched_at": fetched_at, "content_sha256": content_sha256,
            "extractor": res.get("extractor", "pypdf"),
            "extractor_version": getattr(pypdf, "__version__", None),
            "embed_model": EMBED_MODEL, "embed_dim": EMBED_DIM,
            "embedded_at": datetime.now(),
            "pipeline_version": res.get("pipeline_version", PIPELINE_VERSION),
            "quality_flag": "ok" if bundle["raw_tokens"] >= 50 else "low_text",
        }
        bundle.update(status="ok", chunks=chunks)
        return bundle

    # 2) extract (CPU-bound) — offload to the ProcessPool (breaks the GIL wall) when
    #    an executor is given (on-box), else inline (Lambda runs one doc per invocation).
    parts, pages = [], 0
    if extract_executor is not None:
        for fut in [extract_executor.submit(_extract_pdf_worker, str(pp)) for pp in pdf_paths]:
            t, p = fut.result()
            parts.append(t)
            pages += p
    else:
        for pp in pdf_paths:
            t, p = extract_text(pp, log)
            parts.append(t)
            pages += p
    text = "\n\n".join(parts)
    bundle["pages"] = pages
    if not text.strip():
        bundle.update(status="failed", error="no text extracted")
        return bundle
    bundle["raw_tokens"] = count_tokens(text)

    # 3) chunk + 4) embed (embed_chunks retries then RAISES on persistent failure —
    #    no zero-vectors; we turn that into a per-doc failure for the caller)
    chunks = chunk_text(text, doc_id, log)
    try:
        chunks = embed_chunks(chunks, client, log)
    except Exception as e:  # noqa: BLE001
        bundle.update(status="failed", error=f"embed: {e}")
        return bundle

    import pypdf  # for the extractor version (provenance)
    bundle["prov"] = {
        "fetched_at": fetched_at,
        "content_sha256": content_sha256,
        "extractor": "pypdf",
        "extractor_version": getattr(pypdf, "__version__", None),
        "embed_model": EMBED_MODEL,
        "embed_dim": EMBED_DIM,
        "embedded_at": datetime.now(),
        "pipeline_version": PIPELINE_VERSION,
        "quality_flag": "ok" if bundle.get("raw_tokens", 0) >= 50 else "low_text",
    }
    bundle.update(status="ok", chunks=chunks)
    return bundle


def store_document(conn, doc_id: str, symbol: str, doc_meta: dict,
                    pdf_path: Path, pages: int, raw_tokens: int,
                    chunks: list[dict], log: logging.Logger,
                    extra: dict | None = None):
    """Upsert doc_registry row + all chunks into DB.

    `extra` (optional, P1) carries provenance written to the new columns:
        {'exchange': 'NSE'|'BSE', 'source': 'nse'|'bse'|..., 'doc_s3_path': 's3://...',
         'doc_bytes': <int>}
    Defaults to None so single-symbol ingest (which doesn't set them) is unaffected.
    """
    now = datetime.now()
    extra = extra or {}

    # Upsert registry row
    conn.execute("""
        INSERT OR REPLACE INTO doc_registry
            (doc_id, symbol, doc_type, fiscal_year, doc_date, label, url,
             filename, pages, raw_tokens, chunks, status, error_msg, ingested_at,
             exchange, source, doc_s3_path, doc_bytes,
             fetched_at, content_sha256, extractor, extractor_version,
             embed_model, embed_dim, embedded_at, run_id, pipeline_version, quality_flag)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
    """, [
        doc_id, symbol, doc_meta["doc_type"], doc_meta.get("fiscal_year"),
        doc_meta.get("doc_date"), doc_meta.get("label"), doc_meta.get("url"),
        pdf_path.name, pages, raw_tokens, len(chunks), "ingested", None, now,
        extra.get("exchange"), extra.get("source"), extra.get("doc_s3_path"),
        extra.get("doc_bytes"),
        extra.get("fetched_at"), extra.get("content_sha256"), extra.get("extractor"),
        extra.get("extractor_version"), extra.get("embed_model"), extra.get("embed_dim"),
        extra.get("embedded_at"), extra.get("run_id"), extra.get("pipeline_version"),
        extra.get("quality_flag"),
    ])

    # Delete any existing chunks for this doc (idempotent re-ingest)
    conn.execute("DELETE FROM doc_chunks WHERE doc_id = ?", [doc_id])

    # Insert chunks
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


# ── Summary report ────────────────────────────────────────────────────────────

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

    embed_tok  = total_tokens  # approximate (embedding uses same tokenizer)
    embed_cost = embed_tok * EMBED_PRICE
    log.info(f"\n  Embedding tokens:  ~{embed_tok:,}")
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
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not key:
        # Try .env file in ERA/ parent dir
        env_file = BASE_DIR.parent / ".env"
        if env_file.exists():
            for line in env_file.read_text().splitlines():
                if line.startswith("OPENAI_API_KEY="):
                    key = line.split("=", 1)[1].strip()
                    break
    # Normalise whichever source: drop surrounding quotes + an inline '# comment'
    # (e.g. '...#Dev'). OpenAI keys never contain '#'; an unstripped marker → 401.
    key = key.strip().strip('"').strip("'").split("#", 1)[0].strip()
    if not key:
        log.error("OPENAI_API_KEY not set. Export it or add to ERA/.env")
        sys.exit(1)
    log.info(f"  OpenAI key: ...{key[-6:]}")
    return OpenAI(api_key=key)


def main():
    parser = argparse.ArgumentParser(description="Ingest NSE docs for one company")
    parser.add_argument("symbol", type=str, help="NSE symbol, e.g. TCS")
    parser.add_argument("--dry-run", action="store_true",
                        help="Discover URLs only — no download or embedding")
    parser.add_argument("--force", action="store_true",
                        help="Re-ingest even if already in DB")
    parser.add_argument("--skip-concalls", action="store_true",
                        help="Skip concall PDFs (faster test)")
    parser.add_argument("--db-path", type=str, default=None,
                        help="Override DB path (used by parallel bulk ingest)")
    parser.add_argument("--force-live-write", action="store_true",
                        help="Override the live-DB write guard (NOT recommended — "
                             "writes should go through the queue / trigger_job).")
    args   = parser.parse_args()
    symbol = args.symbol.strip().upper()

    # Allow caller to redirect writes to a per-symbol temp DB
    if args.db_path:
        global DB_PATH
        DB_PATH = Path(args.db_path)

    log    = setup_logging(symbol)

    # Guard: refuse a direct write to a LIVE DB (the worker/copy-swap owns it).
    # No-op when --db-path is a per-symbol temp / copy-swap scratch (not a live file).
    if not args.dry_run:
        try:
            import db_lock  # repo root on sys.path (added at module import)
            if db_lock.acquire_live_write_or_refuse(str(DB_PATH), force=args.force_live_write):
                log.info(f"  [lock] holding write lock on live DB {DB_PATH}")
        except Exception as e:  # noqa: BLE001 — LockBusy (refuse) or import issue
            log.error(str(e))
            sys.exit(2)

    client = None if args.dry_run else get_openai_client(log)
    conn   = None if args.dry_run else init_db(log)

    # ── Session ────────────────────────────────────────────────────────────────
    session = make_nse_session(log)
    time.sleep(0.5)

    # ── Discover all document URLs ─────────────────────────────────────────────
    log.info(f"\n{'─'*60}")
    log.info(f"  Discovering documents for {symbol}...")
    log.info(f"{'─'*60}")

    all_docs = []
    all_docs += fetch_annual_report_urls(session, symbol, log)
    time.sleep(0.5)
    # Investor presentations first so that, if a deck is also keyword-matched as a
    # concall/corp-ann, the URL-dedup below keeps the richer presentation typing.
    all_docs += fetch_investor_presentation_urls(session, symbol, log)
    time.sleep(0.5)
    if not args.skip_concalls:
        all_docs += fetch_concall_urls(session, symbol, log)
        time.sleep(0.5)
    all_docs += fetch_corp_ann_urls(session, symbol, log)

    # Dedup by attachment URL — the same PDF can surface under multiple filters
    # (e.g. a results deck matching both presentation and concall keywords). Keep
    # the first occurrence, which by ordering above prefers investor_presentation.
    seen_urls = set()
    deduped   = []
    for d in all_docs:
        u = (d.get("url") or "").split("?")[0].lower()
        if u and u in seen_urls:
            log.debug(f"  Dedup: dropping duplicate {d['doc_type']} URL {d['url']}")
            continue
        seen_urls.add(u)
        deduped.append(d)
    all_docs = deduped

    log.info(f"\n  Total documents discovered: {len(all_docs)}")
    log.info(f"  Breakdown:")
    for dt in ["annual_report", "investor_presentation", "concall", "corp_ann"]:
        n = sum(1 for d in all_docs if d["doc_type"] == dt)
        if n:
            log.info(f"    {dt:<20}: {n}")

    if args.dry_run:
        log.info("\n[DRY RUN] Stopping before download/embed.")
        log.info("Documents that would be ingested:")
        for d in all_docs:
            log.info(f"  [{d['doc_type']}] {d['label'][:70]}  →  {d['url']}")
        return

    # ── Process each document ──────────────────────────────────────────────────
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

        # Skip if already ingested (unless --force)
        if not args.force and conn and doc_already_ingested(conn, doc_id):
            log.info("  Already ingested — skipping (use --force to re-ingest)")
            results.append({"doc_type": doc["doc_type"], "status": "skipped",
                            "chunks": 0, "raw_tokens": 0, "pages": 0})
            continue

        # 1. Download (handles both PDF and ZIP)
        pdf_paths = download_document(session, doc["url"], doc_id, sym_dir, log)
        if not pdf_paths:
            log.warning("  FAILED: download — skipping this document")
            if conn:
                mark_failed(conn, doc_id, symbol, doc, None, "download failed", log)
            results.append({"doc_type": doc["doc_type"], "status": "failed",
                            "chunks": 0, "raw_tokens": 0, "pages": 0})
            time.sleep(1)
            continue

        # 2. Extract text — combine all PDFs (e.g. multi-file zip)
        combined_text  = []
        total_pages    = 0
        for pdf_path in pdf_paths:
            t, p = extract_text(pdf_path, log)
            combined_text.append(t)
            total_pages += p
        text       = "\n\n".join(combined_text)
        pages      = total_pages
        raw_tokens = count_tokens(text)
        log.info(f"  Text: {pages} pages across {len(pdf_paths)} file(s), "
                 f"{raw_tokens:,} tokens, {len(text):,} chars")

        if not text.strip():
            log.warning("  FAILED: no text extracted (scanned PDF?)")
            if conn:
                mark_failed(conn, doc_id, symbol, doc, pdf_path,
                             "no text extracted", log)
            results.append({"doc_type": doc["doc_type"], "status": "failed",
                            "chunks": 0, "raw_tokens": raw_tokens, "pages": pages})
            continue

        # 3. Chunk
        chunks = chunk_text(text, doc_id, log)
        log.info(f"  Chunks: {len(chunks)}")

        # 4. Embed — on total failure embed_chunks RAISES (never zero-vectors);
        #    mark the doc failed (no chunks written) instead of corrupting the store.
        log.info(f"  Embedding {len(chunks)} chunks via {EMBED_MODEL} ({EMBED_DIM}d)...")
        t0 = time.time()
        try:
            chunks = embed_chunks(chunks, client, log)
        except Exception as exc:                 # noqa: BLE001
            log.error(f"  FAILED: embedding — {exc}")
            if conn:
                mark_failed(conn, doc_id, symbol, doc, pdf_paths[0], f"embed: {exc}", log)
            results.append({"doc_type": doc["doc_type"], "status": "failed",
                            "chunks": 0, "raw_tokens": raw_tokens, "pages": pages})
            continue
        embed_secs = time.time() - t0
        chunk_tokens = sum(c["tokens"] for c in chunks)
        embed_cost   = chunk_tokens * EMBED_PRICE
        log.info(f"  Embedded: {chunk_tokens:,} tokens  |  ${embed_cost:.5f}  |  {embed_secs:.1f}s")

        # 5. Store
        store_document(conn, doc_id, symbol, doc, pdf_paths[0],
                        pages, raw_tokens, chunks, log)
        log.info(f"  ✓ Stored in DB: {len(chunks)} chunks")

        results.append({
            "doc_type": doc["doc_type"], "status": "ingested",
            "chunks": len(chunks), "raw_tokens": raw_tokens, "pages": pages,
        })

        time.sleep(0.5)  # polite pause between docs

    # ── Summary ────────────────────────────────────────────────────────────────
    elapsed = time.time() - start_ts
    log.info(f"\n  Total wall time: {elapsed:.0f}s ({elapsed/60:.1f} min)")
    print_summary(symbol, results, log)

    if conn:
        conn.close()


if __name__ == "__main__":
    main()
