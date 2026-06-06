r"""
scrape_promoter_stakes.py
=========================
Scrapes individual promoter entity breakdown from Screener.in's JSON API
for all NSE-listed companies and stores it in `promoter_stakes` table.

API endpoint discovered via reverse-engineering Screener.in's JS:
    GET /api/3/{screenerID}/investors/promoters/quarterly/
    Response: {"Entity Name": {"Dec 2024": "74.89", "Sep 2024": "74.87", ...}, ...}

The screenerID is found in the company page HTML via:
    re.findall(r'data-row-company-id="(\d+)"', str(style_tags))

Schema
------
promoter_stakes (
    subsidiary_symbol   VARCHAR,   -- NSE symbol of the company being held
    promoter_name       VARCHAR,   -- full entity name as shown on Screener
    promoter_symbol     VARCHAR,   -- resolved NSE symbol of the promoter (NULL if unresolved)
    stake_pct           DOUBLE,    -- latest % stake
    quarter_end         DATE,      -- as of which quarter
    PRIMARY KEY (subsidiary_symbol, promoter_name, quarter_end)
)

Reverse lookup for SOTP
-----------------------
When valuing ICICIBANK, query:
    SELECT subsidiary_symbol, promoter_name, stake_pct
    FROM promoter_stakes
    WHERE promoter_symbol = 'ICICIBANK'
    ORDER BY quarter_end DESC

This returns all listed companies where ICICI Bank is a promoter.

Usage
-----
    python3 scrape_promoter_stakes.py                  # scrape all companies
    python3 scrape_promoter_stakes.py --symbols TCS INFY   # specific symbols
    python3 scrape_promoter_stakes.py --resolve-only   # only re-run symbol matching
    python3 scrape_promoter_stakes.py --status         # print table stats
    python3 scrape_promoter_stakes.py --reset          # drop + recreate table
"""

import argparse
import sys
import time
import re
from datetime import datetime
from pathlib import Path

import duckdb

# requests + BeautifulSoup are only needed for the live scraping functions,
# not for get_listed_subsidiaries (which just reads DuckDB).  Lazy-import them
# so the module can be imported by the API server even if these packages are
# absent from the EC2 environment.
try:
    import requests as _requests
    from bs4 import BeautifulSoup as _BeautifulSoup
    _SCRAPE_DEPS_OK = True
except ImportError:
    _requests = None          # type: ignore
    _BeautifulSoup = None     # type: ignore
    _SCRAPE_DEPS_OK = False

# ── Paths ─────────────────────────────────────────────────────────────────────
_HERE    = Path(__file__).parent.resolve()   # absolute path, resolves symlinks
_DB_PATH = _HERE / "india_market.duckdb"
# NOTE: promoter_stakes lives ONLY in the local india_market.duckdb — never in
# MotherDuck.  Do NOT use db_config here: it inherits LOCAL_DB_PATH from the
# server's .env which may contain a relative path that resolves incorrectly
# (e.g. era-server/.env has LOCAL_DB_PATH=../../india_market.duckdb which
# db_config resolves relative to era-agentic/ → /home/india_market.duckdb).
# Always open _DB_PATH directly.

SCRAPE_DELAY = 1.5   # seconds between companies
PAGE_DELAY   = 0.5   # extra pause between page fetch and API call

# Screener.in headers — must include Referer for the JSON API
_SCR_HDR = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

_API_HDR = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "X-Requested-With": "XMLHttpRequest",
}


# ══════════════════════════════════════════════════════════════════════════════
#  DB CONNECTION
# ══════════════════════════════════════════════════════════════════════════════
def get_db(read_only: bool = False) -> duckdb.DuckDBPyConnection:
    """Always connect to the local india_market.duckdb next to this script."""
    return duckdb.connect(str(_DB_PATH), read_only=read_only)


# ══════════════════════════════════════════════════════════════════════════════
#  TABLE SETUP
# ══════════════════════════════════════════════════════════════════════════════
def init_table():
    con = get_db()
    con.execute("""
        CREATE TABLE IF NOT EXISTS promoter_stakes (
            subsidiary_symbol   VARCHAR NOT NULL,
            promoter_name       VARCHAR NOT NULL,
            promoter_symbol     VARCHAR,
            stake_pct           DOUBLE,
            quarter_end         DATE    NOT NULL,
            PRIMARY KEY (subsidiary_symbol, promoter_name, quarter_end)
        )
    """)
    con.execute("CREATE INDEX IF NOT EXISTS idx_ps_sub  ON promoter_stakes(subsidiary_symbol)")
    con.execute("CREATE INDEX IF NOT EXISTS idx_ps_prom ON promoter_stakes(promoter_symbol)")
    con.close()
    print("[init] promoter_stakes table ready", flush=True)


# ══════════════════════════════════════════════════════════════════════════════
#  SCREENER.IN SCRAPER
# ══════════════════════════════════════════════════════════════════════════════
def _get_screener_id(html: str) -> str | None:
    """
    Extract Screener's internal company ID from the page HTML.
    Found in style tags as: data-row-company-id="12345"
    Also checked in div/section data attributes as fallback.
    """
    # Primary: style tags (BuildAlgos confirmed method)
    soup = _BeautifulSoup(html, "lxml")
    for style in soup.find_all("style"):
        ids = re.findall(r'data-row-company-id=["\']?(\d+)["\']?', str(style))
        if ids:
            return ids[0]

    # Fallback: any element with data-row-company-id
    el = soup.find(attrs={"data-row-company-id": True})
    if el:
        return el["data-row-company-id"]

    # Fallback 2: look for it anywhere in the raw HTML
    m = re.search(r'data-row-company-id=["\']?(\d+)["\']?', html)
    if m:
        return m.group(1)

    return None


def _parse_quarter(text: str) -> str | None:
    """Convert 'Dec 2024' → '2024-12-01' (first of month as quarter proxy)."""
    try:
        return datetime.strptime(text.strip(), "%b %Y").strftime("%Y-%m-%d")
    except ValueError:
        return None


def _scrape_promoter_entities(symbol: str, session: "_requests.Session") -> list[dict]:
    """
    1. Fetch company page → extract screenerID
    2. Call /api/3/{screenerID}/investors/promoters/quarterly/
    3. Parse JSON → list of {promoter_name, stake_pct, quarter_end}

    Returns ALL quarters available (most recent first), not just the latest.
    """
    slugs = [symbol, symbol.replace("&", "AND")]

    for slug in slugs:
        for page_url in (
            f"https://www.screener.in/company/{slug}/consolidated/",
            f"https://www.screener.in/company/{slug}/",
        ):
            try:
                r = session.get(page_url, headers=_SCR_HDR, timeout=20)
                if r.status_code == 404:
                    continue
                if not r.ok:
                    print(f"  [{symbol}] HTTP {r.status_code} on {page_url}", flush=True)
                    continue

                screener_id = _get_screener_id(r.text)
                if not screener_id:
                    print(f"  [{symbol}] Could not find screenerID in {page_url}", flush=True)
                    continue

                time.sleep(PAGE_DELAY)

                # Call the JSON API
                api_url = f"https://www.screener.in/api/3/{screener_id}/investors/promoters/quarterly/"
                api_headers = {**_API_HDR, "Referer": page_url}
                api_resp = session.get(api_url, headers=api_headers, timeout=20)

                if api_resp.status_code == 403:
                    print(f"  [{symbol}] 403 on promoters API — may need login", flush=True)
                    return []
                if not api_resp.ok:
                    print(f"  [{symbol}] HTTP {api_resp.status_code} on {api_url}", flush=True)
                    return []

                data = api_resp.json()

                # Response: {"Entity Name": {"Dec 2024": "74.89", ...}, ...}
                records = []
                for entity_name, quarters in data.items():
                    if not isinstance(quarters, dict):
                        continue
                    entity_name = entity_name.strip()
                    if not entity_name:
                        continue
                    # Skip aggregate rows
                    if entity_name.lower() in ("promoters", "total", "sub-total"):
                        continue

                    for qtr_str, pct_str in quarters.items():
                        qtr_date = _parse_quarter(qtr_str)
                        if not qtr_date:
                            continue
                        try:
                            pct = float(str(pct_str).replace(",", "").replace("%", "").strip())
                        except (ValueError, TypeError):
                            continue
                        # Skip zero-stake disclosures (global subsidiaries
                        # listed in filings with no economic stake)
                        if pct <= 0:
                            continue
                        records.append({
                            "promoter_name": entity_name,
                            "stake_pct":     pct,
                            "quarter_end":   qtr_date,
                        })

                return records

            except Exception as e:
                print(f"  [{symbol}] Error: {e}", flush=True)
                continue

    return []


# ══════════════════════════════════════════════════════════════════════════════
#  SYMBOL RESOLVER  (promoter_name → NSE symbol)
# ══════════════════════════════════════════════════════════════════════════════
def _build_name_index(con) -> dict[str, str]:
    """Build lookup: normalised_company_name → symbol from companies table."""
    rows = con.execute("SELECT symbol, company_name FROM companies").fetchall()
    index = {}
    for sym, name in rows:
        if name:
            key = _normalise(name)
            index[key] = sym
    return index


def _normalise(text: str) -> str:
    """Lowercase, strip legal suffixes, collapse whitespace."""
    text = text.lower()
    for suffix in [
        r"\blimited\b", r"\bltd\.?\b", r"\bprivate\b", r"\bpvt\.?\b",
        r"\bcorporation\b", r"\bcorp\.?\b", r"\benterprises\b",
        r"\bholdings?\b", r"\bgroup\b", r"\bindia\b", r"\bindian\b",
        r"\bfinancial services\b", r"\bfinancials?\b",
        r"\bbank\b", r"\binsurance\b", r"\bsecurities\b",
    ]:
        text = re.sub(suffix, " ", text)
    text = re.sub(r"[^a-z0-9 ]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _resolve_symbol(promoter_name: str, name_index: dict[str, str]) -> str | None:
    """Try to find the NSE symbol for a promoter entity name."""
    key = _normalise(promoter_name)
    if not key:
        return None

    # Exact match first
    if key in name_index:
        return name_index[key]

    # Token overlap Jaccard ≥ 0.5
    key_tokens = set(key.split())
    if len(key_tokens) < 2:
        return None

    best_sym   = None
    best_score = 0.0

    for name, sym in name_index.items():
        name_tokens = set(name.split())
        if not name_tokens:
            continue
        # Single-token company names (e.g. "infosys", "wipro", "cipla") are too
        # easily half-matched by a longer promoter name that merely contains that
        # word — e.g. "Globus Infosys Pvt Ltd" → {"globus","infosys"} vs {"infosys"}
        # scores exactly 0.5 and wrongly links Globus Spirits to Infosys. Such
        # single-token targets must match EXACTLY (the exact-match branch above),
        # never via fuzzy overlap.
        if len(name_tokens) < 2:
            continue
        overlap = len(key_tokens & name_tokens)
        score   = overlap / max(len(key_tokens | name_tokens), 1)
        if score > best_score and score >= 0.5:
            best_score = score
            best_sym   = sym

    return best_sym


def resolve_all_symbols(con):
    """Re-run symbol resolution for all rows where promoter_symbol is NULL."""
    name_index = _build_name_index(con)
    rows = con.execute(
        "SELECT DISTINCT promoter_name FROM promoter_stakes WHERE promoter_symbol IS NULL"
    ).fetchall()

    updated = 0
    for (promoter_name,) in rows:
        sym = _resolve_symbol(promoter_name, name_index)
        if sym:
            con.execute(
                "UPDATE promoter_stakes SET promoter_symbol = ? WHERE promoter_name = ?",
                [sym, promoter_name]
            )
            updated += 1

    print(f"[resolve] Resolved {updated}/{len(rows)} promoter names to NSE symbols", flush=True)


# ══════════════════════════════════════════════════════════════════════════════
#  MAIN SCRAPE LOOP
# ══════════════════════════════════════════════════════════════════════════════
def scrape_promoter_stakes(symbols: list[str] | None = None, latest_only: bool = True):
    """
    Args:
        symbols:     List of NSE symbols to scrape. None = all companies.
        latest_only: If True, only store the most recent quarter per promoter.
                     If False, store all available quarters (larger table).
    """
    con = get_db()
    init_table()

    # Get symbols to process
    if symbols:
        todo = symbols
    else:
        all_syms  = [r[0] for r in con.execute("SELECT symbol FROM companies ORDER BY symbol").fetchall()]
        done_syms = {r[0] for r in con.execute(
            "SELECT DISTINCT subsidiary_symbol FROM promoter_stakes"
        ).fetchall()}
        todo = [s for s in all_syms if s not in done_syms]

    print(f"\n📊  Scraping promoter stakes — {len(todo):,} companies to process", flush=True)
    print(f"    Estimated time: {len(todo) * SCRAPE_DELAY / 3600:.1f}–"
          f"{len(todo) * SCRAPE_DELAY * 2 / 3600:.1f} hrs\n", flush=True)

    if not _SCRAPE_DEPS_OK:
        print("[scrape] ERROR: 'requests' and 'beautifulsoup4' are required for scraping. "
              "Install them with: pip install requests beautifulsoup4", flush=True)
        return

    name_index = _build_name_index(con)
    # Use a persistent session so cookies carry over from page → API call
    session    = _requests.Session()

    inserted = 0
    skipped  = 0
    api_errors = 0

    for i, symbol in enumerate(todo, 1):
        records = _scrape_promoter_entities(symbol, session)

        if not records:
            skipped += 1
            api_errors += 1
            if i <= 10 or i % 100 == 0:
                print(f"  [{i}/{len(todo)}] {symbol}: no promoter breakdown found", flush=True)
        else:
            # If latest_only, keep only the most recent quarter per promoter entity
            if latest_only:
                seen: dict[str, dict] = {}
                for rec in sorted(records, key=lambda r: r["quarter_end"], reverse=True):
                    if rec["promoter_name"] not in seen:
                        seen[rec["promoter_name"]] = rec
                to_insert = list(seen.values())
            else:
                to_insert = records

            inserted_this = 0
            for rec in to_insert:
                promoter_sym = _resolve_symbol(rec["promoter_name"], name_index)
                try:
                    con.execute("""
                        INSERT OR REPLACE INTO promoter_stakes
                        (subsidiary_symbol, promoter_name, promoter_symbol, stake_pct, quarter_end)
                        VALUES (?, ?, ?, ?, ?)
                    """, [symbol, rec["promoter_name"], promoter_sym,
                          rec["stake_pct"], rec["quarter_end"]])
                    inserted += 1
                    inserted_this += 1
                except Exception as e:
                    print(f"  [{symbol}] Insert error: {e}", flush=True)

            if i <= 10 or i % 50 == 0:
                found_count = len(set(r["promoter_name"] for r in records))
                print(f"  [{i}/{len(todo)}] {symbol}: "
                      f"{found_count} promoters, {inserted_this} rows inserted", flush=True)

        # Early abort if API is returning 403 consistently
        if api_errors >= 5 and i <= 10:
            print(f"\n⚠️  First {i} companies all failed — API may require authentication.", flush=True)
            print("   Try: python3 scrape_promoter_stakes.py --test-api", flush=True)
            break

        time.sleep(SCRAPE_DELAY)

    con.close()
    print(f"\n✅  Done — {inserted} rows inserted, {skipped} companies with no data", flush=True)


# ══════════════════════════════════════════════════════════════════════════════
#  TEST — verify the API works before running full scrape
# ══════════════════════════════════════════════════════════════════════════════
def test_api(symbol: str = "ICICIBANK"):
    """Quick sanity-check: scrape one symbol and print the result."""
    print(f"\n🔍  Testing API with symbol: {symbol}", flush=True)
    if not _SCRAPE_DEPS_OK:
        print("   ❌ 'requests' or 'beautifulsoup4' not installed — cannot run test", flush=True)
        return

    session = _requests.Session()

    # Step 1: load company page
    page_url = f"https://www.screener.in/company/{symbol}/consolidated/"
    print(f"   Fetching: {page_url}", flush=True)
    r = session.get(page_url, headers=_SCR_HDR, timeout=20)
    print(f"   Page HTTP {r.status_code}", flush=True)

    screener_id = _get_screener_id(r.text)
    print(f"   screenerID: {screener_id}", flush=True)

    if not screener_id:
        print("   ❌ Could not find screenerID — check page HTML", flush=True)
        # Dump a snippet of the page for debugging
        soup = _BeautifulSoup(r.text, "lxml")
        styles = soup.find_all("style")
        print(f"   Page has {len(styles)} <style> tags", flush=True)
        if styles:
            print(f"   First style snippet: {str(styles[0])[:500]}", flush=True)
        return

    # Step 2: call promoters API
    time.sleep(PAGE_DELAY)
    api_url = f"https://www.screener.in/api/3/{screener_id}/investors/promoters/quarterly/"
    print(f"   API URL: {api_url}", flush=True)
    api_headers = {**_API_HDR, "Referer": page_url}
    api_resp = session.get(api_url, headers=api_headers, timeout=20)
    print(f"   API HTTP {api_resp.status_code}", flush=True)
    print(f"   Content-Type: {api_resp.headers.get('Content-Type', 'unknown')}", flush=True)

    if api_resp.ok:
        try:
            data = api_resp.json()
            print(f"\n   ✅ Got JSON response with {len(data)} entities:\n", flush=True)
            for entity, quarters in list(data.items())[:5]:
                latest_q = sorted(quarters.keys(), key=lambda q: _parse_quarter(q) or "", reverse=True)
                latest_pct = quarters.get(latest_q[0], "?") if latest_q else "?"
                print(f"     {entity}: {latest_pct}% (as of {latest_q[0] if latest_q else '?'})", flush=True)
            if len(data) > 5:
                print(f"     ... and {len(data) - 5} more", flush=True)
        except Exception as e:
            print(f"   ❌ JSON parse error: {e}", flush=True)
            print(f"   Raw response (first 500 chars): {api_resp.text[:500]}", flush=True)
    else:
        print(f"   ❌ API call failed: {api_resp.status_code}", flush=True)
        print(f"   Response: {api_resp.text[:500]}", flush=True)


# ══════════════════════════════════════════════════════════════════════════════
#  STATUS REPORT
# ══════════════════════════════════════════════════════════════════════════════
def print_status():
    con = get_db(read_only=True)
    try:
        total    = con.execute("SELECT COUNT(*) FROM promoter_stakes").fetchone()[0]
        subs     = con.execute("SELECT COUNT(DISTINCT subsidiary_symbol) FROM promoter_stakes").fetchone()[0]
        proms    = con.execute("SELECT COUNT(DISTINCT promoter_name) FROM promoter_stakes").fetchone()[0]
        resolved = con.execute(
            "SELECT COUNT(DISTINCT promoter_name) FROM promoter_stakes WHERE promoter_symbol IS NOT NULL"
        ).fetchone()[0]
        latest   = con.execute("SELECT MAX(quarter_end) FROM promoter_stakes").fetchone()[0]

        print(f"\n📊  promoter_stakes table status")
        print(f"    Total rows:            {total:,}")
        print(f"    Distinct subsidiaries: {subs:,}")
        print(f"    Distinct promoters:    {proms:,}")
        print(f"    Resolved to symbol:    {resolved:,} / {proms:,}")
        print(f"    Latest quarter:        {latest}")

        zero_rows = con.execute(
            "SELECT COUNT(*) FROM promoter_stakes WHERE stake_pct = 0"
        ).fetchone()[0]
        meaningful = con.execute(
            "SELECT COUNT(*) FROM promoter_stakes WHERE stake_pct > 0"
        ).fetchone()[0]
        print(f"    Meaningful rows (>0%):  {meaningful:,}")
        print(f"    Zero-stake rows:        {zero_rows:,}  (use --clean-zeros to purge)")

        print(f"\n    Top 15 parent companies by listed subsidiaries (stake > 0%):")
        rows = con.execute("""
            SELECT promoter_symbol,
                   COUNT(DISTINCT subsidiary_symbol) as subsidiaries,
                   STRING_AGG(DISTINCT subsidiary_symbol, ', ') as subs
            FROM promoter_stakes
            WHERE promoter_symbol IS NOT NULL
              AND stake_pct > 0
            GROUP BY promoter_symbol
            ORDER BY subsidiaries DESC
            LIMIT 15
        """).fetchall()
        for r in rows:
            print(f"      {r[0]:12s}  {r[1]:3d} subs  →  {r[2][:80]}")

    except Exception as e:
        print(f"[status] Error: {e}")
    finally:
        con.close()


# ══════════════════════════════════════════════════════════════════════════════
#  SOTP LOOKUP HELPER  (used by valuation engine)
# ══════════════════════════════════════════════════════════════════════════════
def get_listed_subsidiaries(parent_symbol: str, con=None,
                            min_stake: float = 0.01) -> list[dict]:
    """
    Returns all listed companies where parent_symbol is a promoter
    with a meaningful stake (>= min_stake %).

    Filters out 0.00% disclosures — these appear in promoter filings
    for global subsidiaries / related entities with no economic stake.

    Each dict: {subsidiary_symbol, promoter_name, stake_pct, quarter_end}
    Used by SOTPModel to find what listed stakes a parent company holds.
    """
    close_after = con is None
    if con is None:
        con = get_db(read_only=True)

    try:
        rows = con.execute("""
            SELECT subsidiary_symbol, promoter_name, stake_pct, quarter_end
            FROM promoter_stakes
            WHERE promoter_symbol = ?
              AND stake_pct >= ?
            ORDER BY quarter_end DESC, stake_pct DESC
        """, [parent_symbol, min_stake]).fetchall()

        # Deduplicate — keep highest stake per subsidiary (in case of
        # multiple promoter entities from same parent holding same sub)
        seen: dict[str, dict] = {}
        for sub_sym, prom_name, stake, qtr in rows:
            if sub_sym not in seen or stake > seen[sub_sym]["stake_pct"]:
                seen[sub_sym] = {
                    "subsidiary_symbol": sub_sym,
                    "promoter_name":     prom_name,
                    "stake_pct":         stake,
                    "quarter_end":       str(qtr),
                }
        return sorted(seen.values(), key=lambda x: x["stake_pct"], reverse=True)

    finally:
        if close_after:
            con.close()


# ══════════════════════════════════════════════════════════════════════════════
#  CLI
# ══════════════════════════════════════════════════════════════════════════════
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Scrape promoter stakes from Screener.in")
    parser.add_argument("--symbols",      nargs="+", help="Specific symbols to scrape")
    parser.add_argument("--resolve-only", action="store_true",
                        help="Only re-run symbol resolution (no scraping)")
    parser.add_argument("--status",       action="store_true", help="Print table stats and exit")
    parser.add_argument("--test-api",     action="store_true",
                        help="Test the API with one symbol (ICICIBANK) and exit")
    parser.add_argument("--test-symbol",  default="ICICIBANK",
                        help="Symbol to use for --test-api (default: ICICIBANK)")
    parser.add_argument("--all-quarters", action="store_true",
                        help="Store all available quarters, not just the latest")
    parser.add_argument("--reset",        action="store_true",
                        help="Drop and recreate promoter_stakes table (fresh start)")
    parser.add_argument("--clean-zeros",  action="store_true",
                        help="Delete all rows where stake_pct = 0 (noise from promoter filings)")
    args = parser.parse_args()

    if args.status:
        print_status()
        sys.exit(0)

    if args.test_api:
        test_api(symbol=args.test_symbol)
        sys.exit(0)

    if args.reset:
        con = get_db()
        con.execute("DROP TABLE IF EXISTS promoter_stakes")
        con.close()
        print("[reset] promoter_stakes table dropped", flush=True)

    if args.clean_zeros:
        con = get_db()
        n = con.execute("SELECT COUNT(*) FROM promoter_stakes WHERE stake_pct = 0").fetchone()[0]
        con.execute("DELETE FROM promoter_stakes WHERE stake_pct = 0")
        con.close()
        print(f"[clean-zeros] Deleted {n:,} zero-stake rows", flush=True)
        print_status()
        sys.exit(0)

    init_table()

    if args.resolve_only:
        con = get_db()
        resolve_all_symbols(con)
        con.close()
        sys.exit(0)

    scrape_promoter_stakes(
        symbols=args.symbols,
        latest_only=not args.all_quarters,
    )

    # Always run symbol resolution after scraping
    con = get_db()
    resolve_all_symbols(con)
    con.close()

    print_status()
