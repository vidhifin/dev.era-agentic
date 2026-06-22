"""
macro_web_scraper.py  —  Macro Data Scraper (v2)
=================================================

Sources (in priority order):
  1. IMF DataMapper API   — GDP growth, CPI, current account (JSON, no auth)
  2. World Bank API       — GDP growth, inflation, FDI (JSON, no auth)
  3. RBI HTML scrape      — repo rate, policy rates (static HTML page)
  4. Hardcoded fallbacks  — last known values, updated periodically

Strategy: prefer structured JSON APIs over HTML scraping.
HTML scraping uses regex tag-strip + Haiku extraction only for RBI.

Run modes:
  python3 macro_web_scraper.py            # refresh all sources
  python3 macro_web_scraper.py --status   # show cached data
  python3 macro_web_scraper.py --source imf_api  # refresh one source

Cron (weekdays, 6 AM IST = 00:30 UTC):
  35 0 * * 1-5  cd /home/ubuntu/era-agentic/era-server && python3 macro_web_scraper.py >> /home/ubuntu/era-logs/macro_web.log 2>&1

Public functions:
  get_macro_snapshot() -> dict
  get_macro_for_sector(sector) -> list[dict]
"""

import argparse
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import requests
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert

# Macro data (IMF/World Bank/RBI) is UNIVERSAL — store it once in the shared DB
# (resolve_cache_url) so dev+prod read one copy and the scraper runs once.
from db.engine import CacheSessionLocal as SessionLocal
from db.models import MacroIndicator, MacroNarrative

# ─────────────────────────────────────────────────────────────────────────────
#  CONFIG
# ─────────────────────────────────────────────────────────────────────────────
_HERE = Path(__file__).parent

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,*/*;q=0.9",
    "Accept-Language": "en-US,en;q=0.9",
}

API_HEADERS = {
    "User-Agent": "ERA-Analytics/2.0 (contact: fintervue.dev@gmail.com)",
    "Accept": "application/json",
}

# Last known fallback values — updated when real scrape succeeds
# These ensure the feature is never completely empty even when all scrapes fail
FALLBACK_INDICATORS = {
    "rbi_rates": {
        "repo_rate":        {"label": "Repo Rate",              "value": 5.25, "unit": "%",        "period": "Jun 2026", "direction": "down",   "notes": "RBI MPC, neutral stance (Jun 2026)"},
        "sdf_rate":         {"label": "SDF Rate",               "value": 5.00, "unit": "%",        "period": "Jun 2026", "direction": "down",   "notes": "25 bps below repo (policy corridor floor)"},
        "msf_rate":         {"label": "MSF Rate",               "value": 5.50, "unit": "%",        "period": "Jun 2026", "direction": "down",   "notes": "25 bps above repo (policy corridor ceiling)"},
        "crr":              {"label": "CRR",                    "value": 3.00, "unit": "%",        "period": "Jun 2026", "direction": "down",   "notes": "Cut to 3.0% over 2025"},
        "slr":              {"label": "SLR",                    "value": 18.0, "unit": "%",        "period": "Jun 2026", "direction": "stable", "notes": "Unchanged at 18%"},
    },
    "imf_api": {
        "gdp_growth":       {"label": "GDP Growth Rate",        "value": 6.5,  "unit": "%",        "period": "FY2025",   "direction": "stable", "notes": "IMF WEO Apr 2025"},
        "cpi_inflation":    {"label": "CPI Inflation",          "value": 4.6,  "unit": "%",        "period": "FY2025",   "direction": "down",   "notes": "IMF WEO Apr 2025"},
        "current_account":  {"label": "Current Account / GDP", "value": -1.1, "unit": "% of GDP", "period": "FY2025",   "direction": "stable", "notes": "IMF WEO Apr 2025"},
    },
    "worldbank_api": {
        "gdp_growth_wb":    {"label": "GDP Growth (World Bank)","value": 6.7,  "unit": "%",        "period": "2025",     "direction": "stable", "notes": "World Bank Jan 2025"},
        "inflation_wb":     {"label": "CPI Inflation (WB)",     "value": 4.9,  "unit": "%",        "period": "2024",     "direction": "down",   "notes": "World Bank estimate"},
    },
}

SOURCES = {
    "imf_api": {
        "label": "IMF DataMapper API",
        "type":  "api",          # handled by _scrape_imf_api()
        "ttl_h": 168,
        "desc":  "GDP growth, CPI, current account from IMF WEO",
    },
    "worldbank_api": {
        "label": "World Bank API",
        "type":  "api",          # handled by _scrape_worldbank_api()
        "ttl_h": 168,
        "desc":  "GDP growth, inflation, FDI from World Bank",
    },
    "rbi_rates": {
        "label": "RBI Key Policy Rates",
        "type":  "html",
        "url":   "https://www.rbi.org.in/scripts/PublicationsView.aspx?id=22160",
        "ttl_h": 48,
        "desc":  "current repo rate, SDF, MSF, CRR, SLR",
    },
}

# Sector → macro source keys (what's relevant per sector)
SECTOR_MACRO_RELEVANCE = {
    "Banking":            ["rbi_rates", "imf_api"],
    "Financial Services": ["rbi_rates", "imf_api"],
    "Capital Goods":      ["imf_api", "worldbank_api"],
    "Real Estate":        ["rbi_rates", "imf_api"],
    "Power":              ["imf_api", "worldbank_api"],
    "Infrastructure":     ["imf_api", "worldbank_api"],
    "Metals":             ["imf_api", "worldbank_api"],
    "Oil & Gas":          ["imf_api", "worldbank_api"],
    "Chemicals":          ["imf_api", "worldbank_api"],
    "Cement":             ["rbi_rates", "imf_api"],
    "IT":                 ["imf_api", "worldbank_api"],
    "Pharmaceuticals":    ["imf_api", "worldbank_api"],
    "FMCG":               ["rbi_rates", "imf_api"],
    "Automobiles":        ["rbi_rates", "imf_api"],
    "_default":           ["rbi_rates", "imf_api", "worldbank_api"],
}


# ─────────────────────────────────────────────────────────────────────────────
#  POSTGRES DB  (schema owned by Alembic; engine selected via DB_TARGET)
# ─────────────────────────────────────────────────────────────────────────────
def get_db_path() -> str:
    """Public API: identifier of the active DB backend (now Postgres).

    Returns the resolved connection URL for display/status purposes.
    """
    try:
        from db.engine import resolve_url
        return resolve_url()
    except Exception:
        return "postgres"


def _store_indicators(source_key: str, indicators: dict, ttl_h: int):
    now        = datetime.now(timezone.utc)
    scraped_at = now.isoformat()
    expires_at = (now + timedelta(hours=ttl_h)).isoformat()

    with SessionLocal() as s:
        for metric_key, info in indicators.items():
            if not isinstance(info, dict):
                continue
            try:
                val = info.get("value")
                if val is not None:
                    val = float(val)
            except (TypeError, ValueError):
                val = None
            stmt = pg_insert(MacroIndicator).values(
                source_key=source_key, metric=metric_key,
                label=info.get("label"), value=val, unit=info.get("unit"),
                period=info.get("period"), direction=info.get("direction"),
                notes=info.get("notes"), scraped_at=scraped_at,
            ).on_conflict_do_update(
                index_elements=["source_key", "metric"],
                set_={
                    "label": info.get("label"), "value": val, "unit": info.get("unit"),
                    "period": info.get("period"), "direction": info.get("direction"),
                    "notes": info.get("notes"), "scraped_at": scraped_at,
                },
            )
            s.execute(stmt)

        narr = pg_insert(MacroNarrative).values(
            source_key=source_key, raw_text=None, summary=None,
            scraped_at=scraped_at, expires_at=expires_at,
        ).on_conflict_do_update(
            index_elements=["source_key"],
            set_={"raw_text": None, "summary": None,
                  "scraped_at": scraped_at, "expires_at": expires_at},
        )
        s.execute(narr)
        s.commit()


def _is_fresh(source_key: str) -> bool:
    try:
        with SessionLocal() as s:
            row = s.execute(
                select(MacroNarrative.expires_at).where(
                    MacroNarrative.source_key == source_key
                )
            ).first()
        if not row:
            return False
        exp = datetime.fromisoformat(row[0].replace("Z", "+00:00"))
        return datetime.now(timezone.utc) < exp
    except Exception:
        return False


# ─────────────────────────────────────────────────────────────────────────────
#  SOURCE: IMF DataMapper API  (JSON, no auth, no HTML parsing)
# ─────────────────────────────────────────────────────────────────────────────
def _scrape_imf_api() -> dict:
    """
    Fetch India macro forecasts from IMF DataMapper API.
    Returns: { metric_key: {label, value, unit, period, direction, notes} }
    Docs: https://www.imf.org/external/datamapper/api/help
    """
    IMF_BASE = "https://www.imf.org/external/datamapper/api/v1"
    series = {
        "gdp_growth":      ("NGDP_RPCH",  "GDP Growth Rate",          "%"),
        "cpi_inflation":   ("PCPIPCH",    "CPI Inflation",            "%"),
        "current_account": ("BCA_NGDPD",  "Current Account / GDP",    "% of GDP"),
        "unemployment":    ("LUR",         "Unemployment Rate",        "%"),
    }
    indicators = {}
    for metric_key, (imf_code, label, unit) in series.items():
        try:
            r = requests.get(
                f"{IMF_BASE}/{imf_code}/IND",
                headers=API_HEADERS, timeout=20
            )
            if r.status_code != 200:
                print(f"[macro-web] IMF {imf_code} HTTP {r.status_code}", flush=True)
                continue
            data    = r.json()
            years   = data.get("values", {}).get(imf_code, {}).get("IND", {})
            if not years:
                continue
            # IMF WEO publishes the current-year ESTIMATE plus ~5 years of
            # PROJECTIONS, so "latest year with a value" is the 2030/2031 forecast
            # horizon — not what we want to headline. Prefer the current-year value
            # (the most recent estimate); only fall back to the nearest projection
            # if the current year isn't in the series yet.
            import datetime as _dt
            cur_year = _dt.date.today().year
            sorted_y = sorted(years.keys(), reverse=True)
            avail    = [y for y in sorted_y if years.get(y) is not None]
            le_now   = [y for y in avail if int(y) <= cur_year]
            period   = le_now[0] if le_now else (sorted(avail)[0] if avail else None)
            if period is None:
                continue
            val        = years[period]
            is_proj    = int(period) > cur_year
            prev_y     = str(int(period) - 1)
            direction  = None
            if years.get(prev_y) is not None:
                direction = "up" if val > years[prev_y] else (
                            "down" if val < years[prev_y] else "stable")
            indicators[metric_key] = {
                "label":     label,
                "value":     round(val, 2),
                "unit":      unit,
                "period":    f"{period} (IMF WEO {'projection' if is_proj else 'estimate'})",
                "direction": direction,
                "notes":     "IMF World Economic Outlook",
            }
        except Exception as e:
            print(f"[macro-web] IMF {metric_key}: {e}", flush=True)
        time.sleep(0.5)

    print(f"[macro-web] IMF API: {len(indicators)} indicators", flush=True)
    return indicators


# ─────────────────────────────────────────────────────────────────────────────
#  SOURCE: World Bank API  (JSON, no auth, no HTML parsing)
# ─────────────────────────────────────────────────────────────────────────────
def _scrape_worldbank_api() -> dict:
    """
    Fetch India GDP/inflation from World Bank Open Data API.
    Docs: https://datahelpdesk.worldbank.org/knowledgebase/articles/898581
    """
    WB_BASE = "https://api.worldbank.org/v2/country/IND/indicator"
    series = {
        "gdp_growth_wb": ("NY.GDP.MKTP.KD.ZG", "GDP Growth (World Bank)", "%"),
        "inflation_wb":  ("FP.CPI.TOTL.ZG",    "CPI Inflation (World Bank)", "%"),
        "fdi_wb":        ("BX.KLT.DINV.WD.GD.ZS", "FDI Inflows (% of GDP)", "% of GDP"),
    }
    indicators = {}
    for metric_key, (wb_code, label, unit) in series.items():
        try:
            r = requests.get(
                f"{WB_BASE}/{wb_code}?format=json&mrv=4&country=IND",
                headers=API_HEADERS, timeout=20
            )
            if r.status_code != 200:
                print(f"[macro-web] World Bank {wb_code} HTTP {r.status_code}", flush=True)
                continue
            data = r.json()
            if not data or len(data) < 2 or not data[1]:
                continue
            prev_val = None
            for entry in data[1]:
                val = entry.get("value")
                if val is None:
                    continue
                if metric_key not in indicators:
                    indicators[metric_key] = {
                        "label":     label,
                        "value":     round(val, 2),
                        "unit":      unit,
                        "period":    entry.get("date", ""),
                        "direction": None,
                        "notes":     "World Bank Open Data",
                    }
                elif prev_val is None:
                    prev_val = val
                    cur = indicators[metric_key]["value"]
                    indicators[metric_key]["direction"] = (
                        "up" if cur > prev_val else ("down" if cur < prev_val else "stable")
                    )
                    break
        except Exception as e:
            print(f"[macro-web] World Bank {metric_key}: {e}", flush=True)
        time.sleep(0.5)

    print(f"[macro-web] World Bank API: {len(indicators)} indicators", flush=True)
    return indicators


# ─────────────────────────────────────────────────────────────────────────────
#  SOURCE: RBI HTML  (rates page, Haiku extraction fallback)
# ─────────────────────────────────────────────────────────────────────────────
def _fetch_page_text(url: str, max_chars: int = 15000) -> str:
    """Fetch URL, strip HTML, return plain text."""
    try:
        r = requests.get(url, headers=HEADERS, timeout=25)
        if r.status_code != 200:
            print(f"[macro-web] HTTP {r.status_code} for {url}", flush=True)
            return ""
        text = r.text
        text = re.sub(r'<script[^>]*>.*?</script>', ' ', text, flags=re.DOTALL | re.IGNORECASE)
        text = re.sub(r'<style[^>]*>.*?</style>',  ' ', text, flags=re.DOTALL | re.IGNORECASE)
        text = re.sub(r'<[^>]+>', ' ', text)
        text = re.sub(r'&nbsp;', ' ', text)
        text = re.sub(r'&amp;',  '&', text)
        text = re.sub(r'&lt;',   '<', text)
        text = re.sub(r'&gt;',   '>', text)
        text = re.sub(r'\s+', ' ', text).strip()
        # Skip first 1500 chars (usually nav/header boilerplate) to get to content
        if len(text) > 3000:
            text = text[1500:]
        return text[:max_chars]
    except Exception as e:
        print(f"[macro-web] fetch error {url}: {e}", flush=True)
        return ""


def _extract_with_haiku(source_key: str, page_text: str, source_desc: str) -> dict:
    """Use Claude Haiku to extract key macro numbers from raw page text."""
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key or not page_text:
        return {}

    prompt = f"""You are a financial data analyst. Below is text scraped from {source_desc}.

Extract ALL numerical macro-economic indicators you can find. Focus on:
- Interest rates (repo rate, reverse repo, MSF, SDF, CRR, SLR)
- GDP growth rate (actual and forecast)
- Inflation / CPI / WPI (actual and target)
- Fiscal deficit (% of GDP)
- Government capex
- Foreign exchange reserves
- Forward guidance

Return ONLY a JSON object. Keys are snake_case metric names. Values are objects with keys:
label (string), value (number or null), unit (string), period (string), direction ("up"|"down"|"stable"|null), notes (string max 15 words)

Rules:
- If you see a range like 6.0-6.5%, use the midpoint (6.25)
- If "unchanged" for a rate, direction is "stable"
- Maximum 12 indicators
- If you find NO indicators, return {{}}
- Return ONLY the JSON object, no markdown fences, no explanation

PAGE TEXT (first 5000 chars):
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
        print(f"[macro-web] Haiku raw ({len(raw)} chars): {raw[:200]!r}", flush=True)
        # Strip markdown fences
        if raw.startswith("```"):
            raw = "\n".join(raw.split("\n")[1:])
            raw = raw.rstrip("`").strip()
        start, end = raw.find("{"), raw.rfind("}")
        if start == -1 or end <= start:
            return {}
        return json.loads(raw[start:end+1])
    except Exception as e:
        print(f"[macro-web] Haiku extraction error for {source_key}: {e}", flush=True)
        return {}


def _scrape_rbi_rates() -> dict:
    """Scrape RBI policy rates page and extract with Haiku."""
    url  = SOURCES["rbi_rates"]["url"]
    desc = "RBI Key Policy Rates table (repo rate, SDF, MSF, CRR, SLR)"
    print(f"[macro-web] Fetching {url}…", flush=True)
    text = _fetch_page_text(url, max_chars=15000)
    if not text:
        print("[macro-web] RBI: no text, using fallback", flush=True)
        return FALLBACK_INDICATORS.get("rbi_rates", {})
    print(f"[macro-web] RBI: {len(text)} chars. Preview: {text[:300]!r}", flush=True)
    indicators = _extract_with_haiku("rbi_rates", text, desc)
    if not indicators:
        print("[macro-web] RBI: Haiku returned 0 indicators, using fallback", flush=True)
        return FALLBACK_INDICATORS.get("rbi_rates", {})
    return indicators


# ─────────────────────────────────────────────────────────────────────────────
#  SCRAPE ONE SOURCE
# ─────────────────────────────────────────────────────────────────────────────
def scrape_source(source_key: str) -> bool:
    """Scrape one source, store indicators. Returns True on success."""
    cfg = SOURCES.get(source_key)
    if not cfg:
        print(f"[macro-web] Unknown source: {source_key}", flush=True)
        return False

    print(f"[macro-web] Scraping {cfg['label']}…", flush=True)

    if cfg["type"] == "api":
        if source_key == "imf_api":
            indicators = _scrape_imf_api()
        elif source_key == "worldbank_api":
            indicators = _scrape_worldbank_api()
        else:
            indicators = {}
        # API fallback if empty
        if not indicators and source_key in FALLBACK_INDICATORS:
            print(f"[macro-web] {source_key}: API returned 0, using fallback", flush=True)
            indicators = FALLBACK_INDICATORS[source_key]
    else:  # html
        if source_key == "rbi_rates":
            indicators = _scrape_rbi_rates()
        else:
            indicators = {}

    print(f"[macro-web] {source_key}: {len(indicators)} indicators extracted", flush=True)
    if not indicators:
        return False

    _store_indicators(source_key, indicators, cfg["ttl_h"])
    return True


# ─────────────────────────────────────────────────────────────────────────────
#  REFRESH ALL
# ─────────────────────────────────────────────────────────────────────────────
def refresh_all(force: bool = False) -> dict:
    """Refresh all sources. Skips fresh caches unless force=True."""
    results = {}
    for key in SOURCES:
        if not force and _is_fresh(key):
            print(f"[macro-web] {key}: cache fresh, skipping", flush=True)
            results[key] = "skipped_fresh"
            continue
        ok = scrape_source(key)
        results[key] = "ok" if ok else "failed"
        time.sleep(1.5)
    return results


# ─────────────────────────────────────────────────────────────────────────────
#  PUBLIC READ API
# ─────────────────────────────────────────────────────────────────────────────
def get_macro_snapshot() -> dict:
    """All cached macro indicators: { source_key: { metric_key: {...} } }"""
    with SessionLocal() as s:
        rows = s.execute(
            select(MacroIndicator).order_by(
                MacroIndicator.source_key, MacroIndicator.metric
            )
        ).scalars().all()

    out: dict = {}
    for r in rows:
        sk = r.source_key
        if sk not in out:
            out[sk] = {}
        out[sk][r.metric] = {
            "label":      r.label,
            "value":      r.value,
            "unit":       r.unit,
            "period":     r.period,
            "direction":  r.direction,
            "notes":      r.notes,
            "scraped_at": r.scraped_at,
        }

    # If DB is empty, return fallbacks directly
    if not out:
        for sk, inds in FALLBACK_INDICATORS.items():
            out[sk] = {
                k: {**v, "scraped_at": None}
                for k, v in inds.items()
            }
    return out


def get_macro_for_sector(sector: str) -> list[dict]:
    """Flat list of macro indicators relevant to this sector."""
    source_keys = SECTOR_MACRO_RELEVANCE.get(sector, SECTOR_MACRO_RELEVANCE["_default"])
    with SessionLocal() as s:
        rows = s.execute(
            select(MacroIndicator)
            .where(MacroIndicator.source_key.in_(source_keys))
            .order_by(MacroIndicator.source_key, MacroIndicator.metric)
        ).scalars().all()

    result = [
        {
            "source":    SOURCES.get(r.source_key, {}).get("label", r.source_key),
            "metric":    r.metric,
            "label":     r.label or r.metric,
            "value":     r.value,
            "unit":      r.unit or "",
            "period":    r.period or "",
            "direction": r.direction,
            "notes":     r.notes or "",
        }
        for r in rows
        if r.value is not None
    ]

    # Fallback if DB has nothing for this sector
    if not result:
        for sk in source_keys:
            for metric_key, info in FALLBACK_INDICATORS.get(sk, {}).items():
                result.append({
                    "source":    SOURCES.get(sk, {}).get("label", sk),
                    "metric":    metric_key,
                    "label":     info.get("label", metric_key),
                    "value":     info.get("value"),
                    "unit":      info.get("unit", ""),
                    "period":    info.get("period", ""),
                    "direction": info.get("direction"),
                    "notes":     info.get("notes", ""),
                })
    return result


def get_macro_narrative_text(source_key: str) -> str:
    """Return stored raw page text."""
    try:
        with SessionLocal() as s:
            row = s.execute(
                select(MacroNarrative.raw_text).where(
                    MacroNarrative.source_key == source_key
                )
            ).first()
        return row[0] if row and row[0] else ""
    except Exception:
        return ""


# ─────────────────────────────────────────────────────────────────────────────
#  CLI
# ─────────────────────────────────────────────────────────────────────────────
def _show_status():
    from sqlalchemy import func
    with SessionLocal() as s:
        rows = s.execute(
            select(
                MacroIndicator.source_key,
                func.count().label("n"),
                func.max(MacroIndicator.scraped_at).label("last"),
            ).group_by(MacroIndicator.source_key)
        ).all()
        narr = s.execute(
            select(MacroNarrative.source_key, MacroNarrative.expires_at)
        ).all()
        inds = s.execute(
            select(MacroIndicator).order_by(
                MacroIndicator.source_key, MacroIndicator.metric
            )
        ).scalars().all()

    expiry_map = {sk: exp for sk, exp in narr}
    print(f"\n{'='*65}")
    print(f"Macro Web DB: {get_db_path()}")
    print(f"{'='*65}")
    for source_key, n, _last in rows:
        exp   = expiry_map.get(source_key, "?")
        fresh = "✅ fresh" if _is_fresh(source_key) else "⚠️  stale"
        print(f"  {source_key:25s} {n:3d} indicators  {fresh}  expires: {exp[:19] if exp else 'N/A'}")

    print(f"\nAll indicators:")
    for r in inds:
        print(f"  [{r.source_key[:15]}] {r.metric:30s} = {r.value} {r.unit or ''} ({r.period or ''})")
    print(f"{'='*65}\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Macro Web Scraper v2")
    parser.add_argument("--source", type=str, default=None,
                        help=f"Specific source to refresh: {', '.join(SOURCES.keys())}")
    parser.add_argument("--status", action="store_true", help="Show cached data")
    parser.add_argument("--force",  action="store_true", help="Ignore TTL, re-scrape all")
    args = parser.parse_args()

    if args.status:
        _show_status()
        sys.exit(0)

    if args.source:
        ok = scrape_source(args.source)
        print(f"[macro-web] {args.source}: {'ok' if ok else 'failed'}", flush=True)
    else:
        results = refresh_all(force=args.force)
        print(f"[macro-web] Results: {results}", flush=True)
