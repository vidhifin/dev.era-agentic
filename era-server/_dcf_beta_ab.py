#!/usr/bin/env python3
"""
Beta A/B test (read-only, no production impact).

For every NSE non-financial company, run the DCF twice with identical inputs, differing
ONLY in beta:
    A = current  blended_beta   (0.5*Blume + 0.5*Damodaran)
    B = proposed blume_beta     (Damodaran removed)

Reports the IV/CMP bucket movement A→B overall and for the broken-low cohort, plus how
many betas actually rose vs fell. Answers: does removing Damodaran help or hurt?

Run on the server:
    cd /home/ubuntu/era-agentic/era-server
    /home/ubuntu/era-agentic/venv/bin/python _dcf_beta_ab.py
"""
import os, sys, csv, math, contextlib, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "equity_analyst"))

from equity_analyst import FinancialDataExtractor, classify_company, DCFModel
from local_db_fetcher import LocalDBFetcher
import db_connection as dbc

DEVNULL = open(os.devnull, "w")
BUCKETS = ["good", "low", "high", "broken_low", "broken_high", "na"]

def bucket(iv, cmp):
    if not iv or not cmp or cmp <= 0 or iv <= 0: return "na"
    r = iv / cmp
    if r < 0.4:  return "broken_low"
    if r < 0.5:  return "low"
    if r <= 2.0: return "good"
    if r <= 3.0: return "high"
    return "broken_high"

def run(ext, beta, ct):
    with contextlib.redirect_stdout(DEVNULL):
        return DCFModel(ext, overrides={"beta": beta}, ctype=ct).run().iv

# NSE names that have BOTH betas
rows = dbc.qry("""
    SELECT c.symbol, b.blended_beta, b.blume_beta
    FROM companies c JOIN company_betas b ON c.symbol = b.symbol
    WHERE c.exchange = 'NSE' AND b.blended_beta IS NOT NULL AND b.blume_beta IS NOT NULL
    ORDER BY c.symbol
""")
print(f"Beta A/B on {len(rows)} NSE names (blended vs Blume-only)...\n", flush=True)

res, t0 = [], time.time()
for i, (sym, bld, blu) in enumerate(rows, 1):
    rec = dict(sym=sym, beta_blended=round(bld,3), beta_blume=round(blu,3))
    try:
        raw = LocalDBFetcher(sym).fetch()
        if not raw or not raw.get("company_info"): rec["skip"]="no_data"; res.append(rec); continue
        raw["company_info"]["ticker"]=sym; raw["ticker"]=sym
        raw.setdefault("key_metrics",{})["symbol"]=sym
        ext=FinancialDataExtractor(raw); ct=classify_company(raw["company_info"])
        if any(f in (ct or "").lower() for f in ("bank","nbfc","financ","insur")):
            rec["skip"]="financial"; res.append(rec); continue
        cmp=ext.km.get("current_price")
        if not cmp: rec["skip"]="no_price"; res.append(rec); continue
        ivA=run(ext, float(bld), ct)   # current blended
        ivB=run(ext, float(blu), ct)   # Blume only
        rec.update(cmp=round(cmp,1), iv_blended=round(ivA,1), iv_blume=round(ivB,1),
                   bk_blended=bucket(ivA,cmp), bk_blume=bucket(ivB,cmp))
    except Exception as e:
        rec["err"]=str(e)[:60]
    res.append(rec)
    if i % 300 == 0: print(f"  ...{i}/{len(rows)} ({time.time()-t0:.0f}s)", flush=True)

# CSV
out="/home/ubuntu/dcf_beta_ab.csv"
cols=["sym","cmp","beta_blended","beta_blume","iv_blended","iv_blume","bk_blended","bk_blume","skip","err"]
with open(out,"w",newline="") as f:
    w=csv.DictWriter(f,fieldnames=cols); w.writeheader()
    for r in res: w.writerow({k:r.get(k,"") for k in cols})

valid=[r for r in res if r.get("bk_blended") and r["bk_blended"]!="na" and r.get("bk_blume")!="na"]
n=len(valid)
ORD={"good":0,"low":1,"high":1,"broken_low":2,"broken_high":2}
def cnt(rs,key,b): return sum(1 for r in rs if r.get(key)==b)
def prob(rs,key): return sum(1 for r in rs if r.get(key) in ("low","high","broken_low","broken_high"))

print("\n"+"="*64)
print(f"VALID A/B PAIRS: {n}\n")
print(f"  {'bucket':<13}{'BLENDED (now)':>16}{'BLUME-only':>14}")
for b in BUCKETS[:-1]:
    print(f"  {b:<13}{cnt(valid,'bk_blended',b):>7} {100*cnt(valid,'bk_blended',b)/n:>5.1f}%"
          f"{cnt(valid,'bk_blume',b):>7} {100*cnt(valid,'bk_blume',b)/n:>5.1f}%")
print(f"  {'PROBLEM':<13}{prob(valid,'bk_blended'):>7} {100*prob(valid,'bk_blended')/n:>5.1f}%"
      f"{prob(valid,'bk_blume'):>7} {100*prob(valid,'bk_blume')/n:>5.1f}%")

# dispersion
def disp(key):
    ds=sorted(abs(math.log(r[key.replace('bk_','iv_')]/r["cmp"])) for r in valid
              if r.get(key.replace('bk_','iv_')) and r["cmp"] and r[key.replace('bk_','iv_')]>0)
    return ds[len(ds)//2] if ds else float("nan")
print(f"\n  median |ln(IV/CMP)|   blended={disp('bk_blended'):.2f}   blume={disp('bk_blume'):.2f}  (lower=tighter)")

# fixed vs broke
fixed=[r for r in valid if ORD[r['bk_blume']]<ORD[r['bk_blended']]]
broke=[r for r in valid if ORD[r['bk_blume']]>ORD[r['bk_blended']]]
print(f"\n  Blume-only FIXED (better bucket): {len(fixed)}")
print(f"  Blume-only BROKE (worse bucket) : {len(broke)}")

# beta direction
up  =sum(1 for r in valid if r['beta_blume']>r['beta_blended']+0.001)
dn  =sum(1 for r in valid if r['beta_blume']<r['beta_blended']-0.001)
davg=sum(r['beta_blume']-r['beta_blended'] for r in valid)/n
print(f"\n  beta went UP on {up} names, DOWN on {dn}, avg Δbeta = {davg:+.3f}")

# broken-low cohort: what happens to today's broken-low names under Blume-only?
bl=[r for r in valid if r['bk_blended']=="broken_low"]
if bl:
    better=sum(1 for r in bl if ORD[r['bk_blume']]<2)
    worse_same=len(bl)-better
    print(f"\n  Of {len(bl)} BROKEN-LOW (blended) names → {better} improved, {worse_same} stayed broken-low/worse under Blume-only")
print(f"\nCSV: {out}")
