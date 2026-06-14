#!/usr/bin/env python3
"""
Top-250 (by market cap) A/B test of the normalized-FCFF DCF base vs the legacy
median/latest FCF base.

For each non-financial company in the top 250 we run the DCF twice with identical
inputs (blended beta + guidance), differing ONLY in the base-FCF method:
    A = normalized FCFF ON  (current code)
    B = forced fallback     (legacy median/latest/mean FCF)

We then compare each IV to CMP and report hit-rates by cap segment
(Large = rank 1-100, Mid = rank 101-250) and by method, so we can decide whether
the normalized base is a net improvement.

Run on the server:
    cd /home/ubuntu/era-agentic/era-server
    /home/ubuntu/era-agentic/venv/bin/python _dcf_top250_test.py
"""
import os, sys, csv, math, contextlib
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "equity_analyst"))

import equity_analyst as EA
from equity_analyst import FinancialDataExtractor, classify_company, DCFModel
from local_db_fetcher import LocalDBFetcher
import db_connection as dbc

# ── Financial company types use DDM/excess-return, NOT DCF — exclude from this test ──
FIN_CTYPES = {"Banking", "Bank", "Banks", "NBFC", "Financials", "Financial Services",
              "Insurance", "Finance"}

DEVNULL = open(os.devnull, "w")

def silent_run(ext, ov, ct):
    with contextlib.redirect_stdout(DEVNULL):
        return DCFModel(ext, overrides=ov, ctype=ct).run()

def bucket(iv, cmp):
    if not iv or not cmp or cmp <= 0 or iv <= 0:
        return "na"
    r = iv / cmp
    if r < 0.4:  return "broken_low"     # IV << CMP (pathological undervaluation)
    if r < 0.5:  return "low"
    if r <= 2.0: return "good"           # within a sane DCF band
    if r <= 3.0: return "high"
    return "broken_high"

# ── Top 250 by market cap ──
rows = dbc.qry("""
    SELECT c.symbol, COALESCE(c.cap_category,'?'),
           ROUND(pl.current_price * fl.shares_outstanding / 1e7, 0) AS mcap
    FROM companies c
    JOIN fin_latest fl     ON c.symbol = fl.symbol
    JOIN prices_latest pl  ON c.symbol = pl.symbol
    WHERE pl.current_price > 0 AND fl.shares_outstanding > 0
    ORDER BY mcap DESC
    LIMIT 250
""")
betas = {r[0]: r[1] for r in dbc.qry(
    "SELECT symbol, blended_beta FROM company_betas WHERE blended_beta IS NOT NULL")}

real_norm = EA._normalized_base_fcf          # keep a handle to the real function
results = []
print(f"Running A/B DCF on {len(rows)} names...\n", flush=True)

for rank, (sym, cap, mcap) in enumerate(rows, 1):
    seg = "Large" if rank <= 100 else "Mid"
    try:
        raw = LocalDBFetcher(sym).fetch()
        raw["company_info"]["ticker"] = sym
        raw["ticker"] = sym
        raw.setdefault("key_metrics", {})["symbol"] = sym
        ext = FinancialDataExtractor(raw)
        ct  = classify_company(raw["company_info"])
        if any(f.lower() in (ct or "").lower() for f in ("bank", "nbfc", "financ", "insur")):
            results.append(dict(rank=rank, sym=sym, seg=seg, ct=ct, skip="financial"))
            continue
        cmp = ext.km.get("current_price")
        ov  = {"beta": float(betas[sym])} if betas.get(sym) else {}

        # A: normalized ON
        EA._normalized_base_fcf = real_norm
        rA = silent_run(ext, dict(ov), ct)
        ivA = rA.iv
        usedA = rA.details.get("Base FCF Method", "")
        is_norm = usedA.startswith("Normalized")

        # B: forced fallback (legacy)
        EA._normalized_base_fcf = lambda *a, **k: None
        rB = silent_run(ext, dict(ov), ct)
        ivB = rB.iv

        results.append(dict(rank=rank, sym=sym, seg=seg, ct=ct, cmp=cmp,
                            iv_norm=ivA, iv_legacy=ivB, is_norm=is_norm,
                            bk_norm=bucket(ivA, cmp), bk_legacy=bucket(ivB, cmp),
                            method=usedA[:60]))
    except Exception as e:
        results.append(dict(rank=rank, sym=sym, seg=seg, err=str(e)[:80]))
    finally:
        EA._normalized_base_fcf = real_norm
    if rank % 25 == 0:
        print(f"  ...{rank}/{len(rows)}", flush=True)

# ── Write CSV ──
out = "/home/ubuntu/dcf_top250_ab.csv"
cols = ["rank","seg","sym","ct","cmp","iv_norm","iv_legacy","is_norm",
        "bk_norm","bk_legacy","method","skip","err"]
with open(out, "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=cols); w.writeheader()
    for r in results: w.writerow({k: r.get(k, "") for k in cols})

# ── Summary ──
def summarize(rs, label):
    valid = [r for r in rs if "bk_norm" in r and r["bk_norm"] != "na"]
    n = len(valid)
    if not n:
        print(f"\n{label}: no valid runs"); return
    def cnt(key, val): return sum(1 for r in valid if r[key] == val)
    def pct(x): return f"{100*x/n:4.0f}%"
    print(f"\n{label}  (n={n})")
    print(f"  {'bucket':<12}{'NORMALIZED':>14}{'LEGACY':>12}")
    for b in ["broken_low","low","good","high","broken_high"]:
        print(f"  {b:<12}{cnt('bk_norm',b):>6} {pct(cnt('bk_norm',b)):>6}"
              f"{cnt('bk_legacy',b):>6} {pct(cnt('bk_legacy',b)):>5}")
    # median absolute log-ratio (dispersion vs CMP; lower = closer to CMP)
    def mdisp(key):
        ds = sorted(abs(math.log(r[key]/r["cmp"])) for r in valid
                    if r.get(key) and r["cmp"] and r[key] > 0 and r["cmp"] > 0)
        return ds[len(ds)//2] if ds else float("nan")
    print(f"  median |ln(IV/CMP)|   norm={mdisp('iv_norm'):.2f}   legacy={mdisp('iv_legacy'):.2f}"
          f"   (lower = tighter to market)")
    print(f"  normalized base actually used on {cnt('is_norm',True)}/{n} names")

runnable = [r for r in results if "bk_norm" in r]
summarize([r for r in runnable if r["seg"]=="Large"], "LARGE CAP (rank 1-100)")
summarize([r for r in runnable if r["seg"]=="Mid"],   "MID CAP (rank 101-250)")
summarize(runnable, "ALL TOP-250")

skipped = [r for r in results if r.get("skip")]
errs    = [r for r in results if r.get("err")]
print(f"\nSkipped (financials, DDM not DCF): {len(skipped)}")
print(f"Errors: {len(errs)}")
for r in errs[:10]:
    print(f"   {r['sym']}: {r['err']}")

# ── Names the normalized base BROKE that legacy had right (and vice-versa) ──
def moved(frm, to):
    return [r for r in runnable if r.get("bk_legacy")==frm and r.get("bk_norm")==to]
broke = [r for r in runnable if r.get("bk_legacy")=="good" and r.get("bk_norm") in ("broken_low","broken_high","low","high")]
fixed = [r for r in runnable if r.get("bk_norm")=="good" and r.get("bk_legacy") in ("broken_low","broken_high","low","high")]
print(f"\nNormalized FIXED (legacy off→good): {len(fixed)}")
for r in fixed[:15]: print(f"   {r['sym']:12} CMP {r['cmp']:>9.0f}  legacy {r['iv_legacy']:>9.0f} → norm {r['iv_norm']:>9.0f}")
print(f"\nNormalized BROKE (legacy good→off): {len(broke)}")
for r in broke[:15]: print(f"   {r['sym']:12} CMP {r['cmp']:>9.0f}  legacy {r['iv_legacy']:>9.0f} → norm {r['iv_norm']:>9.0f}")

print(f"\nCSV written: {out}")
