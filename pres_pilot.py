#!/usr/bin/env python3
"""
pres_pilot.py — NIFTY-50 INVESTOR-PRESENTATIONS-ONLY pilot.

Ingests just the last 2 years of investor/analyst presentations for the NIFTY 50
(no annual reports / concalls / corp-anns), chunks + embeds them into the LIVE
era_docs.duckdb, and prints LIVE progress: per-symbol cost, running total, and
elapsed time — then a projection (cost + time) for the full 2,398 NSE universe.

Run (live view):
  cd /home/ubuntu/era-agentic && source venv/bin/activate
  nohup python3 -u pres_pilot.py > /home/ubuntu/pres_pilot.log 2>&1 &
  tail -f /home/ubuntu/pres_pilot.log
"""
import os, re, subprocess, time

NIFTY50 = [
    "RELIANCE","HDFCBANK","ICICIBANK","INFY","TCS","ITC","BHARTIARTL","LT","SBIN",
    "AXISBANK","KOTAKBANK","HINDUNILVR","BAJFINANCE","MARUTI","SUNPHARMA","NTPC","HCLTECH",
    "M&M","TATAMOTORS","TITAN","ASIANPAINT","ULTRACEMCO","POWERGRID","ADANIENT","ADANIPORTS",
    "WIPRO","ONGC","NESTLEIND","JSWSTEEL","TATASTEEL","COALINDIA","BAJAJFINSV","GRASIM",
    "HDFCLIFE","SBILIFE","TECHM","BAJAJ-AUTO","HINDALCO","DRREDDY","CIPLA","EICHERMOT",
    "APOLLOHOSP","HEROMOTOCO","INDUSINDBK","TATACONSUM","BPCL","SHRIRAMFIN","TRENT","JIOFIN","BEL",
]

HERE = os.path.dirname(os.path.abspath(__file__))
DB   = os.environ.get("DB_PATH", "/home/ubuntu/era_docs.duckdb")

# Presentations ONLY, last 2 years. Caps for the other doc types set to 0.
ENV = dict(os.environ,
           ING_AR_MAX="0", ING_CONCALL_MAX="0", ING_CORP_ANN_MAX="0",
           ING_PRES_MAX="50", ING_LOOKBACK_DAYS="760")

RE_TOK  = re.compile(r"Embedding tokens:\s*~([\d,]+)")
RE_COST = re.compile(r"Embedding cost:\s*~\$([\d.]+)")
RE_DOCS = re.compile(r"Docs ingested:\s*(\d+)")


def run_symbol(sym: str) -> str:
    """Run ingest for one symbol; retry once if the live DB lock is held."""
    out = ""
    for attempt in range(2):
        r = subprocess.run(
            ["python3", os.path.join(HERE, "ingest_company.py"), sym, "--db-path", DB],
            env=ENV, capture_output=True, text=True, timeout=900,
        )
        out = (r.stdout or "") + (r.stderr or "")
        if "Conflicting lock" in out and attempt == 0:
            time.sleep(8)   # app momentarily held era_docs.duckdb — wait + retry
            continue
        break
    return out


def main():
    n = len(NIFTY50)
    t0 = time.time()
    tot_cost = 0.0; tot_tok = 0; tot_docs = 0
    print(f"Presentations-only pilot — {n} NIFTY-50 names → {DB}", flush=True)
    print("(last 2 years of investor presentations only)\n", flush=True)

    for i, sym in enumerate(NIFTY50, 1):
        out  = run_symbol(sym)
        cost = float(RE_COST.search(out).group(1)) if RE_COST.search(out) else 0.0
        tok  = int(RE_TOK.search(out).group(1).replace(",", "")) if RE_TOK.search(out) else 0
        docs = int(RE_DOCS.search(out).group(1)) if RE_DOCS.search(out) else 0
        lock = "LOCK" if "Conflicting lock" in out else ""
        tot_cost += cost; tot_tok += tok; tot_docs += docs
        el = time.time() - t0
        print(f"[{i:2d}/{n}] {sym:<12} decks={docs:<2} ${cost:.4f} {lock:<4} "
              f"| total ${tot_cost:.4f} | {int(el//60)}m{int(el%60):02d}s", flush=True)

    el = time.time() - t0
    print(f"\n{'='*60}", flush=True)
    print(f"  DONE — {n} symbols | decks={tot_docs} | tokens={tot_tok:,}", flush=True)
    print(f"  total cost : ${tot_cost:.4f}", flush=True)
    print(f"  wall time  : {el/60:.1f} min   (avg {el/n:.1f}s/symbol)", flush=True)
    print(f"  → projected for 2,398 NSE: ${tot_cost/n*2398:.2f}  ·  ~{el/n*2398/3600:.1f} hours", flush=True)
    print(f"{'='*60}", flush=True)


if __name__ == "__main__":
    main()
