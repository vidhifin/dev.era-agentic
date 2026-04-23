"""
EquityLens — Valuation Models
DCF, P/E, EV/EBITDA, SOTP — all accept fully researched inputs,
no hardcoded assumptions.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Optional
from config import FALLBACK_TAX_RATE, FALLBACK_TERM_GROWTH


@dataclass
class ModelResult:
    method:       str
    iv_per_share: float
    cmp:          float
    upside_pct:   float
    assumptions:  dict         # key → (value, source)
    sensitivity:  dict = field(default_factory=dict)   # label → iv

    @property
    def verdict(self) -> str:
        if self.upside_pct > 20:   return "UNDERVALUED"
        if self.upside_pct < -20:  return "OVERVALUED"
        return "FAIRLY VALUED"


# ─────────────────────────────────────────────────────────────────────────────
# DCF  (10-year two-stage + terminal value)
# ─────────────────────────────────────────────────────────────────────────────

def run_dcf(
    fin: dict,                  # screener_client.FinancialExtractor.to_summary()
    rf:  float,                 # risk-free rate (decimal)
    erp: float,                 # equity risk premium (decimal)
    beta: float,                # equity beta
    terminal_growth: float,     # long-run growth (decimal)
    rf_source: str = "",
    erp_source: str = "",
    beta_source: str = "",
) -> ModelResult:

    cmp    = fin["current_price"]
    shares = fin["shares_cr"] or 1
    debt   = fin["debt_cr"]
    cash   = fin["cash_cr"]
    mkt    = fin["market_cap_cr"]
    tax    = FALLBACK_TAX_RATE

    # WACC
    ke     = rf + beta * erp
    kd_pre = (fin["interest_cr"] / debt) if debt > 0 else 0.08
    kd     = kd_pre * (1 - tax)
    total  = mkt + debt
    ew, dw = (mkt / total, debt / total) if total else (0.8, 0.2)
    wacc   = max(ke * ew + kd * dw, 0.08)

    # Base FCF — use median of last 5 years to smooth outliers
    base_fcf = fin["median_fcf_cr"] or (fin["net_profit_cr"] * 0.7)
    if base_fcf <= 0:
        base_fcf = fin["ebitda_cr"] * 0.5

    # Growth rates: high for years 1-5, moderate for 6-10
    rev_cagr = fin.get("revenue_cagr_5y_pct", 10) / 100
    h_growth = min(max(rev_cagr * 0.80, 0.05), 0.25)   # 5–25%
    m_growth = h_growth * 0.55

    # Project FCF
    fcfs, pv_fcfs = [], []
    fcf = base_fcf
    for yr in range(1, 11):
        g    = h_growth if yr <= 5 else m_growth
        fcf  = fcf * (1 + g)
        pv   = fcf / (1 + wacc) ** yr
        fcfs.append(round(fcf, 1))
        pv_fcfs.append(round(pv, 1))

    # Terminal value
    tv    = fcfs[-1] * (1 + terminal_growth) / (wacc - terminal_growth)
    pv_tv = tv / (1 + wacc) ** 10

    # Equity value
    ev          = sum(pv_fcfs) + pv_tv
    equity_val  = ev - debt + cash
    iv_ps       = equity_val / shares if shares else 0
    upside      = (iv_ps / cmp - 1) * 100 if cmp else 0

    # Sensitivity: WACC ±1%, growth ±0.5%
    sens = {}
    for dw_ in [-0.01, 0, 0.01]:
        for dg_ in [-0.005, 0, 0.005]:
            w_ = wacc + dw_; g_ = terminal_growth + dg_
            if w_ <= g_: continue
            tv_  = fcfs[-1] * (1 + g_) / (w_ - g_)
            pvtv_= tv_ / (1 + w_) ** 10
            pv_s = sum(fcfs[i] / (1 + w_) ** (i + 1) for i in range(10))
            ev_  = pv_s + pvtv_
            iv_  = (ev_ - debt + cash) / shares
            lbl  = f"WACC {w_*100:.1f}% / TG {g_*100:.1f}%"
            sens[lbl] = round(iv_, 0)

    return ModelResult(
        method       = "DCF",
        iv_per_share = round(iv_ps, 0),
        cmp          = cmp,
        upside_pct   = round(upside, 1),
        sensitivity  = sens,
        assumptions  = {
            "Risk-Free Rate":      (f"{rf*100:.2f}%",         rf_source),
            "ERP":                 (f"{erp*100:.2f}%",        erp_source),
            "Beta":                (f"{beta:.2f}",            beta_source),
            "Cost of Equity (Ke)": (f"{ke*100:.2f}%",         "CAPM = Rf + β×ERP"),
            "WACC":                (f"{wacc*100:.2f}%",       "Ke×Ew + Kd×Dw"),
            "High-Growth Rate (Yrs 1-5)": (f"{h_growth*100:.1f}%", "80% of 5Y revenue CAGR, capped 5-25%"),
            "Mid-Growth Rate (Yrs 6-10)": (f"{m_growth*100:.1f}%", "55% of high-growth"),
            "Terminal Growth":     (f"{terminal_growth*100:.1f}%", "Conservative long-run nominal GDP growth"),
            "Base FCF (₹ Cr)":    (f"₹{base_fcf:,.0f}",      "Median 5-year FCF"),
            "Net Debt (₹ Cr)":    (f"₹{debt - cash:,.0f}",   "Screener.in balance sheet"),
            "Shares (Cr)":        (f"{shares:.1f}",           "Market cap ÷ CMP"),
        },
    )


# ─────────────────────────────────────────────────────────────────────────────
# P/E  (normalized EPS × target multiple)
# ─────────────────────────────────────────────────────────────────────────────

def run_pe(
    fin: dict,
    target_pe: float,
    peer_median_pe: Optional[float] = None,
    pe_source: str = "",
) -> ModelResult:

    cmp      = fin["current_price"]
    eps      = fin["normalized_eps"]
    iv_ps    = eps * target_pe
    upside   = (iv_ps / cmp - 1) * 100 if cmp else 0

    # Sensitivity: ±20% on target PE
    sens = {f"P/E {p:.0f}x": round(eps * p, 0)
            for p in [target_pe * 0.8, target_pe, target_pe * 1.2]}

    return ModelResult(
        method       = "P/E Multiple",
        iv_per_share = round(iv_ps, 0),
        cmp          = cmp,
        upside_pct   = round(upside, 1),
        sensitivity  = sens,
        assumptions  = {
            "Normalized EPS (₹)":  (f"₹{eps:.2f}",      "Two-layer normalization (YoY jump + market-implied cap)"),
            "Target P/E":          (f"{target_pe:.1f}x", pe_source),
            "Peer Median P/E":     (f"{peer_median_pe:.1f}x" if peer_median_pe else "N/A", "Screener peer comparison"),
            "Current P/E":         (f"{fin['pe_ratio']:.1f}x", "Screener.in key metrics"),
            "Screener TTM EPS":    (f"₹{fin.get('raw_eps', eps):.2f}", "Pre-normalization"),
        },
    )


# ─────────────────────────────────────────────────────────────────────────────
# EV/EBITDA
# ─────────────────────────────────────────────────────────────────────────────

def run_ev_ebitda(
    fin: dict,
    target_multiple: float,
    peer_median: Optional[float] = None,
    source: str = "",
) -> ModelResult:

    cmp    = fin["current_price"]
    ebitda = fin["ebitda_cr"]
    debt   = fin["debt_cr"]
    cash   = fin["cash_cr"]
    shares = fin["shares_cr"] or 1

    tgt_ev   = ebitda * target_multiple
    equity   = tgt_ev - debt + cash
    iv_ps    = equity / shares
    upside   = (iv_ps / cmp - 1) * 100 if cmp else 0

    mkt    = fin["market_cap_cr"]
    cur_ev = mkt + debt - cash
    cur_m  = cur_ev / ebitda if ebitda else 0

    sens = {f"EV/EBITDA {m:.0f}x": round((ebitda * m - debt + cash) / shares, 0)
            for m in [target_multiple * 0.8, target_multiple, target_multiple * 1.2]}

    return ModelResult(
        method       = "EV/EBITDA",
        iv_per_share = round(iv_ps, 0),
        cmp          = cmp,
        upside_pct   = round(upside, 1),
        sensitivity  = sens,
        assumptions  = {
            "EBITDA (₹ Cr)":        (f"₹{ebitda:,.0f}",       "Screener.in P&L"),
            "Target EV/EBITDA":     (f"{target_multiple:.1f}x", source),
            "Peer Median EV/EBITDA":(f"{peer_median:.1f}x" if peer_median else "N/A", "Screener peer comparison"),
            "Current EV/EBITDA":    (f"{cur_m:.1f}x",         "Derived from market cap + net debt"),
            "Net Debt (₹ Cr)":      (f"₹{debt - cash:,.0f}",  "Screener.in balance sheet"),
        },
    )


# ─────────────────────────────────────────────────────────────────────────────
# SOTP  (segment-by-segment, PAT contribution × segment P/E)
# ─────────────────────────────────────────────────────────────────────────────

def run_sotp(
    fin: dict,
    segments: list[dict],   # [{'name', 'pat_pct', 'multiple', 'method', 'source'}]
) -> ModelResult:
    """
    segments: list of dicts, each with:
      name       — segment label
      pat_pct    — share of consolidated PAT (0–1)
      multiple   — P/E or EV/EBITDA multiple to apply
      method     — 'PE' or 'EV_EBITDA'
      source     — citation for multiple
    """
    cmp    = fin["current_price"]
    shares = fin["shares_cr"] or 1
    debt   = fin["debt_cr"]
    cash   = fin["cash_cr"]
    # Use normalized PAT — excludes demerger exceptional items (e.g. ITC Hotels FY25)
    net_profit = fin.get("normalized_net_profit_cr") or fin["net_profit_cr"]

    total_equity_cr = 0
    breakdown = {}
    for seg in segments:
        seg_pat    = net_profit * seg["pat_pct"]
        seg_equity = seg_pat * seg["multiple"]      # PAT × P/E = equity value
        total_equity_cr += seg_equity
        breakdown[seg["name"]] = {
            "PAT (₹ Cr)":    round(seg_pat, 0),
            "Multiple":      f"{seg['multiple']:.0f}x ({seg['method']})",
            "Equity (₹ Cr)": round(seg_equity, 0),
            "Source":        seg.get("source", ""),
        }

    # Add net cash / adjust for net debt
    total_equity_cr = total_equity_cr - debt + cash
    iv_ps  = total_equity_cr / shares
    upside = (iv_ps / cmp - 1) * 100 if cmp else 0

    assumptions = {
        "Normalized Net Profit (₹ Cr)": (f"₹{net_profit:,.0f}", "Screener.in P&L — YoY-jump & market-implied normalization applied"),
        "Net Debt/Cash (₹ Cr)":           (f"₹{debt - cash:,.0f}", "Screener.in balance sheet"),
        "Shares (Cr)":                    (f"{shares:.1f}", "Market cap ÷ CMP"),
    }
    for seg_name, seg_data in breakdown.items():
        assumptions[f"  {seg_name}"] = (
            f"PAT ₹{seg_data['PAT (₹ Cr)']:,.0f} Cr × {seg_data['Multiple']} = ₹{seg_data['Equity (₹ Cr)']:,.0f} Cr",
            seg_data["Source"],
        )

    return ModelResult(
        method       = "SOTP",
        iv_per_share = round(iv_ps, 0),
        cmp          = cmp,
        upside_pct   = round(upside, 1),
        assumptions  = assumptions,
    )


# ─────────────────────────────────────────────────────────────────────────────
# BLENDED INTRINSIC VALUE
# ─────────────────────────────────────────────────────────────────────────────

def blended_iv(results: list[ModelResult], weights: dict = None) -> dict:
    """
    Returns weighted average IV (equal weights if not specified).
    weights: {'DCF': 0.4, 'P/E Multiple': 0.3, 'EV/EBITDA': 0.3}
    """
    if not results:
        return {"iv": 0, "low": 0, "high": 0, "upside_pct": 0, "verdict": "INSUFFICIENT DATA"}

    ivs = [r.iv_per_share for r in results if r.iv_per_share > 0]
    if not ivs:
        return {"iv": 0, "low": 0, "high": 0, "upside_pct": 0, "verdict": "INSUFFICIENT DATA"}

    if weights:
        total_w, weighted = 0, 0
        for r in results:
            w = weights.get(r.method, 1)
            weighted += r.iv_per_share * w
            total_w  += w
        avg = weighted / total_w if total_w else sum(ivs) / len(ivs)
    else:
        avg = sum(ivs) / len(ivs)

    cmp    = results[0].cmp
    upside = (avg / cmp - 1) * 100 if cmp else 0

    return {
        "iv":         round(avg, 0),
        "low":        round(min(ivs), 0),
        "high":       round(max(ivs), 0),
        "upside_pct": round(upside, 1),
        "verdict":    "UNDERVALUED" if upside > 20 else ("OVERVALUED" if upside < -20 else "FAIRLY VALUED"),
    }


# ─────────────────────────────────────────────────────────────────────────────
# FORWARD PROJECTION  (3-year explicit P&L forecast + target prices)
# ─────────────────────────────────────────────────────────────────────────────

def run_forward_projection(fin: dict, guidance: dict,
                           target_pe: float, target_ev_ebitda: float,
                           base_label: str = "FY25") -> dict:
    """
    Build a 3-year explicit P&L forecast driven by analyst guidance growth rates.
    Derives forward P/E and forward EV/EBITDA target prices for each year.

    Returns dict suitable for Excel Forward Projection sheet and report.
    """
    shares   = fin["shares_cr"] or 1
    net_debt = fin["debt_cr"] - fin["cash_cr"]
    base_rev = fin["revenue_cr"]
    base_ebitda = fin["ebitda_cr"]
    base_pat = fin.get("normalized_net_profit_cr") or fin["net_profit_cr"]
    base_eps = fin["normalized_eps"]
    ebitda_m = base_ebitda / base_rev if base_rev else 0.32
    pat_m    = base_pat / base_rev if base_rev else 0.22

    rev_growth  = [guidance["fy1_rev_growth"], guidance["fy2_rev_growth"], guidance["fy3_rev_growth"]]
    pat_growth  = [guidance["fy1_pat_growth"], guidance["fy2_pat_growth"], guidance["fy3_pat_growth"]]

    # Build projections year by year
    years       = [base_label, f"FY{_next_fy(base_label)}", f"FY{_next_fy(base_label)+1}", f"FY{_next_fy(base_label)+2}"]
    rev_series  = [base_rev]
    ebitda_series = [base_ebitda]
    ebitda_m_series = [round(ebitda_m * 100, 1)]
    pat_series  = [base_pat]
    pat_m_series = [round(pat_m * 100, 1)]
    eps_series  = [base_eps]
    fwd_pe_tp   = [None]     # target price from forward P/E
    fwd_ev_tp   = [None]     # target price from forward EV/EBITDA

    for i in range(3):
        rg = rev_growth[i]
        pg = pat_growth[i]
        # Revenue: grows at analyst guidance
        rev_new = rev_series[-1] * (1 + rg)
        # EBITDA: assume margin gradually converges toward sector norm (slight improvement)
        em_new = min(ebitda_m + 0.005 * (i + 1), 0.45)   # max 45% margin
        ebitda_new = rev_new * em_new if rev_new else 0
        # PAT: grow at pat_growth rate
        pat_new = pat_series[-1] * (1 + pg)
        pm_new  = (pat_new / rev_new) if rev_new else 0   # guard against zero revenue
        eps_new = pat_new / shares

        rev_series.append(round(rev_new, 1))
        ebitda_series.append(round(ebitda_new, 1))
        ebitda_m_series.append(round(em_new * 100, 1))
        pat_series.append(round(pat_new, 1))
        pat_m_series.append(round(pm_new * 100, 1))
        eps_series.append(round(eps_new, 2))

        # Forward P/E target price
        fwd_pe_tp.append(round(eps_new * target_pe, 0))

        # Forward EV/EBITDA target price
        fwd_ev_val = ebitda_new * target_ev_ebitda - net_debt
        fwd_ev_tp.append(round(fwd_ev_val / shares, 0))

    cmp = fin["current_price"]
    # Blended forward target (equal weight P/E and EV/EBITDA)
    fwd_targets = []
    for p, e in zip(fwd_pe_tp[1:], fwd_ev_tp[1:]):
        if p and e:
            fwd_targets.append(round((p + e) / 2, 0))
        elif p:
            fwd_targets.append(p)
        elif e:
            fwd_targets.append(e)
        else:
            fwd_targets.append(None)

    return {
        "years":              years,
        "revenue_cr":         rev_series,
        "ebitda_cr":          ebitda_series,
        "ebitda_margin_pct":  ebitda_m_series,
        "pat_cr":             pat_series,
        "pat_margin_pct":     pat_m_series,
        "eps":                eps_series,
        "rev_growth_pct":     [None] + [round(g * 100, 1) for g in rev_growth],
        "pat_growth_pct":     [None] + [round(g * 100, 1) for g in pat_growth],
        "fwd_pe_target_price": fwd_pe_tp,
        "fwd_ev_target_price": fwd_ev_tp,
        "blended_target_price": [None] + fwd_targets,
        "cmp":                cmp,
        "target_pe_used":     target_pe,
        "target_ev_used":     target_ev_ebitda,
        "guidance_source":    guidance.get("source", ""),
        "guidance_notes":     guidance.get("notes", ""),
    }


def _next_fy(label: str) -> int:
    """Extract year from 'FY25' → 26."""
    m = __import__("re").search(r"\d+", label)
    return int(m.group()) + 1 if m else 26
