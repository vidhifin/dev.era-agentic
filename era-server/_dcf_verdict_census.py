#!/usr/bin/env python3
"""
DCF-ONLY verdict census (read-only). Runs JUST the DCF model for every NSE non-financial
(C8 live) and tallies the DCF's own verdict — UNDERVALUED / FAIRLY VALUED / OVERVALUED —
using the engine's native per-model thresholds. Broken out by cap.

Run on the LIVE checkout:
    cd /home/ubuntu/era-dev/era-server
    /home/ubuntu/era-dev/venv/bin/python _dcf_verdict_census.py
"""
import os, sys, csv, contextlib, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "equity_analyst"))
from equity_analyst import FinancialDataExtractor, classify_company, DCFModel
from local_db_fetcher import LocalDBFetcher
import db_connection as dbc

DEVNULL = open(os.devnull, "w")
rows = dbc.qry("SELECT symbol, COALESCE(cap_category,'?') FROM companies WHERE exchange='NSE' ORDER BY symbol")
betas = {r[0]: r[1] for r in dbc.qry("SELECT symbol, blended_beta FROM company_betas WHERE blended_beta IS NOT NULL")}
print(f"DCF-only verdict census on {len(rows)} NSE names...\n", flush=True)

def zone(v):
    v=(v or "").upper()
    if "UNDER" in v: return "UNDERVALUED"
    if "OVER"  in v: return "OVERVALUED"
    if "FAIR"  in v: return "FAIRLY VALUED"
    return "NO VERDICT"

res, t0 = [], time.time()
for i,(sym,cap) in enumerate(rows, 1):
    rec=dict(sym=sym, cap=cap)
    try:
        raw=LocalDBFetcher(sym).fetch()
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
            r=DCFModel(ext, overrides=ov, ctype=ct).run()
        z = zone(r.verdict) if (r.iv and r.iv>0) else "NO IV (<=0)"
        rec.update(cmp=round(cmp,1), iv=round(r.iv,1),
                   reliable=r.details.get("_base_reliable", True), zone=z)
    except Exception as e:
        rec["zone"]="ERROR"; rec["err"]=str(e)[:60]
    res.append(rec)
    if i%300==0: print(f"  ...{i}/{len(rows)} ({time.time()-t0:.0f}s)", flush=True)

with open("/home/ubuntu/dcf_verdict_census.csv","w",newline="") as f:
    w=csv.DictWriter(f, fieldnames=["sym","cap","cmp","iv","reliable","zone","err"]); w.writeheader()
    for r in res: w.writerow({k:r.get(k,"") for k in ["sym","cap","cmp","iv","reliable","zone","err"]})

ZONES=["UNDERVALUED","FAIRLY VALUED","OVERVALUED"]
v=[r for r in res if r.get("zone") in ZONES]; n=len(v)
print("\n"+"="*58)
print(f"NSE non-financials with a DCF verdict: {n}\n")
print(f"  {'zone':<16}{'count':>7}{'share':>8}")
for z in ZONES:
    c=sum(1 for r in v if r["zone"]==z)
    print(f"  {z:<16}{c:>7}{100*c/n:>7.1f}%")
print(f"\n{'cap':<12}{'n':>6}{'UNDER':>8}{'FAIR':>8}{'OVER':>8}")
for cap in ["Large Cap","Mid Cap","Small Cap","Micro Cap","?"]:
    rs=[r for r in v if r["cap"]==cap]
    if not rs: continue
    u=sum(1 for r in rs if r["zone"]=="UNDERVALUED"); fa=sum(1 for r in rs if r["zone"]=="FAIRLY VALUED"); o=sum(1 for r in rs if r["zone"]=="OVERVALUED")
    print(f"{cap:<12}{len(rs):>6}{u:>8}{fa:>8}{o:>8}")
# how many of the verdicts came from an UNRELIABLE base (C6-flagged)
unrel=sum(1 for r in v if r.get("reliable") is False)
print(f"\n  (of which DCF base was C6-flagged unreliable: {unrel})")
from collections import Counter
exc=Counter(r["zone"] for r in res if r.get("zone") not in ZONES)
print("Excluded:", dict(exc))
print(f"\nCSV: /home/ubuntu/dcf_verdict_census.csv")
