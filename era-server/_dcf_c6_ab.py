#!/usr/bin/env python3
"""
C6 A/B (read-only): does the base-FCF plausibility gate improve the BLENDED verdict?

For every NSE non-financial, run the full model set + blend twice:
    ON  = gate active (current code: unreliable-base DCF dropped from the blend)
    OFF = gate disabled (force every DCF base 'reliable' → DCF counted as before)
Only names where the DCF is actually gated differ; for the rest ON==OFF (we skip the
second pass). Reports how the blended IV/CMP bucket moves for the gated names, and the
collateral on fairly-valued names.

Run:
    cd /home/ubuntu/era-agentic/era-server
    /home/ubuntu/era-agentic/venv/bin/python _dcf_c6_ab.py
"""
import os, sys, csv, contextlib, time, copy
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "equity_analyst"))
from equity_analyst import (FinancialDataExtractor, classify_company, run_all_models,
                            select_models_with_rationale, generate_explanation,
                            VALUATION_METHODS)
from local_db_fetcher import LocalDBFetcher
import db_connection as dbc

DEVNULL = open(os.devnull, "w")
def bucket(iv, cmp):
    if not iv or not cmp or cmp<=0 or iv<=0: return "na"
    r=iv/cmp
    return "broken_low" if r<0.4 else "low" if r<0.5 else "good" if r<=2.0 else "high" if r<=3.0 else "broken_high"

rows = dbc.qry("SELECT symbol FROM companies WHERE exchange='NSE' ORDER BY symbol")
betas = {r[0]: r[1] for r in dbc.qry("SELECT symbol, blended_beta FROM company_betas WHERE blended_beta IS NOT NULL")}
print(f"C6 blended A/B on {len(rows)} NSE names...\n", flush=True)

def explain(ext, ctype, raw, methods, ov):
    with contextlib.redirect_stdout(DEVNULL):
        results = run_all_models(ext, ctype, methods, overrides=ov)
        gated = any((r.method or '').upper().startswith('DCF') and r.details.get('_base_reliable') is False
                    for r in results)
        expl_on = generate_explanation(raw["company_info"].get("name",""), ctype, results,
                                       raw.get("key_metrics",{}), nse_sector=raw["company_info"].get("sector"))
        iv_off = expl_on['iv_avg']
        if gated:
            for r in results: r.details['_base_reliable'] = True
            expl_off = generate_explanation(raw["company_info"].get("name",""), ctype, results,
                                            raw.get("key_metrics",{}), nse_sector=raw["company_info"].get("sector"))
            iv_off = expl_off['iv_avg']
    return expl_on['iv_avg'], iv_off, gated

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
        ov={"beta":float(betas[sym])} if betas.get(sym) else {"beta":ext.infer_beta(ct)}
        with contextlib.redirect_stdout(DEVNULL):
            sel=select_models_with_rationale(ext, ct, raw)
        methods=sel['selected'] or VALUATION_METHODS.get(ct,['DCF'])
        iv_on, iv_off, gated = explain(ext, ct, raw, methods, ov)
        res.append(dict(sym=sym, cmp=round(cmp,1), iv_on=round(iv_on,1), iv_off=round(iv_off,1),
                        bk_on=bucket(iv_on,cmp), bk_off=bucket(iv_off,cmp), gated=gated))
    except Exception:
        pass
    if i%300==0: print(f"  ...{i}/{len(rows)} ({time.time()-t0:.0f}s)", flush=True)

with open("/home/ubuntu/dcf_c6_ab.csv","w",newline="") as f:
    w=csv.DictWriter(f, fieldnames=["sym","cmp","iv_on","iv_off","bk_on","bk_off","gated"]); w.writeheader(); w.writerows(res)

val=[r for r in res if r["bk_on"]!="na" or r["bk_off"]!="na"]
BK=["good","low","high","broken_low","broken_high","na"]
def dist(rs,key):
    return {b:sum(1 for r in rs if r[key]==b) for b in BK}
print("\n"+"="*60)
print(f"Valued: {len(val)}   |   DCF gated on {sum(1 for r in res if r['gated'])} names")
print("\nBLENDED bucket — OFF (gate off) vs ON (gate on), ALL names:")
do, dn = dist(val,"bk_off"), dist(val,"bk_on")
for b in BK:
    print(f"  {b:<12} OFF {do[b]:>5}   ON {dn[b]:>5}   Δ {dn[b]-do[b]:+d}")

g=[r for r in val if r["gated"]]
print(f"\nGATED NAMES ONLY ({len(g)}) — blended verdict shift:")
go, gn = dist(g,"bk_off"), dist(g,"bk_on")
for b in BK:
    if go[b] or gn[b]:
        print(f"  {b:<12} OFF {go[b]:>4}   ON {gn[b]:>4}   Δ {gn[b]-go[b]:+d}")
# collateral: gated names that were 'good' under OFF and got worse under ON
collat=[r for r in g if r["bk_off"]=="good" and r["bk_on"]!="good"]
print(f"\n  collateral (was good OFF, not good ON): {len(collat)}")
for r in collat[:12]: print(f"    {r['sym']:<12} cmp {r['cmp']:>8}  iv {r['iv_off']:>8}→{r['iv_on']:>8}  {r['bk_off']}→{r['bk_on']}")
print(f"\nCSV: /home/ubuntu/dcf_c6_ab.csv")
