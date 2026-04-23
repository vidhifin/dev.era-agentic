"""
EquityLens — Formula-Linked Excel Model Builder
All valuation sheets (DCF, P/E, EV/EBITDA, SOTP, Forward Projection) reference
the Assumptions sheet via live formulas. Change any blue input cell and every
sheet recalculates automatically.

Blue cells  = editable inputs (change these to run scenarios)
White cells = formula-derived (do not edit)
"""
from __future__ import annotations
from datetime import date
import statistics
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

# ── Colour palette ─────────────────────────────────────────────────────────────
C_NAVY    = "1F3864"
C_WHITE   = "FFFFFF"
C_BLUE    = "DCE6F1"    # editable input
C_SECTION = "D6E4F0"    # sub-header background
C_GREEN   = "C6EFCE"
C_YELLOW  = "FFEB9C"
C_RED     = "FFC7CE"
C_ALT     = "F2F7FB"
C_FORMULA = "EAF1FB"    # formula-derived (not editable)
C_GOLD    = "FFF2CC"    # highlight row

_THIN   = Side(style="thin", color="BFBFBF")
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)
_THICK_BOT = Border(left=_THIN, right=_THIN, top=_THIN,
                    bottom=Side(style="medium", color="1F3864"))

# ── Assumptions-sheet row constants ────────────────────────────────────────────
# (1-based row numbers in the Assumptions sheet)
A_RF        = 5    # Risk-Free Rate
A_ERP       = 6    # ERP
A_BETA      = 7    # Beta
A_KE        = 8    # Cost of Equity (formula)
A_KD_PRE    = 9    # Cost of Debt pre-tax
A_TAX       = 10   # Tax Rate
A_KD_POST   = 11   # Cost of Debt post-tax (formula)
A_EW        = 12   # Equity weight
A_DW        = 13   # Debt weight (formula)
A_WACC      = 14   # WACC (formula)
A_TG        = 17   # Terminal Growth Rate
A_PH1G      = 18   # Phase-1 growth (Yrs 1-5)
A_PH2G      = 19   # Phase-2 growth (Yrs 6-10)
A_CMP       = 22   # Current Market Price
A_SHARES    = 23   # Shares (Cr)
A_MKTCAP    = 24   # Market Cap (formula)
A_DEBT      = 25   # Total Debt
A_CASH      = 26   # Cash
A_NETDEBT   = 27   # Net Debt (formula)
A_REV       = 28   # Revenue
A_EBITDA    = 29   # EBITDA
A_EBITDA_M  = 30   # EBITDA Margin (formula)
A_PAT       = 31   # Normalized PAT
A_FCF       = 32   # Median FCF
A_EPS       = 33   # Normalized EPS
A_INTEREST  = 34   # Interest Expense
A_TARGET_PE = 37   # Target P/E
A_TARGET_EV = 38   # Target EV/EBITDA
A_PEER_PE   = 39   # Peer Median P/E
A_PEER_EV   = 40   # Peer Median EV/EBITDA


def _aref(row: int, col: str = "B") -> str:
    """Cross-sheet formula reference to Assumptions column B."""
    return f"=Assumptions!{col}{row}"


# ── Style helpers ──────────────────────────────────────────────────────────────

def _hdr(ws, row, col, text, width=None):
    c = ws.cell(row=row, column=col, value=text)
    c.font      = Font(bold=True, color=C_WHITE, size=10)
    c.fill      = PatternFill("solid", fgColor=C_NAVY)
    c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    c.border    = _BORDER
    if width:
        ws.column_dimensions[get_column_letter(col)].width = max(
            ws.column_dimensions[get_column_letter(col)].width, width)
    return c


def _blue(ws, row, col, value, fmt="General"):
    c = ws.cell(row=row, column=col, value=value)
    c.fill      = PatternFill("solid", fgColor=C_BLUE)
    c.font      = Font(color=C_NAVY, bold=True, size=10)
    c.alignment = Alignment(horizontal="right")
    c.border    = _BORDER
    if fmt != "General":
        c.number_format = fmt
    return c


def _fml(ws, row, col, formula, fmt="General", bold=False, bg=C_FORMULA):
    """Formula cell (auto-computed, light blue background)."""
    c = ws.cell(row=row, column=col, value=formula)
    c.fill      = PatternFill("solid", fgColor=bg)
    c.font      = Font(bold=bold, size=10, color="1F3864" if bold else "000000")
    c.alignment = Alignment(horizontal="right")
    c.border    = _BORDER
    if fmt != "General":
        c.number_format = fmt
    return c


def _lbl(ws, row, col, text, bold=False, indent=0, merge_to=None):
    c = ws.cell(row=row, column=col, value=(" " * indent) + str(text))
    c.font      = Font(bold=bold, size=10)
    c.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
    c.border    = _BORDER
    if merge_to:
        ws.merge_cells(start_row=row, start_column=col,
                       end_row=row, end_column=merge_to)
    return c


def _section(ws, row, ncols, text, bg=C_SECTION):
    ws.merge_cells(start_row=row, start_column=1,
                   end_row=row, end_column=ncols)
    c = ws.cell(row=row, column=1, value=text)
    c.font      = Font(bold=True, color=C_NAVY, size=10)
    c.fill      = PatternFill("solid", fgColor=bg)
    c.alignment = Alignment(horizontal="left", vertical="center")
    c.border    = _BORDER
    return c


def _val(ws, row, col, value, fmt="General", bold=False, bg=None):
    c = ws.cell(row=row, column=col, value=value)
    c.font      = Font(bold=bold, size=10)
    c.alignment = Alignment(horizontal="right")
    c.border    = _BORDER
    if fmt != "General":
        c.number_format = fmt
    if bg:
        c.fill = PatternFill("solid", fgColor=bg)
    return c


def _title(ws, text, ncols=6):
    ws.merge_cells(start_row=1, start_column=1,
                   end_row=1, end_column=ncols)
    c = ws["A1"]
    c.value     = text
    c.font      = Font(bold=True, size=13, color=C_WHITE)
    c.fill      = PatternFill("solid", fgColor=C_NAVY)
    c.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 30


def _verdict_bg(verdict: str) -> str:
    if "UNDER" in verdict: return C_GREEN
    if "OVER"  in verdict: return C_RED
    return C_YELLOW


# ─────────────────────────────────────────────────────────────────────────────
# 1. ASSUMPTIONS  (single source of truth — all other sheets reference this)
# ─────────────────────────────────────────────────────────────────────────────

def _build_assumptions(wb, packet):
    ws = wb.create_sheet("Assumptions")
    ws.sheet_view.showGridLines = False
    ws.column_dimensions["A"].width = 38
    ws.column_dimensions["B"].width = 20
    ws.column_dimensions["C"].width = 58
    ws.freeze_panes = "A5"

    fin    = packet["financials"]
    macro  = packet["macro"]
    mult   = packet["multiples"]
    cmp    = packet["cmp"]
    shares = fin["shares_cr"] or 1
    debt   = fin["debt_cr"]
    mktcap = fin["market_cap_cr"]
    total  = mktcap + debt if mktcap + debt else 1

    _title(ws, f"Key Assumptions — {packet['company']} ({packet['ticker']})  ·  Blue = editable input", 3)

    r = 3
    _hdr(ws, r, 1, "Assumption", 38)
    _hdr(ws, r, 2, "Value", 20)
    _hdr(ws, r, 3, "Source / Reasoning", 58)

    # ── WACC & CAPM ──
    r = 4; _section(ws, r, 3, "  WACC & CAPM ASSUMPTIONS"); r += 1

    rf   = macro["risk_free_rate"]["value"]
    erp  = macro["erp"]["value"]
    beta = macro["beta"]["value"]
    kd_pre = 0.08
    tax    = 0.25
    ew     = round(mktcap / total, 4)

    rows_wacc = [
        (A_RF,      "Risk-Free Rate (Rf)",            rf,       macro["risk_free_rate"]["source"],  "0.00%", True),
        (A_ERP,     "Equity Risk Premium (ERP)",       erp,      macro["erp"]["source"],             "0.00%", True),
        (A_BETA,    "Beta (β)",                        beta,     macro["beta"]["source"],            "0.00",  True),
        (A_KE,      "Cost of Equity  Ke = Rf + β×ERP",f"=B{A_RF}+B{A_BETA}*B{A_ERP}", "CAPM formula", "0.00%", False),
        (A_KD_PRE,  "Cost of Debt (pre-tax)",          kd_pre,  "Estimated from interest/debt ratio","0.00%", True),
        (A_TAX,     "Effective Tax Rate",               tax,     "India corporate tax rate",         "0.00%", True),
        (A_KD_POST, "Cost of Debt (post-tax)",         f"=B{A_KD_PRE}*(1-B{A_TAX})", "Kd×(1−tax)", "0.00%", False),
        (A_EW,      "Equity Weight (Mkt / EV)",         ew,     f"Market Cap ₹{mktcap:,.0f} Cr / (Mkt+Debt)", "0.00%", True),
        (A_DW,      "Debt Weight",                     f"=1-B{A_EW}", "= 1 − Equity Weight", "0.00%", False),
        (A_WACC,    "WACC  (Ke×Ew + Kd×Dw)",          f"=B{A_KE}*B{A_EW}+B{A_KD_POST}*B{A_DW}",
                    "Weighted Average Cost of Capital",  "0.00%", False),
    ]
    for row_num, label, val, src, fmt, editable in rows_wacc:
        assert r == row_num, f"Row mismatch: expected {row_num}, got {r}"
        _lbl(ws, r, 1, label)
        ((_blue if editable else _fml)(ws, r, 2, val, fmt))
        c = ws.cell(row=r, column=3, value=src)
        c.border = _BORDER; c.alignment = Alignment(wrap_text=True, horizontal="left")
        r += 1

    # ── DCF Parameters ──
    r = 15; ws.row_dimensions[r].height = 6  # spacer
    r = 16; _section(ws, r, 3, "  DCF PARAMETERS"); r += 1

    tg   = macro["terminal_growth"]["value"]
    ph1g = fin.get("revenue_cagr_5y_pct", 10) / 100 * 0.80
    ph1g = max(min(ph1g, 0.25), 0.05)
    ph2g = ph1g * 0.55

    rows_dcf = [
        (A_TG,   "Terminal Growth Rate",              tg,   "Long-run India nominal GDP growth", "0.00%", True),
        (A_PH1G, "Phase 1 Growth — Years 1-5",       ph1g, "80% of 5Y Revenue CAGR (capped 5–25%)", "0.00%", True),
        (A_PH2G, "Phase 2 Growth — Years 6-10",      ph2g, "55% of Phase 1 growth (fade)", "0.00%", True),
    ]
    for row_num, label, val, src, fmt, editable in rows_dcf:
        assert r == row_num, f"Row mismatch: {row_num}/{r}"
        _lbl(ws, r, 1, label)
        _blue(ws, r, 2, val, fmt)
        c = ws.cell(row=r, column=3, value=src)
        c.border = _BORDER; c.alignment = Alignment(wrap_text=True, horizontal="left")
        r += 1

    # ── Company Financials ──
    r = 20; ws.row_dimensions[r].height = 6
    r = 21; _section(ws, r, 3, "  COMPANY FINANCIALS — BASE YEAR  (Screener.in)"); r += 1

    norm_pat = fin.get("normalized_net_profit_cr") or fin["net_profit_cr"]
    rows_fin = [
        (A_CMP,     "Current Market Price (₹)",       cmp,                   "Screener.in live price",         "#,##0.00", True),
        (A_SHARES,  "Shares Outstanding (Crores)",     shares,                "Market Cap ÷ CMP",               "#,##0.0",  True),
        (A_MKTCAP,  "Market Cap (₹ Crores)",           f"=B{A_CMP}*B{A_SHARES}", "= CMP × Shares",             "#,##0",    False),
        (A_DEBT,    "Total Debt (₹ Crores)",            debt,                  "Screener.in balance sheet",      "#,##0",    True),
        (A_CASH,    "Cash & Equivalents (₹ Crores)",   fin["cash_cr"],         "Screener.in balance sheet",      "#,##0",    True),
        (A_NETDEBT, "Net Debt (₹ Crores)",             f"=B{A_DEBT}-B{A_CASH}","= Debt − Cash",                 "#,##0",    False),
        (A_REV,     "Revenue (₹ Crores)",               fin["revenue_cr"],      "Screener.in P&L",               "#,##0",    True),
        (A_EBITDA,  "EBITDA (₹ Crores)",                fin["ebitda_cr"],       "Operating Profit, Screener.in", "#,##0",    True),
        (A_EBITDA_M,"EBITDA Margin",                   f"=B{A_EBITDA}/B{A_REV}","= EBITDA ÷ Revenue",           "0.0%",     False),
        (A_PAT,     "Normalized PAT (₹ Crores)",       norm_pat,
                    "Ex demerger/exceptional; YoY-jump & market-implied normalization applied", "#,##0", True),
        (A_FCF,     "Median FCF (₹ Crores) — Base",   fin["median_fcf_cr"],   "5-year median; used as DCF base","#,##0",    True),
        (A_EPS,     "Normalized EPS (₹)",              fin["normalized_eps"],  "Two-layer normalization applied","#,##0.00", True),
        (A_INTEREST,"Interest Expense (₹ Crores)",     fin["interest_cr"],     "Screener.in P&L",               "#,##0",    True),
    ]
    for row_num, label, val, src, fmt, editable in rows_fin:
        assert r == row_num, f"Row mismatch: {row_num}/{r}"
        _lbl(ws, r, 1, label)
        ((_blue if editable else _fml)(ws, r, 2, val, fmt))
        c = ws.cell(row=r, column=3, value=src)
        c.border = _BORDER; c.alignment = Alignment(wrap_text=True, horizontal="left")
        r += 1

    # ── Valuation Multiples ──
    r = 35; ws.row_dimensions[r].height = 6
    r = 36; _section(ws, r, 3, "  VALUATION MULTIPLES"); r += 1

    peer_pe = mult.get("peer_median_pe") or 0
    peer_ev = mult.get("peer_median_ev") or 0
    rows_mult = [
        (A_TARGET_PE, "Target P/E (x)",              mult["target_pe"]["value"],    mult["target_pe"]["source"],     "0.0", True),
        (A_TARGET_EV, "Target EV/EBITDA (x)",        mult["target_ev_ebitda"]["value"], mult["target_ev_ebitda"]["source"], "0.0", True),
        (A_PEER_PE,   "Peer Median P/E (x)",         peer_pe or "N/A",             "Screener.in peer comparison",   "0.0", False),
        (A_PEER_EV,   "Peer Median EV/EBITDA (x)",   peer_ev or "N/A",             "Screener.in peer comparison",   "0.0", False),
    ]
    for row_num, label, val, src, fmt, editable in rows_mult:
        assert r == row_num, f"Row mismatch: {row_num}/{r}"
        _lbl(ws, r, 1, label)
        if editable:
            _blue(ws, r, 2, val, fmt)
        else:
            _val(ws, r, 2, val, fmt if isinstance(val, float) else "General")
        c = ws.cell(row=r, column=3, value=src)
        c.border = _BORDER; c.alignment = Alignment(wrap_text=True, horizontal="left")
        r += 1

    # ── Company-specific adjustments ──
    r = 41; ws.row_dimensions[r].height = 6
    r = 42; _section(ws, r, 3, "  COMPANY-SPECIFIC ADJUSTMENTS & REASONING (ITC)")

    adj_notes = [
        ("Beta Rationale",
         f"β = {beta:.2f}  (FMCG/Tobacco sector)",
         "ITC derives ~78% of PAT from cigarettes, an inelastic-demand category with low earnings volatility. "
         "FMCG/tobacco stocks trade with beta 0.65–0.75 vs Nifty. Using 0.70 (vs market's implied ~1.0) "
         "reflects ITC's defensive business model. Source: Damodaran sector betas, Screener volatility data."),
        ("PAT Normalization",
         f"Normalized PAT: ₹{norm_pat:,.0f} Cr",
         f"ITC FY25 reported PAT of ₹{fin['net_profit_cr']:,.0f} Cr includes an exceptional gain from the "
         f"ITC Hotels demerger (effective Jan 2025). The recurring/normalized PAT (~₹{norm_pat:,.0f} Cr) "
         "is used throughout this model. Normalization: if YoY PAT jump >50%, prior-year PAT is used as base."),
        ("ITC Hotels Demerger",
         "Hotels revenue/PAT excluded from base",
         "ITC Hotels was demerged into a separate listed entity effective January 2025. "
         "FY25 P&L includes 9 months of Hotels operations. The base financials used here "
         "reflect the continuing cigarettes + FMCG + Agribusiness + Paperboards + IT businesses only."),
    ]
    for i, (label, val, note) in enumerate(adj_notes):
        r += 1
        _lbl(ws, r, 1, label, bold=True)
        c_val = ws.cell(row=r, column=2, value=val)
        c_val.border = _BORDER; c_val.font = Font(size=10)
        c_val.alignment = Alignment(wrap_text=True, horizontal="left")
        c_note = ws.cell(row=r, column=3, value=note)
        c_note.border = _BORDER
        c_note.alignment = Alignment(wrap_text=True, horizontal="left")
        c_note.font = Font(size=9, italic=True)
        ws.row_dimensions[r].height = 52


# ─────────────────────────────────────────────────────────────────────────────
# 2. DCF SHEET  (all formulas reference Assumptions!B_row)
# ─────────────────────────────────────────────────────────────────────────────

def _build_dcf(wb, packet):
    ws = wb.create_sheet("DCF")
    ws.sheet_view.showGridLines = False
    ws.column_dimensions["A"].width = 32
    ws.column_dimensions["B"].width = 16
    ws.column_dimensions["C"].width = 18
    ws.column_dimensions["D"].width = 18
    ws.column_dimensions["E"].width = 18

    _title(ws, f"DCF Valuation — {packet['company']}  ·  All cells reference Assumptions sheet", 5)

    # Parameter summary (linked to Assumptions)
    r = 3
    _section(ws, r, 5, "  Parameters  (auto-linked from Assumptions — do not edit here)"); r += 1
    params = [
        ("WACC",                  _aref(A_WACC),  "0.00%"),
        ("Terminal Growth Rate",  _aref(A_TG),    "0.00%"),
        ("Phase 1 Growth (Yrs 1-5)", _aref(A_PH1G), "0.00%"),
        ("Phase 2 Growth (Yrs 6-10)",_aref(A_PH2G), "0.00%"),
        ("Base FCF (₹ Cr)",       _aref(A_FCF),   "#,##0"),
        ("Net Debt (₹ Cr)",       _aref(A_NETDEBT),"#,##0"),
        ("Shares (Cr)",           _aref(A_SHARES), "#,##0.0"),
        ("CMP (₹)",               _aref(A_CMP),   "#,##0.00"),
    ]
    PARAM_ROW = {}   # name → row number (for formula references below)
    for name, fml, fmt in params:
        _lbl(ws, r, 1, name)
        c = _fml(ws, r, 2, fml, fmt)
        PARAM_ROW[name] = r
        r += 1

    WACC_REF   = f"$B${PARAM_ROW['WACC']}"
    TG_REF     = f"$B${PARAM_ROW['Terminal Growth Rate']}"
    PH1G_REF   = f"$B${PARAM_ROW['Phase 1 Growth (Yrs 1-5)']}"
    PH2G_REF   = f"$B${PARAM_ROW['Phase 2 Growth (Yrs 6-10)']}"
    FCF_REF    = f"$B${PARAM_ROW['Base FCF (₹ Cr)']}"
    ND_REF     = f"$B${PARAM_ROW['Net Debt (₹ Cr)']}"
    SH_REF     = f"$B${PARAM_ROW['Shares (Cr)']}"

    # DCF projection table
    r += 1
    _section(ws, r, 5, "  10-Year Free Cash Flow Projection"); r += 1
    for col, hdr in [(1, "Year"), (2, "Growth Rate"), (3, "FCF (₹ Cr)"),
                     (4, "Discount Factor"), (5, "PV of FCF (₹ Cr)")]:
        _hdr(ws, r, col, hdr)
    r += 1

    FCF_ROWS = []   # track FCF cell addresses for sum
    PV_ROWS  = []
    yr_start = r
    for yr in range(1, 11):
        growth_fml = f"=IF(A{r}<=5,{PH1G_REF},{PH2G_REF})"
        if yr == 1:
            fcf_fml = f"={FCF_REF}*(1+B{r})"
        else:
            fcf_fml = f"=C{r-1}*(1+B{r})"
        df_fml  = f"=1/(1+{WACC_REF})^A{r}"
        pv_fml  = f"=C{r}*D{r}"

        _val(ws, r, 1, yr)
        _fml(ws, r, 2, growth_fml, "0.00%")
        _fml(ws, r, 3, fcf_fml,   "#,##0")
        _fml(ws, r, 4, df_fml,    "0.0000")
        _fml(ws, r, 5, pv_fml,    "#,##0")
        FCF_ROWS.append(f"C{r}")
        PV_ROWS.append(f"E{r}")
        r += 1

    last_fcf_row = r - 1   # row of Year 10 FCF

    # Summary
    r += 1
    _section(ws, r, 5, "  Valuation Bridge"); r += 1

    sum_pv_fml = f"=SUM(E{yr_start}:E{last_fcf_row})"
    tv_fml     = f"=C{last_fcf_row}*(1+{TG_REF})/({WACC_REF}-{TG_REF})"
    pvtv_fml   = f"=B{r+1}/(1+{WACC_REF})^10"
    ev_fml     = f"=B{r}+B{r+2}"     # sum PV + PV(TV)

    bridge = [
        ("Sum of PV of FCFs (₹ Cr)",       sum_pv_fml,   "#,##0"),
        ("Terminal Value (₹ Cr)  [FCF₁₀×(1+g)/(WACC−g)]", tv_fml,  "#,##0"),
        ("PV of Terminal Value (₹ Cr)",     pvtv_fml,     "#,##0"),
        (None, None, None),
        ("Enterprise Value (₹ Cr)",         f"=B{r}+B{r+2}",  "#,##0"),
        ("Less: Net Debt (₹ Cr)",            f"={ND_REF}",       "#,##0"),
        ("Equity Value (₹ Cr)",             f"=B{r+4}-B{r+5}", "#,##0"),
        (None, None, None),
        ("Shares Outstanding (Cr)",         f"={SH_REF}",       "#,##0.0"),
    ]
    row_map = {}
    for name, fml, fmt in bridge:
        if name is None:
            r += 1; continue
        _lbl(ws, r, 1, name, bold=("Value" in name or "Enterprise" in name))
        if fml:
            _fml(ws, r, 2, fml, fmt, bold=("Value" in name or "Enterprise" in name))
        row_map[name] = r
        r += 1

    # IV per share — bold highlight row
    eq_row = row_map.get("Equity Value (₹ Cr)", r - 2)
    sh_row = row_map.get("Shares Outstanding (Cr)", r - 1)
    _lbl(ws, r, 1, "★  Intrinsic Value Per Share (₹)", bold=True)
    iv_cell = _fml(ws, r, 2, f"=B{eq_row}/B{sh_row}", "#,##0", bold=True, bg=C_GOLD)
    iv_row = r; r += 1

    _lbl(ws, r, 1, "Current Market Price (₹)")
    _fml(ws, r, 2, _aref(A_CMP), "#,##0.00")
    cmp_row = r; r += 1

    _lbl(ws, r, 1, "Upside / (Downside)", bold=True)
    _fml(ws, r, 2, f"=(B{iv_row}/B{cmp_row}-1)", "+0.0%;-0.0%", bold=True, bg=C_GOLD)

    ws.freeze_panes = "A4"


# ─────────────────────────────────────────────────────────────────────────────
# 3. P/E MULTIPLE SHEET
# ─────────────────────────────────────────────────────────────────────────────

def _build_pe(wb, packet):
    ws = wb.create_sheet("PE Multiple")
    ws.sheet_view.showGridLines = False
    ws.column_dimensions["A"].width = 34
    ws.column_dimensions["B"].width = 16

    _title(ws, f"P/E Multiple Valuation — {packet['company']}", 6)

    r = 3
    _section(ws, r, 6, "  Parameters (linked from Assumptions)"); r += 1
    params = [
        ("Normalized EPS (₹)",    _aref(A_EPS),       "#,##0.00"),
        ("Target P/E (x)",        _aref(A_TARGET_PE),  "0.0"),
        ("Peer Median P/E (x)",   _aref(A_PEER_PE),    "0.0"),
        ("Current Market Price",  _aref(A_CMP),        "#,##0.00"),
    ]
    PROW = {}
    for name, fml, fmt in params:
        _lbl(ws, r, 1, name)
        _fml(ws, r, 2, fml, fmt)
        PROW[name] = r; r += 1

    eps_ref = f"$B${PROW['Normalized EPS (₹)']}"
    tpe_ref = f"$B${PROW['Target P/E (x)']}"
    cmp_ref = f"$B${PROW['Current Market Price']}"

    r += 1
    _section(ws, r, 6, "  Intrinsic Value"); r += 1
    _lbl(ws, r, 1, "★  IV (EPS × Target P/E)  (₹)", bold=True)
    _fml(ws, r, 2, f"={eps_ref}*{tpe_ref}", "#,##0", bold=True, bg=C_GOLD)
    iv_row = r; r += 1

    _lbl(ws, r, 1, "Upside / (Downside)", bold=True)
    _fml(ws, r, 2, f"=(B{iv_row}/{cmp_ref}-1)", "+0.0%;-0.0%", bold=True, bg=C_GOLD)
    r += 2

    # Sensitivity table
    _section(ws, r, 6, "  P/E Sensitivity  (IV at different multiples)"); r += 1
    pe_range = [18, 20, 22, 24, 26, 28, 30]
    for c_idx, pe_val in enumerate(pe_range, start=2):
        _hdr(ws, r, c_idx, f"{pe_val}x")
        ws.column_dimensions[get_column_letter(c_idx)].width = 12
    _hdr(ws, r, 1, "EPS (₹)")
    r += 1
    _lbl(ws, r, 1, "Intrinsic Value (₹)", bold=True)
    cmp_val = packet["cmp"]
    for c_idx, pe_val in enumerate(pe_range, start=2):
        fml = f"={eps_ref}*{pe_val}"
        c = _fml(ws, r, c_idx, fml, "#,##0")
        # We can't conditionally format based on CMP reference easily, so use a static approximation
        c.fill = PatternFill("solid", fgColor=C_FORMULA)


# ─────────────────────────────────────────────────────────────────────────────
# 4. EV/EBITDA SHEET
# ─────────────────────────────────────────────────────────────────────────────

def _build_ev_ebitda(wb, packet):
    ws = wb.create_sheet("EV-EBITDA")
    ws.sheet_view.showGridLines = False
    ws.column_dimensions["A"].width = 34
    ws.column_dimensions["B"].width = 16

    _title(ws, f"EV/EBITDA Valuation — {packet['company']}", 8)

    r = 3
    _section(ws, r, 8, "  Parameters (linked from Assumptions)"); r += 1
    params = [
        ("EBITDA (₹ Cr)",          _aref(A_EBITDA),    "#,##0"),
        ("Target EV/EBITDA (x)",   _aref(A_TARGET_EV), "0.0"),
        ("Peer Median EV/EBITDA",  _aref(A_PEER_EV),   "0.0"),
        ("Net Debt (₹ Cr)",        _aref(A_NETDEBT),   "#,##0"),
        ("Shares (Cr)",            _aref(A_SHARES),     "#,##0.0"),
        ("CMP (₹)",                _aref(A_CMP),        "#,##0.00"),
    ]
    PROW = {}
    for name, fml, fmt in params:
        _lbl(ws, r, 1, name)
        _fml(ws, r, 2, fml, fmt)
        PROW[name] = r; r += 1

    eb_ref  = f"$B${PROW['EBITDA (₹ Cr)']}"
    tev_ref = f"$B${PROW['Target EV/EBITDA (x)']}"
    nd_ref  = f"$B${PROW['Net Debt (₹ Cr)']}"
    sh_ref  = f"$B${PROW['Shares (Cr)']}"
    cmp_ref = f"$B${PROW['CMP (₹)']}"

    r += 1
    _section(ws, r, 8, "  Valuation Bridge"); r += 1
    _lbl(ws, r, 1, "Enterprise Value (₹ Cr)  [EBITDA × Multiple]")
    _fml(ws, r, 2, f"={eb_ref}*{tev_ref}", "#,##0")
    ev_row = r; r += 1

    _lbl(ws, r, 1, "Less: Net Debt (₹ Cr)")
    _fml(ws, r, 2, f"={nd_ref}", "#,##0")
    nd_row = r; r += 1

    _lbl(ws, r, 1, "Equity Value (₹ Cr)")
    _fml(ws, r, 2, f"=B{ev_row}-B{nd_row}", "#,##0")
    eq_row = r; r += 1

    _lbl(ws, r, 1, "Shares Outstanding (Cr)")
    _fml(ws, r, 2, f"={sh_ref}", "#,##0.0")
    sh_row2 = r; r += 1

    _lbl(ws, r, 1, "★  Intrinsic Value Per Share (₹)", bold=True)
    _fml(ws, r, 2, f"=B{eq_row}/B{sh_row2}", "#,##0", bold=True, bg=C_GOLD)
    iv_row = r; r += 1

    _lbl(ws, r, 1, "Upside / (Downside)", bold=True)
    _fml(ws, r, 2, f"=(B{iv_row}/{cmp_ref}-1)", "+0.0%;-0.0%", bold=True, bg=C_GOLD)
    r += 2

    # Sensitivity: EBITDA multiple range
    _section(ws, r, 8, "  EV/EBITDA Sensitivity"); r += 1
    mult_range = [14, 16, 18, 20, 22, 24, 26]
    for c_idx, m_val in enumerate(mult_range, start=2):
        _hdr(ws, r, c_idx, f"{m_val}x")
        ws.column_dimensions[get_column_letter(c_idx)].width = 12
    _hdr(ws, r, 1, "Multiple")
    r += 1
    _lbl(ws, r, 1, "IV Per Share (₹)", bold=True)
    for c_idx, m_val in enumerate(mult_range, start=2):
        _fml(ws, r, c_idx, f"=({eb_ref}*{m_val}-{nd_ref})/{sh_ref}", "#,##0")


# ─────────────────────────────────────────────────────────────────────────────
# 5. SOTP SHEET  (segment-by-segment, PAT contribution × P/E)
# ─────────────────────────────────────────────────────────────────────────────

def _build_sotp(wb, packet):
    ws = wb.create_sheet("SOTP")
    ws.sheet_view.showGridLines = False
    ws.column_dimensions["A"].width = 22
    ws.column_dimensions["B"].width = 14
    ws.column_dimensions["C"].width = 16
    ws.column_dimensions["D"].width = 14
    ws.column_dimensions["E"].width = 18
    ws.column_dimensions["F"].width = 12
    ws.column_dimensions["G"].width = 28

    sotp_model = next((m for m in packet["models"] if m["method"] == "SOTP"), None)
    if not sotp_model:
        _title(ws, f"SOTP — {packet['company']}  ·  (SOTP not applicable for this company)", 7)
        return

    _title(ws, f"SOTP Valuation — {packet['company']}  ·  Segment P/E on Normalized PAT", 7)

    r = 3
    _section(ws, r, 7, "  Parameters (linked from Assumptions)"); r += 1
    params = [
        ("Normalized PAT (₹ Cr)",   _aref(A_PAT),     "#,##0"),
        ("Net Debt (₹ Cr)",          _aref(A_NETDEBT), "#,##0"),
        ("Shares Outstanding (Cr)",  _aref(A_SHARES),   "#,##0.0"),
        ("CMP (₹)",                  _aref(A_CMP),      "#,##0.00"),
    ]
    PROW = {}
    for name, fml, fmt in params:
        _lbl(ws, r, 1, name)
        _fml(ws, r, 2, fml, fmt)
        PROW[name] = r; r += 1

    pat_ref = f"$B${PROW['Normalized PAT (₹ Cr)']}"
    nd_ref  = f"$B${PROW['Net Debt (₹ Cr)']}"
    sh_ref  = f"$B${PROW['Shares Outstanding (Cr)']}"
    cmp_ref = f"$B${PROW['CMP (₹)']}"

    r += 1
    _section(ws, r, 7, "  Segment Breakdown  (Blue = editable)"); r += 1
    for col, hdr, w in [(1,"Segment",22),(2,"PAT % Share",14),(3,"Seg PAT (₹ Cr)",16),
                         (4,"P/E Multiple",14),(5,"Equity Value (₹ Cr)",18),(6,"Method",12),(7,"Source",28)]:
        _hdr(ws, r, col, hdr, w)
    r += 1

    segments_raw = [
        ("Cigarettes",  0.78, 34, "P/E", "Regulated tobacco; ECL/ISC analyst consensus"),
        ("FMCG",        0.09, 22, "P/E", "FMCG peer median P/E"),
        ("Agri Business",0.05,12, "P/E", "Trading/agri business; discount to FMCG"),
        ("Paperboards",  0.06,10, "P/E", "Paper sector median"),
        ("IT / Infotech",0.02,14, "P/E", "IT services sector"),
    ]
    seg_start_row = r
    eq_cells = []
    for seg_name, pat_pct, pe_mult, method, source in segments_raw:
        pat_pct_cell_col = 2
        pe_cell_col      = 4
        _lbl(ws, r, 1, seg_name)
        _blue(ws, r, 2, pat_pct, "0%")           # editable PAT %
        _fml(ws, r, 3, f"={pat_ref}*B{r}", "#,##0")  # seg PAT
        _blue(ws, r, 4, pe_mult, "0")             # editable multiple
        _fml(ws, r, 5, f"=C{r}*D{r}", "#,##0")   # equity value
        eq_cells.append(f"E{r}")
        _lbl(ws, r, 6, method)
        _lbl(ws, r, 7, source)
        r += 1

    r += 1
    _section(ws, r, 7, "  Valuation Bridge"); r += 1
    total_eq_fml = f"=SUM({','.join(eq_cells)})"
    _lbl(ws, r, 1, "Total Segment Equity Value (₹ Cr)", bold=True)
    _fml(ws, r, 2, total_eq_fml, "#,##0", bold=True)
    total_row = r; r += 1

    _lbl(ws, r, 1, "Less: Net Debt (₹ Cr)")
    _fml(ws, r, 2, f"={nd_ref}", "#,##0")
    nd_row = r; r += 1

    _lbl(ws, r, 1, "Equity Value (₹ Cr)")
    _fml(ws, r, 2, f"=B{total_row}-B{nd_row}", "#,##0")
    eq_row = r; r += 1

    _lbl(ws, r, 1, "Shares Outstanding (Cr)")
    _fml(ws, r, 2, f"={sh_ref}", "#,##0.0")
    sh_row2 = r; r += 1

    _lbl(ws, r, 1, "★  SOTP IV Per Share (₹)", bold=True)
    _fml(ws, r, 2, f"=B{eq_row}/B{sh_row2}", "#,##0", bold=True, bg=C_GOLD)
    iv_row = r; r += 1

    _lbl(ws, r, 1, "Upside / (Downside)", bold=True)
    _fml(ws, r, 2, f"=(B{iv_row}/{cmp_ref}-1)", "+0.0%;-0.0%", bold=True, bg=C_GOLD)

    # % PAT validation
    r += 2
    _lbl(ws, r, 1, "PAT % check (should sum to 100%):", bold=True)
    pct_sum = f"=SUM(B{seg_start_row}:B{seg_start_row+len(segments_raw)-1})"
    _fml(ws, r, 2, pct_sum, "0%", bold=True)


# ─────────────────────────────────────────────────────────────────────────────
# 6. FORWARD PROJECTION SHEET
# ─────────────────────────────────────────────────────────────────────────────

def _build_forward_projection(wb, packet):
    ws = wb.create_sheet("Forward Projection")
    ws.sheet_view.showGridLines = False
    ws.column_dimensions["A"].width = 34
    for ci, w in [(2,14),(3,14),(4,14),(5,14),(6,40)]:
        ws.column_dimensions[get_column_letter(ci)].width = w

    fp = packet.get("forward_projection")
    if not fp:
        _title(ws, "Forward Projection — not available", 6)
        return

    years  = fp["years"]    # e.g. ["FY25","FY26E","FY27E","FY28E"]
    source = fp.get("guidance_source", "Historical CAGR")
    notes  = fp.get("guidance_notes", "Update blue cells with latest analyst estimates.")

    _title(ws, f"Forward Projection — {packet['company']}  ·  3-Year Explicit P&L Forecast", 6)

    # Source note
    r = 2
    ws.merge_cells(f"A{r}:F{r}")
    c = ws.cell(row=r, column=1,
                value=f"Growth estimates source: {source}  |  {notes}")
    c.font = Font(italic=True, size=9, color="595959")
    c.alignment = Alignment(wrap_text=True, horizontal="left")
    ws.row_dimensions[r].height = 28

    r = 4
    # Headers
    _hdr(ws, r, 1, "Metric")
    for ci, yr in enumerate(years, start=2):
        _hdr(ws, r, ci, yr)
    _hdr(ws, r, 6, "Source / Notes")
    r += 1

    def _row(label, values, fmt, editable_cols=(), note=""):
        nonlocal r
        _lbl(ws, r, 1, label)
        for ci, val in enumerate(values, start=2):
            if val is None:
                c = ws.cell(row=r, column=ci, value="—")
                c.border = _BORDER; c.alignment = Alignment(horizontal="center")
            elif ci in editable_cols:
                _blue(ws, r, ci, val, fmt)
            else:
                _fml(ws, r, ci, val, fmt)
        c_note = ws.cell(row=r, column=6, value=note)
        c_note.border = _BORDER
        c_note.alignment = Alignment(wrap_text=True, horizontal="left", vertical="top")
        c_note.font = Font(size=9, italic=True)
        r += 1

    # Revenue growth % row (blue editable)
    rg = fp["rev_growth_pct"]   # [None, 8.0, 8.5, 8.0]
    rev_growth_row = r
    _lbl(ws, r, 1, "Revenue Growth (%)")
    ws.cell(row=r, column=2, value="—").border = _BORDER
    for ci in range(3, 6):
        val = rg[ci - 2] if (ci - 2) < len(rg) else None
        if val is not None:
            _blue(ws, r, ci, val / 100, "0.0%")
        else:
            ws.cell(row=r, column=ci, value="—").border = _BORDER
    c = ws.cell(row=r, column=6, value=f"Analyst consensus estimates — {source}")
    c.border = _BORDER; c.alignment = Alignment(wrap_text=True, horizontal="left")
    c.font = Font(size=9, italic=True)
    r += 1

    # Revenue (₹ Cr) — FY25 from Assumptions, FY26-28 formula-linked
    rev_row = r
    _lbl(ws, r, 1, "Revenue (₹ Cr)")
    _fml(ws, r, 2, _aref(A_REV), "#,##0")
    for ci in range(3, 6):
        grw_ci = ci   # same column index in revenue growth row
        _fml(ws, r, ci, f"={get_column_letter(ci-1)}{r}*(1+{get_column_letter(grw_ci)}{rev_growth_row})", "#,##0")
    c = ws.cell(row=r, column=6, value="Base from Assumptions!B28; forward years grow at analyst estimates above")
    c.border = _BORDER; c.font = Font(size=9, italic=True)
    c.alignment = Alignment(wrap_text=True, horizontal="left")
    r += 1

    # EBITDA Margin (%) — editable for forward years
    ebitda_m_row = r
    _lbl(ws, r, 1, "EBITDA Margin (%)")
    _fml(ws, r, 2, _aref(A_EBITDA_M), "0.0%")
    for ci, val in enumerate(fp["ebitda_margin_pct"][1:], start=3):
        _blue(ws, r, ci, val / 100, "0.0%")
    c = ws.cell(row=r, column=6, value="Base from Assumptions!B30; adjust forward margins manually if needed")
    c.border = _BORDER; c.font = Font(size=9, italic=True)
    c.alignment = Alignment(wrap_text=True, horizontal="left")
    r += 1

    # EBITDA (₹ Cr)
    ebitda_row = r
    _lbl(ws, r, 1, "EBITDA (₹ Cr)")
    _fml(ws, r, 2, _aref(A_EBITDA), "#,##0")
    for ci in range(3, 6):
        _fml(ws, r, ci, f"={get_column_letter(ci)}{rev_row}*{get_column_letter(ci)}{ebitda_m_row}", "#,##0")
    c = ws.cell(row=r, column=6, value="= Revenue × EBITDA Margin")
    c.border = _BORDER; c.font = Font(size=9, italic=True)
    c.alignment = Alignment(wrap_text=True, horizontal="left")
    r += 1

    # PAT growth % row
    pg = fp["pat_growth_pct"]
    pat_growth_row = r
    _lbl(ws, r, 1, "PAT Growth (%)")
    ws.cell(row=r, column=2, value="—").border = _BORDER
    for ci in range(3, 6):
        val = pg[ci - 2] if (ci - 2) < len(pg) else None
        if val is not None:
            _blue(ws, r, ci, val / 100, "0.0%")
        else:
            ws.cell(row=r, column=ci, value="—").border = _BORDER
    c = ws.cell(row=r, column=6, value="PAT growth may differ from revenue growth due to operating leverage / tax effects")
    c.border = _BORDER; c.font = Font(size=9, italic=True)
    c.alignment = Alignment(wrap_text=True, horizontal="left")
    r += 1

    # PAT (₹ Cr)
    pat_row = r
    _lbl(ws, r, 1, "Normalized PAT (₹ Cr)")
    _fml(ws, r, 2, _aref(A_PAT), "#,##0")
    for ci in range(3, 6):
        _fml(ws, r, ci, f"={get_column_letter(ci-1)}{r}*(1+{get_column_letter(ci)}{pat_growth_row})", "#,##0")
    c = ws.cell(row=r, column=6, value="Base from Assumptions!B31 (normalized, ex one-offs)")
    c.border = _BORDER; c.font = Font(size=9, italic=True)
    c.alignment = Alignment(wrap_text=True, horizontal="left")
    r += 1

    # EPS
    eps_row = r
    _lbl(ws, r, 1, "EPS (₹)")
    _fml(ws, r, 2, _aref(A_EPS), "#,##0.00")
    for ci in range(3, 6):
        _fml(ws, r, ci, f"={get_column_letter(ci)}{pat_row}/Assumptions!$B${A_SHARES}", "#,##0.00")
    c = ws.cell(row=r, column=6, value="= PAT ÷ Shares (Assumptions!B23)")
    c.border = _BORDER; c.font = Font(size=9, italic=True)
    c.alignment = Alignment(wrap_text=True, horizontal="left")
    r += 2

    # Target prices
    _section(ws, r, 6, "  Forward Target Prices  (based on forward multiples)"); r += 1

    # Forward P/E target price
    _section(ws, r, 6, "  1. Forward P/E  (EPS × Target P/E)", C_ALT); r += 1
    _lbl(ws, r, 1, "Target P/E (x)")
    for ci in range(2, 6):
        _fml(ws, r, ci, _aref(A_TARGET_PE), "0.0")
    r += 1
    _lbl(ws, r, 1, "★ Forward P/E Target Price (₹)", bold=True)
    ws.cell(row=r, column=2, value="—").border = _BORDER
    for ci in range(3, 6):
        _fml(ws, r, ci, f"={get_column_letter(ci)}{eps_row}*Assumptions!$B${A_TARGET_PE}", "#,##0", bold=True, bg=C_GOLD)
    r += 2

    # Forward EV/EBITDA target price
    _section(ws, r, 6, "  2. Forward EV/EBITDA  [(EBITDA×Multiple − Net Debt) ÷ Shares]", C_ALT); r += 1
    _lbl(ws, r, 1, "Target EV/EBITDA (x)")
    for ci in range(2, 6):
        _fml(ws, r, ci, _aref(A_TARGET_EV), "0.0")
    r += 1
    _lbl(ws, r, 1, "★ Forward EV/EBITDA Target Price (₹)", bold=True)
    ws.cell(row=r, column=2, value="—").border = _BORDER
    for ci in range(3, 6):
        _fml(ws, r, ci,
             f"=({get_column_letter(ci)}{ebitda_row}*Assumptions!$B${A_TARGET_EV}-Assumptions!$B${A_NETDEBT})/Assumptions!$B${A_SHARES}",
             "#,##0", bold=True, bg=C_GOLD)
    r += 2

    # CMP reference row
    _lbl(ws, r, 1, "Current Market Price (₹)")
    for ci in range(2, 6):
        _fml(ws, r, ci, _aref(A_CMP), "#,##0.00")


# ─────────────────────────────────────────────────────────────────────────────
# 7. SENSITIVITY MATRIX (WACC × Terminal Growth — pre-computed heatmap)
# ─────────────────────────────────────────────────────────────────────────────

def _build_sensitivity(wb, packet):
    ws = wb.create_sheet("Sensitivity")
    ws.sheet_view.showGridLines = False

    _title(ws, f"DCF Sensitivity — {packet['company']}  ·  WACC × Terminal Growth Rate", 8)

    fin    = packet["financials"]
    macro  = packet["macro"]
    base_wacc = macro["wacc_approx"] / 100
    base_tg   = macro["terminal_growth"]["value"]
    base_fcf  = fin["median_fcf_cr"] or fin["net_profit_cr"] * 0.7
    shares    = fin["shares_cr"] or 1
    net_debt  = fin["debt_cr"] - fin["cash_cr"]
    cmp       = packet["cmp"]

    rev_cagr  = fin.get("revenue_cagr_5y_pct", 10) / 100
    ph1g = min(max(rev_cagr * 0.80, 0.05), 0.25)
    ph2g = ph1g * 0.55

    def _dcf_iv(wacc, tg, fcf_base=base_fcf):
        if wacc <= tg: return None
        fcf = fcf_base
        pv_sum = 0
        for yr in range(1, 11):
            g = ph1g if yr <= 5 else ph2g
            fcf = fcf * (1 + g)
            pv_sum += fcf / (1 + wacc) ** yr
        last_fcf = fcf
        tv = last_fcf * (1 + tg) / (wacc - tg)
        pv_tv = tv / (1 + wacc) ** 10
        ev = pv_sum + pv_tv
        return round((ev - net_debt) / shares, 0)

    wacc_steps = [-0.02, -0.01, 0, 0.01, 0.02]
    tg_steps   = [-0.01, -0.005, 0, 0.005, 0.01]

    waccs = [round(base_wacc + dw, 4) for dw in wacc_steps]
    tgs   = [round(base_tg + dg, 4) for dg in tg_steps]

    r = 3
    _section(ws, r, len(tgs) + 2, "  DCF Intrinsic Value (₹/share)  ·  green = undervalued vs CMP, red = overvalued"); r += 1

    # Header row: TG labels across columns
    _hdr(ws, r, 1, "WACC \\ TG →", 18)
    for ci, tg in enumerate(tgs, start=2):
        _hdr(ws, r, ci, f"TG={tg*100:.1f}%", 14)
        ws.column_dimensions[get_column_letter(ci)].width = 14
    ws.column_dimensions["A"].width = 14
    r += 1

    for wacc in waccs:
        _hdr(ws, r, 1, f"WACC={wacc*100:.1f}%")
        for ci, tg in enumerate(tgs, start=2):
            iv = _dcf_iv(wacc, tg)
            if iv is None:
                ws.cell(row=r, column=ci, value="N/A").border = _BORDER
            else:
                bg = C_GREEN if iv > cmp else C_RED
                c = ws.cell(row=r, column=ci, value=iv)
                c.number_format = "#,##0"
                c.border = _BORDER
                c.fill = PatternFill("solid", fgColor=bg)
                c.alignment = Alignment(horizontal="right")
                if abs(wacc - base_wacc) < 0.001 and abs(tg - base_tg) < 0.001:
                    c.font = Font(bold=True)  # base case is bold
        r += 1

    r += 1
    _lbl(ws, r, 1, f"Base Case: WACC={base_wacc*100:.1f}%, TG={base_tg*100:.1f}%, CMP=₹{cmp:,.0f}", bold=True)
    r += 1
    _lbl(ws, r, 1, "Green = IV > CMP (undervalued) | Red = IV < CMP (overvalued)")

    # P/E sensitivity
    r += 3
    fin_data = packet["financials"]
    eps = fin_data.get("normalized_eps", 0)
    _section(ws, r, 8, "  P/E Sensitivity  (Normalized EPS × Target Multiple)"); r += 1
    pe_range = [18, 20, 22, 24, 26, 28, 30]
    _hdr(ws, r, 1, f"EPS = ₹{eps:.2f}", 18)
    for ci, pe in enumerate(pe_range, start=2):
        _hdr(ws, r, ci, f"{pe}x", 13)
        ws.column_dimensions[get_column_letter(ci)].width = 13
    r += 1
    _lbl(ws, r, 1, "Implied IV (₹)", bold=True)
    for ci, pe in enumerate(pe_range, start=2):
        iv = round(eps * pe, 0)
        bg = C_GREEN if iv > cmp else C_RED
        c = ws.cell(row=r, column=ci, value=iv)
        c.number_format = "#,##0"; c.border = _BORDER
        c.fill = PatternFill("solid", fgColor=bg)
        c.alignment = Alignment(horizontal="right")


# ─────────────────────────────────────────────────────────────────────────────
# 8. DASHBOARD
# ─────────────────────────────────────────────────────────────────────────────

def _build_dashboard(wb, packet):
    ws = wb.create_sheet("Dashboard", 0)   # insert at front
    ws.sheet_view.showGridLines = False
    ws.column_dimensions["A"].width = 34
    ws.column_dimensions["B"].width = 20
    ws.column_dimensions["C"].width = 20
    ws.column_dimensions["D"].width = 22

    fin     = packet["financials"]
    blended = packet["blended_iv"]
    cmp     = packet["cmp"]
    today   = date.today().strftime("%d-%b-%Y")

    _title(ws, f"EquityLens  ·  {packet['company']} ({packet['ticker']})  ·  {today}  ·  Not investment advice", 4)

    r = 3
    _section(ws, r, 4, "  Key Metrics"); r += 1
    _hdr(ws, r, 1, "Metric"); _hdr(ws, r, 2, "Value")
    _hdr(ws, r, 3, "Metric"); _hdr(ws, r, 4, "Value")
    r += 1

    left = [
        ("CMP (₹)",               f"₹{cmp:,.0f}"),
        ("Market Cap (₹ Cr)",     f"₹{fin['market_cap_cr']:,.0f}"),
        ("Revenue (₹ Cr)",        f"₹{fin['revenue_cr']:,.0f}"),
        ("EBITDA Margin",         f"{fin['ebitda_margin_pct']}%"),
        ("Normalized EPS (₹)",    f"₹{fin['normalized_eps']}"),
        ("ROE / ROCE",            f"{fin['roe_pct']}% / {fin['roce_pct']}%"),
    ]
    right = [
        ("Blended IV (₹)",        f"₹{blended['iv']:,.0f}"),
        ("IV Range",              f"₹{blended['low']:,.0f} – ₹{blended['high']:,.0f}"),
        ("Upside / Downside",     f"{blended['upside_pct']:+.1f}%"),
        ("Verdict",               blended["verdict"]),
        ("Sector",                fin["sector"]),
        ("Revenue CAGR 5Y",       f"{fin['revenue_cagr_5y_pct']}%"),
    ]
    for (ll, lv), (rl, rv) in zip(left, right):
        _lbl(ws, r, 1, ll)
        bg = None
        if ll == "Verdict" or rl == "Verdict":
            pass
        c = ws.cell(row=r, column=2, value=lv)
        c.border = _BORDER; c.alignment = Alignment(horizontal="right")
        _lbl(ws, r, 3, rl)
        bg = _verdict_bg(rv) if rl == "Verdict" else None
        c2 = ws.cell(row=r, column=4, value=rv)
        c2.border = _BORDER; c2.alignment = Alignment(horizontal="right")
        if bg: c2.fill = PatternFill("solid", fgColor=bg)
        r += 1

    r += 1
    _section(ws, r, 4, "  Valuation Summary"); r += 1
    _hdr(ws, r, 1, "Method"); _hdr(ws, r, 2, "IV / Share (₹)")
    _hdr(ws, r, 3, "Upside %"); _hdr(ws, r, 4, "Verdict")
    r += 1
    for m in packet["models"]:
        bg = _verdict_bg(m["verdict"])
        _lbl(ws, r, 1, m["method"])
        for col, val, fmt in [(2, m["iv_per_share"], "#,##0"),
                               (3, m["upside_pct"] / 100, "+0.0%;-0.0%"),
                               (4, m["verdict"], None)]:
            c = ws.cell(row=r, column=col, value=val)
            c.border = _BORDER; c.fill = PatternFill("solid", fgColor=bg)
            c.alignment = Alignment(horizontal="right")
            if fmt: c.number_format = fmt
        r += 1

    # Blended row
    bg = _verdict_bg(blended["verdict"])
    for col, val, fmt in [(1, "Blended Average", None), (2, blended["iv"], "#,##0"),
                           (3, blended["upside_pct"]/100, "+0.0%;-0.0%"), (4, blended["verdict"], None)]:
        c = ws.cell(row=r, column=col, value=val)
        c.font = Font(bold=True); c.border = _BORDER
        c.fill = PatternFill("solid", fgColor=bg)
        c.alignment = Alignment(horizontal="right" if col > 1 else "left")
        if fmt: c.number_format = fmt
    r += 2

    # Forward projection summary
    fp = packet.get("forward_projection")
    if fp:
        _section(ws, r, 4, "  3-Year Forward Target Price"); r += 1
        _hdr(ws, r, 1, "Year"); _hdr(ws, r, 2, "P/E Target (₹)")
        _hdr(ws, r, 3, "EV/EBITDA Target (₹)"); _hdr(ws, r, 4, "Blended Target (₹)")
        r += 1
        for i, yr in enumerate(fp["years"][1:], start=1):
            _lbl(ws, r, 1, yr)
            for col, arr in [(2, fp["fwd_pe_target_price"]), (3, fp["fwd_ev_target_price"]),
                             (4, fp["blended_target_price"])]:
                val = arr[i] if i < len(arr) else None
                c = ws.cell(row=r, column=col, value=val or "—")
                c.border = _BORDER
                if isinstance(val, (int, float)):
                    c.number_format = "#,##0"
                    bg = _verdict_bg("UNDERVALUED" if val > cmp else "OVERVALUED")
                    c.fill = PatternFill("solid", fgColor=bg)
                c.alignment = Alignment(horizontal="right")
            r += 1
        r += 1

    # QC notes
    qc_notes = packet.get("qc_notes", [])
    if qc_notes:
        _section(ws, r, 4, "  QC Agent Notes"); r += 1
        for note in qc_notes:
            ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=4)
            c = ws.cell(row=r, column=1, value="• " + note)
            c.alignment = Alignment(wrap_text=True, horizontal="left")
            c.border = _BORDER; ws.row_dimensions[r].height = 30
            r += 1

    ws.freeze_panes = "A3"


# ─────────────────────────────────────────────────────────────────────────────
# 9. FINANCIALS (historical)
# ─────────────────────────────────────────────────────────────────────────────

def _build_financials(wb, packet):
    ws = wb.create_sheet("Financials")
    ws.sheet_view.showGridLines = False
    ws.column_dimensions["A"].width = 34
    ws.column_dimensions["B"].width = 20

    fin = packet["financials"]
    _title(ws, f"Financial Snapshot — {packet['company']} | Source: Screener.in", 2)

    r = 3
    _hdr(ws, r, 1, "Metric", 34); _hdr(ws, r, 2, "Value", 20); r += 1
    rows = [
        ("Revenue (₹ Cr)",           f"₹{fin['revenue_cr']:,.0f}"),
        ("EBITDA (₹ Cr)",            f"₹{fin['ebitda_cr']:,.0f}"),
        ("EBITDA Margin",            f"{fin['ebitda_margin_pct']}%"),
        ("Reported Net Profit (₹ Cr)",f"₹{fin['net_profit_cr']:,.0f}"),
        ("Normalized PAT (₹ Cr)",   f"₹{fin.get('normalized_net_profit_cr', fin['net_profit_cr']):,.0f}"),
        ("Normalized EPS (₹)",       f"₹{fin['normalized_eps']}"),
        ("Interest (₹ Cr)",          f"₹{fin['interest_cr']:,.0f}"),
        ("Debt (₹ Cr)",              f"₹{fin['debt_cr']:,.0f}"),
        ("Cash (₹ Cr)",              f"₹{fin['cash_cr']:,.0f}"),
        ("Net Debt (₹ Cr)",         f"₹{fin['debt_cr']-fin['cash_cr']:,.0f}"),
        ("Capex (₹ Cr)",             f"₹{fin['capex_cr']:,.0f}"),
        ("Median FCF (₹ Cr)",        f"₹{fin['median_fcf_cr']:,.0f}"),
        ("ROE",                      f"{fin['roe_pct']}%"),
        ("ROCE",                     f"{fin['roce_pct']}%"),
        ("Book Value/Share (₹)",     f"₹{fin['book_value']}"),
        ("Dividend Yield",           f"{fin['dividend_yield_pct']}%"),
        ("Market Cap (₹ Cr)",        f"₹{fin['market_cap_cr']:,.0f}"),
        ("Shares (Cr)",              f"{fin['shares_cr']:.1f}"),
        ("Revenue CAGR 5Y",          f"{fin['revenue_cagr_5y_pct']}%"),
        ("Profit CAGR 5Y",           f"{fin['profit_cagr_5y_pct']}%"),
    ]
    for i, (lbl, val) in enumerate(rows):
        bg = C_ALT if i % 2 else None
        _lbl(ws, r, 1, lbl)
        c = ws.cell(row=r, column=2, value=val)
        c.border = _BORDER; c.alignment = Alignment(horizontal="right")
        if bg:
            ws.cell(row=r, column=1).fill = PatternFill("solid", fgColor=bg)
            c.fill = PatternFill("solid", fgColor=bg)
        r += 1


# ─────────────────────────────────────────────────────────────────────────────
# 10. PEER COMPARISON
# ─────────────────────────────────────────────────────────────────────────────

def _build_peers(wb, packet):
    ws = wb.create_sheet("Peer Comparison")
    ws.sheet_view.showGridLines = False
    ws.column_dimensions["A"].width = 32
    ws.column_dimensions["B"].width = 14
    ws.column_dimensions["C"].width = 14

    peers = packet.get("multiples", {}).get("peers", [])
    _title(ws, f"Peer Comparison — {packet['company']} | Source: Screener.in", 3)

    r = 3
    _hdr(ws, r, 1, "Company", 32); _hdr(ws, r, 2, "P/E (x)", 14); _hdr(ws, r, 3, "EV/EBITDA", 14)
    r += 1

    if not peers:
        ws.cell(row=r, column=1, value="No peer data fetched").border = _BORDER
        return

    for i, p in enumerate(peers):
        bg = C_ALT if i % 2 else None
        _lbl(ws, r, 1, p.get("name", ""))
        for col, key in [(2, "pe"), (3, "ev_ebitda")]:
            val = p.get(key)
            c = ws.cell(row=r, column=col, value=val if val else "N/A")
            c.border = _BORDER; c.alignment = Alignment(horizontal="right")
            if bg: c.fill = PatternFill("solid", fgColor=bg)
        if bg: ws.cell(row=r, column=1).fill = PatternFill("solid", fgColor=bg)
        r += 1

    r += 1
    _lbl(ws, r, 1, "Median", bold=True)
    for col, key in [(2, "peer_median_pe"), (3, "peer_median_ev")]:
        val = packet.get("multiples", {}).get(key)
        c = ws.cell(row=r, column=col, value=val if val else "N/A")
        c.font = Font(bold=True); c.border = _BORDER
        c.alignment = Alignment(horizontal="right")


# ─────────────────────────────────────────────────────────────────────────────
# MAIN ENTRY POINT
# ─────────────────────────────────────────────────────────────────────────────

def build_excel(packet: dict, output_path: str):
    wb = openpyxl.Workbook()
    wb.remove(wb.active)

    # Build Assumptions FIRST — all other sheets reference it by row number
    _build_assumptions(wb, packet)   # Sheet 1

    # Formula-linked valuation sheets
    _build_dcf(wb, packet)           # Sheet 2
    _build_pe(wb, packet)            # Sheet 3  (tab name: PE Multiple)
    _build_ev_ebitda(wb, packet)     # Sheet 4
    _build_sotp(wb, packet)          # Sheet 5
    _build_forward_projection(wb, packet)  # Sheet 6
    _build_sensitivity(wb, packet)   # Sheet 7

    # Reference / summary sheets
    _build_dashboard(wb, packet)     # Sheet 8 (moved to front via index=0)
    _build_financials(wb, packet)    # Sheet 9
    _build_peers(wb, packet)         # Sheet 10

    # Move Dashboard to first position
    wb.move_sheet("Dashboard", offset=-len(wb.sheetnames) + 1)

    wb.save(output_path)
    print(f"   💾 Excel saved → {output_path}")
