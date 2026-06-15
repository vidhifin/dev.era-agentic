#!/usr/bin/env python3
"""
Final valuation-verdict census (read-only). Runs the FULL blended valuation (all models +
reliability-weighted blend, with C6/C8 live) for every NSE non-financial and tallies the
engine's own overall verdict: UNDERVALUED / FAIRLY PRICED / OVERVALUED. Broken out by cap.

Run:
    cd /home/ubuntu/era-dev/era-server      # or era-agentic — whichever you trust as live
    /home/ubuntu/era-dev/venv/bin/python _verdict_census.py
"""
import os, sys, csv, contextlib, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "equity_analyst"))
from equity_analyst import (FinancialDataExtractor, classify_company, run_all_models,
                            select_models_with_rationale, generate_explanation, VALUATION_METHODS)
from local_db_fetcher import LocalDBFetcher
import db_connection as dbc

DEVNULL = open(os.devnull, "w")
rows = dbc.qry("SELECT symbol, COALESCE(cap_category,'?') FROM companies WHERE exchange='NSE' ORDER BY symbol")
betas = {r[0]: r[1] for r in dbc.qry("SELECT symbol, blended_beta FROM company_betas WHERE blended_beta IS NOT NULL")}
print(f"Verdict census on {len(rows)} NSE names...\n", flush=True)

# normalise the engine's verdict strings into 3 zones
def zone(v):
    v = (v or "").upper()
    if "UNDER" in v: return "UNDERVALUED"
    if "OVER"  in v: return "OVERVALUED"
    if "FAIR"  in v: return "FAIRLY PRICED"
    return "NO VERDICT"

res, t0 = [], time.time()
for i,(sym,cap) in enumerate(rows, 1):
    rec = dict(sym=sym, cap=cap)
    try:
        raw = LocalDBFetcher(sym).fetch()
        if not raw or not raw.get("company_info"): rec["zone"]="NO DATA"; res.append(rec); continue
        raw["company_info"]["ticker"]=sym; raw["ticker"]=sym
        raw.setdefault("key_metrics",{})["symbol"]=sym
        ext=FinancialDataExtractor(raw); ct=classify_company(raw["company_info"])
        if any(f in (ct or "").lower() for f in ("bank","nbfc","financ","insur")):
            rec["zone"]="FINANCIAL (skipped)"; res.append(rec); continue
        cmp=ext.km.get("current_price")
        if not cmp: rec["zone"]="NO PRICE"; res.append(rec); continue
        ov={"beta":float(betas[sym])} if betas.get(sym) else {"beta":ext.infer_beta(ct)}
        with contextlib.redirect_stdout(DEVNULL):
            sel=select_models_with_rationale(ext, ct, raw)
            methods=sel['selected'] or VALUATION_METHODS.get(ct,['DCF'])
            results=run_all_models(ext, ct, methods, overrides=ov)
            expl=generate_explanation(raw["company_info"].get("name",""), ct, results,
                                      raw.get("key_metrics",{}), nse_sector=raw["company_info"].get("sector"))
        rec.update(cmp=round(cmp,1), iv=round(expl.get("iv_avg",0),1),
                   upside=round(expl.get("upside",0),1), zone=zone(expl.get("overall")))
    except Exception as e:
        rec["zone"]="ERROR"; rec["err"]=str(e)[:60]
    res.append(rec)
    if i%300==0: print(f"  ...{i}/{len(rows)} ({time.time()-t0:.0f}s)", flush=True)

with open("/home/ubuntu/verdict_census.csv","w",newline="") as f:
    w=csv.DictWriter(f, fieldnames=["sym","cap","cmp","iv","upside","zone","err"]); w.writeheader()
    for r in res: w.writerow({k:r.get(k,"") for k in ["sym","cap","cmp","iv","upside","zone","err"]})

ZONES=["UNDERVALUED","FAIRLY PRICED","OVERVALUED"]
verdicted=[r for r in res if r.get("zone") in ZONES]
n=len(verdicted)
print("\n"+"="*58)
print(f"NSE non-financials with a verdict: {n}\n")
print(f"  {'zone':<16}{'count':>7}{'share':>8}")
for z in ZONES:
    c=sum(1 for r in verdicted if r["zone"]==z)
    print(f"  {z:<16}{c:>7}{100*c/n:>7.1f}%")
# cap breakdown
print(f"\n{'cap':<12}{'n':>6}{'UNDER':>8}{'FAIR':>8}{'OVER':>8}")
for cap in ["Large Cap","Mid Cap","Small Cap","Micro Cap","?"]:
    rs=[r for r in verdicted if r["cap"]==cap]
    if not rs: continue
    u=sum(1 for r in rs if r["zone"]=="UNDERVALUED"); fa=sum(1 for r in rs if r["zone"]=="FAIRLY PRICED"); o=sum(1 for r in rs if r["zone"]=="OVERVALUED")
    print(f"{cap:<12}{len(rs):>6}{u:>8}{fa:>8}{o:>8}")
# excluded
from collections import Counter
exc=Counter(r["zone"] for r in res if r.get("zone") not in ZONES)
print("\nExcluded:", dict(exc))
print(f"\nCSV: /home/ubuntu/verdict_census.csv")
