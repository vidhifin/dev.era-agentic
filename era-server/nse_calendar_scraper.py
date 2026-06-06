"""
nse_calendar_scraper.py  —  NSE Upcoming Events Scraper
========================================================

Fetches upcoming board meetings, financial results, AGMs, corporate actions
(dividends, splits, bonuses) from NSE public APIs.

Reuses the _get_nse_session() session pattern already proven in nse_ingest_route.py.
Stores results in SQLite (era_nse_calendar.db) so the API serves cached data
without hitting NSE on every request.

Run modes:
  python3 nse_calendar_scraper.py              # refresh all, next 60 days
  python3 nse_calendar_scraper.py --days 90    # extend window
  python3 nse_calendar_scraper.py --status     # show DB stats

Cron (add via: crontab -e on EC2):
  0 6,12,18,0 * * 1-5  cd /home/ubuntu/era-agentic/era-server && python3 nse_calendar_scraper.py >> /tmp/nse_cal.log 2>&1

Public functions (imported by sector_hub_route.py):
  get_upcoming_events(symbols=None, days_ahead=60, event_types=None) -> list[dict]
  get_sector_events(sector_symbols: list[str], days_ahead=60) -> list[dict]
  get_db_path() -> str
"""

import argparse
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import requests
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

# NSE calendar (board meetings/results/corp actions) is UNIVERSAL — store it once
# in the shared DB (resolve_cache_url) so dev+prod read one copy; scraper runs once.
from db.engine import CacheSessionLocal as SessionLocal
from db.models import NseEvent, ScrapeMeta

# ─────────────────────────────────────────────────────────────────────────────
#  CONFIG
# ─────────────────────────────────────────────────────────────────────────────
NSE_BASE    = "https://www.nseindia.com"
SCRAPE_DELAY = 1.2   # seconds between API calls

NSE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept":             "application/json, text/plain, */*",
    "Accept-Language":    "en-US,en;q=0.9,hi;q=0.8",
    # Omit Accept-Encoding so requests uses its own default (gzip+deflate only,
    # which it decompresses automatically). Sending "br" without the brotli
    # package installed causes requests to receive brotli-compressed bodies it
    # cannot decode, resulting in binary garbage instead of JSON.
    "Referer":            "https://www.nseindia.com/",
    "X-Requested-With":   "XMLHttpRequest",
    "sec-ch-ua":          '"Chromium";v="124", "Google Chrome";v="124"',
    "sec-ch-ua-mobile":   "?0",
    "sec-ch-ua-platform": '"Windows"',
    "sec-fetch-dest":     "empty",
    "sec-fetch-mode":     "cors",
    "sec-fetch-site":     "same-origin",
    "Connection":         "keep-alive",
}

# ─────────────────────────────────────────────────────────────────────────────
#  POSTGRES DB  (schema owned by Alembic; engine selected via DB_TARGET)
# ─────────────────────────────────────────────────────────────────────────────
_HERE = Path(__file__).parent

def get_db_path() -> str:
    """Public API (imported elsewhere): identifier of the active DB backend.

    Data now lives in Postgres (schema owned by Alembic). Returns the resolved
    connection URL for display/status purposes rather than a SQLite file path.
    """
    try:
        from db.engine import resolve_url
        return resolve_url()
    except Exception:
        return "postgres"


# ─────────────────────────────────────────────────────────────────────────────
#  NSE SESSION  (identical pattern to nse_ingest_route.py)
# ─────────────────────────────────────────────────────────────────────────────
def _get_nse_session() -> requests.Session:
    """Establish NSE session by visiting homepage + referer pages to get cookies."""
    session = requests.Session()
    session.headers.update(NSE_HEADERS)
    warm_up_urls = [
        NSE_BASE,
        f"{NSE_BASE}/companies-listing/corporate-filings-event-calendar",
        f"{NSE_BASE}/companies-listing/corporate-filings-board-meetings",
    ]
    for url in warm_up_urls:
        try:
            r = session.get(url, timeout=15)
            print(f"[nse-cal] session warm-up {url.split('/')[-1]}: HTTP {r.status_code}, "
                  f"cookies: {list(session.cookies.keys())}", flush=True)
            time.sleep(1.0)
        except Exception as e:
            print(f"[nse-cal] session warm-up warning: {e}", flush=True)
    return session


# ─────────────────────────────────────────────────────────────────────────────
#  NSE API FETCHERS
# ─────────────────────────────────────────────────────────────────────────────

def _fmt_date(dt: datetime) -> str:
    """DD-MM-YYYY as required by NSE APIs."""
    return dt.strftime("%d-%m-%Y")


def _fetch_event_calendar(session: requests.Session,
                          from_dt: datetime, to_dt: datetime) -> list[dict]:
    """
    NSE event-calendar API — returns board meetings, AGMs, results dates.
    Endpoint: /api/event-calendar?fromDate=DD-MM-YYYY&toDate=DD-MM-YYYY
    """
    url = (
        f"{NSE_BASE}/api/event-calendar"
        f"?fromDate={_fmt_date(from_dt)}&toDate={_fmt_date(to_dt)}"
    )
    try:
        r = session.get(url, timeout=20)
        print(f"[nse-cal] event-calendar HTTP {r.status_code} | "
              f"Content-Type: {r.headers.get('Content-Type','?')} | "
              f"Body[0:200]: {r.text[:200]!r}", flush=True)
        if r.status_code != 200:
            return []
        if not r.text.strip():
            print("[nse-cal] event-calendar: empty response body — NSE may be blocking this IP", flush=True)
            return []
        data = r.json()
        return data if isinstance(data, list) else data.get("data", [])
    except Exception as e:
        print(f"[nse-cal] event-calendar error: {e}", flush=True)
        return []


def _fetch_corporate_actions(session: requests.Session,
                             from_dt: datetime, to_dt: datetime) -> list[dict]:
    """
    NSE corporate-actions API — dividends, splits, bonuses, rights.
    Endpoint: /api/corporates-corporateActions?index=equities&from_date=DD-MM-YYYY&to_date=DD-MM-YYYY
    """
    url = (
        f"{NSE_BASE}/api/corporates-corporateActions"
        f"?index=equities"
        f"&from_date={_fmt_date(from_dt)}&to_date={_fmt_date(to_dt)}"
    )
    try:
        r = session.get(url, timeout=20)
        print(f"[nse-cal] corp-actions HTTP {r.status_code} | "
              f"Body[0:200]: {r.text[:200]!r}", flush=True)
        if r.status_code != 200:
            return []
        if not r.text.strip():
            print("[nse-cal] corp-actions: empty response body — NSE may be blocking this IP", flush=True)
            return []
        data = r.json()
        return data if isinstance(data, list) else data.get("data", [])
    except Exception as e:
        print(f"[nse-cal] corp-actions error: {e}", flush=True)
        return []


def _fetch_board_meetings(session: requests.Session,
                          from_dt: datetime, to_dt: datetime) -> list[dict]:
    """
    NSE's board-meetings endpoint has been removed from its public API.
    Board meeting events are now included in the event-calendar response.
    This function is kept as a stub so callers don't need changes.
    """
    print("[nse-cal] board-meetings: endpoint deprecated by NSE; covered by event-calendar", flush=True)
    return []


# ─────────────────────────────────────────────────────────────────────────────
#  NORMALISE RAW API ROWS → UNIFIED EVENT SCHEMA
# ─────────────────────────────────────────────────────────────────────────────

def _parse_nse_date(s: str) -> Optional[str]:
    """Convert NSE date strings to YYYY-MM-DD. Returns None if unparseable."""
    if not s:
        return None
    for fmt in ("%d-%b-%Y", "%d-%m-%Y", "%Y-%m-%d", "%d/%m/%Y", "%b %d, %Y"):
        try:
            return datetime.strptime(s.strip(), fmt).strftime("%Y-%m-%d")
        except ValueError:
            pass
    # Try partial: "18-Jul-2025" style
    try:
        return datetime.strptime(s.strip()[:11], "%d-%b-%Y").strftime("%Y-%m-%d")
    except Exception:
        return None


def _classify_purpose(purpose: str) -> str:
    p = (purpose or "").lower()
    if any(k in p for k in ("quarterly result", "financial result", "q1", "q2", "q3", "q4", "annual result")):
        return "results"
    if "board meeting" in p or "board" in p:
        return "board_meeting"
    if "agm" in p or "annual general" in p:
        return "agm"
    if "dividend" in p or "interim div" in p or "final div" in p:
        return "dividend"
    if "split" in p or "stock split" in p:
        return "split"
    if "bonus" in p:
        return "bonus"
    if "rights" in p:
        return "rights"
    return "other"


def _normalise_event_calendar_row(row: dict, scraped_at: str) -> Optional[dict]:
    """Map event-calendar API row → unified event dict."""
    # Common field names seen in NSE event-calendar
    symbol = (
        row.get("symbol") or row.get("companyCode") or row.get("bCode") or ""
    ).strip().upper()
    company = (
        row.get("company_name") or row.get("companyName") or row.get("company") or ""
    ).strip()
    purpose = (
        row.get("purpose") or row.get("meetingDesc") or row.get("desc") or ""
    ).strip()
    raw_date = (
        row.get("date") or row.get("bMDate") or row.get("meetingDate")
        or row.get("exDate") or row.get("record_date") or ""
    )
    event_date = _parse_nse_date(str(raw_date))
    if not event_date:
        return None

    return {
        "event_type":   _classify_purpose(purpose),
        "symbol":       symbol or None,
        "company_name": company or None,
        "event_date":   event_date,
        "purpose":      purpose or None,
        "value":        None,
        "remarks":      None,
        "scraped_at":   scraped_at,
    }


def _normalise_corporate_action_row(row: dict, scraped_at: str) -> Optional[dict]:
    """Map corporate-actions API row → unified event dict."""
    symbol = (row.get("symbol") or row.get("companyCode") or "").strip().upper()
    company = (row.get("company_name") or row.get("companyName") or "").strip()
    action  = (row.get("subject") or row.get("action") or row.get("purpose") or "").strip()
    raw_date = (
        row.get("exDate") or row.get("ex_date") or row.get("record_date")
        or row.get("recordDate") or row.get("date") or ""
    )
    event_date = _parse_nse_date(str(raw_date))
    if not event_date:
        return None

    # Extract value for dividends
    value = None
    try:
        val_str = str(row.get("faceVal") or row.get("value") or "")
        if val_str:
            value = float(val_str.replace("₹", "").replace("Rs", "").strip())
    except Exception:
        pass

    return {
        "event_type":   _classify_purpose(action),
        "symbol":       symbol or None,
        "company_name": company or None,
        "event_date":   event_date,
        "purpose":      action or None,
        "value":        value,
        "remarks":      (row.get("remarks") or row.get("remark") or "").strip() or None,
        "scraped_at":   scraped_at,
    }


def _normalise_board_meeting_row(row: dict, scraped_at: str) -> Optional[dict]:
    """Map board-meetings API row → unified event dict."""
    symbol = (row.get("symbol") or row.get("sm_symbol") or "").strip().upper()
    company = (row.get("sm_name") or row.get("company_name") or "").strip()
    purpose = (row.get("purpose") or row.get("sm_isin") or "Board Meeting").strip()
    raw_date = (row.get("bm_date") or row.get("meeting_date") or row.get("date") or "")
    event_date = _parse_nse_date(str(raw_date))
    if not event_date:
        return None

    return {
        "event_type":   "board_meeting",
        "symbol":       symbol or None,
        "company_name": company or None,
        "event_date":   event_date,
        "purpose":      purpose or "Board Meeting",
        "value":        None,
        "remarks":      (row.get("remarks") or "").strip() or None,
        "scraped_at":   scraped_at,
    }


# ─────────────────────────────────────────────────────────────────────────────
#  STORE TO SQLITE
# ─────────────────────────────────────────────────────────────────────────────

def _set_meta(s, key: str, value: str):
    """Upsert a scrape_meta key (PK = key)."""
    stmt = pg_insert(ScrapeMeta).values(key=key, value=value).on_conflict_do_update(
        index_elements=["key"], set_={"value": value}
    )
    s.execute(stmt)


def _store_events(events: list[dict], window_from: str, window_to: str):
    """
    Replace events in the scraped date window with fresh data.
    Uses DELETE-then-INSERT to avoid duplicates on re-runs.
    """
    if not events:
        return
    with SessionLocal() as s:
        # Remove stale rows for this date window
        s.execute(
            delete(NseEvent).where(
                NseEvent.event_date >= window_from,
                NseEvent.event_date <= window_to,
            )
        )
        s.execute(pg_insert(NseEvent), events)
        _set_meta(s, "last_refresh", datetime.now(timezone.utc).isoformat())
        _set_meta(s, "window_from", window_from)
        _set_meta(s, "window_to", window_to)
        s.commit()


# ─────────────────────────────────────────────────────────────────────────────
#  MAIN REFRESH  (called by cron or directly)
# ─────────────────────────────────────────────────────────────────────────────

def refresh_calendar(days_ahead: int = 60, days_back: int = 30) -> dict:
    """
    Fetch NSE events for [today - days_back, today + days_ahead].
    Stores results in Postgres. Returns summary dict.
    """
    now      = datetime.now()
    from_dt  = now - timedelta(days=days_back)
    to_dt    = now + timedelta(days=days_ahead)
    scraped  = now.isoformat()

    print(f"[nse-cal] Refreshing {_fmt_date(from_dt)} → {_fmt_date(to_dt)}", flush=True)

    session = _get_nse_session()
    all_events: list[dict] = []

    # 1. Event calendar (board meetings + results + AGMs)
    print("[nse-cal] Fetching event-calendar…", flush=True)
    raw_events = _fetch_event_calendar(session, from_dt, to_dt)
    time.sleep(SCRAPE_DELAY)
    for row in raw_events:
        e = _normalise_event_calendar_row(row, scraped)
        if e:
            all_events.append(e)
    print(f"[nse-cal]   event-calendar: {len(raw_events)} raw → {sum(1 for e in all_events)} valid", flush=True)

    # 2. Board meetings (separate API, overlaps with event-calendar but more detail)
    ec_count = len(all_events)
    print("[nse-cal] Fetching board-meetings…", flush=True)
    raw_bm = _fetch_board_meetings(session, from_dt, to_dt)
    time.sleep(SCRAPE_DELAY)
    for row in raw_bm:
        e = _normalise_board_meeting_row(row, scraped)
        if e:
            all_events.append(e)
    print(f"[nse-cal]   board-meetings: {len(raw_bm)} raw → {len(all_events)-ec_count} new valid", flush=True)

    # 3. Corporate actions (dividends, splits, bonuses)
    bm_count = len(all_events)
    print("[nse-cal] Fetching corporate-actions…", flush=True)
    raw_ca = _fetch_corporate_actions(session, from_dt, to_dt)
    time.sleep(SCRAPE_DELAY)
    for row in raw_ca:
        e = _normalise_corporate_action_row(row, scraped)
        if e:
            all_events.append(e)
    print(f"[nse-cal]   corp-actions: {len(raw_ca)} raw → {len(all_events)-bm_count} new valid", flush=True)

    # Store
    window_from = from_dt.strftime("%Y-%m-%d")
    window_to   = to_dt.strftime("%Y-%m-%d")
    _store_events(all_events, window_from, window_to)

    summary = {
        "total_events": len(all_events),
        "window_from":  window_from,
        "window_to":    window_to,
        "scraped_at":   scraped,
        "by_type":      {},
    }
    for e in all_events:
        t = e["event_type"]
        summary["by_type"][t] = summary["by_type"].get(t, 0) + 1

    print(f"[nse-cal] Done — {len(all_events)} events stored. By type: {summary['by_type']}", flush=True)
    return summary


# ─────────────────────────────────────────────────────────────────────────────
#  PUBLIC READ API  (imported by sector_hub_route.py)
# ─────────────────────────────────────────────────────────────────────────────

def get_upcoming_events(
    symbols: Optional[list[str]] = None,
    days_ahead: int = 60,
    event_types: Optional[list[str]] = None,
) -> list[dict]:
    """
    Return upcoming events from the Postgres cache.
    - symbols:     filter to specific NSE symbols (None = all)
    - days_ahead:  window from today
    - event_types: filter to event types e.g. ['results','board_meeting','dividend']
    """
    today    = datetime.now().strftime("%Y-%m-%d")
    end_date = (datetime.now() + timedelta(days=days_ahead)).strftime("%Y-%m-%d")

    stmt = select(NseEvent).where(
        NseEvent.event_date >= today,
        NseEvent.event_date <= end_date,
    )
    if symbols:
        stmt = stmt.where(NseEvent.symbol.in_([s.upper() for s in symbols]))
    if event_types:
        stmt = stmt.where(NseEvent.event_type.in_(event_types))
    stmt = stmt.order_by(NseEvent.event_date.asc())

    with SessionLocal() as s:
        rows = s.execute(stmt).scalars().all()

    return [
        {
            "id":           r.id,
            "event_type":   r.event_type,
            "symbol":       r.symbol,
            "company_name": r.company_name,
            "event_date":   r.event_date,
            "purpose":      r.purpose,
            "value":        r.value,
            "remarks":      r.remarks,
            "scraped_at":   r.scraped_at,
        }
        for r in rows
    ]


def get_sector_events(sector_symbols: list[str], days_ahead: int = 60) -> list[dict]:
    """Get all upcoming events for a list of symbols (a sector's companies)."""
    if not sector_symbols:
        return []
    return get_upcoming_events(symbols=sector_symbols, days_ahead=days_ahead)


def get_last_refresh() -> Optional[str]:
    """Return ISO timestamp of last successful refresh, or None."""
    try:
        with SessionLocal() as s:
            row = s.execute(
                select(ScrapeMeta.value).where(ScrapeMeta.key == "last_refresh")
            ).first()
        return row[0] if row else None
    except Exception:
        return None


def is_stale(max_age_hours: int = 7) -> bool:
    """True if cache hasn't been refreshed within max_age_hours."""
    ts = get_last_refresh()
    if not ts:
        return True
    try:
        last = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        age  = (datetime.now(timezone.utc) - last).total_seconds() / 3600
        return age > max_age_hours
    except Exception:
        return True


# ─────────────────────────────────────────────────────────────────────────────
#  CLI ENTRYPOINT
# ─────────────────────────────────────────────────────────────────────────────

def _show_status():
    from sqlalchemy import func
    today = datetime.now().strftime("%Y-%m-%d")
    with SessionLocal() as s:
        total = s.execute(select(func.count()).select_from(NseEvent)).scalar() or 0
        upcoming = s.execute(
            select(func.count()).select_from(NseEvent).where(NseEvent.event_date >= today)
        ).scalar() or 0
        by_type = s.execute(
            select(NseEvent.event_type, func.count().label("n"))
            .group_by(NseEvent.event_type)
            .order_by(func.count().desc())
        ).all()
        meta = {k: v for k, v in s.execute(select(ScrapeMeta.key, ScrapeMeta.value)).all()}

    print(f"\n{'='*50}")
    print(f"NSE Calendar DB: {get_db_path()}")
    print(f"Total events:    {total}")
    print(f"Upcoming events: {upcoming}")
    print(f"Last refresh:    {meta.get('last_refresh', 'never')}")
    print(f"Window:          {meta.get('window_from','?')} → {meta.get('window_to','?')}")
    print(f"\nBy type:")
    for event_type, n in by_type:
        print(f"  {event_type:20s} {n}")
    print(f"{'='*50}\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="NSE Calendar Scraper")
    parser.add_argument("--days",   type=int, default=60, help="Days ahead to scrape (default: 60)")
    parser.add_argument("--back",   type=int, default=30, help="Days back to scrape (default: 30)")
    parser.add_argument("--status", action="store_true",  help="Show DB status only")
    parser.add_argument("--force",  action="store_true",  help="Force refresh even if cache is fresh")
    args = parser.parse_args()

    if args.status:
        _show_status()
        sys.exit(0)

    if not args.force and not is_stale(max_age_hours=5):
        last = get_last_refresh()
        print(f"[nse-cal] Cache is fresh (last refresh: {last}). Use --force to override.", flush=True)
        sys.exit(0)

    result = refresh_calendar(days_ahead=args.days, days_back=args.back)
    print(f"[nse-cal] Summary: {result}", flush=True)
