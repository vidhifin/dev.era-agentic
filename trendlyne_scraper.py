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
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import duckdb
import requests
from bs4 import BeautifulSoup

# ── Paths ─────────────────────────────────────────────────────────────────────
_DB_PATH = Path(__file__).parent / "in_guidance.duckdb"
_INDIA_DB = Path(__file__).parent / "india_market.duckdb"

# ── Config ────────────────────────────────────────────────────────────────────
SCRAPE_DELAY   = 1.5          # seconds between requests
MAX_PAGES      = 200          # pages of /research-reports/all/ to walk for ID discovery
REPORTS_WINDOW = 30           # days: only keep reports this fresh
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
#  HTTP helpers
# ══════════════════════════════════════════════════════════════════════════════

_session = requests.Session()
_session.headers.update(HEADERS)


def _get(url: str, retries: int = 3) -> Optional[requests.Response]:
    for attempt in range(retries):
        try:
            r = _session.get(url, timeout=15)
            if r.status_code == 200:
                return r
            if r.status_code == 429:
                wait = 10 * (attempt + 1)
                print(f"  [rate-limit] 429 on {url} — sleeping {wait}s", flush=True)
                time.sleep(wait)
            elif r.status_code in (403, 404):
                return None
            else:
                print(f"  [http] {r.status_code} on {url}", flush=True)
                time.sleep(2)
        except requests.RequestException as e:
            print(f"  [req-err] {e} on {url}", flush=True)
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
    cutoff = datetime.now(timezone.utc) - timedelta(days=REPORTS_WINDOW * 4)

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
                    print(f"[discover] Oldest date {oldest_date_str} exceeds {REPORTS_WINDOW*4}-day window. Done.", flush=True)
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
    Try to discover Trendlyne ID for a single NSE ticker by fetching
    the equity page and looking for the ID in canonical/og-url tags or links.
    Returns the ID string if found, else None.
    """
    url = f"{BASE_URL}/equity/{symbol}/"
    print(f"[discover] Fetching equity page for {symbol}: {url}", flush=True)

    r = _get(url)
    if r is None:
        return None

    soup = BeautifulSoup(r.text, "html.parser")

    # Strategy 1: canonical or og:url tag
    for tag_name, attr in [("link", "href"), ("meta", "content")]:
        tag = soup.find(tag_name, rel="canonical") if attr == "href" else soup.find("meta", property="og:url")
        if tag:
            val = tag.get(attr, "")
            m = re.search(r"/(\d+)/", str(val))
            if m:
                tl_id = m.group(1)
                slug = re.search(r"/equity/\d+/([^/]+)/", str(val))
                slug_str = slug.group(1) if slug else symbol.lower()
                _upsert_id(con, symbol, tl_id, slug_str)
                con.commit()
                return tl_id

    # Strategy 2: look for research-reports/stock/{id}/{symbol}/ links in the page
    m = _ID_RE.search(r.text)
    if m and m.group(2) == symbol:
        tl_id, slug = m.group(1), m.group(3)
        _upsert_id(con, symbol, tl_id, slug)
        con.commit()
        return tl_id

    # Strategy 3: look for data-pk or data-id attributes
    el = soup.find(attrs={"data-pk": True}) or soup.find(attrs={"data-id": True})
    if el:
        tl_id = el.get("data-pk") or el.get("data-id")
        if tl_id and tl_id.isdigit():
            _upsert_id(con, symbol, tl_id, symbol.lower())
            con.commit()
            return tl_id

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
    """Parse one <tr> from a research-reports table."""
    texts = [c.get_text(separator=" ", strip=True) for c in cells]

    # Find date cell
    report_date = None
    for t in texts:
        m = _DATE_RE.search(t)
        if m:
            report_date = _parse_date(m.group(1))
            break

    if not report_date or report_date < cutoff_date:
        return None

    # Find broker (usually a link)
    broker = None
    for cell in cells:
        link = cell.find("a", href=re.compile(r"/research-reports/broker/"))
        if link:
            broker = link.get_text(strip=True)
            break
    if not broker:
        # Fallback: second non-empty text cell that's not a date or number
        for t in texts:
            if t and not re.match(r"^\d", t) and not _DATE_RE.match(t) and len(t) > 3:
                broker = t
                break

    if not broker:
        return None

    # Find target price (numeric)
    target_price = None
    ltp = None
    upside_pct = None
    for t in texts:
        nums = re.findall(r"[\d,]+\.?\d*", t.replace(",", ""))
        if nums and target_price is None:
            v = _safe_float(nums[0])
            if v and v > 10:   # skip tiny numbers — prices are > 10 for Indian stocks
                if target_price is None:
                    target_price = v
                elif ltp is None:
                    ltp = v

    # Find upside %
    for t in texts:
        m = re.search(r"([\-\d.]+)%", t)
        if m:
            upside_pct = _safe_float(m.group(1))
            break

    # Find recommendation
    rec_raw = None
    for t in texts:
        lower = t.lower()
        for key in _REC_MAP:
            if key in lower:
                rec_raw = _normalise_rec(key)
                break
        if rec_raw:
            break

    # Find PDF link
    pdf_url = None
    for cell in cells:
        pdf_link = cell.find("a", href=re.compile(r"\.pdf|/get-document/"))
        if pdf_link:
            pdf_url = pdf_link.get("href", "")
            if pdf_url and not pdf_url.startswith("http"):
                pdf_url = BASE_URL + pdf_url
            break

    return {
        "symbol":         symbol,
        "report_date":    report_date,
        "broker":         broker,
        "recommendation": rec_raw,
        "target_price":   target_price,
        "ltp":            ltp,
        "upside_pct":     upside_pct,
        "summary":        None,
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


def fetch_reports_for_symbol(con: duckdb.DuckDBPyConnection,
                              symbol: str,
                              tl_id: str,
                              slug: str) -> int:
    """
    Fetch broker reports from Trendlyne per-stock page for the last 30 days.
    Returns number of reports inserted/updated.
    """
    cutoff_date = (datetime.now() - timedelta(days=REPORTS_WINDOW)).strftime("%Y-%m-%d")
    url = f"{BASE_URL}/research-reports/stock/{tl_id}/{symbol}/{slug}/"
    print(f"  [reports] Fetching: {url}", flush=True)

    r = _get(url)
    if r is None:
        print(f"  [reports] Failed to fetch {symbol}", flush=True)
        return 0

    rows = _parse_reports_page(r.text, symbol, cutoff_date)
    if not rows:
        print(f"  [reports] No rows parsed for {symbol} (cutoff {cutoff_date})", flush=True)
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
    """Remove broker_recommendations older than REPORTS_WINDOW days."""
    cutoff = (datetime.now() - timedelta(days=REPORTS_WINDOW)).strftime("%Y-%m-%d")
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
        cutoff = (datetime.now() - timedelta(days=REPORTS_WINDOW)).strftime("%Y-%m-%d")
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
        print(f"    Fresh (≤{REPORTS_WINDOW}d):       {fresh:>6} rows")
        print(f"    Buy / Hold / Sell:    {buys} / {holds} / {sells}")

        print("\n  Top 10 brokers by report count (last 30 days):")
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
              reports_only: bool = False) -> None:
    """Full pre-build: ID discovery + report fetching for all companies."""
    _ensure_tables(con)

    if not reports_only:
        print("\n── Phase 1: ID discovery via /research-reports/all/ pagination ──")
        n = discover_ids_from_all_page(con)
        print(f"\n  ✓ {n} IDs discovered/updated from all-reports page")

    if not discover_only:
        # Load all known IDs
        id_rows = con.execute(
            "SELECT symbol, trendlyne_id, slug FROM trendlyne_ids"
        ).fetchall()
        id_map = {sym: (tid, slug) for sym, tid, slug in id_rows}

        print(f"\n── Phase 2: Fetch reports for {len(id_map)} companies ──")
        prune_old_records(con)

        total_reports = 0
        for i, (sym, (tid, slug)) in enumerate(id_map.items(), 1):
            print(f"[{i}/{len(id_map)}] {sym} (id={tid})", flush=True)
            n = fetch_reports_for_symbol(con, sym, tid, slug or sym.lower())
            total_reports += n
            time.sleep(SCRAPE_DELAY)

        print(f"\n  ✓ {total_reports} broker report(s) stored for {len(id_map)} companies")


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
    args = parser.parse_args()

    con = _con()

    if args.status:
        show_status(con)
    elif args.build:
        run_build(con)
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
