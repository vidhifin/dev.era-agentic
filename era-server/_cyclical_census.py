#!/usr/bin/env python3
"""
Cyclical census: apply the engine's own _company_is_cyclical() to every NSE
non-financial name and group the result by sector. Read-only.

Run:
    cd /home/ubuntu/era-agentic/era-server
    /home/ubuntu/era-agentic/venv/bin/python _cyclical_census.py
"""
import os, sys, csv, contextlib
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "equity_analyst"))
from equity_analyst import FinancialDataExtractor, classify_company, _company_is_cyclical
from local_db_fetcher import LocalDBFetcher
import db_connection as dbc

DEVNULL = open(os.devnull, "w")
rows = dbc.qry("SELECT symbol, COALESCE(sector,'(unknown)') FROM companies WHERE exchange='NSE' ORDER BY symbol")

from collections import defaultdict
bysec = defaultdict(lambda: {"cyc": 0, "tot": 0, "names": []})
cyc_all = []
n_eval = 0

for sym, sector in rows:
    try:
        raw = LocalDBFetcher(sym).fetch()
        if not raw or not raw.get("company_info"): continue
        raw["company_info"]["ticker"] = sym; raw["ticker"] = sym
        raw.setdefault("key_metrics", {})["symbol"] = sym
        ext = FinancialDataExtractor(raw); ct = classify_company(raw["company_info"])
        if any(f in (ct or "").lower() for f in ("bank","nbfc","financ","insur")): continue
        opm = [x for x in (ext.last_n('profit_loss', 'OPM %', 6) or []) if x is not None]
        if len(opm) < 4: continue          # detector needs >=4 yrs; else treated non-cyclical
        with contextlib.redirect_stdout(DEVNULL):
            is_cyc = _company_is_cyclical(opm)
        n_eval += 1
        bysec[sector]["tot"] += 1
        if is_cyc:
            bysec[sector]["cyc"] += 1
            bysec[sector]["names"].append(sym)
            cyc_all.append((sym, sector))
    except Exception:
        pass

tot_cyc = sum(s["cyc"] for s in bysec.values())
print(f"NSE non-financials evaluated (>=4 yr margin history): {n_eval}")
print(f"Flagged CYCLICAL: {tot_cyc}  ({100*tot_cyc/max(n_eval,1):.0f}%)\n")

print(f"{'sector':<40}{'cyclical':>9}{'total':>7}{'%cyc':>7}")
for sec in sorted(bysec, key=lambda s: -bysec[s]["cyc"]):
    d = bysec[sec]
    if d["cyc"] == 0: continue
    print(f"{sec[:39]:<40}{d['cyc']:>9}{d['tot']:>7}{100*d['cyc']/d['tot']:>6.0f}%")

with open("/home/ubuntu/cyclical_census.csv","w",newline="") as f:
    w = csv.writer(f); w.writerow(["symbol","sector"]); w.writerows(cyc_all)
print(f"\nFull list ({len(cyc_all)} names) -> /home/ubuntu/cyclical_census.csv")

# Sample names for the top cyclical sectors
print("\nSample cyclical names by top sectors:")
for sec in sorted(bysec, key=lambda s: -bysec[s]["cyc"])[:8]:
    d = bysec[sec]
    if d["cyc"] == 0: continue
    print(f"  {sec[:34]:<34} {', '.join(d['names'][:8])}")
