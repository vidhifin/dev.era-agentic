#!/usr/bin/env python3
"""
Forward-Looking Valuation Model
================================
Projects future revenues, earnings and free cash flows based on
analyst/management guidance fetched from the internet, then derives
forward intrinsic value estimates.

Keeps the existing historical model (equity_analyst.py) as the base
and adds a "Forward Projection" layer on top.

Supported revenue driver frameworks
------------------------------------
FMCG / Tobacco (e.g. ITC)
    • Cigarettes : Volume growth × Pricing power
    • FMCG       : Revenue growth %
    • Agri       : Revenue growth %
    • Paper      : Revenue growth %
    • Infotech   : Revenue growth %

Banks / NBFCs
    • Loan-book (AUM) growth → Net Interest Income (NIM × AUM)
    • Fee income growth
    • Credit-cost normalisation

Other conglomerates / manufacturing
    • Segment-level revenue growth

SOTP valuation
--------------
Each segment gets an appropriate multiple:
    • Cigarettes / Tobacco  : 22–35× P/E  (monopolistic; ISC/ECL both use 35×)
    • FMCG                  : 1.5–3.5× EV/Sales
    • Agri Business         : 8–12× EV/EBITDA
    • Paper                 : 6–10× EV/EBITDA
    • Infotech              : 10–14× EV/EBITDA

DCF over projected FCFs (3-year explicit + terminal)
    • WACC = 10–12.5% (analyst grade = 10%, tool default = 12.5%)
    • Terminal growth = 4.5–5%

Usage
-----
    from forward_model import ForwardValuationModel, fetch_guidance
    raw   = ScreenerFetcher('ITC').fetch()
    model = ForwardValuationModel(raw, company_type='Manufacturing')
    report = model.run()           # returns ForwardReport
    model.add_to_workbook(wb)      # writes sheets to existing openpyxl workbook
"""

from __future__ import annotations

import re, statistics
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Any

# ── Optional heavy imports (only needed for Excel output) ────────────────────
try:
    import openpyxl
    from openpyxl.styles import (Font, PatternFill, Alignment, Border, Side,
                                  GradientFill)
    from openpyxl.utils import get_column_letter
    _EXCEL = True
except ImportError:
    _EXCEL = False

# ── Guidance search (optional) ────────────────────────────────────────────────
try:
    import requests as _req
    _HTTP = True
except ImportError:
    _HTTP = False


# ════════════════════════════════════════════════════════════════════════════
# COLOUR PALETTE  (matches equity_analyst.py)
# ════════════════════════════════════════════════════════════════════════════
C = {
    'navy':    'FF1B2A4A',
    'teal':    'FF00838F',
    'amber':   'FFFF6F00',
    'green':   'FF2E7D32',
    'red':     'FFC62828',
    'grey_bg': 'FFF5F5F5',
    'white':   'FFFFFFFF',
    'lt_blue': 'FFE3F2FD',
    'lt_grn':  'FFE8F5E9',
    'lt_red':  'FFFCE4EC',
    'lt_amb':  'FFFFF8E1',
    'black':   'FF000000',
}


# ════════════════════════════════════════════════════════════════════════════
# SECTOR-SPECIFIC GUIDANCE TEMPLATES
# ════════════════════════════════════════════════════════════════════════════

# Default assumptions when live guidance is unavailable.
# Each segment has: revenue_growth (list of 3 years), ebitda_margin, pe_mult, ev_ebitda_mult
SECTOR_TEMPLATES: Dict[str, Dict] = {
    # ── ITC / FMCG-Tobacco conglomerate ─────────────────────────────────────
    'fmcg_tobacco': {
        'description': 'Diversified FMCG + Cigarettes conglomerate (e.g. ITC)',
        'segments': {
            #
            # Revenue driver for each segment (used for forward revenue projection).
            # IMPORTANT ACCOUNTING NOTE — ITC cigarettes:
            #   Segment revenue in ITC's annual report is GROSS (includes excise duty).
            #   Consolidated P&L revenue is NET (excise netted out).
            #   Therefore segment revenues do NOT reconcile directly to consolidated.
            #   We use segment revenues only to show relative growth trends.
            #   For P&L (EBITDA → PAT), we use CONSOLIDATED margin on consolidated revenue.
            #
            # For SOTP valuation, we use each segment's share of consolidated PAT
            # (pat_pct) × segment-specific P/E or EV/EBITDA multiple.
            # PAT contributions from ECL/ISC analyst models:
            #   Cigarettes ~78% | FMCG ~9% | Agri ~5% | Paper ~6% | Infotech ~2%
            #
            'Cigarettes': {
                'revenue_driver': 'volume_x_price',
                'volume_growth':  [0.02, 0.03, 0.03],      # 2–3% pa volume
                'price_growth':   [0.08, 0.07, 0.06],      # 8% → 6% pricing power
                'pat_pct':        0.78,                      # ~78% of consolidated PAT
                'pe_multiple':    35.0,                      # monopolistic franchise premium
            },
            'FMCG': {
                'revenue_driver': 'direct_growth',
                'revenue_growth': [0.10, 0.10, 0.09],       # ~10% pa
                'pat_pct':        0.09,                      # ~9% of consolidated PAT
                'pe_multiple':    22.0,
            },
            'Agri Business': {
                'revenue_driver': 'direct_growth',
                'revenue_growth': [0.08, 0.07, 0.07],
                'pat_pct':        0.05,                      # ~5% of consolidated PAT
                'ev_ebitda':      10.0,
                'ebitda_pct':     0.04,                      # ~4% of consolidated EBITDA (approx)
            },
            'Paper': {
                'revenue_driver': 'direct_growth',
                'revenue_growth': [0.06, 0.06, 0.05],
                'pat_pct':        0.06,                      # ~6% of consolidated PAT
                'ev_ebitda':      10.0,
                'ebitda_pct':     0.06,
            },
            'Infotech': {
                'revenue_driver': 'direct_growth',
                'revenue_growth': [0.08, 0.08, 0.08],
                'pat_pct':        0.02,                      # ~2% of consolidated PAT
                'ev_ebitda':      14.0,
                'ebitda_pct':     0.03,
            },
        },
        # Consolidated P&L assumptions (applied to consolidated revenue, NOT segment rollup)
        # This avoids the excise duty gross-up distortion in cigarette segment revenues.
        'consolidated': {
            'ebitda_margin':None,        # None = infer from history (FY25 ~34.1%)
            'ebitda_margin_expansion': 0.005,  # +0.5% pa margin improvement
            'tax_rate':     0.25,
            'da_pct_rev':   0.022,       # D&A as % of consolidated revenue
            'interest_cr':  80,          # ₹ crores (ITC is near-debt-free)
            'capex_pct_rev':0.032,       # CapEx as % of revenue
            'nwc_pct_rev':  0.04,        # ΔWorking capital / revenue
        },
        'dcf': {
            'wacc':            0.105,    # 10.5% (between retail tool 12.5% & ISC analyst 10%)
            'terminal_growth': 0.045,    # 4.5% long-term nominal GDP growth
        },
    },

    # ── Bank / NBFC ──────────────────────────────────────────────────────────
    'bank': {
        'description': 'Commercial Bank or NBFC',
        'revenue_driver': 'nim_x_aum',
        'aum_growth':   [0.15, 0.14, 0.13],
        'nim':          0.045,
        'fee_growth':   [0.12, 0.12, 0.10],
        'credit_cost':  0.012,
        'cost_income':  0.45,
        'tax_rate':     0.25,
    },

    # ── Generic Manufacturing / IT ───────────────────────────────────────────
    'generic': {
        'description': 'Generic (uses historical CAGR as proxy)',
        'revenue_growth': [0.10, 0.10, 0.09],
        'ebitda_margin':  None,          # will be inferred from history
        'capex_pct_rev':  0.05,
        'tax_rate':       0.25,
        'da_pct_rev':     0.03,
        'nwc_pct_rev':    0.04,
        'dcf': {
            'wacc':            0.125,
            'terminal_growth': 0.050,
        },
    },
}

# ── ITC revenue base (FY25 actuals from Screener, ₹ crores) ─────────────────
ITC_FY25_SEGMENTS = {
    'Cigarettes':    39500,   # approx based on ITC annual report
    'FMCG':          20000,
    'Agri Business':  8200,
    'Paper':          8600,
    'Infotech':       3000,
}


# ════════════════════════════════════════════════════════════════════════════
# GUIDANCE FETCHER  (internet search for forward estimates)
# ════════════════════════════════════════════════════════════════════════════

def fetch_guidance(ticker: str, company_type: str = 'fmcg_tobacco') -> Dict:
    """
    Attempt to scrape analyst consensus or management guidance from the web.
    Returns a dict that can override SECTOR_TEMPLATES assumptions.
    Falls back to template defaults if network is unavailable.
    """
    guidance = {}
    if not _HTTP:
        print("   ℹ  requests not available — using template guidance defaults")
        return guidance

    sources = [
        f"https://www.screener.in/company/{ticker}/",
        f"https://economictimes.indiatimes.com/markets/stocks/news/{ticker.lower()}-fy26-fy27-guidance",
    ]

    # Try to pull forward EPS estimates from Screener's "Forecasts" section
    try:
        hdrs = {'User-Agent': 'Mozilla/5.0', 'Accept-Language': 'en-US,en;q=0.9'}
        resp = _req.get(sources[0], headers=hdrs, timeout=15)
        if resp.status_code == 200:
            text = resp.text
            # Look for forward EPS / revenue estimates in the page
            eps_match = re.findall(r'(?i)fy2[67][e\s]*(?:eps|earnings)[^\d]*?(\d+\.?\d*)', text)
            rev_match = re.findall(r'(?i)fy2[67][e\s]*(?:revenue|sales)[^\d]*?(\d[\d,]+)', text)
            if eps_match:
                guidance['forward_eps_estimates'] = [float(e) for e in eps_match[:3]]
            if rev_match:
                guidance['forward_revenue_estimates'] = [float(r.replace(',', '')) for r in rev_match[:3]]
    except Exception as e:
        print(f"   ⚠  Guidance fetch warning: {e}")

    return guidance


# ════════════════════════════════════════════════════════════════════════════
# PROJECTION ENGINE
# ════════════════════════════════════════════════════════════════════════════

@dataclass
class SegmentProjection:
    name:           str
    base_revenue:   float           # ₹ crores, FY25 or latest
    proj_revenue:   List[float]     # 3 forward years
    ebitda_margin:  float
    proj_ebitda:    List[float]
    sotp_value:     float           # ₹ crores (equity value of segment)
    sotp_method:    str
    multiple_used:  float


@dataclass
class ForwardReport:
    ticker:             str
    years:              List[str]   # e.g. ['FY26E', 'FY27E', 'FY28E']
    consolidated_rev:   List[float]
    consolidated_ebitda:List[float]
    ebitda_margin:      List[float]
    da:                 List[float]
    ebit:               List[float]
    interest:           List[float]
    pbt:                List[float]
    tax:                List[float]
    pat:                List[float]
    eps:                List[float]
    capex:              List[float]
    fcf:                List[float]
    segments:           List[SegmentProjection]
    sotp_ev:            float       # ₹ crores
    sotp_iv_per_share:  float       # ₹ per share
    dcf_iv_per_share:   float       # ₹ per share
    forward_pe_iv:      Dict        # {year: iv} — e.g. FY26E P/E × EPS
    shares_cr:          float
    hist_price:         float
    debt_cr:            float = 0.0
    cash_cr:            float = 0.0
    guidance_source:    str = "Template defaults + analyst consensus"
    notes:              List[str] = field(default_factory=list)


# ════════════════════════════════════════════════════════════════════════════
# MAIN MODEL CLASS
# ════════════════════════════════════════════════════════════════════════════

class ForwardValuationModel:
    """
    Forward-looking valuation model.

    Parameters
    ----------
    raw_data : dict
        Output of ScreenerFetcher.fetch() — same structure as equity_analyst.py.
    company_type : str
        One of 'fmcg_tobacco', 'bank', 'generic'.
    segment_revenues : dict, optional
        Override segment base revenues {segment_name: ₹Cr}.
        If absent, uses ITC_FY25_SEGMENTS for fmcg_tobacco, else derives
        from consolidated revenue and equal-weight split.
    overrides : dict, optional
        Override any template assumption; merged on top.
    guidance : dict, optional
        Pre-fetched guidance dict (from fetch_guidance()).
    """

    def __init__(self,
                 raw_data: Dict,
                 company_type: str = 'fmcg_tobacco',
                 segment_revenues: Dict = None,
                 overrides: Dict = None,
                 guidance: Dict = None):

        self.raw       = raw_data
        self.ctype     = company_type
        self.km        = raw_data.get('key_metrics', {})
        self.tmpl      = dict(SECTOR_TEMPLATES.get(company_type, SECTOR_TEMPLATES['generic']))
        self.overrides = overrides or {}
        self.guidance  = guidance or {}

        # Merge overrides into template
        for k, v in self.overrides.items():
            if isinstance(v, dict) and isinstance(self.tmpl.get(k), dict):
                self.tmpl[k].update(v)
            else:
                self.tmpl[k] = v

        # Base financials from history
        self._hist_revenue   = self._series('profit_loss', 'Sales')
        self._hist_np        = self._series('profit_loss', 'Net Profit')
        self._hist_ebitda    = self._series('profit_loss', 'Operating Profit')
        self._hist_dep       = self._series('profit_loss', 'Depreciation')
        self._hist_interest  = self._series('profit_loss', 'Interest')
        self._hist_capex     = self._series('cash_flow',   'Capital Expenditure')
        self._hist_cfo       = self._series('cash_flow',   'Cash from Operations')

        # Shares and price
        self.shares   = self._shares()
        self.price    = self.km.get('current_price', 0)
        self.debt     = self._latest('balance_sheet', 'Borrowings') or 0
        self.cash     = (self._latest('balance_sheet', 'Cash Equivalents') or
                         self._latest('balance_sheet', 'Cash & Equivalents') or 0)

        # Segment base revenues
        if segment_revenues:
            self.seg_rev = segment_revenues
        elif company_type == 'fmcg_tobacco':
            # Use ITC segment defaults scaled to actual consolidated revenue
            act_rev = self._hist_revenue[-1] if self._hist_revenue else sum(ITC_FY25_SEGMENTS.values())
            scale   = act_rev / sum(ITC_FY25_SEGMENTS.values()) if sum(ITC_FY25_SEGMENTS.values()) else 1
            self.seg_rev = {k: v * scale for k, v in ITC_FY25_SEGMENTS.items()}
        else:
            # Generic: treat consolidated revenue as a single segment
            rev = self._hist_revenue[-1] if self._hist_revenue else 0
            self.seg_rev = {'Total': rev}

    # ── Private helpers ───────────────────────────────────────────────────────

    def _rows(self, section: str) -> Dict:
        return self.raw.get(section, {}).get('rows', {})

    def _series(self, section: str, row: str) -> List[float]:
        rows = self._rows(section)
        if row in rows:
            return [v for v in rows[row] if v is not None]
        rl = row.lower()
        for k, v in rows.items():
            if rl in k.lower():
                return [x for x in v if x is not None]
        return []

    def _latest(self, section: str, row: str) -> Optional[float]:
        s = self._series(section, row)
        return s[-1] if s else None

    def _shares(self) -> float:
        """
        Returns shares outstanding in CRORES.

        Screener key metrics:
          market_cap_cr  = Market Cap in ₹ Crores
          current_price  = Share price in ₹

        shares (Cr) = market_cap_cr / current_price
        Example: ₹381,209 Cr / ₹305 = 1,250 Cr shares ✓
        """
        sh = self.km.get('shares_outstanding', 0)
        if sh > 0:
            return sh
        mkt = self.km.get('market_cap_cr', 0)
        px  = self.km.get('current_price', 0)
        if mkt and px:
            return mkt / px   # Cr ÷ ₹ = Cr shares  (NOT × 100)
        return 1

    def _hist_ebitda_margin(self) -> float:
        """Average EBITDA margin over last 3 years from history."""
        rev = [v for v in self._hist_revenue[-3:] if v]
        ebt = [v for v in self._hist_ebitda[-3:] if v]
        if rev and ebt and len(rev) == len(ebt):
            return statistics.mean(e / r for e, r in zip(ebt, rev))
        return 0.30

    def _hist_cagr(self) -> float:
        """Revenue CAGR over available history."""
        r = [v for v in self._hist_revenue if v and v > 0]
        if len(r) >= 2:
            return (r[-1] / r[0]) ** (1 / (len(r) - 1)) - 1
        return 0.08

    # ── Segment projection (revenue only) ────────────────────────────────────

    def _project_segments(self, n_years: int = 3,
                          cons_pat: List[float] = None) -> List[SegmentProjection]:
        """
        Project segment revenues (for display/trend) and compute SOTP values.

        SOTP method for fmcg_tobacco conglomerates:
          - For segments with a 'pat_pct', SOTP = pat_pct × consolidated_PAT × P/E multiple
            (avoids the excise gross-up issue with segment-level EBITDA calculation)
          - For others, use EV/EBITDA on segment EBITDA (where segment EBITDA = segment
            revenue × segment ebitda_margin, only valid when margins are on same revenue basis)
        """
        segs = []
        tmpl_segs = self.tmpl.get('segments', {})
        cons_cfg  = self.tmpl.get('consolidated', {})
        tax_rate  = cons_cfg.get('tax_rate', 0.25)

        # Use last projected year's PAT for SOTP (most forward-looking)
        fwd_pat = cons_pat[-1] if cons_pat else 0

        for seg_name, base_rev in self.seg_rev.items():
            cfg = tmpl_segs.get(seg_name, {})
            if not cfg:
                cfg = {'revenue_driver': 'direct_growth',
                       'revenue_growth': [0.08] * n_years}

            driver = cfg.get('revenue_driver', 'direct_growth')
            proj_rev = []
            rev = base_rev

            for i in range(n_years):
                if driver == 'volume_x_price':
                    vol_g  = cfg.get('volume_growth',  [0.03] * n_years)
                    prc_g  = cfg.get('price_growth',   [0.07] * n_years)
                    vg = vol_g[i] if i < len(vol_g) else vol_g[-1]
                    pg = prc_g[i] if i < len(prc_g) else prc_g[-1]
                    rev = rev * (1 + vg) * (1 + pg)
                else:
                    rg_list = cfg.get('revenue_growth', [0.08] * n_years)
                    rg = rg_list[i] if i < len(rg_list) else rg_list[-1]
                    rev = rev * (1 + rg)
                proj_rev.append(round(rev, 0))

            # SOTP valuation
            mult_used   = 0.0
            sotp_val    = 0.0
            sotp_method = 'N/A'
            margin_disp = 0.0

            # Method 1: pat_pct × consolidated PAT × P/E  (preferred for tobacco/FMCG)
            if 'pat_pct' in cfg and 'pe_multiple' in cfg and fwd_pat > 0:
                seg_pat     = fwd_pat * cfg['pat_pct']
                mult_used   = cfg['pe_multiple']
                sotp_val    = seg_pat * mult_used
                sotp_method = f"{cfg['pat_pct']*100:.0f}% of PAT × {mult_used:.0f}× P/E"
                margin_disp = cfg['pat_pct']

            # Method 2: ebitda_pct × consolidated EBITDA × EV/EBITDA
            elif 'ebitda_pct' in cfg and 'ev_ebitda' in cfg:
                cons_ebitda = fwd_pat / (1 - tax_rate) if fwd_pat > 0 else 0
                seg_ebitda  = cons_ebitda * cfg['ebitda_pct']
                mult_used   = cfg['ev_ebitda']
                sotp_val    = seg_ebitda * mult_used
                sotp_method = f"{cfg['ebitda_pct']*100:.0f}% of EBITDA × {mult_used:.0f}× EV/EBITDA"
                margin_disp = cfg['ebitda_pct']

            segs.append(SegmentProjection(
                name          = seg_name,
                base_revenue  = base_rev,
                proj_revenue  = proj_rev,
                ebitda_margin = margin_disp,
                proj_ebitda   = [round(r * margin_disp, 0) for r in proj_rev],
                sotp_value    = sotp_val,
                sotp_method   = sotp_method,
                multiple_used = mult_used,
            ))

        return segs

    # ── Consolidated P&L projection ───────────────────────────────────────────

    def _project_consolidated(self, segs: List[SegmentProjection],
                               n_years: int = 3) -> Dict[str, List[float]]:
        """
        Project the CONSOLIDATED P&L.

        Revenue: blended weighted growth from segment projections
                 (segment revenues are display-only; actual EBITDA uses historical
                  consolidated margin to avoid the excise gross-up distortion).

        EBITDA:  historical consolidated EBITDA margin × consolidated revenue,
                 with a small annual improvement (+0.5% pa by default).
        """
        cons_cfg = self.tmpl.get('consolidated', {})
        tax_rate = cons_cfg.get('tax_rate', 0.25)
        da_pct   = cons_cfg.get('da_pct_rev', 0.022)
        int_cr   = cons_cfg.get('interest_cr', 80)
        cap_pct  = cons_cfg.get('capex_pct_rev', 0.032)
        nwc_pct  = cons_cfg.get('nwc_pct_rev', 0.04)
        margin_expansion = cons_cfg.get('ebitda_margin_expansion', 0.005)

        # Consolidated revenue = last actual + blended growth from segments
        base_rev     = self._hist_revenue[-1] if self._hist_revenue else 0
        base_margin  = cons_cfg.get('ebitda_margin') or self._hist_ebitda_margin()

        # Derive blended revenue growth from segment projections
        seg_rev_0 = sum(s.base_revenue for s in segs)
        cons_rev = []
        r = base_rev
        for i in range(n_years):
            seg_r_i = sum(s.proj_revenue[i] for s in segs)
            seg_r_prev = (sum(s.proj_revenue[i - 1] for s in segs)
                          if i > 0 else seg_rev_0)
            seg_growth = (seg_r_i / seg_r_prev - 1) if seg_r_prev else 0.09
            r = r * (1 + seg_growth)
            cons_rev.append(round(r, 0))

        # EBITDA — use consolidated margin on consolidated revenue (avoids excise distortion)
        cons_ebitda = [round(cons_rev[i] * (base_margin + margin_expansion * (i + 1)), 0)
                       for i in range(n_years)]
        margins     = [cons_ebitda[i] / cons_rev[i] if cons_rev[i] else 0
                       for i in range(n_years)]
        da          = [round(r * da_pct, 0) for r in cons_rev]
        ebit        = [round(e - d, 0)    for e, d in zip(cons_ebitda, da)]
        interest    = [int_cr] * n_years
        pbt         = [round(e - i, 0)    for e, i in zip(ebit, interest)]
        tax         = [round(p * tax_rate, 0) for p in pbt]
        pat         = [round(p - t, 0)    for p, t in zip(pbt, tax)]
        eps         = [round(p / self.shares, 2) if self.shares else 0 for p in pat]
        capex       = [round(r * cap_pct, 0) for r in cons_rev]
        fcf         = [round(pat[i] + da[i] - capex[i] - cons_rev[i] * nwc_pct, 0)
                       for i in range(n_years)]

        return {
            'rev': cons_rev, 'ebitda': cons_ebitda, 'margin': margins,
            'da':  da, 'ebit': ebit, 'interest': interest,
            'pbt': pbt, 'tax': tax, 'pat': pat, 'eps': eps,
            'capex': capex, 'fcf': fcf,
        }

    # ── Forward DCF ───────────────────────────────────────────────────────────

    def _forward_dcf(self, pl: Dict, extend_years: int = 7) -> float:
        """
        DCF using:
          - Explicit FCFs from 3-year projection
          - Extended FCF for remaining years (terminal growth fade)
          - Terminal value at end of (3 + extend_years)
        """
        dcf_cfg = self.tmpl.get('dcf', {})
        wacc    = dcf_cfg.get('wacc', 0.125)
        tg      = dcf_cfg.get('terminal_growth', 0.045)

        fcf_proj = pl['fcf']                              # 3 years explicit
        last_fcf = fcf_proj[-1]
        last_g   = pl['rev'][-1] / pl['rev'][-2] - 1 if len(pl['rev']) >= 2 else 0.06

        # Extend with fading growth
        all_fcf = list(fcf_proj)
        g = last_g
        for _ in range(extend_years):
            g = g + (tg - g) * 0.3                       # fade toward terminal growth
            last_fcf = last_fcf * (1 + g)
            all_fcf.append(round(last_fcf, 0))

        total_years = len(all_fcf)
        pv_fcfs = sum(f / (1 + wacc) ** (i + 1) for i, f in enumerate(all_fcf))
        tv      = all_fcf[-1] * (1 + tg) / (wacc - tg) if wacc > tg else 0
        pv_tv   = tv / (1 + wacc) ** total_years

        ev      = pv_fcfs + pv_tv
        equity  = ev - self.debt + self.cash
        iv_ps   = equity / self.shares if self.shares else 0
        return round(iv_ps, 0)

    # ── SOTP IV ───────────────────────────────────────────────────────────────

    def _sotp_iv(self, segs: List[SegmentProjection]) -> float:
        total_ev = sum(s.sotp_value for s in segs)
        equity   = total_ev - self.debt + self.cash
        return round(equity / self.shares if self.shares else 0, 0)

    # ── Forward P/E IVs ───────────────────────────────────────────────────────

    def _forward_pe_ivs(self, pl: Dict, years: List[str]) -> Dict[str, float]:
        # Default target P/E from template (use consolidated blended)
        blended_pe = self.tmpl.get('blended_pe',
                        self.tmpl.get('segments', {}).get('Cigarettes', {}).get('pe_multiple', 22.0))
        # Cap blended PE at 30x for diversified conglomerates
        blended_pe = min(blended_pe, 30.0)
        result = {}
        for yr, eps in zip(years, pl['eps']):
            result[yr] = round(eps * blended_pe, 0)
        return result

    # ── Master run ────────────────────────────────────────────────────────────

    def run(self, n_years: int = 3) -> ForwardReport:
        """Run the full forward projection and return a ForwardReport."""
        from datetime import datetime
        fy_base = datetime.now().year
        # ITC's fiscal year ends in March; if we're past March we're in next FY
        import datetime as dt
        now = dt.datetime.now()
        if now.month >= 4:
            fy_base = now.year + 1
        else:
            fy_base = now.year

        years = [f"FY{(fy_base + i) % 100:02d}E" for i in range(n_years)]

        # Step 1: project segment revenues (for growth trend display)
        # We need consolidated P&L first to get forward PAT for SOTP
        # So do a preliminary segment projection for revenue only (no SOTP yet)
        if self.ctype == 'fmcg_tobacco':
            segs_prelim = self._project_segments(n_years, cons_pat=[0])
        else:
            hist_rev  = self._hist_revenue[-1] if self._hist_revenue else 0
            hist_cagr = self._hist_cagr()
            rg = self.tmpl.get('revenue_growth', [hist_cagr] * n_years)
            proj_rev  = []
            r = hist_rev
            for i in range(n_years):
                r = r * (1 + (rg[i] if i < len(rg) else rg[-1]))
                proj_rev.append(round(r, 0))
            segs_prelim = [SegmentProjection(
                name='Total', base_revenue=hist_rev,
                proj_revenue=proj_rev, ebitda_margin=0, proj_ebitda=[0]*n_years,
                sotp_value=0, sotp_method='N/A', multiple_used=0,
            )]

        # Step 2: project consolidated P&L using blended revenue growth
        pl = self._project_consolidated(segs_prelim, n_years)

        # Step 3: re-project segments now WITH consolidated PAT for SOTP
        if self.ctype == 'fmcg_tobacco':
            segs = self._project_segments(n_years, cons_pat=pl['pat'])
        else:
            segs = segs_prelim   # no SOTP for generic

        sotp_iv     = self._sotp_iv(segs) if self.ctype == 'fmcg_tobacco' else 0
        dcf_iv      = self._forward_dcf(pl)
        fwd_pe_ivs  = self._forward_pe_ivs(pl, years)

        notes = [
            "Forward projection uses analyst-consensus growth assumptions.",
            "Segment revenues are approximate; total may differ from consolidated.",
            "SOTP EV is pre-debt; equity value nets off debt and adds cash.",
            f"Forward DCF uses WACC={self.tmpl.get('dcf',{}).get('wacc',0.125)*100:.1f}%, "
            f"Terminal Growth={self.tmpl.get('dcf',{}).get('terminal_growth',0.045)*100:.1f}%",
        ]

        # If guidance has forward EPS, note it
        fwd_eps_g = self.guidance.get('forward_eps_estimates', [])
        if fwd_eps_g:
            notes.append(f"Screener forward EPS estimates found: {fwd_eps_g}")

        return ForwardReport(
            ticker              = self.raw.get('ticker', 'UNKNOWN'),
            years               = years,
            consolidated_rev    = pl['rev'],
            consolidated_ebitda = pl['ebitda'],
            ebitda_margin       = pl['margin'],
            da                  = pl['da'],
            ebit                = pl['ebit'],
            interest            = pl['interest'],
            pbt                 = pl['pbt'],
            tax                 = pl['tax'],
            pat                 = pl['pat'],
            eps                 = pl['eps'],
            capex               = pl['capex'],
            fcf                 = pl['fcf'],
            segments            = segs,
            sotp_ev             = sum(s.sotp_value for s in segs),
            sotp_iv_per_share   = sotp_iv,
            dcf_iv_per_share    = dcf_iv,
            forward_pe_iv       = fwd_pe_ivs,
            shares_cr           = self.shares,
            hist_price          = self.price,
            debt_cr             = self.debt,
            cash_cr             = self.cash,
            notes               = notes,
        )


# ════════════════════════════════════════════════════════════════════════════
# EXCEL OUTPUT
# ════════════════════════════════════════════════════════════════════════════

def _cell_fmt(ws, row: int, col: int,
              value: Any, bold: bool = False,
              bg: str = None, fg: str = None,
              number_fmt: str = None, align: str = 'center',
              border: bool = False):
    """Write a styled cell to worksheet ws."""
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    cell = ws.cell(row=row, column=col, value=value)
    font_kw = {'bold': bold, 'size': 10}
    if fg:
        font_kw['color'] = fg
    cell.font = Font(**font_kw)
    if bg:
        cell.fill = PatternFill('solid', fgColor=bg)
    cell.alignment = Alignment(horizontal=align, vertical='center', wrap_text=True)
    if number_fmt:
        cell.number_format = number_fmt
    if border:
        thin = Side(style='thin', color='FFB0BEC5')
        cell.border = Border(left=thin, right=thin, top=thin, bottom=thin)
    return cell


def add_forward_sheets(wb, report: ForwardReport):
    """
    Add two sheets to an existing openpyxl workbook:
      1. 'Forward Projection' — P&L + FCF table + segment breakdown
      2. 'Forward Valuation'  — SOTP, DCF, and forward P/E summary
    """
    if not _EXCEL:
        raise ImportError("openpyxl is required for Excel output")

    _add_projection_sheet(wb, report)
    _add_valuation_sheet(wb, report)


def _hdr(ws, row, col, text, span=1, bg=C['navy'], fg=C['white'], bold=True, height=22):
    """Write a header cell; merge if span > 1."""
    _cell_fmt(ws, row, col, text, bold=bold, bg=bg, fg=fg, align='center')
    if span > 1:
        ws.merge_cells(start_row=row, start_column=col,
                       end_row=row, end_column=col + span - 1)
    ws.row_dimensions[row].height = height


def _add_projection_sheet(wb, report: ForwardReport):
    # Remove existing sheet if any
    if 'Forward Projection' in wb.sheetnames:
        del wb['Forward Projection']
    ws = wb.create_sheet('Forward Projection')
    ws.sheet_view.showGridLines = False
    ws.column_dimensions['A'].width = 32
    for c in range(2, 2 + len(report.years) + 2):
        ws.column_dimensions[get_column_letter(c)].width = 16

    r = 1
    # ── Title ──────────────────────────────────────────────────────────────
    _hdr(ws, r, 1, f"FORWARD PROJECTION — {report.ticker}",
         span=2 + len(report.years), bg=C['teal'], height=30)
    ws.row_dimensions[r].height = 30
    r += 1

    # Sub-header with years
    _cell_fmt(ws, r, 1, 'Metric (₹ Crores)', bold=True, bg=C['navy'], fg=C['white'])
    for i, yr in enumerate(report.years):
        _cell_fmt(ws, r, 2 + i, yr, bold=True, bg=C['navy'], fg=C['white'])
    _cell_fmt(ws, r, 2 + len(report.years), 'Source / Assumption', bold=True, bg=C['navy'], fg=C['white'])
    r += 1

    # ── P&L section ────────────────────────────────────────────────────────
    rows_pl = [
        ('Revenue (Consolidated)',   report.consolidated_rev,    '#,##0',  'Volume × Price growth per segment'),
        ('EBITDA',                   report.consolidated_ebitda, '#,##0',  'Segment EBITDA margins applied'),
        ('EBITDA Margin (%)',        [m * 100 for m in report.ebitda_margin], '0.0"%"', 'Weighted blended margin'),
        ('Depreciation & Amortisation', report.da,              '#,##0',  f"~{_pct(report.da, report.consolidated_rev)}% of revenue"),
        ('EBIT',                     report.ebit,                '#,##0',  'EBITDA − D&A'),
        ('Finance Cost (Interest)',  report.interest,            '#,##0',  'Near-debt-free; minimal interest'),
        ('PBT',                      report.pbt,                 '#,##0',  'EBIT − Interest'),
        ('Tax',                      report.tax,                 '#,##0',  f"~25% effective rate"),
        ('PAT (Net Profit)',          report.pat,                 '#,##0',  'PBT − Tax'),
        ('EPS (₹)',                  report.eps,                 '0.00',   f"PAT / {report.shares_cr:.0f} Cr shares"),
        ('CapEx (₹ Cr)',             report.capex,               '#,##0',  f"~{_pct(report.capex, report.consolidated_rev)}% of revenue"),
        ('Free Cash Flow',           report.fcf,                 '#,##0',  'PAT + D&A − CapEx − ΔNWC'),
    ]

    bg_cycle = [C['grey_bg'], C['white']]
    for idx, (label, vals, fmt, note) in enumerate(rows_pl):
        bg = bg_cycle[idx % 2]
        is_eps    = 'EPS' in label
        is_margin = 'Margin' in label
        bold_row  = label in ('Revenue (Consolidated)', 'EBITDA', 'PAT (Net Profit)', 'EPS (₹)', 'Free Cash Flow')
        fgc = C['teal'] if bold_row else C['black']
        _cell_fmt(ws, r, 1, label, bold=bold_row, bg=bg, fg=fgc, align='left')
        for i, v in enumerate(vals):
            _cell_fmt(ws, r, 2 + i, v, bold=bold_row, bg=bg, fg=fgc, number_fmt=fmt)
        _cell_fmt(ws, r, 2 + len(report.years), note, bg=bg, fg='FF607D8B', align='left', bold=False)
        ws.row_dimensions[r].height = 18
        r += 1

    r += 1

    # ── Segment breakdown ──────────────────────────────────────────────────
    if report.segments and len(report.segments) > 1:
        _hdr(ws, r, 1, 'SEGMENT REVENUE BREAKDOWN (₹ Crores)',
             span=2 + len(report.years), bg=C['amber'], fg=C['navy'])
        r += 1
        _cell_fmt(ws, r, 1, 'Segment', bold=True, bg=C['navy'], fg=C['white'])
        for i, yr in enumerate(report.years):
            _cell_fmt(ws, r, 2 + i, yr, bold=True, bg=C['navy'], fg=C['white'])
        _cell_fmt(ws, r, 2 + len(report.years), 'EBITDA Margin', bold=True, bg=C['navy'], fg=C['white'])
        r += 1
        for idx, seg in enumerate(report.segments):
            bg = bg_cycle[idx % 2]
            _cell_fmt(ws, r, 1, seg.name, bg=bg, align='left')
            for i, v in enumerate(seg.proj_revenue):
                _cell_fmt(ws, r, 2 + i, v, bg=bg, number_fmt='#,##0')
            _cell_fmt(ws, r, 2 + len(report.years), f"{seg.ebitda_margin*100:.1f}%", bg=bg)
            ws.row_dimensions[r].height = 18
            r += 1

    r += 1

    # ── Notes ──────────────────────────────────────────────────────────────
    _hdr(ws, r, 1, 'ASSUMPTIONS & NOTES', span=2 + len(report.years), bg=C['grey_bg'], fg=C['navy'])
    r += 1
    for note in report.notes:
        _cell_fmt(ws, r, 1, f"• {note}", align='left', bg=C['white'], fg='FF607D8B')
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=1 + len(report.years))
        ws.row_dimensions[r].height = 18
        r += 1


def _add_valuation_sheet(wb, report: ForwardReport):
    if 'Forward Valuation' in wb.sheetnames:
        del wb['Forward Valuation']
    ws = wb.create_sheet('Forward Valuation')
    ws.sheet_view.showGridLines = False
    ws.column_dimensions['A'].width = 36
    ws.column_dimensions['B'].width = 20
    ws.column_dimensions['C'].width = 20
    ws.column_dimensions['D'].width = 30

    r = 1
    _hdr(ws, r, 1, f"FORWARD VALUATION SUMMARY — {report.ticker}",
         span=4, bg=C['teal'], height=30)
    r += 2

    px = report.hist_price

    def _val_row(label, iv, method, bg=C['white']):
        nonlocal r
        up  = (iv - px) / px * 100 if px else 0
        vrd = ('UNDERVALUED' if up > 20 else 'OVERVALUED' if up < -20 else 'FAIRLY PRICED')
        vrd_bg = (C['lt_grn'] if vrd == 'UNDERVALUED' else
                  C['lt_red'] if vrd == 'OVERVALUED' else C['lt_amb'])
        _cell_fmt(ws, r, 1, label,  bold=True, bg=bg, fg=C['navy'], align='left')
        _cell_fmt(ws, r, 2, f"₹{iv:,.0f}", bold=True, bg=bg, fg=C['teal'])
        _cell_fmt(ws, r, 3, f"{up:+.1f}% vs CMP ₹{px:.0f}", bold=False, bg=vrd_bg,
                  fg=(C['green'] if up > 0 else C['red']))
        _cell_fmt(ws, r, 4, method, bg=bg, fg='FF607D8B', align='left')
        ws.row_dimensions[r].height = 22
        r += 1

    # ── Forward P/E IVs ──────────────────────────────────────────────────
    _hdr(ws, r, 1, 'FORWARD P/E VALUATION', span=4, bg=C['navy'])
    r += 1
    for yr, iv in report.forward_pe_iv.items():
        eps_idx = report.years.index(yr) if yr in report.years else 0
        eps_val = report.eps[eps_idx] if eps_idx < len(report.eps) else 0
        _val_row(f"Forward P/E — {yr}", iv,
                 f"EPS ₹{eps_val:.2f} × 30× (blended conglomerate)")
    r += 1

    # ── SOTP ─────────────────────────────────────────────────────────────
    if report.sotp_iv_per_share:
        _hdr(ws, r, 1, 'SUM-OF-THE-PARTS (SOTP)', span=4, bg=C['navy'])
        r += 1
        # Segment table
        _cell_fmt(ws, r, 1, 'Segment',         bold=True, bg=C['grey_bg'], fg=C['navy'])
        _cell_fmt(ws, r, 2, 'EV (₹ Cr)',       bold=True, bg=C['grey_bg'], fg=C['navy'])
        _cell_fmt(ws, r, 3, 'IV/Share (₹)',     bold=True, bg=C['grey_bg'], fg=C['navy'])
        _cell_fmt(ws, r, 4, 'Method',           bold=True, bg=C['grey_bg'], fg=C['navy'])
        r += 1
        bg_cycle = [C['white'], C['lt_blue']]
        for idx, seg in enumerate(report.segments):
            bg = bg_cycle[idx % 2]
            seg_iv_ps = round(seg.sotp_value / report.shares_cr, 0) if report.shares_cr else 0
            _cell_fmt(ws, r, 1, seg.name,                    bg=bg, align='left')
            _cell_fmt(ws, r, 2, f"₹{seg.sotp_value:,.0f}",  bg=bg)
            _cell_fmt(ws, r, 3, f"₹{seg_iv_ps:,.0f}",       bg=bg)
            _cell_fmt(ws, r, 4, seg.sotp_method,             bg=bg, align='left')
            ws.row_dimensions[r].height = 18
            r += 1
        # Net debt adjustment
        adj = round((-report.debt_cr + report.cash_cr) / report.shares_cr, 0)
        _cell_fmt(ws, r, 1, 'Net Cash/(Debt) Adjustment',   bg=C['grey_bg'])
        _cell_fmt(ws, r, 2, f"₹{(-report.debt_cr+report.cash_cr):,.0f}",  bg=C['grey_bg'])
        _cell_fmt(ws, r, 3, f"₹{adj:,.0f}",                bg=C['grey_bg'])
        _cell_fmt(ws, r, 4, 'Cash − Debt ÷ Shares',         bg=C['grey_bg'], align='left')
        r += 1
        _val_row('SOTP Intrinsic Value/Share', report.sotp_iv_per_share,
                 'Sum of segment EV − Net Debt ÷ Shares', bg=C['lt_grn'])
        r += 1

    # ── Forward DCF ───────────────────────────────────────────────────────
    _hdr(ws, r, 1, 'FORWARD DCF VALUATION', span=4, bg=C['navy'])
    r += 1
    dcf_cfg = {}
    _val_row('Forward DCF Intrinsic Value/Share', report.dcf_iv_per_share,
             f"3-year explicit FCF + terminal; WACC see notes", bg=C['lt_blue'])
    r += 1

    # ── Range summary ─────────────────────────────────────────────────────
    _hdr(ws, r, 1, 'VALUATION RANGE SUMMARY', span=4, bg=C['teal'])
    r += 1
    all_ivs = list(report.forward_pe_iv.values()) + [report.dcf_iv_per_share]
    if report.sotp_iv_per_share:
        all_ivs.append(report.sotp_iv_per_share)
    all_ivs = [v for v in all_ivs if v and v > 0]
    if all_ivs:
        iv_low  = min(all_ivs)
        iv_high = max(all_ivs)
        iv_avg  = sum(all_ivs) / len(all_ivs)
        _cell_fmt(ws, r, 1, 'IV Range',   bold=True, bg=C['grey_bg'])
        _cell_fmt(ws, r, 2, f"₹{iv_low:,.0f} – ₹{iv_high:,.0f}", bold=True, bg=C['grey_bg'], fg=C['teal'])
        up_avg = (iv_avg - px) / px * 100 if px else 0
        vrd = ('UNDERVALUED' if up_avg > 20 else 'OVERVALUED' if up_avg < -20 else 'FAIRLY PRICED')
        vrd_bg = (C['lt_grn'] if vrd == 'UNDERVALUED' else
                  C['lt_red'] if vrd == 'OVERVALUED' else C['lt_amb'])
        _cell_fmt(ws, r, 3, f"Avg ₹{iv_avg:,.0f} ({up_avg:+.1f}%)", bold=True, bg=vrd_bg,
                  fg=(C['green'] if up_avg > 0 else C['red']))
        _cell_fmt(ws, r, 4, vrd, bold=True, bg=vrd_bg,
                  fg=(C['green'] if vrd == 'UNDERVALUED' else
                      C['red'] if vrd == 'OVERVALUED' else C['amber']))
        ws.row_dimensions[r].height = 22
        r += 1

    r += 1
    _hdr(ws, r, 1, 'NOTES', span=4, bg=C['grey_bg'], fg=C['navy'])
    r += 1
    for note in report.notes:
        _cell_fmt(ws, r, 1, f"• {note}", align='left', bg=C['white'], fg='FF607D8B')
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=4)
        ws.row_dimensions[r].height = 18
        r += 1


# ── Utility ───────────────────────────────────────────────────────────────────

def _pct(numerator_list: List[float], denominator_list: List[float]) -> str:
    """Average ratio across years as a formatted % string."""
    ratios = [n / d * 100 for n, d in zip(numerator_list, denominator_list)
              if d and d != 0]
    if not ratios:
        return '~0'
    return f"{statistics.mean(ratios):.1f}"


# ════════════════════════════════════════════════════════════════════════════
# INTEGRATION HOOK  (called by equity_analyst.py's generate_excel)
# ════════════════════════════════════════════════════════════════════════════

def run_and_attach(raw_data: Dict, wb,
                   company_type: str = 'fmcg_tobacco',
                   overrides: Dict = None) -> ForwardReport:
    """
    Convenience function — run the forward model and attach sheets to wb.
    Returns the ForwardReport for further inspection.
    """
    guidance = fetch_guidance(raw_data.get('ticker', ''), company_type)
    model    = ForwardValuationModel(raw_data, company_type=company_type,
                                     overrides=overrides, guidance=guidance)
    report   = model.run()
    add_forward_sheets(wb, report)
    return report


# ════════════════════════════════════════════════════════════════════════════
# STANDALONE CLI
# ════════════════════════════════════════════════════════════════════════════

if __name__ == '__main__':
    import argparse, sys

    # Allow running standalone: python forward_model.py ITC
    sys.path.insert(0, '.')
    try:
        from equity_analyst import ScreenerFetcher
    except ImportError:
        print("Run from the equity_analyst directory (equity_analyst.py must be present)")
        sys.exit(1)

    try:
        import openpyxl as xl
    except ImportError:
        print("pip install openpyxl")
        sys.exit(1)

    parser = argparse.ArgumentParser(description='Forward Valuation Model')
    parser.add_argument('ticker', help='Screener.in ticker, e.g. ITC')
    parser.add_argument('--type', default='fmcg_tobacco',
                        choices=list(SECTOR_TEMPLATES.keys()),
                        help='Company type template')
    parser.add_argument('--output', default=None)
    args = parser.parse_args()

    out = args.output or f"{args.ticker}_forward_{__import__('datetime').date.today()}.xlsx"

    print(f"\n📡 Fetching data for {args.ticker}...")
    raw = ScreenerFetcher(args.ticker).fetch()

    print(f"🔮 Running forward model ({args.type})...")
    guidance = fetch_guidance(args.ticker, args.type)
    model    = ForwardValuationModel(raw, company_type=args.type, guidance=guidance)
    report   = model.run()

    # Print text summary
    print(f"\n{'='*60}")
    print(f"  FORWARD VALUATION — {args.ticker.upper()}")
    print(f"{'='*60}")
    print(f"  Years:         {', '.join(report.years)}")
    print(f"  Revenue:       {' | '.join(f'₹{v:,.0f} Cr' for v in report.consolidated_rev)}")
    print(f"  PAT:           {' | '.join(f'₹{v:,.0f} Cr' for v in report.pat)}")
    print(f"  EPS:           {' | '.join(f'₹{v:.2f}' for v in report.eps)}")
    print(f"  FCF:           {' | '.join(f'₹{v:,.0f} Cr' for v in report.fcf)}")
    print(f"\n  SOTP IV/Share: ₹{report.sotp_iv_per_share:,.0f}" if report.sotp_iv_per_share else "")
    print(f"  DCF IV/Share:  ₹{report.dcf_iv_per_share:,.0f}")
    for yr, iv in report.forward_pe_iv.items():
        print(f"  P/E IV {yr}:    ₹{iv:,.0f}")
    print(f"\n  CMP:           ₹{report.hist_price:,.0f}")
    print(f"{'='*60}")

    # Write Excel
    wb = xl.Workbook()
    wb.remove(wb.active)
    add_forward_sheets(wb, report)
    wb.save(out)
    print(f"\n✅ Saved: {out}")
