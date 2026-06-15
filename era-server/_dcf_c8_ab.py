#!/usr/bin/env python3
"""
C8 A/B (read-only): tighten the turnaround guard so a POST-PEAK cyclical (margins rolled
over from a high) is normalized to the mid-cycle median instead of valued off its recent
near-peak margin.

For every NSE non-financial, run the DCF twice (identical inputs, blended beta):
    OFF = pre-C8  (TURNAROUND_REQUIRE_SUSTAINED = False)
    ON  = C8      (TURNAROUND_REQUIRE_SUSTAINED = True)
Reports how many names flip turnaround→median, the IV/CMP bucket shift, and a spotlight on
INDIGO / CGPOWER.

Run:
    cd /home/ubuntu/era-agentic/era-server
    /home/ubuntu/era-agentic/venv/bin/python _dcf_c8_ab.py
"""
import os, sys, csv, contextlib, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "equity_analyst"))
import equity_analyst as EA
from equity_analyst import FinancialDataExtractor, classify_company, DCFModel
from local_db_fetcher import LocalDBFetcher
import db_connection as dbc

DEVNULL = open(os.devnull, "w")
def bucket(iv, cmp):
    if not iv or not cmp or cmp<=0 or iv<=0: return "na"
    r=iv/cmp
    return "broken_low" if r<0.4 else "low" if r<0.5 else "good" if r<=2.0 else "high" if r<=3.0 else "broken_high"

def run(ext, beta, ct, sustained):
    EA.TURNAROUND_REQUIRE_SUSTAINED = sustained
    with contextlib.redirect_stdout(DEVNULL):
        r = DCFModel(ext, overrides={"beta": beta}, ctype=ct).run()
    return r.iv, r.details.get("Base FCF Method","")

rows = dbc.qry("SELECT symbol FROM companies WHERE exchange='NSE' ORDER BY symbol")
betas = {r[0]: r[1] for r in dbc.qry("SELECT symbol, blended_beta FROM company_betas WHERE blended_beta IS NOT NULL")}
print(f"C8 A/B on {len(rows)} NSE names...\n", flush=True)

res, t0 = [], time.time()
for i,(sym,) in enumerate(rows, 1):
    try:
        raw = LocalDBFetcher(sym).fetch()
        if not raw or not raw.get("company_info"): continue
        raw["company_info"]["ticker"]=sym; raw["ticker"]=sym
        raw.setdefault("key_metrics",{})["symbol"]=sym
        ext=FinancialDataExtractor(raw); ct=classify_company(raw["company_info"])
        if any(f in (ct or "").lower() for f in ("bank","nbfc","financ","insur")): continue
        cmp=ext.km.get("current_price")
        if not cmp: continue
        beta=float(betas[sym]) if betas.get(sym) else ext.infer_beta(ct)
        iv_off, m_off = run(ext, beta, ct, False)
        iv_on,  m_on  = run(ext, beta, ct, True)
        flipped = ("turnaround" in m_off) and ("turnaround" not in m_on)
        res.append(dict(sym=sym, cmp=round(cmp,1), iv_off=round(iv_off,1), iv_on=round(iv_on,1),
                        bk_off=bucket(iv_off,cmp), bk_on=bucket(iv_on,cmp), flipped=flipped))
    except Exception:
        pass
    if i%300==0: print(f"  ...{i}/{len(rows)} ({time.time()-t0:.0f}s)", flush=True)
EA.TURNAROUND_REQUIRE_SUSTAINED = True

with open("/home/ubuntu/dcf_c8_ab.csv","w",newline="") as f:
    w=csv.DictWriter(f, fieldnames=["sym","cmp","iv_off","iv_on","bk_off","bk_on","flipped"]); w.writeheader(); w.writerows(res)

BK=["good","low","high","broken_low","broken_high","na"]
ORD={"good":0,"low":1,"high":1,"broken_low":2,"broken_high":2,"na":3}
val=[r for r in res if r["bk_off"]!="na" or r["bk_on"]!="na"]
flip=[r for r in res if r["flipped"]]
print("\n"+"="*60)
print(f"Valued: {len(val)}   |   turnaround→median flips: {len(flip)}")
print("\nDCF bucket — OFF (pre-C8) vs ON (C8), ALL names:")
for b in BK:
    o=sum(1 for r in val if r['bk_off']==b); n=sum(1 for r in val if r['bk_on']==b)
    print(f"  {b:<12} OFF {o:>5}   ON {n:>5}   Δ {n-o:+d}")
fixed=sum(1 for r in flip if ORD[r['bk_on']]<ORD[r['bk_off']])
worse=sum(1 for r in flip if ORD[r['bk_on']]>ORD[r['bk_off']])
print(f"\nAmong the {len(flip)} flips:  better bucket {fixed} · worse {worse} · same {len(flip)-fixed-worse}")
print("\nSample flips (turnaround→median): sym  cmp  iv_off→iv_on  bucket")
for r in flip[:15]:
    print(f"  {r['sym']:<12}{r['cmp']:>9}{r['iv_off']:>10}→{r['iv_on']:<10}{r['bk_off']}→{r['bk_on']}")
print("\nSPOTLIGHT:")
for r in res:
    if r["sym"] in ("INDIGO","CGPOWER","INTERGLOBE"):
        print(f"  {r['sym']:<12} cmp {r['cmp']:>8}  iv {r['iv_off']:>8}→{r['iv_on']:<8}  {r['bk_off']}→{r['bk_on']}  flipped={r['flipped']}")
print(f"\nCSV: /home/ubuntu/dcf_c8_ab.csv")
