"""
EquityLens — Agent 2: Quality Controller & Report Writer
Audits Agent 1's packet, re-verifies if IV is outside ±50% of CMP,
then writes the final 2-page professional equity research report.
"""
from __future__ import annotations
import textwrap, json
from datetime import date
import anthropic

from config import AGENT2_MODEL, ANTHROPIC_API_KEY, QC_BREACH_THRESHOLD


class QCReportWriter:
    """
    Agent 2 — QC + Report Writer.
    Steps:
      1. Sanity-check blended IV against CMP (±50% threshold)
      2. If breach → re-verify Agent 1's key assumptions via Claude
      3. Write the final 2-page equity research report in Markdown
      4. Return (markdown_report, qc_notes, final_packet)
    """

    def __init__(self, api_key: str = None):
        self.client = anthropic.Anthropic(api_key=api_key or ANTHROPIC_API_KEY)

    def run(self, packet: dict) -> tuple[str, list[str], dict]:
        print("\n" + "═" * 62)
        print("  🧐  AGENT 2 — QUALITY CONTROLLER & REPORT WRITER")
        print("═" * 62)

        cmp       = packet["cmp"]
        blended   = packet["blended_iv"]
        iv_avg    = blended["iv"]
        deviation = abs(iv_avg / cmp - 1) if cmp else 0
        qc_notes  = []

        # ── Step 1: Sanity check ───────────────────────────────────────────
        print(f"\n🔎 Step 1: Sanity check  (IV ₹{iv_avg:,.0f} vs CMP ₹{cmp:,.0f}  →  {deviation*100:.1f}% deviation)")

        if deviation > QC_BREACH_THRESHOLD:
            print(f"   ⚠  Breach detected ({deviation*100:.1f}% > {QC_BREACH_THRESHOLD*100:.0f}% threshold)  →  re-verifying…")
            corrections = self._reverify(packet)
            qc_notes.extend(corrections)
            for note in corrections:
                print(f"   📝 QC: {note}")
        else:
            print(f"   ✅ Within ±{QC_BREACH_THRESHOLD*100:.0f}% — no re-verification required")

        # ── Step 2: Write report ───────────────────────────────────────────
        print("\n✍️  Step 2: Writing final report…")
        report_md = self._write_report(packet, qc_notes)
        print("   ✅ Report written")

        # Attach QC notes to packet for downstream use
        packet["qc_notes"]   = qc_notes
        packet["report_md"]  = report_md

        return report_md, qc_notes, packet

    # ─────────────────────────────────────────────────────────────────────────
    # RE-VERIFICATION  (called only when IV is > ±50% of CMP)
    # ─────────────────────────────────────────────────────────────────────────

    def _reverify(self, packet: dict) -> list[str]:
        """Ask Claude to re-examine Agent 1's assumptions and flag specific issues."""

        cmp     = packet["cmp"]
        blended = packet["blended_iv"]
        fin     = packet["financials"]
        macro   = packet["macro"]
        models_txt = "\n".join(
            f"  {m['method']}: IV ₹{m['iv_per_share']:,.0f}  (upside {m['upside_pct']:+.1f}%)"
            for m in packet["models"]
        )

        prompt = textwrap.dedent(f"""
            You are Agent 2 (QC) for EquityLens, an expert Indian equity research system.

            Agent 1 has produced a valuation of {packet['company']} ({packet['ticker']}) with:
              Blended IV: ₹{blended['iv']:,.0f}  |  CMP: ₹{cmp:,.0f}  |  Deviation: {abs(blended['iv']/cmp - 1)*100:.1f}%

            This deviation exceeds the ±50% QC threshold, triggering re-verification.

            Your job:
            1. Identify the SPECIFIC assumption(s) most likely responsible for the extreme deviation
            2. Check whether each is reasonable for this company and sector
            3. Suggest a concrete correction (with your reasoning), OR confirm the assumption is correct
               and that the market may be mispricing the stock

            Be specific — cite the assumption name, Agent 1's value, and what you'd correct it to.
            Max 5 bullet points.

            ── AGENT 1 INPUTS ──
            Financials:
              Revenue ₹{fin['revenue_cr']:,.0f} Cr | EBITDA margin {fin['ebitda_margin_pct']}%
              Net Profit ₹{fin['net_profit_cr']:,.0f} Cr | Normalized EPS ₹{fin['normalized_eps']}
              Debt ₹{fin['debt_cr']:,.0f} Cr | Cash ₹{fin['cash_cr']:,.0f} Cr
              Median FCF ₹{fin['median_fcf_cr']:,.0f} Cr | Shares {fin['shares_cr']:.0f} Cr

            Macro:
              WACC ~{macro['wacc_approx']}%  (Rf {macro['risk_free_rate']['value']*100:.2f}%,
              ERP {macro['erp']['value']*100:.2f}%, Beta {macro['beta']['value']:.2f})
              Terminal Growth {macro['terminal_growth']['value']*100:.1f}%

            Valuation Models:
{models_txt}

            Synthesis from Agent 1:
            {packet.get('synthesis','N/A')[:600]}
        """)

        msg = self.client.messages.create(
            model      = AGENT2_MODEL,
            max_tokens = 600,
            system     = "You are a rigorous equity research QC analyst. Be direct and specific.",
            messages   = [{"role": "user", "content": prompt}],
        )
        text = msg.content[0].text
        # Parse bullet points into list
        lines = [l.strip().lstrip("•-123456789. ") for l in text.splitlines() if l.strip()]
        return [l for l in lines if len(l) > 20][:6]

    # ─────────────────────────────────────────────────────────────────────────
    # REPORT WRITER
    # ─────────────────────────────────────────────────────────────────────────

    def _write_report(self, packet: dict, qc_notes: list[str]) -> str:
        """Ask Claude to write the full equity research report."""

        fin     = packet["financials"]
        macro   = packet["macro"]
        blended = packet["blended_iv"]
        cmp     = packet["cmp"]
        today   = date.today().strftime("%d %B %Y")
        norm_pat = fin.get("normalized_net_profit_cr") or fin["net_profit_cr"]
        fp      = packet.get("forward_projection", {})
        guidance = packet.get("guidance", {})

        models_txt = "\n".join(
            f"| {m['method']} | ₹{m['iv_per_share']:,.0f} | {m['upside_pct']:+.1f}% | {m['verdict']} |"
            for m in packet["models"]
        )
        news_txt = "\n".join(f"- {n['title']}" for n in packet.get("news", [])[:6]) or "- No recent news fetched"
        qc_txt   = "\n".join(f"- {n}" for n in qc_notes) if qc_notes else "- No QC issues flagged"
        consensus = packet.get("consensus", {})
        peers_txt = "\n".join(
            f"| {p['name']} | {p.get('pe','N/A')}x | {p.get('ev_ebitda','N/A')}x |"
            for p in packet.get("multiples", {}).get("peers", [])[:4]
        ) or "| N/A | N/A | N/A |"

        # Forward projection table text
        fwd_txt = "Not available"
        if fp and fp.get("years"):
            fwd_rows = []
            for i, yr in enumerate(fp["years"][1:], start=1):
                rev = fp["revenue_cr"][i] if i < len(fp["revenue_cr"]) else "—"
                pat = fp["pat_cr"][i] if i < len(fp["pat_cr"]) else "—"
                eps = fp["eps"][i] if i < len(fp["eps"]) else "—"
                pe_tp = fp["fwd_pe_target_price"][i] if i < len(fp["fwd_pe_target_price"]) else "—"
                ev_tp = fp["fwd_ev_target_price"][i] if i < len(fp["fwd_ev_target_price"]) else "—"
                bl_tp = fp["blended_target_price"][i] if i < len(fp["blended_target_price"]) else "—"
                fwd_rows.append(
                    f"| {yr} | ₹{rev:,.0f} Cr | ₹{pat:,.0f} Cr | ₹{eps:.2f} |"
                    f" ₹{pe_tp:,.0f} | ₹{ev_tp:,.0f} | ₹{bl_tp:,.0f} |"
                    if all(isinstance(x, (int, float)) for x in [rev, pat, eps, pe_tp, ev_tp, bl_tp])
                    else f"| {yr} | — | — | — | — | — | — |"
                )
            fwd_txt = (
                "| Year | Revenue | PAT | EPS | P/E Target | EV/EBITDA Target | Blended Target |\n"
                "|------|---------|-----|-----|-----------|-----------------|----------------|\n"
                + "\n".join(fwd_rows)
                + f"\n\nGrowth estimates source: {guidance.get('source','Historical CAGR')}"
            )

        prompt = textwrap.dedent(f"""
            You are Agent 2 — Report Writer for EquityLens, a professional Indian equity research system.
            Write a comprehensive, institutional-quality equity research report in clean Markdown.

            STRICT RULES:
            - Never hallucinate numbers. Use ONLY the data provided below.
            - Every key number must cite its source.
            - If a figure is uncertain or estimated, say so explicitly.
            - Be direct, analytical, and actionable. No filler language.
            - The SWOT must be specific to {packet['company']} over the NEXT 5 YEARS — not generic.
            - The ITC-Specific Assumptions section MUST explain beta choice and PAT normalization with reasoning.

            ═══════════════════════════════════════════════
            RESEARCH DATA
            ═══════════════════════════════════════════════

            COMPANY: {packet['company']} ({packet['ticker']})
            DATE: {today}
            CMP: ₹{cmp:,.0f}  |  Market Cap: ₹{fin['market_cap_cr']:,.0f} Cr
            Sector: {fin['sector']} | Industry: {fin['industry']}

            FINANCIALS (Screener.in — latest annual):
            Revenue             : ₹{fin['revenue_cr']:,.0f} Cr
            EBITDA              : ₹{fin['ebitda_cr']:,.0f} Cr  ({fin['ebitda_margin_pct']}% margin)
            Reported Net Profit : ₹{fin['net_profit_cr']:,.0f} Cr  (includes ITC Hotels exceptional in FY25)
            Normalized PAT      : ₹{norm_pat:,.0f} Cr  (ex demerger/exceptional — used in all models)
            Normalized EPS      : ₹{fin['normalized_eps']}
            Debt / Cash         : ₹{fin['debt_cr']:,.0f} Cr / ₹{fin['cash_cr']:,.0f} Cr
            ROE / ROCE          : {fin['roe_pct']}% / {fin['roce_pct']}%
            Revenue CAGR 5Y     : {fin['revenue_cagr_5y_pct']}%  |  Profit CAGR 5Y: {fin['profit_cagr_5y_pct']}%
            Median FCF          : ₹{fin['median_fcf_cr']:,.0f} Cr

            MACRO INPUTS (live research):
            Risk-Free Rate : {macro['risk_free_rate']['value']*100:.2f}%  — {macro['risk_free_rate']['source']}
            ERP            : {macro['erp']['value']*100:.2f}%  — {macro['erp']['source']}
            Beta (β)       : {macro['beta']['value']:.2f}  — {macro['beta']['source']}
            WACC           : ~{macro['wacc_approx']}%
            Terminal Growth: {macro['terminal_growth']['value']*100:.1f}%

            ITC-SPECIFIC ADJUSTMENTS:
            1. Beta = {macro['beta']['value']:.2f}: ITC derives ~78% of PAT from cigarettes (inelastic demand,
               low earnings volatility). FMCG/tobacco sector beta typically 0.65–0.75. Using 0.70 vs the
               market's implied ~1.0 reflects ITC's defensive, cash-generative business model.
            2. PAT Normalization: FY25 reported PAT ₹{fin['net_profit_cr']:,.0f} Cr inflated by ITC Hotels
               demerger exceptional gain. Normalized recurring PAT = ₹{norm_pat:,.0f} Cr.
               ITC Hotels was demerged effective Jan 2025 into a separate listed entity.
               All models use the ₹{norm_pat:,.0f} Cr normalized figure to avoid overstating intrinsic value.

            VALUATION MODELS:
            | Method | IV/Share | Upside | Verdict |
            |--------|----------|--------|---------|
{models_txt}
            | **Blended Average** | **₹{blended['iv']:,.0f}** | **{blended['upside_pct']:+.1f}%** | **{blended['verdict']}** |
            IV Range: ₹{blended['low']:,.0f} – ₹{blended['high']:,.0f}

            FORWARD PROJECTION & TARGET PRICES:
            {fwd_txt}

            PEER COMPARISON:
            | Company | P/E | EV/EBITDA |
            |---------|-----|-----------|
{peers_txt}
            Target P/E used: {packet['multiples']['target_pe']['value']}x ({packet['multiples']['target_pe']['source']})
            Target EV/EBITDA used: {packet['multiples']['target_ev_ebitda']['value']}x

            ANALYST CONSENSUS:
            Target Price: {consensus.get('target_price') or 'N/A'} | Rating: {consensus.get('consensus') or 'N/A'}

            AGENT 1 SYNTHESIS:
            {packet.get('synthesis','N/A')}

            QC NOTES:
{qc_txt}

            RECENT NEWS & CATALYSTS:
{news_txt}

            ═══════════════════════════════════════════════
            REQUIRED REPORT STRUCTURE — write all sections:
            ═══════════════════════════════════════════════

            # {packet['company']} ({packet['ticker']}) — Equity Research Report
            **Date:** {today} | **Rating:** [BUY / HOLD / SELL based on verdict] | **Target Price (12M):** ₹X,XXX | **CMP:** ₹{cmp:,.0f}

            ## Executive Summary
            [3 sentences: business description, investment thesis, verdict with upside/downside %]

            ## Valuation Summary
            [Reproduce valuation table. Then explain IV range ₹{blended['low']:,.0f}–₹{blended['high']:,.0f} and model weights]

            ## ITC-Specific Assumptions & Reasoning
            [MANDATORY SECTION — explain beta=0.70 choice with tobacco/FMCG sector context.
             Explain PAT normalization: why ₹{norm_pat:,.0f} Cr is used instead of reported ₹{fin['net_profit_cr']:,.0f} Cr.
             Explain ITC Hotels demerger impact. Table format: Assumption | Value | Reasoning | Impact on Valuation]

            ## Forward Projection & Target Price (3-Year)
            [Reproduce forward projection table. Explain FY26E/FY27E/FY28E target prices.
             Note what analyst guidance was used and where growth assumptions came from.]

            ## Key Assumptions & Sources
            [Table: Assumption | Value | Source — WACC, Beta, ERP, Rf, Terminal Growth, Target P/E, EV/EBITDA]

            ## Financial Snapshot
            [Table: Revenue, EBITDA margin, Normalized PAT, EPS, Debt, Cash, ROE, ROCE, FCF, Revenue CAGR]

            ## SWOT Analysis — {packet['company']} (Next 5 Years)
            **Strengths** (4 specific bullets):
            **Weaknesses** (4 specific bullets):
            **Opportunities** (4 specific bullets — growth levers over FY25–FY30):
            **Threats** (4 specific bullets — risks to the investment thesis):

            ## Key Catalysts & Risks
            **Catalysts** (3–4 bullets): [Draw from news and synthesis — near-term triggers]
            **Risks** (3–4 bullets): [Regulatory, competitive, macro risks]

            ## Target Price Rationale
            [Step-by-step: how each model IV was derived, how they are blended,
             why the 12-month target price is set at ₹X. Cross-reference forward projection.]

            ## QC Agent Notes
            [Re-verification findings or confirmation that all assumptions are sound]

            ---
            *EquityLens Research | {today} | For illustrative purposes only — not investment advice.*
        """)

        msg = self.client.messages.create(
            model      = AGENT2_MODEL,
            max_tokens = 4000,
            system     = (
                "You are a senior sell-side equity research analyst at a top Indian brokerage, "
                "writing for institutional investors. Be precise, data-driven, and cite sources. "
                "Never invent numbers not in the research packet. "
                "The SWOT must be forward-looking and company-specific, not generic. "
                "The ITC-Specific Assumptions section is mandatory and must clearly explain "
                "the beta rationale and PAT normalization with their quantitative impact."
            ),
            messages   = [{"role": "user", "content": prompt}],
        )
        return msg.content[0].text
