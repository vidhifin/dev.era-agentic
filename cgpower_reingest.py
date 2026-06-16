#!/usr/bin/env python3
"""
cgpower_reingest.py — CG Power deep re-ingest into the LIVE era_docs.duckdb.

Reuses ingest_company.py end-to-end (NSE fetch → download → chunk → embed → upsert);
it only RAISES the caps so we capture, within the lookback window:
  • latest 2 Annual Reports        (re-tries the FY2025 AR that previously FAILED)
  • ALL concalls + earnings transcripts   (not just the latest 5)
  • ALL corporate announcements           (not just the latest 5)

LOOKBACK_DAYS = 800 covers ~Apr-2024 → now, i.e. all of 2025 and 2026.

Writes to the SAME DB the app reads (doc_chat_route.DB_PATH), so the site/screener/
chat pick up the refreshed CG Power docs immediately.

Run from the repo root:
    cd /home/ubuntu/era-agentic
    python3 cgpower_reingest.py
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "era-server"))

# Resolve the LIVE era_docs DB the app actually reads, so we don't write to a
# stray copy (the two-DB problem that bit us before).
try:
    from doc_chat_route import DB_PATH as LIVE_DB
    LIVE_DB = str(LIVE_DB)
except Exception as e:
    LIVE_DB = None
    print(f"[cgpower] WARN: could not resolve doc_chat_route.DB_PATH ({e}); "
          f"falling back to ingest_company's default era_docs.duckdb", flush=True)

import ingest_company as ic

# ── Raise the caps (module globals are read at call-time, so this takes effect) ──
ic.ANNUAL_REPORT_MAX = 2      # latest 2 ARs
ic.CONCALL_MAX       = 200    # effectively "all" concalls + transcripts in window
ic.CORP_ANN_MAX      = 200    # effectively "all" corporate announcements in window
ic.INVESTOR_PRES_MAX = 50     # effectively "all" investor/analyst presentations in window
ic.LOOKBACK_DAYS     = 800    # ~Apr-2024 → now → covers all of 2025 + 2026

argv = ["ingest_company.py", "CGPOWER", "--force"]
if LIVE_DB:
    argv += ["--db-path", LIVE_DB]
sys.argv = argv

print(f"[cgpower] re-ingesting CGPOWER  (ARs=2, concalls<=200, corp_ann<=200, "
      f"lookback={ic.LOOKBACK_DAYS}d)  → {LIVE_DB or 'default era_docs.duckdb'}", flush=True)
ic.main()
print("[cgpower] done. Next: run cgpower_analyze.py to mine order-book / business-lines / market-size.", flush=True)
