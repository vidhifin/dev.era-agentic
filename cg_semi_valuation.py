#!/usr/bin/env python3
"""
cg_semi_valuation.py — size CG Power's SEMICONDUCTOR (OSAT) business in ₹/share,
using ONLY:
  • document facts  (from CG's investor presentation / filings)
  • peer ratios     (from india_market.duckdb — the Screener taxonomy we tagged)

It prints every step and labels every assumption, so you can sanity-check and comment.

Logic (the chain we agreed):
    ₹7,600cr capex  ─× peer asset-turnover ─▶ semi revenue at full scale
                    ─× peer EBITDA margin   ─▶ semi EBITDA
                    ─× peer EV/EBITDA       ─▶ semi Enterprise Value
                    (≈ equity, JV ~grant-funded) × 92.3% ÷ 157cr sh ─▶ ₹/share (gross)
                    × realisation% (ramp × probability)             ─▶ ₹/share (risk-adj)

Run:
    python3 cg_semi_valuation.py --db-path /home/ubuntu/india_market.duckdb
    # if auto-detected cohort looks wrong, override:
    python3 cg_semi_valuation.py --db-path ... --code IN0XXXXXXXX
    python3 cg_semi_valuation.py --db-path ... --peers KAYNES,MOSCHIP,SPEL,...
"""
import argparse, statistics as st, sys
try:
    import duckdb
except ImportError:
    print("pip install duckdb"); sys.exit(1)

# ─────────────────────────────────────────────────────────────────────────────
# DOC-SOURCED INPUTS  — every number here comes from CG's investor presentation /
# filings (we verified these from the ingested decks). NOT assumptions.
# ─────────────────────────────────────────────────────────────────────────────
CAPEX_CR  = 7600.0   # ₹cr — total OSAT project cost (G1+G2)      [CG investor presentation]
CG_STAKE  = 0.923    # CG's equity stake in the CG Semi JV         [CG investor presentation]
SHARES_CR = 157.0    # CG Power shares outstanding (crore)         [accepted earlier]
DCF_IV    = 158.0    # CG Power DCF intrinsic value, ₹/share       [our engine]
CMP       = 940.0    # CG Power current market price, ₹/share      [market]
# Note: existing semi (Axiro) was ~US$56m revenue in CY2023 (~₹470cr) — sub-scale,
# so it's already inside the DCF/core; the BUILD below is the NEW Sanand fab only.

# ─────────────────────────────────────────────────────────────────────────────
# THE ONLY ASSUMPTIONS — a "realisation factor" = ramp × probability × timing.
# This is genuinely the future (no one, including CG, has published it), so we
# DON'T hide it in a point estimate — we show the whole band.
# ─────────────────────────────────────────────────────────────────────────────
REALISATION = [1.00, 0.75, 0.50, 0.25]   # 100% = fully ramped & certain; 25% = early/uncertain

LATEST = """
WITH fl AS (
    SELECT f.* FROM financials f
    JOIN (SELECT symbol, MAX(year) my FROM financials WHERE quarter=0 GROUP BY symbol) ly
      ON f.symbol=ly.symbol AND f.year=ly.my
    WHERE f.quarter=0
),
pl AS (
    SELECT p.symbol, p.close price FROM prices p
    JOIN (SELECT symbol, MAX(date) d FROM prices GROUP BY symbol) t
      ON p.symbol=t.symbol AND p.date=t.d
)
SELECT c.symbol, c.company_name, c.cap_category, c.scr_l4_industry,
       pl.price, fl.revenue, fl.ebitda, fl.net_profit, fl.assets,
       fl.debt, fl.cash_equivalents AS cash, fl.shares_outstanding AS shares
FROM companies c
JOIN fl ON fl.symbol=c.symbol
JOIN pl ON pl.symbol=c.symbol
WHERE c.scr_industry_code = ?
"""


def median(xs):
    xs = [x for x in xs if x is not None]
    return st.median(xs) if xs else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db-path", default="india_market.duckdb")
    ap.add_argument("--code", default=None, help="force a scr_industry_code")
    ap.add_argument("--peers", default=None, help="comma symbols to override cohort")
    args = ap.parse_args()
    con = duckdb.connect(args.db_path, read_only=True)

    # ── 1. Resolve the cohort ────────────────────────────────────────────────
    # --peers wins (explicit proxy list, since India has no listed OSAT cohort);
    # else --code; else try to auto-detect a 'semiconductor' industry.
    rows = None
    if args.peers:
        want = [s.strip().upper() for s in args.peers.split(",") if s.strip()]
        ph = ",".join("?" * len(want))
        peer_sql = LATEST.replace("WHERE c.scr_industry_code = ?",
                                  f"WHERE c.symbol IN ({ph})")
        rows = con.execute(peer_sql, want).fetchall()
        code = "PROXY:" + ",".join(want)
    elif args.code:
        code = args.code
    else:
        cands = con.execute("""
            SELECT scr_industry_code, any_value(scr_l4_industry) lbl, count(*) n
            FROM companies
            WHERE scr_l4_industry ILIKE '%semicon%' OR scr_l3_broad_industry ILIKE '%semicon%'
            GROUP BY 1 ORDER BY n DESC""").fetchall()
        if not cands:
            print("No 'semiconductor' industry found in tagged taxonomy. "
                  "Inspect with:  SELECT DISTINCT scr_l4_industry FROM companies "
                  "WHERE scr_l4_industry ILIKE '%semi%' OR scr_l4_industry ILIKE '%electronic%';")
            sys.exit(1)
        print("Semiconductor-ish industries found in DB:")
        for c_, l_, n_ in cands:
            print(f"   {c_}  {l_}  ({n_} cos)")
        code = cands[0][0]
        print(f"→ using cohort: {cands[0][1]}  [{code}]\n")

    if rows is None:
        rows = con.execute(LATEST, [code]).fetchall()
    cols = ["symbol","name","cap","ind","price","rev","ebitda","np","assets","debt","cash","shares"]
    coh = [dict(zip(cols, r)) for r in rows]

    # ── 2. Compute the THREE peer ratios from owned financials ────────────────
    ato = [d["rev"]/d["assets"]            for d in coh if d["rev"] and d["assets"]]                 # asset turnover
    mgn = [d["ebitda"]/d["rev"]            for d in coh if d["ebitda"] and d["rev"] and d["rev"]>0]  # EBITDA margin
    eve = [((d["price"]*d["shares"]/1e7)+ (d["debt"] or 0) - (d["cash"] or 0))/d["ebitda"]
           for d in coh if d["ebitda"] and d["ebitda"]>0 and d["price"] and d["shares"]]             # EV/EBITDA  (mcap in ₹cr)
    m_ato, m_mgn, m_eve = median(ato), median(mgn), median(eve)

    print(f"=== Semiconductor cohort [{code}] — {len(coh)} companies in DB ===")
    print(f"{'symbol':<12}{'cap':<10}{'Rev/Assets':>11}{'EBITDAmgn':>11}{'EV/EBITDA':>11}")
    for d in coh:
        a = d["rev"]/d["assets"] if d["rev"] and d["assets"] else None
        g = d["ebitda"]/d["rev"] if d["ebitda"] and d["rev"] else None
        e = (((d["price"]*d["shares"]/1e7)+(d["debt"] or 0)-(d["cash"] or 0))/d["ebitda"]
             if d["ebitda"] and d["ebitda"]>0 and d["price"] and d["shares"] else None)
        f=lambda x: f"{x:.2f}" if x is not None else "-"
        print(f"{d['symbol']:<12}{(d['cap'] or '')[:9]:<10}{f(a):>11}{f(g):>11}{f(e):>11}")
    print(f"\nPEER MEDIANS →  asset-turnover={m_ato:.2f}   EBITDA-margin={m_mgn*100:.1f}%   "
          f"EV/EBITDA={m_eve:.1f}x")

    if not (m_ato and m_mgn and m_eve):
        print("\nCohort too thin to derive all three ratios — pass --peers with a wider set.")
        sys.exit(1)

    # ── 3. The chain: doc capex × peer ratios → CG semi value ─────────────────
    rev  = CAPEX_CR * m_ato          # full-scale semi revenue
    ebit = rev * m_mgn               # semi EBITDA
    ev   = ebit * m_eve              # semi enterprise value
    # ASSUMPTION: JV net debt ≈ 0 (project is ~70% grant-funded), so equity ≈ EV.
    eq_cg = ev * CG_STAKE            # CG's share of equity value
    gross_ps = eq_cg / SHARES_CR     # ₹/share, fully ramped & certain (undiscounted)

    print("\n── CG semiconductor build (doc capex × peer ratios) ──")
    print(f"  capex / asset base ....... ₹{CAPEX_CR:,.0f} cr        [doc]")
    print(f"  × asset-turnover {m_ato:.2f} ..... revenue   ₹{rev:,.0f} cr   [peer ratio]")
    print(f"  × EBITDA margin {m_mgn*100:.0f}% ...... EBITDA    ₹{ebit:,.0f} cr   [peer ratio]")
    print(f"  × EV/EBITDA {m_eve:.1f}x ......... EV        ₹{ev:,.0f} cr   [peer ratio]")
    print(f"  ≈ equity (JV ~grant-funded, ASSUMPTION net debt≈0)")
    print(f"  × {CG_STAKE:.3f} CG stake ÷ {SHARES_CR:.0f}cr sh = ₹{gross_ps:,.0f}/share  (full-scale, undiscounted)")

    # ── 4. Risk/timing band — the ONLY assumptions, shown openly ──────────────
    print("\n── Risk/timing scenarios (realisation = ramp × probability × timing) ──")
    print("   ASSUMPTION: this factor is the future; no one (incl. CG) has published it.")
    print(f"   {'realisation':<14}{'semi ₹/share':>14}{'fair value (₹158+semi)':>24}{'% of ₹782 gap':>16}")
    gap = CMP - DCF_IV
    for r in REALISATION:
        semi = gross_ps * r
        fair = DCF_IV + semi
        print(f"   {int(r*100)}%{'':<11}{semi:>14,.0f}{fair:>24,.0f}{semi/gap*100:>15.0f}%")

    print(f"\n  CMP ₹{CMP:,.0f}  |  DCF IV ₹{DCF_IV:,.0f}  |  gap ₹{gap:,.0f}")
    print("  Read: the semi ₹/share column is how much of the ₹158→₹940 gap the OSAT")
    print("  build explains at each realisation level; the rest is core sector re-rating")
    print("  + speculation.")

    print("\n── ASSUMPTIONS CALLED OUT ──")
    print("  1. Capex ₹7,600cr treated as the revenue-generating asset base.")
    print("  2. Revenue via TOTAL-asset turnover (we have total, not net-fixed, assets)")
    print("     → conservative (total assets > fixed assets, so understates revenue).")
    print("  3. JV net debt ≈ 0 (project ~70% grant-funded) → equity ≈ EV.")
    print("  4. Realisation factor (ramp×probability×timing) — shown as a band, not a point.")
    print("  5. Indian listed 'semiconductor' names skew to DESIGN/EMS (asset-light,")
    print("     higher-margin) vs OSAT → peer margin/EV-EBITDA likely OVERSTATE the OSAT")
    print("     leg. Treat the output as an UPPER bound; widen down for a true OSAT read.")
    con.close()


if __name__ == "__main__":
    main()
