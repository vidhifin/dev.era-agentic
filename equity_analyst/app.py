"""
Indian Equity Research Analyst — Streamlit Web App
====================================================
Run locally:    streamlit run app.py
Deploy free:    https://share.streamlit.io  (connect your GitHub repo)

Fetches live data from Screener.in and shows analysis in browser tabs.
"""

import streamlit as st
import pandas as pd
import sys, io
from datetime import datetime

# ── NSE/BSE ticker list for predictive search ─────────────────────────────────
# ~300 most-traded tickers covering all major indices (Nifty50, Midcap150, etc.)
KNOWN_TICKERS = [
    # Nifty 50
    "RELIANCE","TCS","HDFCBANK","INFY","ICICIBANK","HINDUNILVR","ITC","SBIN","BAJFINANCE",
    "BHARTIARTL","KOTAKBANK","LT","HCLTECH","ASIANPAINT","AXISBANK","MARUTI","SUNPHARMA",
    "TITAN","ULTRACEMCO","WIPRO","NESTLEIND","POWERGRID","NTPC","TECHM","ONGC","BAJAJFINSV",
    "TATAMOTORS","ADANIENT","ADANIPORTS","COALINDIA","BPCL","INDUSINDBK","GRASIM","DIVISLAB",
    "DRREDDY","CIPLA","EICHERMOT","HINDALCO","JSWSTEEL","TATACONSUM","TATASTEEL","APOLLOHOSP",
    "BRITANNIA","HDFCLIFE","SBILIFE","HEROMOTOCO","M&M","UPL","SHREECEM","BAJAJ-AUTO",
    # Nifty Midcap / popular stocks
    "DMART","PIDILITIND","SIEMENS","HAVELLS","VOLTAS","CROMPTON","ABCAPITAL","MUTHOOTFIN",
    "CHOLAFIN","SBICARD","NYKAA","ZOMATO","POLICYBZR","PAYTM","ICICIGI","HDFCAMC",
    "IRCTC","DELHIVERY","INDIGO","SPICEJET","TATAPOWER","ADANIGREEN","ADANITRANS",
    "TRENT","PAGE","MARICO","DABUR","COLPAL","EMAMILTD","GODREJCP","GODREJPROP",
    "OBEROIRLTY","DLF","PRESTIGE","BRIGADE","SOBHA","LODHA","SIGNATURE",
    "BANKBARODA","CANBK","UNIONBANK","PNB","IDFCFIRSTB","FEDERALBNK","BANDHANBNK",
    "RBLBANK","YESBANK","CSLT","EQUITASBNK","UJJIVANSFB","ESAFSFB","AUBANK",
    "NAVINFLUOR","AAPL","LALPATHLAB","METROPOLIS","KIMS","MAXHEALTH","FORTIS",
    "AUROPHARMA","TORNTPHARM","ALKEM","GLENMARK","IPCALAB","PFIZER","ABBOTINDIA",
    "PERSISTENT","COFORGE","MPHASIS","LTIM","LTTS","KPIT","TANLA","CYIENT",
    "DIXON","AMBER","KAJARIACER","ASAHIINDIA","CERA","ORIENTELEC","BLUESTARCO",
    "INGERRAND","THERMAX","CUMMINSIND","BHEL","HAL","BEL","BEML","GRSE","MDL",
    "TATAELXSI","TATACOMM","GSPL","GUJGASLTD","IGL","MGL","APLAPOLLO","JINDALSTEL",
    "SAIL","NMDC","MOIL","NATIONALUM","VEDL","HINDZINC","GMRAIRPORT","AIAENG",
    "SUPRAJIT","MOTHERSON","MINDAIND","ENDURANCE","CRAFTSMAN","SCHAEFFLER",
    "POLYCAB","FINOLEX","HBLPOWER","SOLARINDS","SKFINDIA","GRINDWELL",
    "STARHEALTH","GICRE","NIACL","SHRIRAMFIN","BAJAJHLDNG","MANAPPURAM",
    "ANGELONE","CAMS","KFINTECH","BSE","MCX","CDSL","DEPFINANCE",
    "TRIDENT","RAYMOND","ARVIND","GOKALDAS","KITEX","HIMATSEIDE",
    "ZEEL","SUNCLAYLTD","INOXLEISUR","PVR","PVRINOX","SAREGAMA","TIPS",
    "JUSTDIAL","INDIAMART","TRADINGO","RATEGAIN","MAPMYINDIA","CARTRADE",
    "SULA","MCDOWELL-N","RADICO","GLOBUSSPR","VARUNBEV","DEVYANI","JUBLFOOD",
    "WESTLIFE","SAPPHIRE","BARBEQUE","RESTAURANT","EASEMYTRIP","THOMASCOOK",
    "PCJEWELLER","KALYANKJIL","THANGAMAYL","RAJESHEXPO","GOLDIAM",
    "GRANULES","SUDARSCHEM","DEEPAKNITR","AAVAS","HOMEFIRST","APTUS","CAN FIN",
    "EDELWEISS","MOTILALOFS","ICICIPRULI","HDFCAMC","NIPPONINDL","ABSLAMC",
]

# ── Import core engine ──────────────────────────────────────────────────────
from equity_analyst import (
    ScreenerFetcher, FinancialDataExtractor, classify_company,
    VALUATION_METHODS, SECTOR_BENCHMARKS, run_all_models,
    generate_explanation, generate_excel, METHOD_PLAIN,
    INDIA_RISK_FREE_RATE, INDIA_MARKET_PREMIUM, INDIA_TERMINAL_GROWTH,
    INDIA_CORPORATE_TAX,
    reverse_dcf_growth, generate_gap_analysis,
)

# ── Page config ──────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="🇮🇳 Equity Research Analyst",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ── Custom CSS ───────────────────────────────────────────────────────────────
st.markdown("""
<style>
.stMetric label { font-size: 0.82rem; font-weight: 600; color: #555; }
.verdict-box    { padding: 18px 24px; border-radius: 10px; font-size: 1.3rem;
                  font-weight: 700; text-align: center; margin: 12px 0; }
.undervalued    { background: #d9ead3; color: #274e13; border: 2px solid #38761d; }
.overvalued     { background: #fce4d6; color: #7f0000; border: 2px solid #cc0000; }
.fair           { background: #fff2cc; color: #7d6608; border: 2px solid #bf9000; }
.step-header    { background: #2f5496; color: white; padding: 6px 14px;
                  border-radius: 6px; font-weight: 700; margin: 10px 0 4px 0; }
.input-cell     { background: #fff2cc; border-radius: 4px; padding: 2px 8px;
                  font-weight: 600; color: #0000cc; font-size: 0.9rem; }
.formula-cell   { background: #f8f9fa; border-radius: 4px; padding: 2px 8px;
                  font-family: monospace; font-size: 0.82rem; color: #333; }
.result-cell    { background: #c9daf8; border-radius: 4px; padding: 4px 10px;
                  font-weight: 700; font-size: 1.0rem; }
</style>
""", unsafe_allow_html=True)


# ── Sidebar ───────────────────────────────────────────────────────────────────
with st.sidebar:
    st.markdown("## 🇮🇳 Equity Research Analyst")
    st.caption("Powered by Screener.in data")

    # ── Predictive ticker search ──────────────────────────────────────────────
    # Two-step: type to filter, then pick from the narrowed list
    search_query = st.text_input(
        "Search Ticker / Company",
        value=st.session_state.get("last_ticker_search", ""),
        placeholder="Type RELIANCE, HDFC, TCS…",
        help="Type part of the ticker to filter the list below, or enter any NSE/BSE symbol",
    ).upper().strip()
    st.session_state["last_ticker_search"] = search_query

    if search_query:
        matches = [t for t in KNOWN_TICKERS if search_query in t]
    else:
        matches = KNOWN_TICKERS[:20]  # show top 20 when empty

    if matches:
        default_idx = 0
        # If the query exactly matches a known ticker, pre-select it
        if search_query in matches:
            default_idx = matches.index(search_query)
        selected = st.selectbox(
            "Select Ticker",
            options=matches,
            index=default_idx,
            help="Pick from the filtered list or type any ticker above",
        )
    else:
        st.caption(f"No known ticker matches '{search_query}' — will try it directly")
        selected = search_query

    # Allow the user to override with a completely free-form ticker
    use_custom = st.checkbox("Enter custom ticker not in list", value=False)
    if use_custom:
        ticker = st.text_input("Custom NSE/BSE Ticker",
                               value=search_query or "RELIANCE").upper().strip()
    else:
        ticker = selected

    consolidated = st.checkbox("Use Consolidated Financials", value=True,
                                help="Uncheck for standalone (parent-only) numbers")

    override_type = st.selectbox("Override Company Type (optional)", [
        "Auto-Detect",
        "Manufacturing", "Banks", "SaaS", "Real Estate",
        "Commodities", "Infrastructure", "Startups", "Holding Companies"
    ])

    st.divider()
    st.markdown("### ⚙ Assumptions")
    rf   = st.number_input("Risk-Free Rate (%)", value=7.0, step=0.1,
                            help="10-yr G-Sec yield") / 100
    erp  = st.number_input("Equity Risk Premium (%)", value=6.5, step=0.1) / 100
    tg   = st.number_input("Terminal Growth Rate (%)", value=5.0, step=0.1) / 100

    analyze = st.button("🔍 Analyze", type="primary", use_container_width=True)

    st.divider()
    st.markdown("""
**Quick guide:**
- 🔵 Blue = editable input
- ⚫ Formula-derived value
- 🟢 Undervalued: IV > Price by >20%
- 🟡 Fairly Priced: within ±20%
- 🔴 Overvalued: Price > IV by >20%
""")


# ── Session state ────────────────────────────────────────────────────────────
if 'results'  not in st.session_state: st.session_state.results  = None
if 'raw'      not in st.session_state: st.session_state.raw      = None
if 'ext'      not in st.session_state: st.session_state.ext      = None
if 'ctype'    not in st.session_state: st.session_state.ctype    = None
if 'expl'     not in st.session_state: st.session_state.expl     = None
if 'methods'  not in st.session_state: st.session_state.methods  = None


# ── Fetch & analyse ──────────────────────────────────────────────────────────
if analyze:
    with st.spinner(f"⏳ Fetching {ticker} data from Screener.in…"):
        fetcher = ScreenerFetcher(ticker, consolidated=consolidated)
        raw     = fetcher.fetch()

    ctype   = (override_type if override_type != "Auto-Detect"
               else classify_company(raw['company_info']))
    methods = VALUATION_METHODS[ctype]
    ext     = FinancialDataExtractor(raw)

    # Override constants with sidebar values
    import equity_analyst as ea
    ea.INDIA_RISK_FREE_RATE  = rf
    ea.INDIA_MARKET_PREMIUM  = erp
    ea.INDIA_TERMINAL_GROWTH = tg

    with st.spinner("🔢 Running valuation models…"):
        results = run_all_models(ext, ctype, methods)

    expl = generate_explanation(
        raw['company_info'].get('name', ticker), ctype, results, raw['key_metrics'])

    # Reverse DCF + gap analysis (DCF IV as reference; fall back to avg IV)
    _dcf_r  = next((r for r in results if r.method == 'DCF'), None)
    _dcf_iv = _dcf_r.iv if _dcf_r else (results[0].iv if results else 0)
    _wacc   = ext.wacc()
    rdcf        = reverse_dcf_growth(ext, wacc=_wacc, tg=tg)
    gap_reasons = generate_gap_analysis(ext, _dcf_iv) if _dcf_iv else []

    # Store in session
    st.session_state.update(
        results=results, raw=raw, ext=ext,
        ctype=ctype, expl=expl, methods=methods,
        rdcf=rdcf, gap_reasons=gap_reasons,
    )


# ── Main display ──────────────────────────────────────────────────────────────
if st.session_state.results is None:
    st.markdown("""
    # 🇮🇳 Indian Equity Research Analyst

    Enter a ticker in the sidebar and click **Analyze** to get a full valuation report.

    **Supported company types & methods:**
    | Company Type | Methods |
    |---|---|
    | Manufacturing | DCF + EV/EBITDA + P/E |
    | Banks / NBFC | P/B Excess Return + DDM |
    | SaaS / IT | EV/Revenue + EV/EBITDA + P/E |
    | Real Estate | NAV + EV/EBITDA |
    | Commodities | EV/EBITDA + P/E |
    | Infrastructure | DCF + EV/EBITDA |
    | Startups | VC Method + EV/Revenue |
    | Holding Companies | SOTP + P/B |

    *Data sourced live from [Screener.in](https://www.screener.in) — no login required.*
    """)
    st.stop()


# ── Unpack state ─────────────────────────────────────────────────────────────
results     = st.session_state.results
raw         = st.session_state.raw
ext         = st.session_state.ext
ctype       = st.session_state.ctype
expl        = st.session_state.expl
methods     = st.session_state.methods
rdcf        = st.session_state.get('rdcf')
gap_reasons = st.session_state.get('gap_reasons', [])
km          = raw.get('key_metrics', {})
info        = raw.get('company_info', {})


# ── TABS ──────────────────────────────────────────────────────────────────────
tab_names = ["📊 Dashboard", "📈 Financials",
             "🔢 Valuation", "📐 Calc Trace", "📖 Plain English"]
t1, t2, t3, t4, t5 = st.tabs(tab_names)


# ═══════════════════ TAB 1: DASHBOARD ═══════════════════════════════════════
with t1:
    st.markdown(f"## {info.get('name', raw['ticker'])}")
    st.caption(f"Ticker: **{raw['ticker']}** | Sector: {info.get('sector','N/A')} | "
               f"Type: **{ctype}** | As of {raw['fetch_date']} | Source: screener.in")

    # ── Verdict box ──
    ovr  = expl['overall']
    css_ = {'UNDERVALUED': 'undervalued', 'OVERVALUED': 'overvalued',
            'FAIRLY PRICED': 'fair'}.get(ovr, 'fair')
    emoji = {'UNDERVALUED': '🟢', 'OVERVALUED': '🔴',
             'FAIRLY PRICED': '🟡'}.get(ovr, '🟡')
    st.markdown(
        f'<div class="verdict-box {css_}">{emoji} {ovr}</div>',
        unsafe_allow_html=True)

    px = km.get('current_price', 0)
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Current Price", f"₹{px:,.0f}")
    c2.metric("Avg Intrinsic Value", f"₹{expl['iv_avg']:,.0f}",
              delta=f"{expl['upside']:+.1f}%")
    c3.metric("IV Range", f"₹{expl['iv_low']:,.0f} – ₹{expl['iv_high']:,.0f}")
    c4.metric("Models Run", len(results))

    st.divider()

    # ── Key metrics ──
    st.markdown("### Key Financial Metrics")
    m1, m2, m3, m4, m5, m6 = st.columns(6)
    m1.metric("Market Cap", f"₹{km.get('market_cap_cr',0):,.0f} Cr")
    m2.metric("P/E Ratio", f"{km.get('pe_ratio',0):.1f}x")
    m3.metric("Book Value/Share", f"₹{km.get('book_value',0):,.0f}")
    m4.metric("ROE", f"{km.get('roe',0):.1f}%")
    m5.metric("ROCE", f"{km.get('roce',0):.1f}%")
    m6.metric("Dividend Yield", f"{km.get('dividend_yield',0):.2f}%")

    m7, m8, m9, m10 = st.columns(4)
    m7.metric("EPS", f"₹{km.get('eps',0):.2f}")
    m8.metric("52W High", f"₹{km.get('high_52w',0):,.0f}")
    m9.metric("52W Low",  f"₹{km.get('low_52w',0):,.0f}")
    m10.metric("Face Value", f"₹{km.get('face_value',10)}")

    st.divider()

    # ── Model results table ──
    st.markdown("### Valuation Model Results")
    rows = []
    for r in results:
        up = f"{r.upside:+.1f}%"
        emoji2 = {'UNDERVALUED': '🟢', 'OVERVALUED': '🔴',
                  'FAIRLY PRICED': '🟡', 'Insufficient Data': '⚪'}.get(r.verdict, '⚪')
        rows.append({
            "Model":             r.method,
            "Intrinsic Value":   f"₹{r.iv:,.0f}",
            "Current Price":     f"₹{r.px:,.0f}",
            "Upside/(Downside)": up,
            "Verdict":           f"{emoji2} {r.verdict}",
            "Approach":          METHOD_PLAIN.get(r.method, ('',''))[0],
        })
    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

    # ── Shareholding ──
    sh_data = raw.get('shareholding', {})
    if sh_data:
        st.divider()
        st.markdown("### Shareholding Pattern (%)")
        sh_df = pd.DataFrame(list(sh_data.items()), columns=["Holder", "% Holding"])
        sh_df = sh_df[sh_df['% Holding'].notna()]
        c1, c2 = st.columns([1, 2])
        with c1:
            st.dataframe(sh_df, hide_index=True, use_container_width=True)
        with c2:
            try:
                import plotly.express as px_chart
                fig = px_chart.pie(sh_df, names='Holder', values='% Holding',
                                   hole=0.4, color_discrete_sequence=px_chart.colors.sequential.Blues_r)
                fig.update_layout(height=260, margin=dict(t=10, b=10, l=10, r=10))
                st.plotly_chart(fig, use_container_width=True)
            except ImportError:
                st.bar_chart(sh_df.set_index('Holder'))


# ═══════════════════ TAB 2: FINANCIALS ═══════════════════════════════════════
with t2:
    st.markdown("## Financial Statements (₹ Crores)")

    def section_df(raw, key, rename_col='Metric') -> pd.DataFrame:
        sec  = raw.get(key, {})
        hdrs = sec.get('headers', [])
        rows = sec.get('rows', {})
        if not hdrs or not rows:
            return pd.DataFrame()
        df = pd.DataFrame.from_dict(rows, orient='index', columns=hdrs)
        df.index.name = rename_col
        return df

    stab1, stab2, stab3, stab4 = st.tabs(
        ["📈 P&L", "📊 Balance Sheet", "💵 Cash Flow", "📐 Ratios"])

    with stab1:
        df = section_df(raw, 'profit_loss', 'P&L Item')
        if not df.empty:
            st.dataframe(df.style.format("{:,.0f}", na_rep="—"), use_container_width=True)
            # Revenue & Profit chart
            rev_row = df[df.index.str.contains('Sales|Revenue', case=False, regex=True)]
            np_row  = df[df.index.str.contains('Net Profit', case=False, regex=True)]
            if not rev_row.empty and not np_row.empty:
                chart_df = pd.concat([rev_row, np_row]).T
                chart_df.columns = [str(c).split('\n')[0][:30] for c in chart_df.columns]
                try:
                    import plotly.graph_objects as go
                    fig = go.Figure()
                    cols = chart_df.columns
                    fig.add_bar(x=chart_df.index, y=chart_df.iloc[:, 0],
                                name=cols[0], marker_color='#2f5496')
                    if len(cols) > 1:
                        fig.add_bar(x=chart_df.index, y=chart_df.iloc[:, 1],
                                    name=cols[1], marker_color='#70ad47')
                    fig.update_layout(title="Revenue vs Net Profit (₹ Cr)",
                                      barmode='group', height=350)
                    st.plotly_chart(fig, use_container_width=True)
                except ImportError:
                    st.line_chart(chart_df)

    with stab2:
        df = section_df(raw, 'balance_sheet', 'BS Item')
        if not df.empty:
            st.dataframe(df.style.format("{:,.0f}", na_rep="—"), use_container_width=True)

    with stab3:
        df = section_df(raw, 'cash_flow', 'CF Item')
        if not df.empty:
            st.dataframe(df.style.format("{:,.0f}", na_rep="—"), use_container_width=True)

    with stab4:
        df = section_df(raw, 'ratios', 'Ratio')
        if not df.empty:
            st.dataframe(df.style.format("{:,.1f}", na_rep="—"), use_container_width=True)


# ═══════════════════ TAB 3: VALUATION ════════════════════════════════════════
with t3:
    st.markdown(f"## Valuation Summary — {ctype}")

    px = km.get('current_price', 0)
    # Chart: IV vs current price for each model
    try:
        import plotly.graph_objects as go
        fig = go.Figure()
        model_names = [r.method for r in results]
        ivs         = [r.iv for r in results]
        colours     = ['#70ad47' if r.upside > 20 else
                       '#ff0000' if r.upside < -20 else '#bf9000'
                       for r in results]
        fig.add_bar(x=model_names, y=ivs, marker_color=colours,
                    name='Intrinsic Value')
        fig.add_hline(y=px, line_color='navy', line_dash='dash',
                      annotation_text=f'Current Price ₹{px:,.0f}')
        fig.update_layout(title="Intrinsic Value vs Current Price (₹)",
                          yaxis_title="₹ per share", height=380)
        st.plotly_chart(fig, use_container_width=True)
    except ImportError:
        st.bar_chart(pd.DataFrame({'Intrinsic Value': {r.method: r.iv for r in results}}))

    st.divider()
    for r in results:
        ovr_emoji = {'UNDERVALUED': '🟢', 'OVERVALUED': '🔴',
                     'FAIRLY PRICED': '🟡'}.get(r.verdict, '⚪')
        with st.expander(f"{ovr_emoji} {r.method}  —  ₹{r.iv:,.0f}  ({r.upside:+.1f}%)"):
            st.markdown(f"**Verdict:** {r.verdict}")
            if r.verdict != 'Insufficient Data':
                prog = min(max((r.iv / (px * 2) if px else 0.5), 0), 1)
                st.progress(prog, text=f"IV ₹{r.iv:,.0f} vs Price ₹{px:,.0f}")
            kv_rows = [(k, v) for k, v in r.details.items() if not k.startswith('_')]
            if kv_rows:
                df_d = pd.DataFrame(kv_rows, columns=['Parameter', 'Value'])
                st.dataframe(df_d, hide_index=True, use_container_width=True)
            if r.method in METHOD_PLAIN:
                _, desc = METHOD_PLAIN[r.method]
                st.info(f"**What this means:** {desc}")


# ═══════════════════ TAB 4: CALC TRACE ════════════════════════════════════════
with t4:
    st.markdown("## 🔍 Step-by-Step Calculation Trace")
    st.caption("Every number below is shown with the formula that produced it. "
               "🔵 Blue = input, ⚫ Formula, ★ = key result you can change to run scenarios.")

    def _row(label, value, kind='formula', note=None):
        """Render a calculation row with color coding."""
        if kind == 'header':
            st.markdown(f'<div class="step-header">{label}</div>', unsafe_allow_html=True)
            return
        if kind == 'blank':
            st.markdown("<div style='height:6px'></div>", unsafe_allow_html=True)
            return
        col1, col2, col3 = st.columns([3, 1.5, 2])
        with col1:
            st.markdown(label)
        with col2:
            css = ('input-cell' if kind == 'input' else
                   'result-cell' if kind == 'result' else 'formula-cell')
            st.markdown(f'<span class="{css}">{value}</span>', unsafe_allow_html=True)
        with col3:
            if note:
                st.caption(note)

    for r in results:
        m = r.method

        with st.expander(f"▶  {m} — Full Calculation", expanded=(m == results[0].method)):

            if m == 'DCF':
                _row("**STEP 1 — WACC**", "", 'header')
                _row("Risk-Free Rate", f"{rf*100:.1f}%", 'input', "10-yr G-Sec yield")
                _row("Equity Risk Premium", f"{erp*100:.1f}%", 'input', "India ERP")
                _row("Beta", "1.0", 'input', "1.0 = market-neutral")
                ke = rf + 1.0 * erp
                _row("Cost of Equity  [= Rf + β × ERP]", f"{ke*100:.2f}%", 'formula',
                     f"= {rf*100:.1f}% + 1.0 × {erp*100:.1f}%")
                debt = ext.debt()
                interest = ext.latest('profit_loss', 'Interest') or 0
                kd_pre = (interest / debt) if debt > 0 else 0.08
                kd = kd_pre * (1 - INDIA_CORPORATE_TAX)
                mkt = km.get('market_cap_cr', 0) or 0
                total = mkt + debt
                ew = mkt / total if total else 0.7
                wacc = ext.wacc()
                _row("Total Debt (₹ Cr)", f"₹{debt:,.0f}", 'input')
                _row("Interest Expense (₹ Cr)", f"₹{interest:,.0f}", 'input')
                _row("Pre-tax Cost of Debt  [= Interest ÷ Debt]", f"{kd_pre*100:.2f}%", 'formula')
                _row("After-tax Cost of Debt  [= Kd × (1−tax)]", f"{kd*100:.2f}%", 'formula')
                _row("Equity Weight  [= MktCap ÷ (MktCap+Debt)]", f"{ew*100:.1f}%", 'formula')
                _row("★ WACC  [= Ke×Ew + Kd×Dw]", f"{wacc*100:.2f}%", 'result',
                     "Discount rate for all future cash flows")

                _row("**STEP 2 — FREE CASH FLOW HISTORY**", "", 'header')
                fcf_h = ext.fcf_series(5)
                hdrs  = raw.get('cash_flow', {}).get('headers', [])[-5:]
                ocf_h = ext.last_n('cash_flow', 'Cash from Oper', 5)
                cap_h = [abs(v) for v in ext.get_series('cash_flow', 'Cash from Invest')
                         if v is not None][-5:]
                # Normalise all series to the same (shortest) length to avoid
                # "All arrays must be of the same length" when building the DataFrame
                n = min(len(fcf_h), len(hdrs), len(ocf_h), len(cap_h))
                fcf_h = fcf_h[-n:] if n else fcf_h
                hdrs  = hdrs[-n:]  if n else hdrs
                ocf_h = ocf_h[-n:] if n else ocf_h
                cap_h = cap_h[-n:] if n else cap_h
                if n > 0:
                    tbl = {"Year": hdrs,
                           "OCF (₹ Cr)":     [f"₹{v:,.0f}" for v in ocf_h],
                           "CapEx (₹ Cr)":   [f"₹{v:,.0f}" for v in cap_h],
                           "FCF = OCF−CapEx":[f"₹{v:,.0f}" for v in fcf_h]}
                    st.dataframe(pd.DataFrame(tbl), hide_index=True, use_container_width=True)

                import statistics as _stats_app
                base_fcf = (_stats_app.median(fcf_h) if len(fcf_h) >= 3
                            else (fcf_h[-1] if fcf_h else 0))
                rev_h  = ext.last_n('profit_loss', 'Sales', 5)
                cagr   = ext.cagr(rev_h) or 0.10
                hg     = cagr * 0.8
                _row("Normalized Base FCF — Median of 5 Years", f"₹{base_fcf:,.0f}", 'result')
                _row("Revenue CAGR (5yr)", f"{cagr*100:.1f}%", 'formula',
                     "= (Latest Revenue / Old Revenue)^(1/4) − 1")
                _row("High-Growth Rate (CAGR × 80%)", f"{hg*100:.1f}%", 'formula')

                _row("**STEP 3 — 10-YEAR PROJECTION**", "", 'header')
                proj = r.details.get('_proj_fcf', [])
                gr   = r.details.get('_gr', [])
                pv_f = r.details.get('_pv_f', [])
                if proj:
                    # Normalise lengths — all three lists must match
                    np2 = min(len(proj), len(gr), len(pv_f))
                    proj, gr, pv_f = proj[:np2], gr[:np2], pv_f[:np2]
                    tbl2 = {
                        "Year":             list(range(1, np2 + 1)),
                        "Growth %":         [f"{g*100:.1f}%" for g in gr],
                        "FCF (₹ Cr)":       [f"₹{v:,.0f}" for v in proj],
                        "Discount Factor":  [f"{1/(1+wacc)**(i+1):.4f}" for i in range(np2)],
                        "PV of FCF (₹ Cr)":[f"₹{v:,.0f}" for v in pv_f],
                    }
                    st.dataframe(pd.DataFrame(tbl2), hide_index=True, use_container_width=True)

                _row("**STEPS 4–8 — TV → EV → EQUITY → PER SHARE**", "", 'header')
                for k2, v2 in r.details.items():
                    if not k2.startswith('_'):
                        kind_ = 'result' if 'Intrinsic' in k2 or 'Equity Value' in k2 or 'Enterprise Value' in k2 else 'formula'
                        _row(k2, str(v2), kind_)

            else:
                # Generic trace for other models
                for k2, v2 in r.details.items():
                    if not k2.startswith('_'):
                        kind_ = 'result' if 'Intrinsic' in k2 or '★' in k2 else 'formula'
                        _row(k2, str(v2), kind_)

    # ── Reverse DCF ──────────────────────────────────────────────────────────
    st.divider()
    st.markdown("### 🔄 Reverse DCF — What Growth Rate Is the Market Pricing In?")
    if rdcf:
        ig   = rdcf['implied_growth']
        fwdg = rdcf['forward_dcf_growth']
        hcagr = rdcf.get('historical_rev_cagr')
        px_  = rdcf['current_price']
        wacc_= rdcf['wacc']
        tg_  = rdcf['tg']
        base_= rdcf['base_fcf']

        # Colour-coded callout
        if ig > fwdg * 1.25:
            mood, mood_css = "🔴 Market is pricing in significantly higher growth than ERA's model", "overvalued"
        elif ig < fwdg * 0.75:
            mood, mood_css = "🟢 Market is pricing in lower growth than ERA's model", "undervalued"
        else:
            mood, mood_css = "🟡 Market's implied growth is close to ERA's forward assumption", "fair"

        st.markdown(f'<div class="verdict-box {mood_css}">{mood}</div>', unsafe_allow_html=True)

        rc1, rc2, rc3, rc4 = st.columns(4)
        rc1.metric("Implied FCF Growth (Market)", f"{ig*100:.1f}%",
                   help="The FCF CAGR that, plugged into ERA's DCF, produces exactly the current market price")
        rc2.metric("ERA Forward DCF Growth", f"{fwdg*100:.1f}%",
                   help="The growth rate ERA's model uses (80% of 5-yr revenue CAGR)")
        rc3.metric("Historical Rev CAGR (5yr)", f"{hcagr*100:.1f}%" if hcagr else "N/A",
                   help="Actual 5-year revenue compounded growth rate from DB")
        rc4.metric("Base FCF Used", f"₹{base_:,.0f} Cr",
                   help="Median Free Cash Flow over last 5 years — ERA's DCF starting point")

        st.caption(
            f"**How to read this:** At the current price of ₹{px_:,.0f}, the market is implying "
            f"that this company's free cash flows will grow at **{ig*100:.1f}% per year** for the next 5 years "
            f"(fading to {tg_*100:.1f}% terminal), discounted at WACC = {wacc_*100:.2f}%. "
            f"ERA's model uses **{fwdg*100:.1f}%** — the gap explains most of the IV vs CMP difference."
        )
    else:
        st.info("Reverse DCF not available — current price or FCF data missing.")

    # ── Gap Analysis ─────────────────────────────────────────────────────────
    if gap_reasons:
        st.divider()
        st.markdown("### 🔍 Why Does the Market Price Differ from ERA's Intrinsic Value?")
        st.caption("Each reason below is derived directly from the company's actual financial data — "
                   "no guesswork. Expand each card to see the numbers.")

        sev_order = {'high': 0, 'medium': 1, 'low': 2}
        for reason in sorted(gap_reasons, key=lambda r: sev_order.get(r['severity'], 9)):
            sev = reason['severity']
            dir_ = reason['direction']
            icon = '🔴' if (sev == 'high' and dir_ == 'premium') else \
                   '🟠' if sev == 'medium' else '🔵'
            with st.expander(f"{icon} {reason['title']}"):
                st.markdown(reason['detail'])
                st.markdown(f"**Data:** `{reason['data']}`")
                badge_col = '#c9daf8' if dir_ == 'premium' else '#d9ead3'
                badge_txt = '📈 Market trades above IV (premium)' if dir_ == 'premium' \
                            else '📉 Market trades below IV (discount)'
                st.markdown(
                    f'<span style="background:{badge_col};padding:3px 10px;'
                    f'border-radius:6px;font-size:0.82rem;font-weight:600">'
                    f'{badge_txt}</span>',
                    unsafe_allow_html=True
                )

    st.divider()
    st.markdown("💡 **Tip:** Download the Excel report below to see every formula in Excel — "
                "you can change blue (input) cells and watch results update instantly.")


# ═══════════════════ TAB 5: PLAIN ENGLISH ════════════════════════════════════
with t5:
    st.markdown("## 📖 Plain English Explanation")
    st.caption("What the analysis means — no jargon required.")

    ovr   = expl['overall']
    emoji_ = {'UNDERVALUED': '🟢', 'OVERVALUED': '🔴', 'FAIRLY PRICED': '🟡'}.get(ovr, '🟡')
    css_  = {'UNDERVALUED': 'undervalued', 'OVERVALUED': 'overvalued', 'FAIRLY PRICED': 'fair'}.get(ovr, 'fair')
    st.markdown(f'<div class="verdict-box {css_}">{emoji_} {ovr}</div>', unsafe_allow_html=True)

    px = km.get('current_price', 0)
    st.markdown(f"""
Our models estimate the **fair value** of this company's shares to be between
**₹{expl['iv_low']:,.0f} and ₹{expl['iv_high']:,.0f}** (average: **₹{expl['iv_avg']:,.0f}**).

The stock is currently priced at **₹{px:,.0f}**, which implies an average
**{"upside" if expl['upside'] >= 0 else "downside"} of {abs(expl['upside']):.1f}%**.
""")

    st.divider()
    st.markdown("### 🔍 How We Valued This Company")
    for pr in expl.get('plain_results', []):
        emo = {'UNDERVALUED': '🟢', 'OVERVALUED': '🔴', 'FAIRLY PRICED': '🟡'}.get(pr['verdict'], '⚪')
        with st.expander(f"{emo} {pr['method']} ({pr['title']})"):
            st.markdown(pr['description'])
            st.markdown(f"**Result:** ₹{pr['iv']:,.0f}/share  |  "
                        f"Upside: {pr['upside']:+.1f}%  |  {pr['verdict']}")

    if expl.get('metrics_plain'):
        st.divider()
        st.markdown("### 📊 What the Numbers Mean")
        for mp in expl['metrics_plain']:
            st.success(f"✔  {mp}")

    # ── Market vs IV: Reverse DCF summary in plain language ──────────────────
    if rdcf:
        st.divider()
        st.markdown("### 🔄 What Growth Is the Market Expecting?")
        ig_  = rdcf['implied_growth']
        fwd_ = rdcf['forward_dcf_growth']
        px__ = rdcf['current_price']
        st.markdown(f"""
At its current price of **₹{px__:,.0f}**, the market is effectively betting that this
company's free cash flows will grow at roughly **{ig_*100:.0f}% per year** for the next five years.

ERA's model assumes a more conservative **{fwd_*100:.0f}% growth** — that gap is the
primary reason ERA's Intrinsic Value is {'lower' if ig_ > fwd_ else 'higher'} than the
current market price. Neither number is "wrong": the market may simply have greater
confidence in the company's future than ERA's backward-looking model does.
""")

    # ── Gap Analysis in plain language ───────────────────────────────────────
    if gap_reasons:
        st.divider()
        st.markdown("### 🔍 Specific Reasons for the Gap — In Plain English")
        st.caption("Each of these is backed by actual numbers from the company's financial statements.")
        sev_order = {'high': 0, 'medium': 1, 'low': 2}
        for reason in sorted(gap_reasons, key=lambda r: sev_order.get(r['severity'], 9)):
            sev = reason['severity']
            if sev == 'high':
                st.error(f"**{reason['title']}**\n\n{reason['detail']}\n\n📊 *{reason['data']}*")
            elif sev == 'medium':
                st.warning(f"**{reason['title']}**\n\n{reason['detail']}\n\n📊 *{reason['data']}*")
            else:
                st.info(f"**{reason['title']}**\n\n{reason['detail']}\n\n📊 *{reason['data']}*")

    st.divider()
    st.markdown("### ⚠ Important Disclaimers")
    for risk in expl.get('risks', []):
        st.warning(risk)


# ═══════════════════ FOOTER: DOWNLOAD EXCEL ══════════════════════════════════
st.divider()
col_l, col_r = st.columns([2, 1])
with col_l:
    st.caption(f"📡 Data from Screener.in | Analysis date: {datetime.now().strftime('%d %b %Y %H:%M')}")

with col_r:
    if st.session_state.results:
        buf = io.BytesIO()
        generate_excel(raw, ctype, results, expl, ext, methods,
                       buf if False else f"/tmp/{ticker}_report.xlsx")
        # Read the file and offer download
        try:
            with open(f"/tmp/{ticker}_report.xlsx", "rb") as f:
                excel_bytes = f.read()
            st.download_button(
                label="⬇ Download Excel (with formulas)",
                data=excel_bytes,
                file_name=f"{ticker}_equity_report_{datetime.now().strftime('%Y%m%d')}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                use_container_width=True,
            )
        except FileNotFoundError:
            st.caption("Excel download unavailable")
