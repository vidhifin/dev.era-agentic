#!/usr/bin/env python3
"""
peer_residual_poc.py — proof-of-concept: explain (CMP − DCF intrinsic value) for
ONE stock using its Screener peer cohort (scr_industry_code) drawn entirely from
india_market.duckdb. No web calls.

Decomposition (all from owned data except --dcf-iv which the engine produces):

    CMP
     │
     ├─ DCF intrinsic value ...................... cash-flow fair value (engine)
     ├─ Sector re-rating ......................... peer-median P/E × own EPS  −  DCF IV
     └─ Stock-specific residual .................. CMP − peer-implied price
                                                   (what's left after peers; e.g. CG's
                                                    semiconductor optionality)

Peer set = all companies sharing the target's scr_industry_code (Screener's
"Heavy Electrical Equipment" cohort for CGPOWER). Two medians are shown:
  • full cohort
  • large/mid-cap subset (the genuine comp for a large-cap; micro-caps excluded)

Usage:
    python3 peer_residual_poc.py CGPOWER --db-path /home/ubuntu/india_market.duckdb --dcf-iv 158
"""
import argparse
import statistics as st
import sys
from pathlib import Path

try:
    import duckdb
except ImportError:
    print("pip install duckdb"); sys.exit(1)

LATEST_FIN = """
WITH fin_latest AS (
    SELECT f.* FROM financials f
    INNER JOIN (SELECT symbol, MAX(year) my FROM financials WHERE quarter=0 GROUP BY symbol) ly
      ON f.symbol=ly.symbol AND f.year=ly.my
    WHERE f.quarter=0
),
price_latest AS (
    SELECT p.symbol, p.close AS price FROM prices p
    INNER JOIN (SELECT symbol, MAX(date) d FROM prices GROUP BY symbol) t
      ON p.symbol=t.symbol AND p.date=t.d
)
SELECT c.symbol, c.company_name, c.cap_category,
       pl.price, fl.eps, fl.net_profit, fl.revenue, fl.ebitda,
       fl.debt, fl.cash_equivalents AS cash, fl.shares_outstanding AS shares,
       fl.equity
FROM companies c
JOIN fin_latest  fl ON fl.symbol = c.symbol
JOIN price_latest pl ON pl.symbol = c.symbol
WHERE c.scr_industry_code = ?
"""


def pe(price, eps):
    return price / eps if eps and eps > 0 else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("symbol")
    ap.add_argument("--db-path", default="india_market.duckdb")
    ap.add_argument("--dcf-iv", type=float, required=True,
                    help="DCF intrinsic value/share from the engine (e.g. 158)")
    args = ap.parse_args()
    sym = args.symbol.upper()
    con = duckdb.connect(args.db_path, read_only=True)

    code = con.execute(
        "SELECT scr_industry_code FROM companies WHERE symbol=?", [sym]).fetchone()
    if not code or not code[0]:
        print(f"{sym} has no scr_industry_code — run the tagger for it + its cohort first.")
        sys.exit(1)
    code = code[0]

    rows = con.execute(LATEST_FIN, [code]).fetchall()
    cols = ["symbol","name","cap","price","eps","np","rev","ebitda","debt","cash","shares","equity"]
    data = [dict(zip(cols, r)) for r in rows]
    for d in data:
        d["pe"] = pe(d["price"], d["eps"])
        d["pat_margin"] = (d["np"]/d["rev"]*100) if d["rev"] else None

    me = next((d for d in data if d["symbol"] == sym), None)
    if not me:
        print(f"{sym} not found in cohort financials."); sys.exit(1)

    peers = [d for d in data if d["symbol"] != sym]
    full_pes = [d["pe"] for d in peers if d["pe"]]
    lm_pes   = [d["pe"] for d in peers if d["pe"] and d["cap"] in ("Large Cap","Mid Cap")]

    print(f"\n=== {sym}  ({me['name']}) — peer cohort {code} ===")
    print(f"cohort size in DB: {len(data)}  (peers with valid P/E: full={len(full_pes)}, large/mid={len(lm_pes)})\n")
    print(f"{'symbol':<13}{'cap':<11}{'P/E':>8}{'PATmgn%':>9}")
    for d in sorted(data, key=lambda x:-(x['pe'] or 0)):
        print(f"{d['symbol']:<13}{(d['cap'] or '')[:10]:<11}"
              f"{(round(d['pe'],1) if d['pe'] else '-'):>8}"
              f"{(round(d['pat_margin'],1) if d['pat_margin'] else '-'):>9}")

    med_full = st.median(full_pes) if full_pes else None
    med_lm   = st.median(lm_pes) if lm_pes else None
    cmp_, eps = me["price"], me["eps"]
    iv = args.dcf_iv

    def bridge(label, med):
        if not med or not eps or eps <= 0:
            print(f"\n[{label}] insufficient data"); return
        implied = eps * med
        gap = cmp_ - iv
        sector = implied - iv
        specific = cmp_ - implied
        print(f"\n── Bridge using {label} (median P/E={med:.1f}, {sym} EPS={eps:.2f}) ──")
        print(f"  CMP ..................... ₹{cmp_:,.0f}")
        print(f"  DCF intrinsic value ..... ₹{iv:,.0f}")
        print(f"  Peer-implied price ...... ₹{implied:,.0f}   (EPS × peer-median P/E)")
        print(f"  ── decomposition of the ₹{gap:,.0f} gap ──")
        print(f"   sector re-rating ....... ₹{sector:,.0f}   ({sector/gap*100:.0f}%)  [peer multiple − DCF]")
        print(f"   stock-specific residual  ₹{specific:,.0f}   ({specific/gap*100:.0f}%)  [CMP − peer-implied]")

    print(f"\n{sym}: CMP ₹{cmp_:,.0f} | own P/E {pe(cmp_,eps):.1f} | DCF IV ₹{iv:,.0f}")
    bridge("FULL cohort", med_full)
    bridge("LARGE/MID-cap peers", med_lm)
    con.close()


if __name__ == "__main__":
    main()
