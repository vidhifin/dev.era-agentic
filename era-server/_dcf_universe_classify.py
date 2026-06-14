#!/usr/bin/env python3
"""
Run the CURRENT DCF (normalized base + guardrails) once per non-financial company across
the WHOLE universe, classify each by IV/CMP, and report the problem-rate overall and by
cap category. Diagnostic only — does not touch production valuations.

Run on the server:
    cd /home/ubuntu/era-agentic/era-server
    /home/ubuntu/era-agentic/venv/bin/python _dcf_universe_classify.py
"""
import os, sys, csv, contextlib, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "equity_analyst"))

from equity_analyst import FinancialDataExtractor, classify_company, DCFModel
from local_db_fetcher import LocalDBFetcher
import db_connection as dbc

DEVNULL = open(os.devnull, "w")

def bucket(iv, cmp):
    if not iv or not cmp or cmp <= 0 or iv <= 0:
        return "na"
    r = iv / cmp
    if r < 0.4:  return "broken_low"     # IV << CMP
    if r < 0.5:  return "low"
    if r <= 2.0: return "good"           # sane DCF band
    if r <= 3.0: return "high"
    return "broken_high"                 # IV >> CMP

BUCKETS = ["good", "low", "high", "broken_low", "broken_high", "na"]

rows = dbc.qry("SELECT symbol, COALESCE(cap_category,'?') FROM companies "
               "WHERE exchange = 'NSE' ORDER BY symbol")
betas = {r[0]: r[1] for r in dbc.qry(
    "SELECT symbol, blended_beta FROM company_betas WHERE blended_beta IS NOT NULL")}

print(f"Classifying {len(rows)} companies...\n", flush=True)
results, t0 = [], time.time()

for i, (sym, cap) in enumerate(rows, 1):
    rec = dict(sym=sym, cap=cap)
    try:
        raw = LocalDBFetcher(sym).fetch()
        if not raw or not raw.get("company_info"):
            rec["skip"] = "no_data"; results.append(rec); continue
        raw["company_info"]["ticker"] = sym; raw["ticker"] = sym
        raw.setdefault("key_metrics", {})["symbol"] = sym
        ext = FinancialDataExtractor(raw)
        ct  = classify_company(raw["company_info"])
        if any(f in (ct or "").lower() for f in ("bank", "nbfc", "financ", "insur")):
            rec["skip"] = "financial"; results.append(rec); continue
        cmp = ext.km.get("current_price")
        if not cmp:
            rec["skip"] = "no_price"; results.append(rec); continue
        ov  = {"beta": float(betas[sym])} if betas.get(sym) else {}
        with contextlib.redirect_stdout(DEVNULL):
            r = DCFModel(ext, overrides=ov, ctype=ct).run()
        rec.update(cmp=round(cmp, 1), iv=round(r.iv, 1),
                   ratio=round(r.iv/cmp, 2) if (r.iv and cmp) else None,
                   bk=bucket(r.iv, cmp),
                   norm=r.details.get("Base FCF Method", "").startswith("Normalized"))
    except Exception as e:
        rec["err"] = str(e)[:70]
    results.append(rec)
    if i % 250 == 0:
        print(f"  ...{i}/{len(rows)}  ({time.time()-t0:.0f}s)", flush=True)

# ── CSV ──
out = "/home/ubuntu/dcf_universe_classify.csv"
cols = ["sym","cap","cmp","iv","ratio","bk","norm","skip","err"]
with open(out, "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=cols); w.writeheader()
    for r in results: w.writerow({k: r.get(k, "") for k in cols})

# ── Summary helpers ──
valued = [r for r in results if r.get("bk") and r["bk"] != "na"]
def table(rs, label):
    n = len(rs)
    if not n: return
    print(f"\n{label}  (n={n})")
    for b in BUCKETS[:-1]:
        c = sum(1 for r in rs if r.get("bk") == b)
        bar = "█" * int(40*c/n)
        print(f"  {b:<12}{c:>5}  {100*c/n:5.1f}%  {bar}")
    prob = sum(1 for r in rs if r.get("bk") in ("broken_low","low","high","broken_high"))
    print(f"  {'— PROBLEM':<12}{prob:>5}  {100*prob/n:5.1f}%  (anything outside 0.5–2.0×)")

print("\n" + "="*60)
table(valued, "WHOLE UNIVERSE (non-financial, valued)")

# By cap category
order = ["Large Cap","Mid Cap","Small Cap","Micro Cap","?"]
present = [c for c in order if any(r.get("cap")==c for r in valued)] + \
          [c for c in sorted(set(r.get("cap") for r in valued)) if c not in order]
for cap in present:
    table([r for r in valued if r.get("cap")==cap], f"CAP = {cap}")

# Coverage / exclusions
skips = {}
for r in results:
    if r.get("skip"): skips[r["skip"]] = skips.get(r["skip"],0)+1
errs = [r for r in results if r.get("err")]
norm_used = sum(1 for r in valued if r.get("norm"))
print("\n" + "="*60)
print(f"Total companies        : {len(results)}")
print(f"Valued (non-financial) : {len(valued)}")
print(f"  normalized base used : {norm_used}  ({100*norm_used/max(len(valued),1):.0f}%)")
print(f"  legacy fallback used : {len(valued)-norm_used}")
print(f"Skipped                : {sum(skips.values())}  {skips}")
print(f"Errors                 : {len(errs)}")
for r in errs[:8]: print(f"   {r['sym']}: {r['err']}")
print(f"\nCSV: {out}")
