#!/usr/bin/env python3
"""
osat_peer_semi_valuation.py
===========================
Value CG Power's OSAT (semiconductor) leg using GLOBAL listed OSAT pure-play
peers — the like-for-like comp India doesn't have — pulled live via yfinance,
combined with CG's investor-presentation facts.

Pipeline (exactly the 4 inputs you asked for):
  1. Peer pull (yfinance): net margin, asset-turnover (rev/assets), trailing P/E
  2. Fully-ramped revenue  = ₹7,600cr capex  × peer-median asset-turnover   [doc × peer]
  3. OSAT net profit       = revenue          × peer-median net margin       [peer]
  4. Equity value          = net profit       × peer-median P/E (exit mult.) [peer]
     → × 92.3% CG stake ÷ 157cr shares = ₹/share (fully ramped, undiscounted)
  5. Risk/time discount    = realisation band (the only assumption, shown openly)

Peers (global pure-play OSAT):
  AMKR Amkor · ASX ASE (largest) · IMOS ChipMOS · 6239.TW Powertech
  600584.SS JCET · 002156.SZ Tongfu Microelectronics

Run (server, venv with yfinance):
  python3 osat_peer_semi_valuation.py
  python3 osat_peer_semi_valuation.py --peers AMKR,ASX,IMOS         # override set
"""
import argparse, statistics as st, sys
try:
    import yfinance as yf
except ImportError:
    print("pip install yfinance"); sys.exit(1)

# ── DOC-SOURCED (CG investor presentation / filings) — NOT assumptions ──
CAPEX_CR  = 7600.0   # ₹cr OSAT project cost           [CG investor presentation]
CG_STAKE  = 0.923    # CG stake in CG Semi JV          [CG investor presentation]
SHARES_CR = 157.0    # CG shares outstanding (crore)   [accepted]
DCF_IV    = 158.0    # CG DCF intrinsic value ₹/share  [our engine]
CMP       = 940.0    # CG market price ₹/share         [market]

DEFAULT_PEERS = ["AMKR", "ASX", "IMOS", "6239.TW", "600584.SS", "002156.SZ"]
REALISATION   = [1.00, 0.75, 0.50, 0.25]   # ramp × probability × timing — the only knob


def median(xs):
    xs = [x for x in xs if x is not None]
    return st.median(xs) if xs else None


def pull(ticker: str) -> dict:
    """Return net_margin, asset_turnover, trailing P/E for one OSAT peer."""
    tk = yf.Ticker(ticker)
    info = {}
    try:
        info = tk.info or {}
    except Exception:
        pass

    net_margin = info.get("profitMargins")          # net margin (decimal)
    pe         = info.get("trailingPE")
    rev        = info.get("totalRevenue")
    ni         = info.get("netIncomeToCommon")

    # total assets (info rarely has it) → balance sheet
    total_assets = None
    try:
        bs = tk.balance_sheet
        for key in ("Total Assets", "TotalAssets"):
            if key in bs.index:
                total_assets = float(bs.loc[key].iloc[0]); break
    except Exception:
        pass

    if net_margin is None and rev and ni:
        net_margin = ni / rev
    asset_turnover = (rev / total_assets) if (rev and total_assets) else None
    return {"ticker": ticker, "net_margin": net_margin,
            "asset_turnover": asset_turnover, "pe": pe}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--peers", default=",".join(DEFAULT_PEERS))
    args = ap.parse_args()
    peers = [p.strip() for p in args.peers.split(",") if p.strip()]

    print(f"Pulling {len(peers)} global OSAT peers via yfinance ...\n")
    data = []
    print(f"{'ticker':<12}{'net margin':>12}{'asset turn':>12}{'trailing PE':>13}")
    for p in peers:
        d = pull(p)
        data.append(d)
        f = lambda x, pct=False: ("-" if x is None else
                                  (f"{x*100:.1f}%" if pct else f"{x:.2f}"))
        print(f"{p:<12}{f(d['net_margin'],1):>12}{f(d['asset_turnover']):>12}{f(d['pe']):>13}")

    m_margin = median([d["net_margin"]     for d in data])
    m_ato    = median([d["asset_turnover"] for d in data])
    m_pe     = median([d["pe"]             for d in data])

    if not (m_margin and m_ato and m_pe):
        print("\nCouldn't get all three medians (yfinance gaps). Try --peers AMKR,ASX,IMOS "
              "(US ADRs have the cleanest data).")
        sys.exit(1)

    print(f"\nPEER MEDIANS →  net margin={m_margin*100:.1f}%   asset-turnover={m_ato:.2f}   "
          f"exit P/E={m_pe:.1f}x")

    # ── The 4 inputs you specified ──
    revenue = CAPEX_CR * m_ato            # 1. fully-ramped revenue   [doc capex × peer turn]
    net_pft = revenue * m_margin          # 2. OSAT net profit        [× peer margin]
    equity  = net_pft * m_pe              # 3. equity value           [× peer exit P/E]
    cg_eq   = equity * CG_STAKE
    gross_ps = cg_eq / SHARES_CR          #    ₹/share, full ramp, undiscounted

    print("\n── CG semiconductor (OSAT) build:  doc capex × global-OSAT peer economics ──")
    print(f"  Fully-ramped revenue = ₹{CAPEX_CR:,.0f}cr × {m_ato:.2f} turn  = ₹{revenue:,.0f} cr")
    print(f"  OSAT net profit      = ₹{revenue:,.0f}cr × {m_margin*100:.1f}% margin = ₹{net_pft:,.0f} cr")
    print(f"  Equity value         = ₹{net_pft:,.0f}cr × {m_pe:.1f} P/E    = ₹{equity:,.0f} cr")
    print(f"  CG share (92.3%) ÷ {SHARES_CR:.0f}cr sh                      = ₹{gross_ps:,.0f}/share (full ramp)")

    # ── 4. Risk/time discount — the only assumption, as a band ──
    gap = CMP - DCF_IV
    print("\n── + risk/time discount (realisation = ramp × probability × timing) ──")
    print(f"   {'realisation':<13}{'semi ₹/share':>14}{'fair value ₹158+semi':>22}{'% of ₹'+str(int(gap))+' gap':>16}")
    for r in REALISATION:
        semi = gross_ps * r
        print(f"   {int(r*100)}%{'':<10}{semi:>14,.0f}{DCF_IV+semi:>22,.0f}{semi/gap*100:>15.0f}%")

    print(f"\n  CMP ₹{CMP:,.0f} | DCF IV ₹{DCF_IV:,.0f} | gap to explain ₹{gap:,.0f}")
    print("\n── ASSUMPTIONS / SOURCES ──")
    print("  • capex ₹7,600cr, 92.3% stake, 157cr shares  → CG investor presentation [doc]")
    print("  • net margin, asset-turnover, exit P/E        → median of global listed OSAT peers")
    print("  • revenue via capex × asset-turnover (capex = the revenue-generating asset base)")
    print("  • realisation factor (ramp×probability×timing) → the ONLY judgment knob, shown as a band")
    print("  • global OSAT peers are MATURE; CG is greenfield → treat 100% row as a ceiling")


if __name__ == "__main__":
    main()
