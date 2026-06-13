#!/usr/bin/env python3
"""Load BSE-only companies into the `companies` table (reproducible BSE universe).

WHY THIS EXISTS
---------------
The NSE universe is loaded by `india_market.py` (`load_companies()` ← NSE
EQUITY_L.csv). The BSE-only names (~2,600 companies that are NOT also on NSE)
were originally added to the live DB **manually / out-of-band** — there was no
committed loader, so a from-scratch rebuild would silently lose all BSE coverage
(prices via yfinance `.BO`, financials via the `bse_code` Screener slug).

This script is that missing loader. It is idempotent and safe to re-run.

SOURCE
------
BSE's official "List of Scrips" API (active equities):
  https://api.bseindia.com/BseIndiaAPI/api/ListofScripData/w?segment=Equity&status=Active
Fields used: SCRIP_CD → bse_code, scrip_id → symbol, ISIN_NUMBER → isin,
             Issuer_Name/Scrip_Name → company_name.

POLICY
------
- NSE is primary. A BSE scrip whose ISIN already exists in `companies` is
  dual-listed → the existing (NSE) row wins; we do NOT add a duplicate.
- Only BSE-EXCLUSIVE names are inserted, tagged `exchange='BSE'` with their
  numeric `bse_code` (the Screener slug + Yahoo `<code>.BO` ticker for BSE).
- Existing untagged rows are tagged `exchange='NSE'` (back-fills the column).

USAGE
-----
  python3 load_bse_companies.py                 # writes to the default DB
  python3 load_bse_companies.py --db PATH        # explicit DB
  python3 load_bse_companies.py --dry-run        # report only, no writes

NOTE: the API blocks bots without browser-like headers (Referer/Origin). The
DB must be writable — stop the API (release the DuckDB lock) before running,
same as the other writers. Run after the NSE load; refresh periodically to pick
up new BSE listings (suggested: alongside cap_refresh, semi-annually).
"""
from __future__ import annotations

import argparse
import sys

import duckdb
import requests

DEFAULT_DB = "/home/ubuntu/era-agentic/india_market.duckdb"
API_URL = (
    "https://api.bseindia.com/BseIndiaAPI/api/ListofScripData/w"
    "?Group=&Scripcode=&industry=&segment=Equity&status=Active"
)
HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Referer": "https://www.bseindia.com/",
    "Origin": "https://www.bseindia.com",
}


def fetch_bse_scrips() -> list[dict]:
    r = requests.get(API_URL, headers=HEADERS, timeout=60)
    r.raise_for_status()
    data = r.json()
    if not isinstance(data, list) or not data:
        raise SystemExit("BSE API returned no scrip list")
    return data


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", default=DEFAULT_DB)
    ap.add_argument("--dry-run", action="store_true", help="report only, no writes")
    args = ap.parse_args()

    con = duckdb.connect(args.db, read_only=args.dry_run)

    # Ensure the exchange/bse_code columns exist (idempotent).
    cols = [r[1] for r in con.execute("PRAGMA table_info('companies')").fetchall()]
    if not args.dry_run:
        if "exchange" not in cols:
            con.execute("ALTER TABLE companies ADD COLUMN exchange VARCHAR")
        if "bse_code" not in cols:
            con.execute("ALTER TABLE companies ADD COLUMN bse_code VARCHAR")
        # Back-fill the exchange tag for the NSE-loaded rows.
        con.execute("UPDATE companies SET exchange='NSE' WHERE exchange IS NULL")

    existing_isin = {
        r[0] for r in con.execute(
            "SELECT isin FROM companies WHERE isin IS NOT NULL"
        ).fetchall()
    }
    existing_sym = {r[0] for r in con.execute("SELECT symbol FROM companies").fetchall()}

    scrips = fetch_bse_scrips()
    print(f"BSE active-equity scrips fetched: {len(scrips)}", flush=True)

    to_insert: list[tuple] = []
    skipped_dual = skipped_collision = skipped_bad = 0
    for s in scrips:
        code = str(s.get("SCRIP_CD") or "").strip()
        sym = str(s.get("scrip_id") or "").strip().upper()
        isin = str(s.get("ISIN_NUMBER") or "").strip()
        name = (s.get("Issuer_Name") or s.get("Scrip_Name") or "").strip()
        if not code or not sym:
            skipped_bad += 1
            continue
        if isin and isin in existing_isin:
            skipped_dual += 1           # dual-listed → NSE row wins
            continue
        if sym in existing_sym:
            skipped_collision += 1      # symbol already used (different ISIN) → protect PK
            continue
        to_insert.append((sym, name, isin or None, "BSE", code))
        existing_sym.add(sym)
        if isin:
            existing_isin.add(isin)

    print(
        f"  to insert (BSE-only new): {len(to_insert)} | "
        f"skipped dual-listed: {skipped_dual} | symbol-collision: {skipped_collision} | "
        f"malformed: {skipped_bad}",
        flush=True,
    )
    for row in to_insert[:5]:
        print("   e.g.", row, flush=True)

    if args.dry_run:
        print("[dry-run] no writes made.", flush=True)
        con.close()
        return

    if to_insert:
        con.executemany(
            "INSERT INTO companies (symbol, company_name, isin, exchange, bse_code) "
            "VALUES (?, ?, ?, ?, ?) ON CONFLICT (symbol) DO NOTHING",
            to_insert,
        )

    for ex, n in con.execute(
        "SELECT COALESCE(exchange,'(null)'), COUNT(*) FROM companies GROUP BY 1 ORDER BY 2 DESC"
    ).fetchall():
        print(f"  {ex}: {n}", flush=True)
    con.close()


if __name__ == "__main__":
    main()
