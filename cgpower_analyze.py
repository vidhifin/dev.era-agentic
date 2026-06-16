#!/usr/bin/env python3
"""
cgpower_analyze.py — mine CG Power's ingested docs (era_docs.duckdb) for the three
things we care about, and dump the matching primary-source text to a CSV:

  1. ORDER_BOOK_DURATION — order book / backlog size AND the period it executes over
  2. LINES_OF_BUSINESS    — the segments / divisions / new verticals CG operates in
  3. MARKET_SIZE_TAM      — any stated market size / TAM / growth for those businesses
                            (so we can compute CG's current share + headroom)

Reads the SAME DB the app uses (doc_chat_route.DB_PATH). Output:
    /home/ubuntu/cgpower_findings.csv   (theme, doc, date, chunk text)

Run:
    cd /home/ubuntu/era-agentic
    python3 cgpower_analyze.py
"""
import os
import sys
import csv

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "era-server"))
from doc_chat_route import DB_PATH
import duckdb

# Keyword sets per theme. Kept fairly specific so we don't return the whole AR.
THEMES = {
    "ORDER_BOOK_DURATION": [
        "order book", "order backlog", "unexecuted order", "to be executed",
        "executable over", "execution period", "spread over", "executed over",
        "order intake", "book-to-bill", "revenue visibility", "carry forward order",
    ],
    "LINES_OF_BUSINESS": [
        "business segment", "reportable segment", "lines of business", "business division",
        "two business", "diversif", "new vertical", "foray", "consumer appliance",
        "fmeg", "semiconductor", "osat", "atmp", "railway", "traction",
        "fast moving electrical",
    ],
    "MARKET_SIZE_TAM": [
        "market size", "industry size", "addressable market", " tam ", "market opportunity",
        "market is expected", "market is projected", "expected to reach", "projected to reach",
        "billion", "cagr", "estimated to grow", "market is estimated", "opportunity of",
    ],
}

con = duckdb.connect(str(DB_PATH), read_only=True)
rows = con.execute("""
    SELECT dr.doc_type, dr.label, dr.fiscal_year, dr.doc_date, dc.chunk_idx, dc.text
    FROM doc_chunks dc JOIN doc_registry dr ON dc.doc_id = dr.doc_id
    WHERE upper(dr.symbol) = 'CGPOWER' AND dr.status = 'ingested'
    ORDER BY dr.fiscal_year DESC NULLS LAST, dr.doc_date DESC NULLS LAST, dc.chunk_idx
""").fetchall()

out = "/home/ubuntu/cgpower_findings.csv"
counts = {t: 0 for t in THEMES}
seen = set()
with open(out, "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["theme", "doc_type", "label", "fiscal_year", "doc_date", "chunk_idx", "text"])
    for theme, kws in THEMES.items():
        for dt, lbl, fy, dd, idx, txt in rows:
            tl = (txt or "").lower()
            if any(k in tl for k in kws):
                key = (theme, dt, lbl, idx)
                if key in seen:
                    continue
                seen.add(key)
                w.writerow([theme, dt, lbl, fy, dd, idx, txt])
                counts[theme] += 1

print(f"Scanned {len(rows)} CGPOWER chunks.")
for t, n in counts.items():
    print(f"  {t:<22} {n} matching chunks")
print(f"\nCSV: {out}")
