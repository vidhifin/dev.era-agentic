"""
macro_web_scraper.py  —  Macro Data Web Scraper
=================================================

Scrapes key macro indicators for India from:
  - RBI Monetary Policy (repo rate, CPI target, GDP forecast)
  - IMF India Country Page (GDP growth, inflation outlook)
  - World Bank India Page (GDP growth, poverty, development indicators)
  - Union Budget (fiscal deficit, capex allocation)
  - Economic Survey (sector growth targets)

Strategy:
  1. Fetch HTML/text of each page
  2. Use Claude Haiku to extract key numbers from the raw text
     (avoids brittle CSS/XPath selectors that break when pages change)
  3. Store structured output in SQLite (era_macro_web.db) with 24h TTL
  4. Fall back to last cached values if scrape fails

Run modes:
  python3 macro_web_scraper.py            # refresh all sources
  python3 macro_web_scraper.py --status   # show cached data
  python3 macro_web_scraper.py --source rbi  # refresh one source

Cron (add via: crontab -e on EC2):
  0 6 * * *  cd /home/ubuntu/era-agentic/era-server && python3 macro_web_scraper.py >> /tmp/macro_web.log 2>&1

Public functions (imported by sector_hub_route.py):
  get_macro_snapshot() -> dict           # all cached indicators
  get_macro_for_sector(sector) -> dict   # sector-relevant subset
"""

import argparse
import json
import os
import sqlite3
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import requests

# ─────────────────────────────────────────────────────────────────────────────
#  CONFIG
# ─────────────────────────────────────────────────────────────────────────────
_HERE = Path(__file__).parent

SOURCES = {
    "rbi_mpc": {
        "label":   "RBI Monetary Policy",
        "url":     "https://www.rbi.org.in/scripts/Annualpolicy.aspx",
        "ttl_h":   48,   # MPC meets every ~2 months, daily refresh is fine
        "desc":    "repo rate, CPI target, GDP forecast from RBI MPC statements",
    },
    "rbi_rates": {
        "label":   "RBI Key Policy Rates",
        "url":     "https://www.rbi.org.in/scripts/PublicationsView.aspx?id=22160",
        "ttl_h":   24,
        "desc":    "current repo rate, SDF, MSF, CRR, SLR",
    },
    "imf_india": {
        "label":   "IMF India",
        "url":     "https://www.imf.org/en/countries/ind",
        "ttl_h":   168,  # IMF updates quarterly
        "desc":    "GDP growth forecast, inflation forecast from IMF WEO",
    },
    "worldbank_india": {
        "label":   "World Bank India",
        "url":     "https://www.worldbank.org/ext/en/country/india",
        "ttl_h":   168,
        "desc":    "GDP growth, poverty, development outlook",
    },
    "budget": {
        "label":   "Union Budget",
        "url":     "https://www.indiabudget.gov.in/",
        "ttl_h":   720,  # yearly
        "desc":    "fiscal deficit target, capex allocation, key budget announcements",
    },
    "economic_survey": {
        "label":   "Economic Survey",
        "url":     "https://www.indiabudget.gov.in/economicsurvey/",
        "ttl_h":   720,  # yearly
        "desc":    "GDP outlook, sector growth targets, structural reforms",
    },
}

# Sector → relevant macro source keys
SECTOR_MACRO_RELEVANCE = {
    "Banking":             ["rbi_mpc", "rbi_rates", "imf_india"],
    "Financial Services":  ["rbi_mpc", "rbi_rates"],
    "Capital Goods":       ["budget", "economic_survey", "rbi_mpc"],
    "Real Estate":         ["rbi_mpc", "rbi_rates", "budget"],
    "Power":               ["budget", "economic_survey"],
    "Infrastructure":      ["budget", "economic_survey", "rbi_mpc"],
    "Metals":              ["worldbank_india", "imf_india"],
    "Oil & Gas":           ["worldbank_india", "imf_india", "budget"],
    "Chemicals":           ["imf_india", "budget"],
    "Cement":              ["budget", "economic_survey", "rbi_mpc"],
    "IT":                  ["imf_india", "worldbank_india"],
    "Pharmaceuticals":     ["imf_india", "budget"],
    "FMCG":                ["economic_survey", "imf_india", "rbi_mpc"],
    "Automobiles":         ["rbi_mpc", "budget", "economic_survey"],
    "_default":            ["rbi_mpc", "imf_india", "worldbank_india"],
}

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,*/*;q=0.9",
    "Accept-Language": "en-US,en;q=0.9",
}


# ─────────────────────────────────────────────────────────────────────────────
#  SQLITE DB
# ─────────────────────────────────────────────────────────────────────────────
def get_db_path() -> str:
    for candidate in [_HERE / "era_macro_web.db", _HERE.parent / "era_macro_web.db"]:
        if candidate.parent.exists():
            return str(candidate)
    return str(_HERE / "era_macro_web.db")


def _get_db() -> sqlite3.Connection:
    con = sqlite3.connect(get_db_path())
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    return con


def _init_db():
    con = _get_db()
    con.executescript("""
        CREATE TABLE IF NOT EXISTS macro_indicators (
            source_key   TEXT NOT NULL,
            metric       TEXT NOT NULL,
            label        TEXT,
            value        REAL,
            unit         TEXT,
            period       TEXT,    -- e.g. "FY2025", "2024-25", "Q2 2025"
            direction    TEXT,    -- 'up' | 'down' | 'stable' | null
            notes        TEXT,
            scraped_at   TEXT NOT NULL,
            PRIMARY KEY (source_key, metric)
        );

        CREATE TABLE IF NOT EXISTS macro_narratives (
            source_key  TEXT PRIMARY KEY,
            raw_text    TEXT,        -- first 4000 chars of page text
            summary     TEXT,        -- Haiku-extracted summary
            scraped_at  TEXT NOT NULL,
            expires_at  TEXT NOT NULL
        );
    """)
    con.commit()
    con.close()


# ─────────────────────────────────────────────────────────────────────────────
#  PAGE FETCHER
# ─────────────────────────────────────────────────────────────────────────────
def _fetch_page_text(url: str, max_chars: int = 8000) -> str:
    """Fetch a URL and return plain text (strip HTML tags). Max max_chars chars."""
    try:
        r = requests.get(url, headers=HEADERS, timeout=25)
        if r.status_code != 200:
            print(f"[macro-web] HTTP {r.status_code} for {url}", flush=True)
            return ""
        text = r.text

        # Strip HTML tags with simple regex (no beautifulsoup dependency)
        import re
        text = re.sub(r'<script[^>]*>.*?</script>', ' ', text, flags=re.DOTALL | re.IGNORECASE)
        text = re.sub(r'<style[^>]*>.*?</style>',  ' ', text, flags=re.DOTALL | re.IGNORECASE)
        text = re.sub(r'<[^>]+>', ' ', text)
        text = re.sub(r'&nbsp;', ' ', text)
        text = re.sub(r'&amp;',  '&', text)
        text = re.sub(r'&lt;',   '<', text)
        text = re.sub(r'&gt;',   '>', text)
        text = re.sub(r'\s+', ' ', text).strip()
        return text[:max_chars]
    except Exception as e:
        print(f"[macro-web] fetch error {url}: {e}", flush=True)
        return ""


# ─────────────────────────────────────────────────────────────────────────────
#  HAIKU EXTRACTION
# ─────────────────────────────────────────────────────────────────────────────
def _extract_with_haiku(source_key: str, page_text: str, source_desc: str) -> dict:
    """
    Use Claude Haiku to extract key macro numbers from raw page text.
    Returns dict: { metric_key: {label, value, unit, period, direction, notes} }
    """
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key or not page_text:
        return {}

    prompt = f"""You are a financial data analyst. Below is text scraped from the {source_key} page ({source_desc}).

Extract ALL numerical macro-economic indicators you can find. Focus on:
- Interest rates (repo rate, reverse repo, MSF, SDF, CRR, SLR)
- GDP growth rate (actual and forecast)
- Inflation / CPI / WPI (actual and target)
- Fiscal deficit (% of GDP)
- Government capex
- Unemployment rate
- Current account deficit
- Foreign exchange reserves
- Any sector-specific growth targets
- Forward guidance (e.g., "expected to grow at 6.5% in FY26")

Return ONLY a JSON object. Keys are snake_case metric names. Values are objects:
{{
  "metric_key": {{
    "label":     "Human readable name",
    "value":     <number or null>,
    "unit":      "% | ₹ Cr | USD Bn | bps | etc",
    "period":    "FY2025 or Q2 2025 or etc",
    "direction": "up | down | stable | null",
    "notes":     "brief context (max 15 words)"
  }}
}}

Rules:
- If a number is a range (e.g. 6.0-6.5%), use the midpoint (6.25)
- If you see "unchanged" for a rate, note direction as "stable"
- Maximum 15 indicators
- Return ONLY the JSON object, no markdown, no explanation

PAGE TEXT:
{page_text[:5000]}
"""

    try:
        import anthropic
        client = anthropic.Anthropic(api_key=api_key)
        resp = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=1200,
            messages=[{"role": "user", "content": prompt}],
        )
        raw = resp.content[0].text.strip()
        # Strip markdown code fences if present
        if raw.startswith("```"):
            raw = "\n".join(raw.split("\n")[1:])
            if raw.endswith("```"):
                raw = raw[:-3].strip()
        start, end = raw.find("{"), raw.rfind("}")
        if start != -1 and end > start:
            raw = raw[start:end+1]
        return json.loads(raw)
    except Exception as e:
        print(f"[macro-web] Haiku extraction error for {source_key}: {e}", flush=True)
        return {}


# ─────────────────────────────────────────────────────────────────────────────
#  SCRAPE ONE SOURCE
# ─────────────────────────────────────────────────────────────────────────────
def _is_fresh(source_key: str) -> bool:
    try:
        con = _get_db()
        row = con.execute(
            "SELECT expires_at FROM macro_narratives WHERE source_key=?", [source_key]
        ).fetchone()
        con.close()
        if not row:
            return False
        exp = datetime.fromisoformat(row["expires_at"].replace("Z", "+00:00"))
        return datetime.now(timezone.utc) < exp
    except Exception:
        return False


def scrape_source(source_key: str) -> bool:
    """Scrape one source, store indicators + narrative. Returns True on success."""
    cfg = SOURCES.get(source_key)
    if not cfg:
        print(f"[macro-web] Unknown source: {source_key}", flush=True)
        return False

    print(f"[macro-web] Scraping {cfg['label']} ({cfg['url']})…", flush=True)
    text = _fetch_page_text(cfg["url"])
    if not text:
        print(f"[macro-web]   → No text fetched, skipping", flush=True)
        return False

    print(f"[macro-web]   → {len(text)} chars fetched, extracting with Haiku…", flush=True)
    indicators = _extract_with_haiku(source_key, text, cfg["desc"])
    print(f"[macro-web]   → {len(indicators)} indicators extracted", flush=True)

    now        = datetime.now(timezone.utc)
    scraped_at = now.isoformat()
    expires_at = (now + timedelta(hours=cfg["ttl_h"])).isoformat()

    con = _get_db()
    # Store indicators
    for metric_key, info in indicators.items():
        if not isinstance(info, dict):
            continue
        try:
            val = info.get("value")
            if val is not None:
                val = float(val)
        except (TypeError, ValueError):
            val = None
        con.execute(
            """INSERT OR REPLACE INTO macro_indicators
               (source_key, metric, label, value, unit, period, direction, notes, scraped_at)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (
                source_key, metric_key,
                info.get("label"), val, info.get("unit"),
                info.get("period"), info.get("direction"), info.get("notes"),
                scraped_at,
            )
        )
    # Store narrative
    con.execute(
        """INSERT OR REPLACE INTO macro_narratives
           (source_key, raw_text, summary, scraped_at, expires_at)
           VALUES (?,?,?,?,?)""",
        (source_key, text[:4000], None, scraped_at, expires_at)
    )
    con.commit()
    con.close()
    return True


# ─────────────────────────────────────────────────────────────────────────────
#  REFRESH ALL
# ─────────────────────────────────────────────────────────────────────────────
def refresh_all(force: bool = False) -> dict:
    """Refresh all sources. Skips fresh caches unless force=True."""
    _init_db()
    results = {}
    for key in SOURCES:
        if not force and _is_fresh(key):
            print(f"[macro-web] {key}: cache fresh, skipping", flush=True)
            results[key] = "skipped_fresh"
            continue
        ok = scrape_source(key)
        results[key] = "ok" if ok else "failed"
        time.sleep(2.0)  # polite delay between sources
    return results


# ─────────────────────────────────────────────────────────────────────────────
#  PUBLIC READ API
# ─────────────────────────────────────────────────────────────────────────────
def get_macro_snapshot() -> dict:
    """
    Return all cached macro indicators as a flat dict:
    { source_key: { metric_key: {label, value, unit, period, notes} } }
    """
    _init_db()
    con  = _get_db()
    rows = con.execute(
        "SELECT * FROM macro_indicators ORDER BY source_key, metric"
    ).fetchall()
    con.close()

    out: dict = {}
    for r in rows:
        sk = r["source_key"]
        if sk not in out:
            out[sk] = {}
        out[sk][r["metric"]] = {
            "label":     r["label"],
            "value":     r["value"],
            "unit":      r["unit"],
            "period":    r["period"],
            "direction": r["direction"],
            "notes":     r["notes"],
            "scraped_at": r["scraped_at"],
        }
    return out


def get_macro_for_sector(sector: str) -> list[dict]:
    """
    Return flat list of macro indicators relevant to this sector.
    Each item: {source, metric, label, value, unit, period, direction, notes}
    """
    _init_db()
    source_keys = SECTOR_MACRO_RELEVANCE.get(sector, SECTOR_MACRO_RELEVANCE["_default"])
    con  = _get_db()
    placeholders = ",".join("?" * len(source_keys))
    rows = con.execute(
        f"SELECT * FROM macro_indicators WHERE source_key IN ({placeholders}) ORDER BY source_key, metric",
        source_keys,
    ).fetchall()
    con.close()

    return [
        {
            "source":    SOURCES.get(r["source_key"], {}).get("label", r["source_key"]),
            "metric":    r["metric"],
            "label":     r["label"] or r["metric"],
            "value":     r["value"],
            "unit":      r["unit"] or "",
            "period":    r["period"] or "",
            "direction": r["direction"],
            "notes":     r["notes"] or "",
        }
        for r in rows
        if r["value"] is not None
    ]


def get_macro_narrative_text(source_key: str) -> str:
    """Return stored raw page text for re-use in Haiku narration."""
    try:
        _init_db()
        con = _get_db()
        row = con.execute(
            "SELECT raw_text FROM macro_narratives WHERE source_key=?", [source_key]
        ).fetchone()
        con.close()
        return row["raw_text"] if row else ""
    except Exception:
        return ""


# ─────────────────────────────────────────────────────────────────────────────
#  CLI
# ─────────────────────────────────────────────────────────────────────────────
def _show_status():
    _init_db()
    con = _get_db()
    rows = con.execute(
        "SELECT source_key, COUNT(*) as n, MAX(scraped_at) as last FROM macro_indicators GROUP BY source_key"
    ).fetchall()
    narr = con.execute("SELECT source_key, expires_at FROM macro_narratives").fetchall()
    con.close()

    expiry_map = {r["source_key"]: r["expires_at"] for r in narr}

    print(f"\n{'='*60}")
    print(f"Macro Web DB: {get_db_path()}")
    print(f"{'='*60}")
    for r in rows:
        sk  = r["source_key"]
        exp = expiry_map.get(sk, "?")
        fresh = "✅ fresh" if _is_fresh(sk) else "⚠️  stale"
        print(f"  {sk:25s} {r['n']:3d} indicators  {fresh}  expires: {exp[:19]}")

    print(f"\nAll indicators:")
    all_ind = con if False else None
    con2 = _get_db()
    inds = con2.execute("SELECT * FROM macro_indicators ORDER BY source_key, metric").fetchall()
    con2.close()
    for r in inds:
        print(f"  [{r['source_key'][:15]}] {r['metric']:30s} = {r['value']} {r['unit'] or ''} ({r['period'] or ''})")
    print(f"{'='*60}\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Macro Web Scraper")
    parser.add_argument("--source", type=str, default=None,
                        help=f"Specific source to refresh: {', '.join(SOURCES.keys())}")
    parser.add_argument("--status", action="store_true", help="Show cached data")
    parser.add_argument("--force",  action="store_true", help="Ignore TTL, re-scrape all")
    args = parser.parse_args()

    if args.status:
        _show_status()
        sys.exit(0)

    if args.source:
        _init_db()
        scrape_source(args.source)
    else:
        results = refresh_all(force=args.force)
        print(f"[macro-web] Results: {results}", flush=True)
