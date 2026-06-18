#!/usr/bin/env python3
"""
nifty50_pilot_ingest.py — COST PILOT.

Ingest ALL concalls + corporate announcements + investor presentations from the
last 2 years for each NIFTY-50 company, then report the total embedding cost so we
can decide whether to roll out to the full NSE universe.

How it works:
  • sets env caps high ("everything in window") and subprocess-runs ingest_company.py
    per symbol (subprocess avoids the shell '&' issue with symbols like M&M / BAJAJ-AUTO)
  • parses each run's "Embedding tokens / cost / Docs ingested" from stdout
  • does NOT --force, so already-ingested docs are skipped → the printed cost is the
    realistic INCREMENTAL cost to enrich current coverage to a full 2-year backfill
  • resumable: re-running just skips what's already in the DB
  • writes a per-symbol CSV + prints a grand total (tokens, $, docs, wall-time)

Run (server, venv):
  cd /home/ubuntu/era-agentic && source venv/bin/activate
  nohup python3 nifty50_pilot_ingest.py --db-path /home/ubuntu/era_docs.duckdb \
    > /home/ubuntu/nifty50_pilot.log 2>&1 &
  tail -f /home/ubuntu/nifty50_pilot.log
"""
import argparse, csv, os, re, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).parent

# NIFTY-50 (edit if constituents have changed; --symbols overrides).
NIFTY50 = [
    "RELIANCE","HDFCBANK","ICICIBANK","INFY","TCS","ITC","BHARTIARTL","LT","SBIN",
    "AXISBANK","KOTAKBANK","HINDUNILVR","BAJFINANCE","MARUTI","SUNPHARMA","NTPC",
    "HCLTECH","M&M","TATAMOTORS","TITAN","ASIANPAINT","ULTRACEMCO","POWERGRID",
    "ADANIENT","ADANIPORTS","WIPRO","ONGC","NESTLEIND","JSWSTEEL","TATASTEEL",
    "COALINDIA","BAJAJFINSV","GRASIM","HDFCLIFE","SBILIFE","TECHM","BAJAJ-AUTO",
    "HINDALCO","DRREDDY","CIPLA","EICHERMOT","APOLLOHOSP","HEROMOTOCO","INDUSINDBK",
    "TATACONSUM","BPCL","SHRIRAMFIN","TRENT","JIOFIN","BEL",
]

# "everything in the last 2 years"
CAPS = {
    "ING_LOOKBACK_DAYS": "760",
    "ING_AR_MAX":        "2",
    "ING_CONCALL_MAX":   "200",
    "ING_CORP_ANN_MAX":  "200",
    "ING_PRES_MAX":      "50",
}

TOK_RE  = re.compile(r"Embedding tokens:\s*~([\d,]+)")
COST_RE = re.compile(r"Embedding cost:\s*~\$([\d.]+)")
DOCS_RE = re.compile(r"Docs ingested:\s*(\d+)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db-path", default="/home/ubuntu/era_docs.duckdb")
    ap.add_argument("--symbols", default=None, help="comma list to override NIFTY50")
    ap.add_argument("--force", action="store_true", help="re-embed even if already in DB")
    args = ap.parse_args()
    syms = [s.strip().upper() for s in args.symbols.split(",")] if args.symbols else NIFTY50

    env = dict(os.environ, **CAPS)
    t0 = time.time()
    tot_tok = tot_cost = tot_docs = 0
    out = HERE / "nifty50_pilot_cost.csv"
    rows = []

    print(f"NIFTY-50 cost pilot — {len(syms)} symbols → {args.db_path}")
    print(f"caps: {CAPS}\n")
    for i, sym in enumerate(syms, 1):
        cmd = ["python3", str(HERE / "ingest_company.py"), sym,
               "--db-path", args.db_path]
        if args.force:
            cmd.append("--force")
        t = time.time()
        try:
            r = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=1800)
            so = r.stdout + r.stderr
        except subprocess.TimeoutExpired:
            so = ""
            print(f"[{i}/{len(syms)}] {sym:<12} TIMEOUT")
        tok  = int(TOK_RE.search(so).group(1).replace(",", "")) if TOK_RE.search(so) else 0
        cost = float(COST_RE.search(so).group(1)) if COST_RE.search(so) else 0.0
        docs = int(DOCS_RE.search(so).group(1)) if DOCS_RE.search(so) else 0
        tot_tok += tok; tot_cost += cost; tot_docs += docs
        rows.append([sym, docs, tok, f"{cost:.4f}", f"{time.time()-t:.0f}s"])
        print(f"[{i}/{len(syms)}] {sym:<12} docs={docs:<4} tokens={tok:<10,} ${cost:.4f}")

    with open(out, "w", newline="") as f:
        w = csv.writer(f); w.writerow(["symbol","docs","tokens","cost_usd","secs"]); w.writerows(rows)

    n = len(syms)
    print("\n" + "="*56)
    print(f"  NIFTY-50 PILOT TOTAL ({n} symbols)")
    print(f"  docs ingested : {tot_docs}")
    print(f"  embed tokens  : {tot_tok:,}")
    print(f"  embed cost    : ${tot_cost:.4f}")
    print(f"  avg / company : ${tot_cost/n:.4f}")
    print(f"  → projected for 2,398 NSE: ${tot_cost/n*2398:.2f}")
    print(f"  wall time     : {(time.time()-t0)/60:.1f} min")
    print(f"  per-symbol CSV: {out}")
    print("="*56)


if __name__ == "__main__":
    main()
