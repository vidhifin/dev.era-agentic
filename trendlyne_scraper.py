"""
trendlyne_scraper.py — Trendlyne broker recommendation ingestion for ERA India.

Discovers Trendlyne internal IDs for NSE tickers, then scrapes broker
recommendations (Buy/Hold/Sell, target price, broker name) for the last 30 days.
Stores everything in in_guidance.duckdb alongside the yfinance analyst estimates.

Tables created:
  trendlyne_ids             (symbol, trendlyne_id, slug, discovered_at)
  broker_recommendations    (symbol, report_date, broker, recommendation,
                             target_price, ltp, upside_pct, summary,
                             pdf_url, fetched_at)

Usage:
  python3 trendlyne_scraper.py --build             # full pre-build for all ~2393 companies
  python3 trendlyne_scraper.py --symbol HDFCBANK   # single company
  python3 trendlyne_scraper.py --status            # show DB stats
  python3 trendlyne_scraper.py --discover-ids      # only run the ID discovery step
  python3 trendlyne_scraper.py --fetch-reports     # only fetch reports (IDs must exist)

Notes:
  - ID discovery paginates /research-reports/all/ (covers all companies with actual
    broker coverage — which is exactly the set we care about).
  - Per-company report pages are fetched individually for the last 30 days.
  - Rate limit: ~1.5s between requests (polite scraping).
  - Trendlyne does NOT require login for report metadata (title, rec, target, broker).
  - Run with ERA server stopped if possible (avoids DuckDB write-lock conflicts).
"""

from __future__ import annotations

import argparse
import queue
import re
import sys
import threading
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import duckdb
import requests
from bs4 import BeautifulSoup

# ── Cutoff: 1st of the previous calendar month ────────────────────────────────
def _reports_cutoff() -> str:
    """
    Returns the cutoff date as 'YYYY-MM-DD': the 1st of the previous month.
    On 21 May 2026 → '2026-04-01'  (shows all of April + May to date).
    On 5 Jan 2027  → '2026-12-01'  (wraps year correctly).
    """
    today = date.today()
    if today.month == 1:
        return date(today.year - 1, 12, 1).isoformat()
    return date(today.year, today.month - 1, 1).isoformat()


# ── Paths ─────────────────────────────────────────────────────────────────────
_DB_PATH = Path(__file__).parent / "in_guidance.duckdb"
_INDIA_DB = Path(__file__).parent / "india_market.duckdb"

# ── Config ────────────────────────────────────────────────────────────────────
SCRAPE_DELAY   = 1.5          # seconds between requests
MAX_PAGES      = 200          # pages of /research-reports/all/ to walk for ID discovery
REPORTS_WINDOW = 30           # days: fallback — actual cutoff uses _reports_cutoff()
BASE_URL       = "https://trendlyne.com"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Referer": "https://trendlyne.com/research-reports/all/",
}

# Recommendation normalisation
_REC_MAP = {
    "buy":         "Buy",
    "strong buy":  "Strong Buy",
    "outperform":  "Buy",
    "accumulate":  "Buy",
    "add":         "Buy",
    "hold":        "Hold",
    "neutral":     "Hold",
    "reduce":      "Sell",
    "sell":        "Sell",
    "underperform":"Sell",
    "avoid":       "Sell",
}


# ══════════════════════════════════════════════════════════════════════════════
#  DB helpers
# ══════════════════════════════════════════════════════════════════════════════

def _con() -> duckdb.DuckDBPyConnection:
    """Return a writable connection to in_guidance.duckdb."""
    return duckdb.connect(str(_DB_PATH))


def _ensure_tables(con: duckdb.DuckDBPyConnection) -> None:
    con.execute("""
        CREATE TABLE IF NOT EXISTS trendlyne_ids (
            symbol        VARCHAR PRIMARY KEY,
            trendlyne_id  VARCHAR NOT NULL,
            slug          VARCHAR,
            discovered_at TIMESTAMP
        )
    """)
    con.execute("""
        CREATE TABLE IF NOT EXISTS broker_recommendations (
            symbol         VARCHAR NOT NULL,
            report_date    DATE    NOT NULL,
            broker         VARCHAR NOT NULL,
            recommendation VARCHAR,
            target_price   DOUBLE,
            ltp            DOUBLE,
            upside_pct     DOUBLE,
            summary        VARCHAR,
            pdf_url        VARCHAR,
            fetched_at     TIMESTAMP,
            PRIMARY KEY (symbol, report_date, broker)
        )
    """)
    con.commit()


def _upsert_id(con, symbol: str, tl_id: str, slug: str) -> None:
    con.execute("""
        INSERT INTO trendlyne_ids (symbol, trendlyne_id, slug, discovered_at)
        VALUES (?, ?, ?, NOW())
        ON CONFLICT (symbol) DO UPDATE SET
            trendlyne_id  = excluded.trendlyne_id,
            slug          = excluded.slug,
            discovered_at = excluded.discovered_at
    """, [symbol, tl_id, slug])


def _upsert_rec(con, row: dict) -> None:
    con.execute("""
        INSERT INTO broker_recommendations
            (symbol, report_date, broker, recommendation,
             target_price, ltp, upside_pct, summary, pdf_url, fetched_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NOW())
        ON CONFLICT (symbol, report_date, broker) DO UPDATE SET
            recommendation = excluded.recommendation,
            target_price   = excluded.target_price,
            ltp            = excluded.ltp,
            upside_pct     = excluded.upside_pct,
            summary        = excluded.summary,
            pdf_url        = excluded.pdf_url,
            fetched_at     = excluded.fetched_at
    """, [
        row["symbol"], row["report_date"], row["broker"],
        row.get("recommendation"), row.get("target_price"),
        row.get("ltp"), row.get("upside_pct"),
        row.get("summary"), row.get("pdf_url"),
    ])


# ══════════════════════════════════════════════════════════════════════════════
#  HTTP helpers  — single shared session, warmed up once on the main thread
# ══════════════════════════════════════════════════════════════════════════════

_session = requests.Session()
_session.headers.update(HEADERS)
_session_lock = threading.Lock()   # serialise concurrent requests


def _warmup_session() -> None:
    """
    Visit the Trendlyne homepage once so the session gets cookies.
    Must be called from the main thread before spawning workers.
    """
    try:
        r = _session.get(f"{BASE_URL}/", timeout=10)
        print(f"[warmup] Session ready (status {r.status_code})", flush=True)
    except Exception as e:
        print(f"[warmup] Warning: {e}", flush=True)


def _get(url: str, retries: int = 2) -> Optional[requests.Response]:
    """
    GET url with retry. Serialises concurrent requests through a lock so the
    shared session stays consistent across threads.
    Non-retryable: 403, 404, 405. Rate-limit: 429 backs off and retries.
    """
    referer = BASE_URL + "/research-reports/all/"
    for attempt in range(retries):
        try:
            with _session_lock:
                r = _session.get(url, timeout=15, headers={"Referer": referer})
            if r.status_code == 200:
                return r
            if r.status_code == 429:
                wait = 15 * (attempt + 1)
                print(f"  [rate-limit] 429 — sleeping {wait}s", flush=True)
                time.sleep(wait)
            elif r.status_code in (403, 404, 405):
                return None
            else:
                print(f"  [http] {r.status_code} on {url}", flush=True)
                time.sleep(3)
        except requests.RequestException as e:
            print(f"  [req-err] {e}", flush=True)
            time.sleep(3)
    return None


# ══════════════════════════════════════════════════════════════════════════════
#  ID discovery — paginate /research-reports/all/
# ══════════════════════════════════════════════════════════════════════════════

_ID_RE = re.compile(r"/research-reports/stock/(\d+)/([A-Z0-9&\-\.]+)/([^/]+)/")


def _parse_ids_from_page(html: str) -> list[tuple[str, str, str]]:
    """Return list of (trendlyne_id, symbol, slug) tuples from a page."""
    results = []
    seen = set()
    for m in _ID_RE.finditer(html):
        tl_id, sym, slug = m.group(1), m.group(2), m.group(3)
        # Skip index entries (NIFTY, BANKNIFTY, SEC* sector codes)
        if sym.startswith("SEC") or sym in ("NIFTY", "BANKNIFTY", "NIFTYMID"):
            continue
        key = (tl_id, sym)
        if key not in seen:
            seen.add(key)
            results.append((tl_id, sym, slug))
    return results


def discover_ids_from_all_page(con: duckdb.DuckDBPyConnection,
                                max_pages: int = MAX_PAGES) -> int:
    """
    Paginate /research-reports/all/ and store ticker→ID mappings.
    Returns number of new/updated IDs discovered.
    """
    total_new = 0
    cutoff_str = _reports_cutoff()
    cutoff = datetime.strptime(cutoff_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)

    for page in range(1, max_pages + 1):
        url = f"{BASE_URL}/research-reports/all/?page={page}"
        print(f"[discover] Page {page}/{max_pages} — {url}", flush=True)

        r = _get(url)
        if r is None:
            print(f"[discover] Got None response on page {page}, stopping.", flush=True)
            break

        entries = _parse_ids_from_page(r.text)
        if not entries:
            print(f"[discover] No entries on page {page}, stopping pagination.", flush=True)
            break

        # Check if page has gone beyond our report window by looking at dates
        soup = BeautifulSoup(r.text, "html.parser")
        date_tags = soup.find_all(string=re.compile(r"\d{2} \w{3} \d{4}"))
        if date_tags:
            oldest_date_str = date_tags[-1].strip() if isinstance(date_tags[-1], str) else ""
            try:
                oldest_date = datetime.strptime(oldest_date_str, "%d %b %Y").replace(tzinfo=timezone.utc)
                if oldest_date < cutoff:
                    # Store what we found on this page then stop
                    for tl_id, sym, slug in entries:
                        _upsert_id(con, sym, tl_id, slug)
                        total_new += 1
                    con.commit()
                    print(f"[discover] Oldest date {oldest_date_str} before cutoff {cutoff_str}. Done.", flush=True)
                    break
            except ValueError:
                pass

        for tl_id, sym, slug in entries:
            _upsert_id(con, sym, tl_id, slug)
            total_new += 1

        con.commit()
        print(f"  → {len(entries)} IDs found on page {page} (total so far: {total_new})", flush=True)
        time.sleep(SCRAPE_DELAY)

    return total_new


def discover_id_for_symbol(con: duckdb.DuckDBPyConnection,
                            symbol: str) -> Optional[str]:
    """
    Try to discover Trendlyne ID for a single NSE ticker using four strategies:
      1. Fetch /research-reports/post/{symbol}/ — follows redirect containing ID
      2. Trendlyne search-suggest JSON API
      3. Scan /research-reports/all/ pages 1-5 for the ticker
      4. Fetch /equity/{symbol}/ and scan page source
    Returns the trendlyne_id string if found, else None.
    """

    # ── Strategy 1: research-reports/post redirect ────────────────────────────
    # URL like https://trendlyne.com/research-reports/post/HDFCBANK/ redirects to
    # https://trendlyne.com/research-reports/post/HDFCBANK/533/hdfc-bank-ltd/
    url1 = f"{BASE_URL}/research-reports/post/{symbol}/"
    print(f"[discover] Strategy 1 — post redirect: {url1}", flush=True)
    r1 = _get(url1)
    if r1 is not None:
        # Check the final URL after redirects
        final_url = r1.url
        m = re.search(r"/research-reports/post/" + re.escape(symbol) + r"/(\d+)/([^/]+)/",
                      final_url, re.IGNORECASE)
        if m:
            tl_id, slug = m.group(1), m.group(2)
            print(f"[discover] Found via redirect: id={tl_id} slug={slug}", flush=True)
            _upsert_id(con, symbol, tl_id, slug)
            con.commit()
            return tl_id
        # Also scan page body for the stock link
        m2 = re.search(
            r"/research-reports/stock/(\d+)/" + re.escape(symbol) + r"/([^/\"]+)/",
            r1.text, re.IGNORECASE
        )
        if m2:
            tl_id, slug = m2.group(1), m2.group(2)
            print(f"[discover] Found in post-page body: id={tl_id}", flush=True)
            _upsert_id(con, symbol, tl_id, slug)
            con.commit()
            return tl_id

    time.sleep(SCRAPE_DELAY)

    # ── Strategy 2: Trendlyne search-suggest API ──────────────────────────────
    # Trendlyne's autocomplete endpoint returns JSON with id/symbol pairs
    for search_url in [
        f"{BASE_URL}/api/search-suggest/?q={symbol}",
        f"{BASE_URL}/search-suggest/?query={symbol}",
        f"{BASE_URL}/ajax/search/?query={symbol}&format=json",
    ]:
        print(f"[discover] Strategy 2 — search API: {search_url}", flush=True)
        try:
            rs = _session.get(search_url, timeout=8)
            if rs.status_code == 200 and rs.headers.get("content-type", "").startswith("application/json"):
                data = rs.json()
                # Handle various JSON shapes Trendlyne might return
                items = data if isinstance(data, list) else data.get("results", data.get("data", []))
                for item in (items if isinstance(items, list) else []):
                    sym_check = (item.get("symbol") or item.get("ticker") or "").upper()
                    if sym_check == symbol:
                        tl_id = str(item.get("id") or item.get("pk") or "")
                        slug  = item.get("slug") or symbol.lower()
                        if tl_id.isdigit():
                            print(f"[discover] Found via search API: id={tl_id}", flush=True)
                            _upsert_id(con, symbol, tl_id, slug)
                            con.commit()
                            return tl_id
        except Exception:
            pass
        time.sleep(0.5)

    # ── Strategy 3: Scan first 5 pages of /research-reports/all/ ─────────────
    print(f"[discover] Strategy 3 — scan all-reports pages for {symbol}", flush=True)
    for page in range(1, 6):
        url3 = f"{BASE_URL}/research-reports/all/?page={page}"
        r3 = _get(url3)
        if r3 is None:
            break
        m3 = re.search(
            r"/research-reports/stock/(\d+)/" + re.escape(symbol) + r"/([^/\"]+)/",
            r3.text, re.IGNORECASE
        )
        if m3:
            tl_id, slug = m3.group(1), m3.group(2)
            print(f"[discover] Found on all-reports page {page}: id={tl_id}", flush=True)
            _upsert_id(con, symbol, tl_id, slug)
            con.commit()
            return tl_id
        time.sleep(SCRAPE_DELAY)

    # ── Strategy 4: Equity page deep scan ────────────────────────────────────
    url4 = f"{BASE_URL}/equity/{symbol}/"
    print(f"[discover] Strategy 4 — equity page: {url4}", flush=True)
    r4 = _get(url4)
    if r4 is not None:
        # Any /research-reports/stock/{id}/{symbol}/ in the page
        m4 = re.search(
            r"/research-reports/stock/(\d+)/" + re.escape(symbol) + r"/([^/\"']+)/",
            r4.text, re.IGNORECASE
        )
        if m4:
            tl_id, slug = m4.group(1), m4.group(2)
            _upsert_id(con, symbol, tl_id, slug)
            con.commit()
            return tl_id
        # data-pk / data-id / data-stockid attributes
        soup4 = BeautifulSoup(r4.text, "html.parser")
        for attr_name in ("data-pk", "data-id", "data-stockid", "data-stock-id"):
            el = soup4.find(attrs={attr_name: True})
            if el:
                tl_id = el.get(attr_name, "")
                if tl_id.isdigit():
                    _upsert_id(con, symbol, tl_id, symbol.lower())
                    con.commit()
                    return tl_id

    print(f"[discover] All strategies exhausted for {symbol} — ID not found", flush=True)
    return None


# ══════════════════════════════════════════════════════════════════════════════
#  Report fetching — per-stock page
# ══════════════════════════════════════════════════════════════════════════════

_DATE_RE = re.compile(r"\b(\d{2} \w{3} \d{4})\b")

_MONTH_MAP = {
    "jan": "Jan", "feb": "Feb", "mar": "Mar", "apr": "Apr",
    "may": "May", "jun": "Jun", "jul": "Jul", "aug": "Aug",
    "sep": "Sep", "oct": "Oct", "nov": "Nov", "dec": "Dec",
}


def _parse_date(s: str) -> Optional[str]:
    """Parse '08 Apr 2026' → '2026-04-08'. Returns None on failure."""
    s = s.strip()
    try:
        return datetime.strptime(s, "%d %b %Y").strftime("%Y-%m-%d")
    except ValueError:
        pass
    # Try normalising month case
    parts = s.split()
    if len(parts) == 3:
        parts[1] = _MONTH_MAP.get(parts[1].lower(), parts[1])
        try:
            return datetime.strptime(" ".join(parts), "%d %b %Y").strftime("%Y-%m-%d")
        except ValueError:
            pass
    return None


def _normalise_rec(raw: str) -> str:
    """Normalise recommendation string to Buy / Hold / Sell / Strong Buy."""
    key = raw.strip().lower()
    return _REC_MAP.get(key, raw.strip().title())


def _safe_float(s) -> Optional[float]:
    if s is None:
        return None
    try:
        return float(str(s).replace(",", "").strip())
    except (ValueError, TypeError):
        return None


def _parse_reports_page(html: str, symbol: str,
                         cutoff_date: str) -> list[dict]:
    """
    Parse the per-stock research-reports page HTML and extract report rows.
    Returns list of dicts with keys: symbol, report_date, broker,
    recommendation, target_price, ltp, upside_pct, summary, pdf_url.
    """
    soup = BeautifulSoup(html, "html.parser")
    rows = []

    # Each report card on the per-stock page has a specific structure.
    # We look for table rows or card divs that contain the key fields.
    # The structure seen from /research-reports/all/ page:
    # - Date string (DD Mon YYYY)
    # - Company link (we already know the company)
    # - Broker link
    # - Target price
    # - Upside %
    # - Recommendation (Buy/Hold/Sell)
    # - PDF link

    # Try table-based layout first (most likely on per-stock page)
    table = soup.find("table")
    if table:
        for tr in table.find_all("tr"):
            cells = tr.find_all("td")
            if len(cells) < 4:
                continue
            row = _parse_table_row(cells, symbol, cutoff_date)
            if row:
                rows.append(row)
        if rows:
            return rows

    # Fallback: card/div based layout — look for divs with date + broker + rec
    cards = soup.find_all("div", class_=re.compile(r"research.report|report.card|report.row", re.I))
    for card in cards:
        row = _parse_card(card, symbol, cutoff_date)
        if row:
            rows.append(row)

    return rows


def _parse_table_row(cells, symbol: str, cutoff_date: str) -> Optional[dict]:
    """
    Parse one <tr> from a Trendlyne per-stock research-reports table.

    Confirmed column layout (from page inspection):
      Col 0:  empty
      Col 1:  Date (DD Mon YYYY)
      Col 2:  Company name link — ALWAYS SKIP (it's the stock, not the broker)
      Col 3:  Broker name (link to /research-reports/broker/) OR "Consensus" entry
      Col 4:  LTP (current market price)
      Col 5:  Target price
      Col 6:  Previous close + % change — skip
      Col 7:  Upside %
      Col 8:  Recommendation (Buy / Hold / Sell)
      Col 9:  pdf / post / cache action links
      Col 10: empty
      Col 11: Expanded details — PDF link + report title + summary snippet
    """
    if len(cells) < 9:
        return None

    # Col 1 → date
    report_date = None
    m = _DATE_RE.search(cells[1].get_text(strip=True))
    if m:
        report_date = _parse_date(m.group(1))
    if not report_date or report_date < cutoff_date:
        return None

    # Col 3 → broker  (Col 2 is always the company name — never touch it)
    broker = None
    broker_cell = cells[3]
    broker_link = broker_cell.find("a", href=re.compile(r"/research-reports/broker/", re.I))
    if broker_link:
        broker = broker_link.get_text(strip=True)
    else:
        # Special case: Trendlyne's own "Consensus Share Price Target" row
        consensus_link = broker_cell.find("a", href=re.compile(r"/consensus-estimates/", re.I))
        if consensus_link:
            broker = "Consensus"

    if not broker:
        return None   # Unknown broker — skip rather than store garbage

    # Col 4 → LTP,  Col 5 → Target
    ltp          = _safe_float(cells[4].get_text(strip=True)) if len(cells) > 4 else None
    target_price = _safe_float(cells[5].get_text(strip=True)) if len(cells) > 5 else None

    # Col 7 → Upside %  (plain number, no % sign on this page)
    upside_pct = None
    if len(cells) > 7:
        up_text = cells[7].get_text(strip=True)
        upside_pct = _safe_float(up_text)

    # Col 8 → Recommendation
    rec_raw = None
    if len(cells) > 8:
        rec_text = cells[8].get_text(strip=True).lower().strip()
        if rec_text in _REC_MAP:
            rec_raw = _normalise_rec(rec_text)
        else:
            for key in sorted(_REC_MAP, key=len, reverse=True):
                if key in rec_text:
                    rec_raw = _normalise_rec(key)
                    break

    # Col 11 → PDF link + summary snippet
    pdf_url = None
    summary = None
    if len(cells) > 11:
        detail_cell = cells[11]
        pdf_link = detail_cell.find("a", href=re.compile(r"/get-document/post/pdf/"))
        if pdf_link:
            pdf_url = pdf_link.get("href", "")
            if pdf_url and not pdf_url.startswith("http"):
                pdf_url = BASE_URL + pdf_url
        # Summary: last text node in the cell (after broker name)
        texts = [t.strip() for t in detail_cell.strings if t.strip()]
        # Filter out social/share noise and keep the descriptive snippet
        skip = {"Broker Report", "Share on", "Alert", broker}
        kept = [t for t in texts if t not in skip and len(t) > 20]
        if kept:
            summary = kept[-1][:250]  # last non-trivial text = body snippet

    return {
        "symbol":         symbol,
        "report_date":    report_date,
        "broker":         broker,
        "recommendation": rec_raw,
        "target_price":   target_price,
        "ltp":            ltp,
        "upside_pct":     upside_pct,
        "summary":        summary,
        "pdf_url":        pdf_url,
    }


def _parse_card(card, symbol: str, cutoff_date: str) -> Optional[dict]:
    """Parse a card/div style report entry."""
    text = card.get_text(separator=" ", strip=True)

    m = _DATE_RE.search(text)
    if not m:
        return None
    report_date = _parse_date(m.group(1))
    if not report_date or report_date < cutoff_date:
        return None

    broker_link = card.find("a", href=re.compile(r"/research-reports/broker/"))
    broker = broker_link.get_text(strip=True) if broker_link else None
    if not broker:
        return None

    # Target price
    target_price = None
    m2 = re.search(r"[Tt]arget[:\s]*([\d,]+\.?\d*)", text)
    if m2:
        target_price = _safe_float(m2.group(1))

    # Upside
    upside_pct = None
    m3 = re.search(r"([\-\d.]+)%", text)
    if m3:
        upside_pct = _safe_float(m3.group(1))

    # Recommendation
    rec_raw = None
    for key in _REC_MAP:
        if key in text.lower():
            rec_raw = _normalise_rec(key)
            break

    # PDF
    pdf_url = None
    pdf_link = card.find("a", href=re.compile(r"\.pdf|/get-document/"))
    if pdf_link:
        pdf_url = pdf_link.get("href", "")
        if pdf_url and not pdf_url.startswith("http"):
            pdf_url = BASE_URL + pdf_url

    return {
        "symbol":         symbol,
        "report_date":    report_date,
        "broker":         broker,
        "recommendation": rec_raw,
        "target_price":   target_price,
        "ltp":            None,
        "upside_pct":     upside_pct,
        "summary":        None,
        "pdf_url":        pdf_url,
    }


def _fetch_and_parse(symbol: str, tl_id: str, slug: str) -> list[dict]:
    """
    Fetch + parse a per-stock reports page. Thread-safe: no DB access.
    Returns a (possibly empty) list of parsed report dicts.
    """
    cutoff_date = _reports_cutoff()
    url = f"{BASE_URL}/research-reports/stock/{tl_id}/{symbol}/{slug}/"
    r = _get(url)
    if r is None:
        return []
    rows = _parse_reports_page(r.text, symbol, cutoff_date)
    return rows


def fetch_reports_for_symbol(con: duckdb.DuckDBPyConnection,
                              symbol: str,
                              tl_id: str,
                              slug: str) -> int:
    """
    Fetch broker reports from Trendlyne per-stock page (single-threaded path).
    Returns number of reports inserted/updated.
    """
    print(f"  [reports] Fetching {symbol} (id={tl_id})", flush=True)
    rows = _fetch_and_parse(symbol, tl_id, slug)
    if not rows:
        print(f"  [reports] {symbol}: 0 rows (nothing in window)", flush=True)
        return 0
    count = 0
    for row in rows:
        try:
            _upsert_rec(con, row)
            count += 1
        except Exception as e:
            print(f"  [reports] upsert error for {symbol}: {e}", flush=True)
    con.commit()
    print(f"  [reports] {symbol}: {count} report(s) stored", flush=True)
    return count


# ══════════════════════════════════════════════════════════════════════════════
#  Prune old records
# ══════════════════════════════════════════════════════════════════════════════

def prune_old_records(con: duckdb.DuckDBPyConnection) -> int:
    """Remove broker_recommendations before the start of the previous calendar month."""
    cutoff = _reports_cutoff()
    result = con.execute(
        "SELECT COUNT(*) FROM broker_recommendations WHERE report_date < ?", [cutoff]
    ).fetchone()[0]
    con.execute("DELETE FROM broker_recommendations WHERE report_date < ?", [cutoff])
    con.commit()
    print(f"[prune] Deleted {result} records older than {cutoff}", flush=True)
    return result


# ══════════════════════════════════════════════════════════════════════════════
#  Status report
# ══════════════════════════════════════════════════════════════════════════════

def show_status(con: duckdb.DuckDBPyConnection) -> None:
    print("\n=== Trendlyne DB Status ===")

    tables = [r[0] for r in con.execute("SHOW TABLES").fetchall()]

    if "trendlyne_ids" in tables:
        n = con.execute("SELECT COUNT(*) FROM trendlyne_ids").fetchone()[0]
        print(f"  trendlyne_ids:          {n:>6} companies mapped")
    else:
        print("  trendlyne_ids:          (table not yet created)")

    if "broker_recommendations" in tables:
        total = con.execute("SELECT COUNT(*) FROM broker_recommendations").fetchone()[0]
        symbols = con.execute("SELECT COUNT(DISTINCT symbol) FROM broker_recommendations").fetchone()[0]
        cutoff = _reports_cutoff()
        fresh = con.execute(
            "SELECT COUNT(*) FROM broker_recommendations WHERE report_date >= ?", [cutoff]
        ).fetchone()[0]
        buys = con.execute(
            "SELECT COUNT(*) FROM broker_recommendations WHERE recommendation IN ('Buy','Strong Buy') AND report_date >= ?", [cutoff]
        ).fetchone()[0]
        holds = con.execute(
            "SELECT COUNT(*) FROM broker_recommendations WHERE recommendation = 'Hold' AND report_date >= ?", [cutoff]
        ).fetchone()[0]
        sells = con.execute(
            "SELECT COUNT(*) FROM broker_recommendations WHERE recommendation = 'Sell' AND report_date >= ?", [cutoff]
        ).fetchone()[0]
        print(f"  broker_recommendations: {total:>6} total rows / {symbols} companies")
        print(f"    Since {cutoff}:      {fresh:>6} rows")
        print(f"    Buy / Hold / Sell:    {buys} / {holds} / {sells}")

        print(f"\n  Top 10 brokers by report count (since {cutoff}):")
        rows = con.execute("""
            SELECT broker, COUNT(*) as n
            FROM broker_recommendations
            WHERE report_date >= ?
            GROUP BY broker ORDER BY n DESC LIMIT 10
        """, [cutoff]).fetchall()
        for broker, n in rows:
            print(f"    {broker:<35} {n}")
    else:
        print("  broker_recommendations: (table not yet created)")

    print()


# ══════════════════════════════════════════════════════════════════════════════
#  Main orchestration
# ══════════════════════════════════════════════════════════════════════════════

def _get_all_symbols() -> list[str]:
    """Load all NSE symbols from india_market.duckdb."""
    if not _INDIA_DB.exists():
        print(f"[warn] india_market.duckdb not found at {_INDIA_DB}", flush=True)
        return []
    try:
        con = duckdb.connect(str(_INDIA_DB), read_only=True)
        rows = con.execute("SELECT symbol FROM companies ORDER BY symbol").fetchall()
        return [r[0] for r in rows]
    except Exception as e:
        print(f"[warn] Could not read companies: {e}", flush=True)
        return []


def run_build(con: duckdb.DuckDBPyConnection,
              discover_only: bool = False,
              reports_only: bool = False,
              workers: int = 3) -> None:
    """
    Full pre-build: ID discovery + parallel report fetching.

    workers=3 runs 3 HTTP fetchers concurrently (each with its own 1.5s delay),
    giving ~3× speedup while staying polite to Trendlyne. DB writes are always
    single-threaded (main thread drains a queue).
    """
    _ensure_tables(con)

    if not reports_only:
        print("\n── Phase 1: ID discovery via /research-reports/all/ pagination ──")
        n = discover_ids_from_all_page(con)
        print(f"\n  ✓ {n} IDs discovered/updated from all-reports page")

    if not discover_only:
        id_rows = con.execute(
            "SELECT symbol, trendlyne_id, slug FROM trendlyne_ids"
        ).fetchall()
        id_map = list(id_rows)  # [(sym, tid, slug), ...]

        print(f"\n── Phase 2: Fetch reports for {len(id_map)} companies ({workers} parallel workers) ──")
        _warmup_session()   # establish session cookies before spawning workers
        prune_old_records(con)

        # Work queue: each item is (index, symbol, tl_id, slug)
        work_q: queue.Queue = queue.Queue()
        for i, (sym, tid, slug) in enumerate(id_map, 1):
            work_q.put((i, sym, tid, slug or sym.lower()))

        # Result queue: each item is (symbol, [row_dicts]) or None (sentinel)
        result_q: queue.Queue = queue.Queue()
        total_companies = len(id_map)
        _print_lock = threading.Lock()

        def worker():
            while True:
                try:
                    i, sym, tid, slug = work_q.get(timeout=2)
                except queue.Empty:
                    break
                with _print_lock:
                    print(f"  [{i}/{total_companies}] Fetching {sym}", flush=True)
                rows = _fetch_and_parse(sym, tid, slug)
                result_q.put((sym, rows))
                work_q.task_done()
                time.sleep(SCRAPE_DELAY)  # polite per-worker delay

        # Start worker threads — stagger by 2s so they don't all hit Trendlyne at once
        threads = []
        for i in range(workers):
            t = threading.Thread(target=worker, daemon=True)
            threads.append(t)
            t.start()
            if i < workers - 1:
                time.sleep(2.0)

        # Main thread: drain result queue and write to DB
        total_reports = 0
        done = 0
        while done < total_companies:
            try:
                sym, rows = result_q.get(timeout=30)
            except queue.Empty:
                # Check if all workers have finished
                if not any(t.is_alive() for t in threads):
                    break
                continue
            count = 0
            for row in rows:
                try:
                    _upsert_rec(con, row)
                    count += 1
                except Exception as e:
                    with _print_lock:
                        print(f"  [db-err] {sym}: {e}", flush=True)
            if count:
                con.commit()
            total_reports += count
            done += 1
            if count:
                with _print_lock:
                    print(f"  ✓ {sym}: {count} report(s)", flush=True)

        for t in threads:
            t.join()

        print(f"\n  ✓ {total_reports} broker report(s) stored across {total_companies} companies")


def run_symbol(con: duckdb.DuckDBPyConnection, symbol: str) -> None:
    """Fetch/update a single company."""
    _ensure_tables(con)
    sym = symbol.upper().strip()

    # Look up existing ID
    row = con.execute(
        "SELECT trendlyne_id, slug FROM trendlyne_ids WHERE symbol = ?", [sym]
    ).fetchone()

    if row:
        tl_id, slug = row
        print(f"[{sym}] Using cached ID={tl_id}", flush=True)
    else:
        print(f"[{sym}] No cached ID — attempting discovery...", flush=True)
        tl_id = discover_id_for_symbol(con, sym)
        if not tl_id:
            print(f"[{sym}] Could not find Trendlyne ID. Try running --build first.", flush=True)
            return
        row = con.execute(
            "SELECT trendlyne_id, slug FROM trendlyne_ids WHERE symbol = ?", [sym]
        ).fetchone()
        tl_id, slug = row

    n = fetch_reports_for_symbol(con, sym, tl_id, slug or sym.lower())
    print(f"[{sym}] Done — {n} report(s) stored/updated.")


# ══════════════════════════════════════════════════════════════════════════════
#  CLI
# ══════════════════════════════════════════════════════════════════════════════

def main() -> None:
    parser = argparse.ArgumentParser(description="Trendlyne broker recommendation scraper")
    grp = parser.add_mutually_exclusive_group(required=True)
    grp.add_argument("--build",          action="store_true", help="Full build: ID discovery + all reports")
    grp.add_argument("--symbol",         metavar="TICKER",    help="Update single symbol")
    grp.add_argument("--status",         action="store_true", help="Show DB stats")
    grp.add_argument("--discover-ids",   action="store_true", help="Only run ID discovery step")
    grp.add_argument("--fetch-reports",  action="store_true", help="Only fetch reports (IDs must exist)")
    parser.add_argument("--workers",     type=int, default=3,
                        help="Parallel HTTP workers for Phase 2 (default: 3, max recommended: 5)")
    args = parser.parse_args()

    con = _con()

    if args.status:
        show_status(con)
    elif args.build:
        run_build(con, workers=args.workers)
    elif args.discover_ids:
        _ensure_tables(con)
        n = discover_ids_from_all_page(con)
        print(f"\nDone. {n} IDs discovered/updated.")
    elif args.fetch_reports:
        run_build(con, reports_only=True)
    elif args.symbol:
        run_symbol(con, args.symbol)

    con.close()


if __name__ == "__main__":
    main()
