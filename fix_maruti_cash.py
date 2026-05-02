#!/usr/bin/env python3
"""
fix_maruti_cash.py
------------------
Targeted fix for companies missing cash_equivalents / cash_from_financing
in their latest annual (FY2026) record. Scrapes Screener.in with verbose
label diagnostics, then writes directly to the DB.

Usage:
    python3 era-agentic/fix_maruti_cash.py              # fix MARUTI only
    python3 era-agentic/fix_maruti_cash.py --all-null   # fix all companies with null FY2026 cash fields
    python3 era-agentic/fix_maruti_cash.py --diagnose   # print table labels only (no DB write)
    python3 era-agentic/fix_maruti_cash.py INFY TCS     # fix specific tickers
"""

import sys, re, time, math, os
import duckdb
import requests
import pandas as pd
from bs4 import BeautifulSoup

# ── Config ─────────────────────────────────────────────────────────────────────
# Resolve DB path relative to this script's location (works whether you run
# from ERA/ or from ERA/era-agentic/)
_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH     = os.path.join(_SCRIPT_DIR, "..", "india_market.duckdb")
DELAY      = 1.5      # seconds between Screener.in requests
TIMEOUT    = 25

_SCR_HDR = {
    "User-Agent":      "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                       "AppleWebKit/537.36 (KHTML, like Gecko) "
                       "Chrome/124.0.0.0 Safari/537.36",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept":          "text/html,application/xhtml+xml",
    "Referer":         "https://www.screener.in/",
}

# Extended label sets — cast a wider net than the main scraper
_CASH_EQUIV_LABELS = [
    "cash and cash equivalents",
    "cash & cash equivalents",
    "cash equivalents",
    "cash and bank balances",
    "cash & bank balances",
    "cash and bank",
    "cash & bank",
    "cash balance",
    "cash in hand",
    "bank balances",
    # NOTE: bare "cash" intentionally excluded — too broad, matches CF rows
]

def _matches_cash_equiv(label):
    """Strict match: label must contain one of the multi-word cash-equivalents phrases."""
    return any(kw in label for kw in _CASH_EQUIV_LABELS)
_FINANCING_LABELS = [
    "cash from financing activity",        # Screener.in singular form (e.g. MARUTI)
    "cash from financing activities",
    "cash from financing",
    "net cash from financing activity",
    "net cash from financing activities",
    "net cash from financing",
    "net cash used in financing activity",
    "net cash used in financing activities",
    "net cash used in financing",
    "financing activity",
    "financing activities",
    "cash flows from financing activity",
    "cash flows from financing activities",
]
_OPERATING_LABELS = [
    "cash from operating activity",        # Screener.in singular form
    "cash from operating activities",
    "cash from operating",
    "net cash from operating activity",
    "net cash from operating activities",
    "net cash from operating",
    "net cash provided by operating",
    "operating activity",
    "operating activities",
    "cash flows from operating activity",
    "cash flows from operating activities",
    "cash generated from operations",
]
_INVESTING_LABELS = [
    "cash from investing activity",
    "cash from investing activities",
    "cash from investing",
    "net cash from investing activity",
    "net cash from investing activities",
    "net cash from investing",
    "net cash used in investing activity",
    "net cash used in investing activities",
    "net cash used in investing",
    "investing activity",
    "investing activities",
]
_FCF_LABELS = [
    "free cash flow",
    "fcf",
]

# ── Helpers ────────────────────────────────────────────────────────────────────

def _sf(v, nd=2):
    """Round to nd decimal places; return None if NaN/inf."""
    try:
        f = float(v)
        return None if (math.isnan(f) or math.isinf(f)) else round(f, nd)
    except Exception:
        return None


def _parse_number(s):
    """Parse a Screener.in cell like '12,345.67' or '-1,234' into float."""
    if not s:
        return None
    s2 = re.sub(r"[,\s]", "", str(s).strip())
    try:
        return float(s2)
    except ValueError:
        return None


def _parse_year(hdr):
    """
    Return the fiscal year integer from a header like:
        'Mar 2026', '2026', 'TTM', etc.
    Returns None if not parseable.
    """
    m = re.search(r'\b(20\d{2})\b', hdr)
    return int(m.group(1)) if m else None


def _cell_text(td):
    return td.get_text(strip=True).replace('\xa0', ' ')


def _scrape_maruti(symbol, diagnose=False):
    """
    Scrape Screener.in for `symbol` and return a dict:
        { year: { 'cash_equivalents': float|None,
                  'cash_from_financing': float|None,
                  'operating_cash_flow': float|None } }

    If diagnose=True, print all table labels found (no DB write).
    """
    results = {}

    for url in [
        f"https://www.screener.in/company/{symbol}/consolidated/",
        f"https://www.screener.in/company/{symbol}/",
    ]:
        print(f"   Fetching {url} …", flush=True)
        try:
            resp = requests.get(url, headers=_SCR_HDR, timeout=TIMEOUT)
        except Exception as e:
            print(f"   ✗ Request error: {e}")
            continue

        if not resp.ok:
            print(f"   ✗ HTTP {resp.status_code}")
            continue

        print(f"   ✓ HTTP {resp.status_code} ({len(resp.text):,} bytes)")
        soup = BeautifulSoup(resp.text, "lxml")

        for tbl_idx, table in enumerate(soup.find_all("table")):
            rows = table.find_all("tr")
            if not rows:
                continue

            # Build headers from first row
            header_tds = rows[0].find_all(["td", "th"])
            headers = [_cell_text(td) for td in header_tds]

            # Detect annual-style headers (contain a 4-digit year)
            yr_headers = [h for h in headers if re.search(r'\b20\d{2}\b', h)]
            if len(yr_headers) < 2:
                continue   # skip tables with fewer than 2 year-columns

            # Collect all row labels
            row_labels = []
            row_map = {}  # label_lower -> list of cell texts (one per header)
            for row in rows[1:]:
                tds = row.find_all(["td", "th"])
                if not tds:
                    continue
                label = _cell_text(tds[0]).lower().strip()
                cells = [_cell_text(td) for td in tds[1:]]
                row_labels.append(label)
                row_map[label] = cells

            if diagnose:
                print(f"\n   ── Table {tbl_idx} | Headers: {headers[:6]} …")
                for lbl in row_labels:
                    print(f"         '{lbl}'")
                continue

            # Try to extract cash fields from this table
            for label, cells in row_map.items():
                for i, hdr in enumerate(headers[1:]):  # skip first (label) col
                    yr = _parse_year(hdr)
                    if yr is None or i >= len(cells):
                        continue
                    val = _parse_number(cells[i])
                    if val is None:
                        continue

                    if yr not in results:
                        results[yr] = {}

                    # Check for cash_equivalents (strict match to avoid CF row false positives)
                    if _matches_cash_equiv(label):
                        if "cash_equivalents" not in results[yr]:
                            results[yr]["cash_equivalents"] = _sf(val)
                            print(f"   ✓ cash_equivalents FY{yr}: {val}  (label: '{label}')")

                    # Check for cash_from_financing
                    if any(kw in label for kw in _FINANCING_LABELS):
                        if "cash_from_financing" not in results[yr]:
                            results[yr]["cash_from_financing"] = _sf(val)
                            print(f"   ✓ cash_from_financing FY{yr}: {val}  (label: '{label}')")

                    # Capture investing CF (signed)
                    if any(kw in label for kw in _INVESTING_LABELS):
                        if "investing_cf" not in results[yr]:
                            results[yr]["investing_cf"] = _sf(val)

                    # Capture Screener's own FCF value (more accurate than OCF - investing_cf)
                    if any(kw in label for kw in _FCF_LABELS):
                        if "free_cash_flow" not in results[yr]:
                            results[yr]["free_cash_flow"] = _sf(val)
                            print(f"   ✓ free_cash_flow  FY{yr}: {val}  (label: '{label}')")

                    # Also capture operating CF for context
                    if any(kw in label for kw in _OPERATING_LABELS):
                        if "operating_cash_flow" not in results[yr]:
                            results[yr]["operating_cash_flow"] = _sf(val)

        if results or diagnose:
            break   # got data from first working URL
        time.sleep(DELAY)

    return results


def apply_to_db(symbol, data, dry_run=False):
    """Write extracted cash fields to the DB for the given symbol."""
    if not data:
        print(f"   ⚠ No cash data extracted for {symbol}")
        return

    con = duckdb.connect(DB_PATH)

    for yr, fields in data.items():
        # Check if this annual record exists
        existing = con.execute(
            "SELECT year, cash_equivalents, cash_from_financing, free_cash_flow, investing_cf "
            "FROM financials "
            "WHERE symbol=? AND period='annual' AND year=? AND quarter=0",
            [symbol, yr]
        ).fetchone()

        if existing is None:
            print(f"   ⚠ No FY{yr} annual record found for {symbol} — skipping")
            continue

        _, cur_cash, cur_fin, cur_fcf, cur_inv = existing
        updates = []
        params  = []

        ce   = fields.get("cash_equivalents")
        cff  = fields.get("cash_from_financing")
        fcf  = fields.get("free_cash_flow")
        icf  = fields.get("investing_cf")

        if ce  is not None and cur_cash is None:
            updates.append("cash_equivalents = ?");    params.append(ce)
        if cff is not None and cur_fin  is None:
            updates.append("cash_from_financing = ?"); params.append(cff)
        if fcf is not None and cur_fcf  is None:
            updates.append("free_cash_flow = ?");      params.append(fcf)
        if icf is not None and cur_inv  is None:
            updates.append("investing_cf = ?");        params.append(icf)
            # Also update capital_expenditure proxy = abs(investing_cf) if missing
            updates.append("capital_expenditure = COALESCE(capital_expenditure, ?)");
            params.append(abs(icf))

        if not updates:
            print(f"   ℹ FY{yr} — all fields already present, skipping")
            continue

        params += [symbol, yr]
        sql = f"UPDATE financials SET {', '.join(updates)} WHERE symbol=? AND period='annual' AND year=? AND quarter=0"

        if dry_run:
            print(f"   DRY-RUN | {sql} | params={params}")
        else:
            con.execute(sql, params)
            print(f"   ✅ FY{yr} updated: {dict(zip([u.split(' ')[0] for u in updates], params[:len(updates)]))}")

    con.close()


def find_null_symbols():
    """Find all symbols with NULL cash fields in their latest annual year."""
    con = duckdb.connect(DB_PATH, read_only=True)
    rows = con.execute("""
        SELECT DISTINCT f.symbol
        FROM financials f
        INNER JOIN (
            SELECT symbol, MAX(year) AS max_year
            FROM financials WHERE period='annual'
            GROUP BY symbol
        ) latest ON f.symbol=latest.symbol AND f.year=latest.max_year
        WHERE f.period='annual' AND f.quarter=0
          AND (f.cash_equivalents IS NULL OR f.cash_from_financing IS NULL)
        ORDER BY f.symbol
    """).fetchall()
    con.close()
    return [r[0] for r in rows]


# ── Main ───────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    args    = sys.argv[1:]
    all_null = "--all-null" in args
    diagnose = "--diagnose" in args
    dry_run  = "--dry-run"  in args
    tickers  = [a for a in args if not a.startswith("--")]

    if all_null:
        tickers = find_null_symbols()
        print(f"Found {len(tickers)} companies with NULL cash fields in latest year.\n")
    elif not tickers:
        tickers = ["MARUTI"]

    print(f"Processing {len(tickers)} symbol(s): {tickers[:10]}{'...' if len(tickers)>10 else ''}\n")

    for sym in tickers:
        print(f"\n{'='*60}")
        print(f"  {sym}")
        print(f"{'='*60}")

        data = _scrape_maruti(sym, diagnose=diagnose)

        if not diagnose:
            apply_to_db(sym, data, dry_run=dry_run)

        time.sleep(DELAY)

    print("\n✅  Done.")
    if not diagnose:
        print("\nRun `python3 india_market.py --benchmarks` to recompute sector benchmarks.")
