#!/usr/bin/env python3
"""
DCF DRIVER DIAGNOSIS (read-only). Runs the current DCF for every NSE non-financial,
then explains WHY the abysmal names are abysmal by exposing the actual drivers:
beta, WACC, high-growth rate, base FCF (absolute + as % of revenue), ROIC, and how
much of value sits in the terminal (fragility).

Output:
  1. Median of each driver across buckets (good vs broken_low vs broken_high) — the
     systematic story.
  2. The 20 most over-valued and 20 most under-valued names with their full driver set.
  3. CSV of every name + drivers.

Run:
    cd /home/ubuntu/era-agentic/era-server
    /home/ubuntu/era-agentic/venv/bin/python _dcf_param_diagnosis.py
"""
import os, sys, csv, contextlib, time, statistics as st
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "equity_analyst"))
from equity_analyst import FinancialDataExtractor, classify_company, DCFModel
from local_db_fetcher import LocalDBFetcher
import db_connection as dbc

DEVNULL = open(os.devnull, "w")
def bk(iv, cmp):
    if not iv or not cmp or cmp<=0 or iv<=0: return "na"
    r=iv/cmp
    return "broken_low" if r<0.4 else "low" if r<0.5 else "good" if r<=2.0 else "high" if r<=3.0 else "broken_high"

rows = dbc.qry("SELECT symbol FROM companies WHERE exchange='NSE' ORDER BY symbol")
betas = {r[0]: r[1] for r in dbc.qry("SELECT symbol, blended_beta FROM company_betas WHERE blended_beta IS NOT NULL")}
print(f"Diagnosing {len(rows)} NSE names...\n", flush=True)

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
        ov={"beta":float(betas[sym])} if betas.get(sym) else {}
        with contextlib.redirect_stdout(DEVNULL):
            r=DCFModel(ext, overrides=ov, ctype=ct).run()
        d=r.details
        rev_latest = (d.get("_rev_h") or [None])[-1]
        base=d.get("_base"); ev=d.get("_ev"); pvt=d.get("_pv_t")
        res.append(dict(
            sym=sym, cmp=round(cmp,1), iv=round(r.iv,1),
            ratio=round(r.iv/cmp,2) if (r.iv and cmp) else None, bk=bk(r.iv,cmp),
            beta=round(d.get("_beta",0),2), wacc=round(d.get("_wacc",0)*100,1),
            growth=round(d.get("_h_grow",0)*100,1), tg=round(d.get("_tg",0)*100,1),
            base=round(base,0) if base else None,
            base_pct_rev=round(100*base/rev_latest,1) if (base and rev_latest) else None,
            roic=round(d.get("_roic")*100,1) if d.get("_roic") else None,
            term_share=round(100*pvt/ev,0) if (pvt and ev and ev!=0) else None,
            norm=str(d.get("Base FCF Method","")).startswith("Normalized"),
        ))
    except Exception:
        pass
    if i%300==0: print(f"  ...{i}/{len(rows)} ({time.time()-t0:.0f}s)", flush=True)

with open("/home/ubuntu/dcf_param_diagnosis.csv","w",newline="") as f:
    cols=["sym","cmp","iv","ratio","bk","beta","wacc","growth","tg","base","base_pct_rev","roic","term_share","norm"]
    w=csv.DictWriter(f,fieldnames=cols); w.writeheader(); w.writerows(res)

def med(rs,k):
    v=[r[k] for r in rs if r.get(k) is not None]
    return round(st.median(v),1) if v else None

print("\n"+"="*78)
print("SYSTEMATIC DRIVER MEDIANS BY BUCKET")
print(f"{'bucket':<13}{'n':>5}{'beta':>7}{'WACC%':>7}{'growth%':>8}{'ROIC%':>7}{'base/rev%':>10}{'term%':>7}{'norm%':>7}")
for b in ["good","broken_low","broken_high"]:
    rs=[r for r in res if r["bk"]==b]
    if not rs: continue
    normpct=round(100*sum(1 for r in rs if r["norm"])/len(rs))
    print(f"{b:<13}{len(rs):>5}{med(rs,'beta') or 0:>7}{med(rs,'wacc') or 0:>7}{med(rs,'growth') or 0:>8}"
          f"{med(rs,'roic') or 0:>7}{med(rs,'base_pct_rev') or 0:>10}{med(rs,'term_share') or 0:>7}{normpct:>7}")

def dump(rs, title):
    print(f"\n{title}")
    print(f"  {'sym':<12}{'cmp':>8}{'iv':>9}{'r':>6}{'beta':>6}{'wacc':>6}{'grw':>6}{'roic':>6}{'b/rev':>7}{'term':>6}  base_method")
    for r in rs:
        print(f"  {r['sym']:<12}{r['cmp'] or 0:>8.0f}{r['iv'] or 0:>9.0f}{r['ratio'] or 0:>6.2f}"
              f"{r['beta']:>6}{r['wacc']:>6}{r['growth']:>6}{r['roic'] or 0:>6}"
              f"{r['base_pct_rev'] or 0:>7}{r['term_share'] or 0:>6}  {'norm' if r['norm'] else 'legacy'}")

valued=[r for r in res if r["ratio"]]
over =sorted(valued, key=lambda r:-r["ratio"])[:20]
under=sorted([r for r in valued if r["iv"]>0], key=lambda r:r["ratio"])[:20]
dump(over,  "TOP 20 OVER-VALUED (IV >> CMP) — driver set")
dump(under, "TOP 20 UNDER-VALUED (IV << CMP) — driver set")
print(f"\nTotal valued: {len(valued)}   CSV: /home/ubuntu/dcf_param_diagnosis.csv")
