"""
EquityLens — Agent 1: Valuation Specialist
Researches live inputs, builds models, produces a structured research packet
that Agent 2 will audit and turn into a final report.
"""
from __future__ import annotations
import json, textwrap
from typing import Optional
import anthropic

from config import AGENT1_MODEL, ANTHROPIC_API_KEY, FALLBACK_TERM_GROWTH
from screener_client import ScreenerFetcher, FinancialExtractor
from data_fetcher import (
    fetch_gsec_yield, fetch_erp, fetch_beta,
    fetch_peer_multiples, fetch_news, fetch_analyst_consensus,
    fetch_analyst_guidance,
)
from models import run_dcf, run_pe, run_ev_ebitda, run_sotp, blended_iv, run_forward_projection, ModelResult


# ─────────────────────────────────────────────────────────────────────────────
# SECTOR VALUATION BENCHMARKS (fallback when peer fetch fails)
# ─────────────────────────────────────────────────────────────────────────────

SECTOR_BENCHMARKS = {
    "Manufacturing":     {"pe": 22, "ev_ebitda": 14},
    "Banks":             {"pe": 15, "ev_ebitda": 10},
    "SaaS":              {"pe": 35, "ev_ebitda": 20},
    "Real Estate":       {"pe": 20, "ev_ebitda": 18},
    "Commodities":       {"pe": 10, "ev_ebitda":  7},
    "Infrastructure":    {"pe": 18, "ev_ebitda": 12},
    "Startups":          {"pe": 50, "ev_ebitda": 25},
    "Holding Companies": {"pe": 18, "ev_ebitda": 12},
    "Default":           {"pe": 20, "ev_ebitda": 12},
}

FMCG_TOBACCO_SEGMENTS = [
    {"name": "Cigarettes",    "pat_pct": 0.78, "multiple": 34, "method": "PE",
     "source": "Sector P/E for regulated tobacco; ECL/ISC analyst consensus"},
    {"name": "FMCG",          "pat_pct": 0.09, "multiple": 22, "method": "PE",
     "source": "FMCG peer median P/E"},
    {"name": "Agri Business", "pat_pct": 0.05, "multiple": 12, "method": "PE",
     "source": "Commodity agri-business median"},
    {"name": "Paper",         "pat_pct": 0.06, "multiple": 10, "method": "PE",
     "source": "Paper sector median"},
    {"name": "Infotech",      "pat_pct": 0.02, "multiple": 14, "method": "PE",
     "source": "IT services midcap median"},
]


# ─────────────────────────────────────────────────────────────────────────────
# MAIN AGENT
# ─────────────────────────────────────────────────────────────────────────────

class ValuationSpecialist:
    """
    Agent 1 — Valuation Specialist.
    Steps:
      1. Fetch financials from Screener
      2. Research live macro inputs (G-Sec, ERP, Beta)
      3. Fetch peer multiples and news
      4. Run valuation models
      5. Ask Claude to synthesize assumptions and flag any concerns
      6. Return structured research packet
    """

    def __init__(self, api_key: str = None):
        self.client = anthropic.Anthropic(api_key=api_key or ANTHROPIC_API_KEY)

    def run(self, ticker: str, consolidated: bool = True) -> dict:
        print("\n" + "═" * 62)
        print("  🔬  AGENT 1 — VALUATION SPECIALIST")
        print("═" * 62)

        # ── Step 1: Financials ─────────────────────────────────────────────
        print("\n📡 Step 1: Fetching financials from Screener.in…")
        fetcher = ScreenerFetcher(ticker, consolidated=consolidated)
        raw     = fetcher.fetch()
        ext     = FinancialExtractor(raw)
        fin     = ext.to_summary()
        cmp     = fin["current_price"]
        print(f"   Company : {fin['company']}")
        print(f"   Sector  : {fin['sector']} / {fin['industry']}")
        print(f"   CMP     : ₹{cmp:,.0f}  |  Mkt Cap: ₹{fin['market_cap_cr']:,.0f} Cr")

        # ── Step 2: Macro inputs ───────────────────────────────────────────
        print("\n🌐 Step 2: Researching live macro inputs…")
        rf,  rf_src  = fetch_gsec_yield()
        erp, erp_src = fetch_erp()
        beta, beta_src = fetch_beta(ticker, raw["key_metrics"],
                                     fin["sector"], fin["industry"])
        tg = FALLBACK_TERM_GROWTH
        print(f"   Risk-Free Rate : {rf*100:.2f}%  ({rf_src[:60]})")
        print(f"   ERP            : {erp*100:.2f}%  ({erp_src[:60]})")
        print(f"   Beta           : {beta:.2f}  ({beta_src[:60]})")
        print(f"   Terminal Growth: {tg*100:.1f}%  (conservative long-run India GDP)")

        # ── Step 3: Peer multiples & news ──────────────────────────────────
        print("\n🔍 Step 3: Fetching peer multiples and news…")
        peers    = fetch_peer_multiples(ticker)
        news     = fetch_news(fin["company"], ticker)
        consensus= fetch_analyst_consensus(ticker, fin["company"])

        peer_pe  = peers.get("median_pe")
        peer_ev  = peers.get("median_ev_ebitda")
        sector   = fin["sector"] or "Default"
        bench    = SECTOR_BENCHMARKS.get(sector, SECTOR_BENCHMARKS["Default"])

        target_pe  = peer_pe  or bench["pe"]
        target_ev  = peer_ev  or bench["ev_ebitda"]
        pe_src     = f"Screener.in peer median ({peers['source']})" if peer_pe else f"Sector benchmark for {sector}"
        ev_src     = f"Screener.in peer median ({peers['source']})" if peer_ev else f"Sector benchmark for {sector}"

        print(f"   Target P/E     : {target_pe:.1f}x  ({pe_src[:55]})")
        print(f"   Target EV/EBITDA: {target_ev:.1f}x  ({ev_src[:55]})")
        print(f"   News items     : {len(news)}")

        # ── Step 4: Run models ─────────────────────────────────────────────
        print("\n📊 Step 4: Running valuation models…")
        fin["raw_eps"] = raw["key_metrics"].get("eps", fin["normalized_eps"])

        results: list[ModelResult] = []

        # DCF
        try:
            dcf = run_dcf(fin, rf, erp, beta, tg, rf_src, erp_src, beta_src)
            results.append(dcf)
            print(f"   ✅ DCF         : ₹{dcf.iv_per_share:,.0f}  ({dcf.upside_pct:+.1f}%)  [{dcf.verdict}]")
        except Exception as e:
            print(f"   ⚠  DCF skipped: {e}")

        # P/E
        try:
            pe_r = run_pe(fin, target_pe, peer_pe, pe_src)
            results.append(pe_r)
            print(f"   ✅ P/E         : ₹{pe_r.iv_per_share:,.0f}  ({pe_r.upside_pct:+.1f}%)  [{pe_r.verdict}]")
        except Exception as e:
            print(f"   ⚠  P/E skipped: {e}")

        # EV/EBITDA
        try:
            ev_r = run_ev_ebitda(fin, target_ev, peer_ev, ev_src)
            results.append(ev_r)
            print(f"   ✅ EV/EBITDA   : ₹{ev_r.iv_per_share:,.0f}  ({ev_r.upside_pct:+.1f}%)  [{ev_r.verdict}]")
        except Exception as e:
            print(f"   ⚠  EV/EBITDA skipped: {e}")

        # SOTP (for diversified / conglomerates)
        is_conglomerate = any(kw in (fin["sector"] + fin["industry"]).lower()
                              for kw in ["tobacco", "fmcg", "conglomerate", "holding", "diversified"])
        if is_conglomerate:
            try:
                sotp = run_sotp(fin, FMCG_TOBACCO_SEGMENTS)
                results.append(sotp)
                print(f"   ✅ SOTP        : ₹{sotp.iv_per_share:,.0f}  ({sotp.upside_pct:+.1f}%)  [{sotp.verdict}]")
            except Exception as e:
                print(f"   ⚠  SOTP skipped: {e}")

        # Blended
        blended = blended_iv(results)
        print(f"\n   📌 Blended IV  : ₹{blended['low']:,.0f} – ₹{blended['high']:,.0f}  (avg ₹{blended['iv']:,.0f})")
        print(f"   📌 Verdict     : {blended['verdict']}  ({blended['upside_pct']:+.1f}% vs CMP ₹{cmp:,.0f})")

        # ── Step 5: Forward projection with analyst guidance ──────────────
        print("\n📈 Step 5: Building forward projection…")
        rev_cagr = fin.get("revenue_cagr_5y_pct", 8) / 100
        pat_cagr = fin.get("profit_cagr_5y_pct", 10) / 100
        guidance = fetch_analyst_guidance(ticker, fin["company"], rev_cagr, pat_cagr)
        print(f"   Source  : {guidance['source'][:70]}")
        print(f"   FY26E Rev Growth : {guidance['fy1_rev_growth']*100:.1f}%  |  PAT Growth: {guidance['fy1_pat_growth']*100:.1f}%")
        print(f"   FY27E Rev Growth : {guidance['fy2_rev_growth']*100:.1f}%  |  PAT Growth: {guidance['fy2_pat_growth']*100:.1f}%")
        print(f"   FY28E Rev Growth : {guidance['fy3_rev_growth']*100:.1f}%  |  PAT Growth: {guidance['fy3_pat_growth']*100:.1f}%")

        forward_proj = run_forward_projection(fin, guidance, target_pe, target_ev)
        if forward_proj['fwd_pe_target_price'][1]:
            print(f"   FY26E Target Price (P/E)      : ₹{forward_proj['fwd_pe_target_price'][1]:,.0f}")
        if forward_proj['fwd_pe_target_price'][2]:
            print(f"   FY27E Target Price (P/E)      : ₹{forward_proj['fwd_pe_target_price'][2]:,.0f}")
        if forward_proj['blended_target_price'][3]:
            print(f"   FY28E Blended Target Price    : ₹{forward_proj['blended_target_price'][3]:,.0f}")

        # ── Step 6: Claude synthesis ───────────────────────────────────────
        print("\n🤖 Step 6: Claude synthesizing assumptions…")
        synthesis = self._synthesize(fin, rf, erp, beta, tg, rf_src, erp_src,
                                     beta_src, results, blended, news, consensus, peers,
                                     guidance=guidance, forward_proj=forward_proj)

        # ── Pack research output ───────────────────────────────────────────
        packet = {
            "ticker":       ticker,
            "company":      fin["company"],
            "financials":   fin,
            "macro": {
                "risk_free_rate":  {"value": rf,  "source": rf_src},
                "erp":             {"value": erp, "source": erp_src},
                "beta":            {"value": beta,"source": beta_src},
                "terminal_growth": {"value": tg,  "source": "Conservative 5% long-run India nominal GDP"},
                "wacc_approx":     round((rf + beta * erp) * 100, 2),
            },
            "multiples": {
                "target_pe":        {"value": target_pe, "source": pe_src},
                "target_ev_ebitda": {"value": target_ev, "source": ev_src},
                "peer_median_pe":   peer_pe,
                "peer_median_ev":   peer_ev,
                "peers":            peers.get("peers", [])[:5],
            },
            "models":             [_model_to_dict(r) for r in results],
            "blended_iv":         blended,
            "guidance":           guidance,
            "forward_projection": forward_proj,
            "news":               news,
            "consensus":          consensus,
            "synthesis":          synthesis,
            "cmp":                cmp,
        }
        return packet

    def _synthesize(self, fin, rf, erp, beta, tg, rf_src, erp_src, beta_src,
                    results, blended, news, consensus, peers,
                    guidance=None, forward_proj=None) -> str:
        """Ask Claude to review the research packet and flag concerns."""

        models_txt = "\n".join(
            f"  {r.method}: IV ₹{r.iv_per_share:,.0f}  ({r.upside_pct:+.1f}%)  {r.verdict}"
            for r in results
        )
        news_txt = "\n".join(f"  • {n['title']}" for n in news[:5]) or "  No news fetched"
        peer_txt = "\n".join(
            f"  {p['name']}: P/E {p['pe']}x, EV/EBITDA {p['ev_ebitda']}x"
            for p in peers.get("peers", [])[:4]
        ) or "  No peer data"

        prompt = textwrap.dedent(f"""
            You are Agent 1 — Valuation Specialist for EquityLens, an expert Indian equity research system.
            You have just completed a quantitative analysis of {fin['company']} ({fin.get('ticker','')}).
            Review all inputs below. Your job is to:
            1. Confirm or flag any assumptions that look unreasonable given the company's sector, growth profile, and current macro environment
            2. Note any adjustments made and why (e.g. EPS normalized for one-time items, SOTP applied for conglomerate)
            3. Comment on the key news/catalysts that should inform the forward view
            4. Summarise the bull case, bear case and base case
            5. Flag anything Agent 2 (QC) should pay special attention to

            Keep your response to ~300 words, structured with clear headings.

            ── FINANCIALS ──
            Revenue: ₹{fin['revenue_cr']:,.0f} Cr | EBITDA margin: {fin['ebitda_margin_pct']}%
            Net Profit: ₹{fin['net_profit_cr']:,.0f} Cr | Normalized EPS: ₹{fin['normalized_eps']}
            Debt: ₹{fin['debt_cr']:,.0f} Cr | Cash: ₹{fin['cash_cr']:,.0f} Cr
            ROE: {fin['roe_pct']}% | ROCE: {fin['roce_pct']}%
            Revenue CAGR 5Y: {fin['revenue_cagr_5y_pct']}% | Profit CAGR 5Y: {fin['profit_cagr_5y_pct']}%
            Median FCF: ₹{fin['median_fcf_cr']:,.0f} Cr | CMP: ₹{fin['current_price']:,.0f}

            ── MACRO INPUTS ──
            Risk-Free Rate: {rf*100:.2f}% (Source: {rf_src})
            ERP: {erp*100:.2f}% (Source: {erp_src})
            Beta: {beta:.2f} (Source: {beta_src})
            Terminal Growth: {tg*100:.1f}%
            Implied WACC: ~{(rf + beta*erp)*100:.2f}%

            ── VALUATION MODELS ──
{models_txt}
            Blended IV: ₹{blended['low']:,.0f}–₹{blended['high']:,.0f} | Avg: ₹{blended['iv']:,.0f} | {blended['verdict']} ({blended['upside_pct']:+.1f}%)

            ── PEERS ──
{peer_txt}

            ── RECENT NEWS ──
{news_txt}

            ── ANALYST CONSENSUS ──
            Target Price: {consensus.get('target_price') or 'N/A'} | Rating: {consensus.get('consensus') or 'N/A'}

            ── FORWARD PROJECTION (3-year) ──
            {_fmt_forward(forward_proj)}
        """)

        msg = self.client.messages.create(
            model      = AGENT1_MODEL,
            max_tokens = 700,
            system     = "You are a rigorous equity analyst. Be concise, factual, and source-aware.",
            messages   = [{"role": "user", "content": prompt}],
        )
        return msg.content[0].text


def _fmt_forward(fp: dict) -> str:
    if not fp:
        return "Not available"
    lines = []
    for i, yr in enumerate(fp["years"][1:], start=1):
        pe_tp = fp["fwd_pe_target_price"][i]
        ev_tp = fp["fwd_ev_target_price"][i]
        bl_tp = fp["blended_target_price"][i]
        lines.append(
            f"  {yr}: Rev ₹{fp['revenue_cr'][i]:,.0f}Cr | EPS ₹{fp['eps'][i]:.2f} | "
            f"P/E Target ₹{pe_tp:,.0f} | EV Target ₹{ev_tp:,.0f} | Blended ₹{bl_tp:,.0f}"
            if pe_tp and ev_tp and bl_tp else f"  {yr}: projections incomplete"
        )
    lines.append(f"  Source: {fp.get('guidance_source','')}")
    return "\n".join(lines)


def _model_to_dict(r: ModelResult) -> dict:
    return {
        "method":        r.method,
        "iv_per_share":  r.iv_per_share,
        "cmp":           r.cmp,
        "upside_pct":    r.upside_pct,
        "verdict":       r.verdict,
        "assumptions":   {k: {"value": v[0], "source": v[1]} for k, v in r.assumptions.items()},
        "sensitivity":   r.sensitivity,
    }
