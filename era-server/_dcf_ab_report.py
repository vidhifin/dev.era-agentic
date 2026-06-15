#!/usr/bin/env python3
"""Print full before/after DCF IV table from dcf_top250_ab.csv, with a one-line
reason on every name where the normalized base is WORSE than legacy."""
import csv, math

CSV = "/home/ubuntu/dcf_top250_ab.csv"
ORDER = {"good": 0, "low": 1, "high": 1, "broken_low": 2, "broken_high": 2, "na": 3, "": 3}

def f(x):
    try: return float(x)
    except: return None

def reason(cmp, ivl, ivn, method):
    """One-line explanation of what broke when normalized is worse."""
    if not cmp or not ivn: return "no IV produced"
    r = ivn / cmp
    m = method or ""
    if r > 2.0:   # normalized now OVER-values
        if "capex→2× D&A" in m:
            return "capex floor over-corrected — low-reinvestment name, under-charged capex"
        if "turnaround" in m:
            return "turnaround margin (recent) richer than through-cycle reality"
        return "normalized margin/base set IV too high vs market"
    if r < 0.5:   # normalized now UNDER-values
        if "mid-cycle (median)" in m:
            return "mid-cycle median margin too conservative for this name"
        if "recent 3-yr" in m:
            return "recent margin × normalized capex still below market's growth pricing"
        return "normalized base cut IV below legacy"
    return "bucket shifted but IV still near CMP"

rows = []
with open(CSV) as fh:
    for d in csv.DictReader(fh):
        rows.append(d)

print(f"{'#':>3} {'SEG':<5} {'TICKER':<12} {'CMP':>9} {'LEGACY':>9} {'NORM':>9} {'Δ%':>7}  {'L→N bucket':<22} REASON-IF-WORSE")
print("-" * 130)
worse = []
for d in sorted(rows, key=lambda x: int(x["rank"]) if x["rank"] else 9999):
    sym, seg = d["sym"], d["seg"]
    if d.get("skip"):
        print(f"{d['rank']:>3} {seg:<5} {sym:<12} {'— financial (DDM, skipped)':<}")
        continue
    if d.get("err"):
        print(f"{d['rank']:>3} {seg:<5} {sym:<12} ERROR: {d['err']}")
        continue
    cmp, ivl, ivn = f(d["cmp"]), f(d["iv_legacy"]), f(d["iv_norm"])
    bkl, bkn = d["bk_legacy"], d["bk_norm"]
    dlt = ((ivn - ivl) / ivl * 100) if (ivl and ivl != 0) else None
    is_worse = ORDER.get(bkn, 3) > ORDER.get(bkl, 3)
    rsn = reason(cmp, ivl, ivn, d.get("method", "")) if is_worse else ""
    mark = "  ⚠" if is_worse else "   "
    print(f"{d['rank']:>3} {seg:<5} {sym:<12} {cmp or 0:>9.0f} {ivl or 0:>9.0f} {ivn or 0:>9.0f} "
          f"{(f'{dlt:+.0f}' if dlt is not None else 'na'):>7}  {bkl+'→'+bkn:<22}{mark} {rsn}")
    if is_worse:
        worse.append((d["rank"], seg, sym, cmp, ivl, ivn, rsn))

print("\n" + "=" * 60)
print(f"WORSE OFF UNDER NORMALIZED: {len(worse)} names")
for rk, seg, sym, cmp, ivl, ivn, rsn in worse:
    print(f"  {sym:<12} CMP {cmp or 0:>8.0f}  {ivl or 0:>8.0f} → {ivn or 0:>8.0f}   {rsn}")
