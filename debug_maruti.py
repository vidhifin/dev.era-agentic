#!/usr/bin/env python3
"""
debug_maruti.py
===============
Diagnoses why MARUTI's annual P&L is not being scraped.
Fetches the Screener.in page and reports what tables are found and how they're classified.

Run from ERA/ directory:
    python3 era-agentic/debug_maruti.py
"""
import sys, re
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))  # ERA/

import requests
from bs4 import BeautifulSoup

_HDR = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept-Language": "en-US,en;q=0.9",
}

def _classify(labels_str):
    if (any(k in labels_str for k in ("sales", "net sales", "revenue from operations", "total revenue"))
            or re.search(r'\brevenue\b', labels_str)):
        return "pl_or_quarterly"
    if any(k in labels_str for k in ("total assets", "share capital", "reserves",
                                      "borrowings", "equity share", "borrowing")):
        return "bs"
    if any(k in labels_str for k in ("cash from operating", "operating activities",
                                      "cash from investing", "investing activities",
                                      "cash from financing", "net cash flow")):
        return "cf"
    return "UNKNOWN"

for url in [
    "https://www.screener.in/company/MARUTI/consolidated/",
    "https://www.screener.in/company/MARUTI/",
]:
    print(f"\n{'='*70}")
    print(f"URL: {url}")
    try:
        r = requests.get(url, headers=_HDR, timeout=20)
        print(f"HTTP {r.status_code}")
        if not r.ok:
            continue

        soup = BeautifulSoup(r.text, "lxml")
        tables = soup.find_all("table")
        print(f"Total tables found: {len(tables)}")

        for ti, table in enumerate(tables):
            # Get headers
            headers = []
            thead = table.find("thead")
            if thead:
                ths = thead.find_all(["th", "td"])
                if ths:
                    headers = [h.get_text(strip=True) for h in ths[1:]]

            if not headers:
                rows = table.find_all("tr")
                if rows:
                    cells = rows[0].find_all(["th", "td"])
                    if cells:
                        headers = [c.get_text(strip=True) for c in cells[1:]]

            # Get row labels
            row_labels = []
            for tr in table.find_all("tr"):
                cells = tr.find_all("td")
                if cells:
                    lbl = cells[0].get_text(strip=True).lower().strip()
                    if lbl:
                        row_labels.append(lbl)

            labels_str = " ".join(row_labels)
            ttype = _classify(labels_str)

            # Count annual vs quarterly headers
            annual_hdrs = [h for h in headers
                           if re.search(r'\b(19|20)\d{2}\b', h)
                           and not re.match(r'^(Jan|Feb|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d{4}$', h)]
            non_mar_count = sum(1 for h in headers
                                if re.match(r'^(Jan|Feb|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d{4}$', h))

            print(f"\n  Table {ti+1}:")
            print(f"    Headers ({len(headers)}): {headers[:6]}{'...' if len(headers)>6 else ''}")
            print(f"    Annual hdrs: {len(annual_hdrs)}  Non-Mar count: {non_mar_count}")
            print(f"    Row labels ({len(row_labels)}): {row_labels[:8]}{'...' if len(row_labels)>8 else ''}")
            print(f"    → Classified as: {ttype}")

            if ttype == "pl_or_quarterly":
                if len(annual_hdrs) >= 3 and non_mar_count < 2:
                    print(f"    ✅ WOULD be treated as ANNUAL P&L")
                elif non_mar_count >= 2:
                    print(f"    📋 WOULD be treated as QUARTERLY P&L")
                else:
                    print(f"    ⚠️  annual_hdrs={len(annual_hdrs)} — NOT enough to classify as annual (need ≥3)")

            # Check if revenue label is present
            rev_found = (any(k in labels_str for k in ("sales", "net sales", "revenue from operations", "total revenue"))
                        or bool(re.search(r'\brevenue\b', labels_str)))
            if not rev_found and row_labels:
                print(f"    ⚠️  NO revenue label found in row labels!")
                print(f"    All labels: {row_labels}")

    except Exception as e:
        print(f"ERROR: {e}")
        import traceback; traceback.print_exc()
