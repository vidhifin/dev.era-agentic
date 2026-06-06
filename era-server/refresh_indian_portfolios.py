"""
refresh_indian_portfolios.py
-----------------------------
Quarterly refresh script for all Indian investor portfolios.

Pipeline per investor:
  1. Scrape Trendlyne (primary)
  2. If Trendlyne fails / returns < 3 holdings → fallback to Screener.in
  3. If both fail → keep existing static JSON unchanged (no overwrite)
  4. On success → write knowledge/portfolios/{slug}.json
                → delete knowledge/portfolios/cache/{slug}.json  (bust 24h cache)
                → clear in-memory cache entry

Run manually:
  python3 refresh_indian_portfolios.py

Run for a single investor:
  python3 refresh_indian_portfolios.py --slug ashish-kacholia

Quarterly cron (runs 25th of Jan/Apr/Jul/Oct at 02:00 IST = 20:30 UTC prev day):
  30 20 24 1,4,7,10 * cd /path/to/era-server && python3 refresh_indian_portfolios.py
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from datetime import datetime
from pathlib import Path

# ── Logging ───────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-7s  %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("refresh_indian")

# ── Paths ─────────────────────────────────────────────────────────────────────
_HERE       = Path(__file__).parent
_STATIC_DIR = _HERE / "knowledge" / "portfolios"
_CACHE_DIR  = _STATIC_DIR / "cache"

# ── All Indian investors (slug → human name) ─────────────────────────────────
INDIAN_INVESTORS = {
    "ashish-kacholia":     "Ashish Kacholia",
    "dolly-khanna":        "Dolly Khanna",
    "vijay-kedia":         "Vijay Kedia",
    "porinju-veliyath":    "Porinju Veliyath",
    "shivani-trivedi":     "Shivani Tejas Trivedi",
    "radhakishan-damani":  "Radhakishan Damani",
    "rakesh-jhunjhunwala": "Rakesh Jhunjhunwala",
}

# Delay between investor scrapes (be polite)
SCRAPE_DELAY = 3.0


# ── Core refresh for one investor ─────────────────────────────────────────────
def refresh_one(slug: str) -> dict:
    """
    Scrape, write static JSON, bust cache.
    Returns a result dict: {slug, status, source, holdings_count, error}
    """
    from portfolio_scraper import (
        _scrape_trendlyne, _scrape_screener,
        _TRENDLYNE_MAP, _SCREENER_MAP,
        _MEM_CACHE,
    )

    name = INDIAN_INVESTORS.get(slug, slug)
    log.info("── %s (%s) ──────────────────────────────", name, slug)

    # ── 1. Try Trendlyne ──────────────────────────────────────────────────────
    data = None
    source_used = None

    if slug in _TRENDLYNE_MAP:
        log.info("  [trendlyne] scraping %s …", _TRENDLYNE_MAP[slug])
        try:
            data = _scrape_trendlyne(slug, _TRENDLYNE_MAP[slug])
            if data and len(data.get("holdings", [])) >= 3:
                source_used = "trendlyne"
                log.info("  [trendlyne] ✓  %d holdings", len(data["holdings"]))
            else:
                log.warning("  [trendlyne] thin data (%d holdings) — trying Screener.in",
                            len(data.get("holdings", [])) if data else 0)
                data = None
        except Exception as e:
            log.warning("  [trendlyne] failed: %s", e)
            data = None

    # ── 2. Fallback: Screener.in ──────────────────────────────────────────────
    if data is None and slug in _SCREENER_MAP:
        log.info("  [screener] scraping %s …", _SCREENER_MAP[slug])
        try:
            data = _scrape_screener(slug, _SCREENER_MAP[slug])
            if data and len(data.get("holdings", [])) >= 3:
                source_used = "screener"
                log.info("  [screener] ✓  %d holdings", len(data["holdings"]))
            else:
                log.warning("  [screener] thin data — keeping existing static JSON")
                data = None
        except Exception as e:
            log.warning("  [screener] failed: %s", e)
            data = None

    # ── 3. If both failed, skip ───────────────────────────────────────────────
    if data is None:
        log.error("  ✗  both sources failed for %s — static JSON unchanged", slug)
        return {"slug": slug, "status": "failed", "source": None,
                "holdings_count": 0, "error": "both sources failed"}

    # ── 4. Write static JSON ──────────────────────────────────────────────────
    data["_source_type"]  = "static"          # mark as canonical snapshot
    data["_refreshed_at"] = datetime.utcnow().isoformat() + "Z"
    # Remove cache-internal field if it crept in
    data.pop("_cached_at", None)

    static_path = _STATIC_DIR / f"{slug}.json"
    try:
        static_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        log.info("  ✓  wrote %s", static_path.name)
    except Exception as e:
        log.error("  ✗  could not write static JSON: %s", e)
        return {"slug": slug, "status": "failed", "source": source_used,
                "holdings_count": len(data.get("holdings", [])), "error": str(e)}

    # ── 5. Bust 24h cache ─────────────────────────────────────────────────────
    cache_path = _CACHE_DIR / f"{slug}.json"
    if cache_path.exists():
        try:
            cache_path.unlink()
            log.info("  ✓  deleted cache/%s.json", slug)
        except Exception as e:
            log.warning("  ⚠  could not delete cache file: %s", e)

    # Clear in-memory cache entry (safe even if key absent)
    _MEM_CACHE.pop(slug, None)
    log.info("  ✓  memory cache cleared for %s", slug)

    return {
        "slug":           slug,
        "status":         "ok",
        "source":         source_used,
        "holdings_count": len(data.get("holdings", [])),
        "as_of":          data.get("as_of", "?"),
        "error":          None,
    }


# ── Main ──────────────────────────────────────────────────────────────────────
def main():
    parser = argparse.ArgumentParser(description="Refresh Indian investor portfolios")
    parser.add_argument(
        "--slug", metavar="SLUG",
        help="Refresh a single investor only (e.g. ashish-kacholia)"
    )
    parser.add_argument(
        "--delay", type=float, default=SCRAPE_DELAY,
        help=f"Seconds between investor scrapes (default: {SCRAPE_DELAY})"
    )
    args = parser.parse_args()

    if args.slug:
        if args.slug not in INDIAN_INVESTORS:
            log.error("Unknown slug '%s'. Valid: %s", args.slug,
                      ", ".join(INDIAN_INVESTORS))
            sys.exit(1)
        slugs = [args.slug]
    else:
        slugs = list(INDIAN_INVESTORS.keys())

    log.info("═══ Indian Portfolio Refresh  —  %s  ═══", datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC"))
    log.info("Investors to refresh: %d", len(slugs))

    results = []
    for i, slug in enumerate(slugs, 1):
        result = refresh_one(slug)
        results.append(result)
        if i < len(slugs):
            log.info("  sleeping %.1fs …", args.delay)
            time.sleep(args.delay)

    # ── Summary ───────────────────────────────────────────────────────────────
    ok      = [r for r in results if r["status"] == "ok"]
    failed  = [r for r in results if r["status"] != "ok"]

    log.info("")
    log.info("═══ Summary ═══════════════════════════════════════")
    log.info("  ✓  Success : %d", len(ok))
    log.info("  ✗  Failed  : %d", len(failed))
    for r in ok:
        log.info("     %-25s  %-10s  %d holdings  (%s)",
                 r["slug"], r["source"], r["holdings_count"], r["as_of"])
    for r in failed:
        log.info("     %-25s  FAILED  — %s", r["slug"], r.get("error", ""))
    log.info("═══════════════════════════════════════════════════")

    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
