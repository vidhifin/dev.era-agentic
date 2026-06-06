"""
ERA — Portfolio Pre-warm Script
================================
Fetches the latest 13F portfolio from SEC EDGAR for every global investor
that has an edgar_cik set in investors.json, and saves it as a static
fallback JSON at knowledge/portfolios/{slug}.json.

Run manually:
    python prewarm_portfolios.py

Run on server startup (add to main.py):
    import threading
    threading.Thread(target=prewarm_all, daemon=True).start()

What it does:
  1. Reads investors.json — finds all investors with edgar_cik set
  2. For each: fetches SEC EDGAR submissions → finds latest 13F-HR
  3. Downloads infotable XML → parses holdings
  4. Saves to knowledge/portfolios/{slug}.json (static fallback)
  5. Also writes to cache so live requests are served from cache

Skips investors that already have a fresh static file (< 90 days old).
Force-refresh everything with: python prewarm_portfolios.py --force
"""

import json
import logging
import sys
import time
from pathlib import Path

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-7s  %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("prewarm")

_HERE       = Path(__file__).parent
_INVESTORS  = _HERE / "knowledge" / "investors.json"
_STATIC_DIR = _HERE / "knowledge" / "portfolios"
_CACHE_DIR  = _STATIC_DIR / "cache"
_CACHE_DIR.mkdir(parents=True, exist_ok=True)

REFRESH_DAYS = 90   # skip static file if newer than this


def _static_path(slug: str) -> Path:
    return _STATIC_DIR / f"{slug}.json"


def _is_fresh(slug: str) -> bool:
    p = _static_path(slug)
    if not p.exists():
        return False
    age_days = (time.time() - p.stat().st_mtime) / 86400
    return age_days < REFRESH_DAYS


def prewarm_all(force: bool = False) -> None:
    """Fetch and save static fallback JSON for every investor with edgar_cik."""
    try:
        investors = json.loads(_INVESTORS.read_text(encoding="utf-8"))
    except Exception as e:
        log.error("Could not read investors.json: %s", e)
        return

    targets = [i for i in investors if i.get("edgar_cik")]
    log.info("Pre-warming portfolios for %d global investors ...", len(targets))

    # Import scraper after path is set up
    sys.path.insert(0, str(_HERE))
    try:
        from portfolio_scraper import _scrape_edgar_13f, _write_cache
    except ImportError as e:
        log.error("Could not import portfolio_scraper: %s", e)
        return

    results = {"ok": 0, "skipped": 0, "failed": 0}

    for inv in targets:
        slug   = inv["slug"]
        cik    = inv["edgar_cik"]
        name   = inv["name"]
        entity = inv.get("edgar_entity", name)

        if not force and _is_fresh(slug):
            log.info("  %-30s SKIP  (static file < %d days old)", name, REFRESH_DAYS)
            results["skipped"] += 1
            continue

        log.info("  %-30s fetching EDGAR CIK %s ...", name, cik)
        try:
            portfolio = _scrape_edgar_13f(slug, {
                "cik":    cik,
                "name":   name,
                "entity": entity,
            })
            if not portfolio:
                log.warning("  %-30s no data returned", name)
                results["failed"] += 1
                continue

            # Save as static fallback
            portfolio["_source_type"] = "static"
            _static_path(slug).write_text(
                json.dumps(portfolio, indent=2, ensure_ascii=False),
                encoding="utf-8"
            )

            # Also update cache so live requests are served instantly
            _write_cache(slug, portfolio)

            holdings_n = len(portfolio.get("holdings", []))
            log.info("  %-30s OK    %s  %d holdings saved", name, portfolio.get("as_of", "?"), holdings_n)
            results["ok"] += 1

        except Exception as e:
            log.error("  %-30s FAILED: %s", name, e)
            results["failed"] += 1

        # Small delay to be polite to SEC EDGAR servers
        time.sleep(1)

    log.info(
        "Done. OK=%d  Skipped=%d  Failed=%d",
        results["ok"], results["skipped"], results["failed"]
    )


if __name__ == "__main__":
    force = "--force" in sys.argv
    if force:
        log.info("Force mode — refreshing all static files regardless of age")
    prewarm_all(force=force)
