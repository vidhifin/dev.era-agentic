#!/usr/bin/env python3
"""
scrape_screener_classification.py
=================================
Fetch Screener.in's 4-level industry taxonomy for every company in
india_market.duckdb and store it, so that *peer groups* can be derived by a
simple `GROUP BY` on the level-4 industry code — instead of the useless coarse
`sector` column (where all 289 "Capital Goods" names share one label).

Screener encodes the taxonomy in the company-page breadcrumb as title-tagged
links, e.g. for CGPOWER:

    /market/IN07/                       title="Broad Sector"   → Industrials
    /market/IN07/IN0702/                title="Sector"         → Capital Goods
    /market/IN07/IN0702/IN070203/       title="Broad Industry" → Electrical Equipment
    /market/IN07/IN0702/IN070203/IN070203001/  title="Industry"→ Heavy Electrical Equipment

The level-4 code (IN070203001) is the PEER-GROUP KEY: every company sharing it is
a true comparable (Hitachi Energy, ABB, BHEL, Siemens, Siemens Energy, GE Vernova
T&D, CG Power …), which is exactly Screener's "Peer comparison / Median: N Co."

New columns added to `companies` (idempotent):
    scr_l1_broad_sector, scr_l2_sector, scr_l3_broad_industry, scr_l4_industry,
    scr_industry_code,  scr_classified_at

Usage:
    # validate the parser on a few names, no DB write:
    python3 scrape_screener_classification.py --symbols CGPOWER,TCS,HDFCBANK --dry-run

    # full run (resumes; skips already-classified unless --force):
    python3 scrape_screener_classification.py --db-path /home/ubuntu/india_market.duckdb

    # re-tag everything:
    python3 scrape_screener_classification.py --db-path /home/ubuntu/india_market.duckdb --force

Dependencies: requests, beautifulsoup4, duckdb
"""
import argparse
import re
import sys
import time
from datetime import datetime
from pathlib import Path

import requests
try:
    from bs4 import BeautifulSoup
    import duckdb
except ImportError as e:
    print(f"ERROR: missing package ({e}). Run: pip install beautifulsoup4 duckdb requests")
    sys.exit(1)

SCREENER_BASE = "https://www.screener.in"
HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                   "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate",
}

# Screener breadcrumb title attribute → our column. Order = hierarchy depth.
TITLE_TO_COL = {
    "Broad Sector":   "scr_l1_broad_sector",
    "Sector":         "scr_l2_sector",
    "Broad Industry": "scr_l3_broad_industry",
    "Industry":       "scr_l4_industry",
}


def extract_taxonomy(html: str) -> dict:
    """Return {col: name} plus 'scr_industry_code' from the company-page breadcrumb."""
    soup = BeautifulSoup(html, "html.parser")
    out = {}
    industry_code = None
    for a in soup.select("a[href*='/market/IN']"):
        title = (a.get("title") or "").strip()
        name  = a.get_text(strip=True)
        href  = a.get("href", "")
        if title in TITLE_TO_COL and name:
            out[TITLE_TO_COL[title]] = name
            if title == "Industry":
                codes = re.findall(r"IN\d+", href)
                if codes:
                    industry_code = codes[-1]   # deepest segment = peer key
    if industry_code:
        out["scr_industry_code"] = industry_code
    return out


def fetch_company_html(session: requests.Session, symbol: str) -> str | None:
    for suffix in ("/consolidated/", "/"):
        url = f"{SCREENER_BASE}/company/{symbol}{suffix}"
        try:
            r = session.get(url, timeout=20)
            if r.status_code == 200 and "/company/" in r.url:
                return r.text
            if r.status_code == 404:
                return None
        except Exception as e:
            print(f"      ⚠  {url}: {e}")
        time.sleep(0.5)
    return None


def ensure_columns(con):
    for col in ("scr_l1_broad_sector", "scr_l2_sector", "scr_l3_broad_industry",
                "scr_l4_industry", "scr_industry_code"):
        con.execute(f"ALTER TABLE companies ADD COLUMN IF NOT EXISTS {col} VARCHAR")
    con.execute("ALTER TABLE companies ADD COLUMN IF NOT EXISTS scr_classified_at TIMESTAMP")


def main():
    ap = argparse.ArgumentParser(description="Scrape Screener 4-level industry taxonomy")
    ap.add_argument("--db-path", default="india_market.duckdb", help="path to india_market.duckdb")
    ap.add_argument("--symbols", default=None, help="comma-separated symbols (default: whole table)")
    ap.add_argument("--limit", type=int, default=None, help="cap number of symbols")
    ap.add_argument("--force", action="store_true", help="re-classify even if already tagged")
    ap.add_argument("--dry-run", action="store_true", help="fetch + print, no DB write")
    ap.add_argument("--sleep", type=float, default=0.7, help="seconds between requests")
    args = ap.parse_args()

    db = Path(args.db_path)
    if not db.exists():
        print(f"ERROR: DB not found: {db}")
        sys.exit(1)

    con = duckdb.connect(str(db))
    if not args.dry_run:
        ensure_columns(con)

    if args.symbols:
        symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    else:
        where = "" if args.force else \
            "WHERE scr_industry_code IS NULL" if _has_col(con, "scr_industry_code") else ""
        rows = con.execute(
            f"SELECT symbol FROM companies {where} ORDER BY symbol").fetchall()
        symbols = [r[0] for r in rows]
    if args.limit:
        symbols = symbols[:args.limit]

    print(f"[screener-tax] DB={db}  symbols={len(symbols)}  dry_run={args.dry_run}  force={args.force}")
    session = requests.Session()
    session.headers.update(HEADERS)

    ok = miss = fail = 0
    t0 = time.time()
    for i, sym in enumerate(symbols, 1):
        html = fetch_company_html(session, sym)
        if not html:
            miss += 1
            print(f"  [{i}/{len(symbols)}] {sym:<14} — no Screener page")
            time.sleep(args.sleep)
            continue
        tax = extract_taxonomy(html)
        if not tax.get("scr_industry_code"):
            fail += 1
            print(f"  [{i}/{len(symbols)}] {sym:<14} — page fetched but no taxonomy found")
            time.sleep(args.sleep)
            continue
        ok += 1
        crumb = " › ".join(filter(None, [
            tax.get("scr_l1_broad_sector"), tax.get("scr_l2_sector"),
            tax.get("scr_l3_broad_industry"), tax.get("scr_l4_industry")]))
        print(f"  [{i}/{len(symbols)}] {sym:<14} [{tax['scr_industry_code']}] {crumb}")

        if not args.dry_run:
            sets, vals = [], []
            for col in ("scr_l1_broad_sector", "scr_l2_sector", "scr_l3_broad_industry",
                        "scr_l4_industry", "scr_industry_code"):
                sets.append(f"{col} = ?")
                vals.append(tax.get(col))
            sets.append("scr_classified_at = ?")
            vals.append(datetime.now())
            vals.append(sym)
            con.execute(f"UPDATE companies SET {', '.join(sets)} WHERE symbol = ?", vals)
        time.sleep(args.sleep)

    print(f"\n[screener-tax] done in {time.time()-t0:.0f}s  "
          f"classified={ok}  no_page={miss}  no_taxonomy={fail}")
    if not args.dry_run:
        print("[screener-tax] peer groups now available via: "
              "GROUP BY scr_industry_code")
    con.close()


def _has_col(con, col) -> bool:
    cols = [r[1] for r in con.execute("PRAGMA table_info('companies')").fetchall()]
    return col in cols


if __name__ == "__main__":
    main()
