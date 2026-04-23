#!/usr/bin/env python3
"""
╔══════════════════════════════════════════════════════════╗
║          EquityLens  —  Two-Agent Equity Research        ║
║          for Indian Listed Stocks                        ║
╠══════════════════════════════════════════════════════════╣
║  Agent 1: Valuation Specialist                          ║
║    → Scrapes live financials from Screener.in            ║
║    → Researches G-Sec yield, ERP, Beta from the web     ║
║    → Runs DCF, P/E, EV/EBITDA, SOTP models             ║
║    → Claude synthesizes and flags concerns              ║
║                                                          ║
║  Agent 2: QC + Report Writer                            ║
║    → Sanity-checks: if IV is ±50% of CMP → re-verify   ║
║    → Claude writes a professional 2-page report         ║
║    → Outputs: PDF report + Excel model                  ║
╚══════════════════════════════════════════════════════════╝

Usage:
  python equitylens.py ITC
  python equitylens.py HDFCBANK --type Banks
  python equitylens.py RELIANCE --standalone
  python equitylens.py TCS --output-dir ~/Desktop/reports

Requires:
  ANTHROPIC_API_KEY environment variable (or --api-key flag)
"""
import sys, os, argparse, json
from datetime import datetime

# ── Ensure we can import siblings ────────────────────────────────────────────
sys.path.insert(0, os.path.dirname(__file__))

from agent1_researcher import ValuationSpecialist
from agent2_qc_writer   import QCReportWriter
from excel_builder       import build_excel
from pdf_builder         import build_pdf


def parse_args():
    p = argparse.ArgumentParser(
        description="EquityLens — Two-Agent Equity Research for Indian Stocks",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    p.add_argument("ticker",
                   help="NSE ticker symbol (e.g. ITC, HDFCBANK, TCS, RELIANCE)")
    p.add_argument("--api-key", default=None,
                   help="Anthropic API key (default: $ANTHROPIC_API_KEY env var)")
    p.add_argument("--standalone", action="store_true",
                   help="Use standalone (non-consolidated) financials")
    p.add_argument("--output-dir", default=".",
                   help="Directory to save PDF and Excel outputs (default: current dir)")
    p.add_argument("--save-json", action="store_true",
                   help="Also save the raw research packet as JSON (for debugging)")
    p.add_argument("--no-pdf", action="store_true",
                   help="Skip PDF generation")
    p.add_argument("--no-excel", action="store_true",
                   help="Skip Excel generation")
    return p.parse_args()


def banner():
    print("\n" + "╔" + "═" * 60 + "╗")
    print("║" + "  EquityLens  —  Two-Agent Indian Equity Research".center(60) + "║")
    print("╚" + "═" * 60 + "╝")


def main():
    args   = parse_args()
    banner()

    ticker  = args.ticker.upper()
    api_key = args.api_key or os.getenv("ANTHROPIC_API_KEY", "")

    if not api_key:
        print("\n❌ Error: Anthropic API key not found.")
        print("   Set the ANTHROPIC_API_KEY environment variable or use --api-key")
        sys.exit(1)

    # Quick key validation before spending time on data fetching
    print(f"\n🔑 API key loaded: {api_key[:14]}...{api_key[-4:]}  (length: {len(api_key)})")
    if len(api_key) < 40 or not api_key.startswith("sk-ant-"):
        print("❌ API key looks malformed. Expected format: sk-ant-api03-...")
        sys.exit(1)

    os.makedirs(args.output_dir, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d")
    base  = os.path.join(args.output_dir, f"{ticker}_equitylens_{stamp}")

    # ── Agent 1 ───────────────────────────────────────────────────────────
    agent1  = ValuationSpecialist(api_key=api_key)
    packet  = agent1.run(ticker, consolidated=not args.standalone)

    # ── Agent 2 ───────────────────────────────────────────────────────────
    agent2  = QCReportWriter(api_key=api_key)
    report_md, qc_notes, final_packet = agent2.run(packet)

    # ── Output: PDF ───────────────────────────────────────────────────────
    if not args.no_pdf:
        print("\n📄 Generating PDF report…")
        try:
            build_pdf(final_packet, report_md, f"{base}_report.pdf")
        except Exception as e:
            print(f"   ⚠  PDF generation failed: {e}")
            print(f"   Saving Markdown report instead…")
            md_path = f"{base}_report.md"
            with open(md_path, "w") as f:
                f.write(report_md)
            print(f"   📝 Markdown saved → {md_path}")

    # ── Output: Excel ─────────────────────────────────────────────────────
    if not args.no_excel:
        print("\n📊 Generating Excel model…")
        try:
            build_excel(final_packet, f"{base}_model.xlsx")
        except Exception as e:
            print(f"   ⚠  Excel generation failed: {e}")

    # ── Output: JSON (optional) ───────────────────────────────────────────
    if args.save_json:
        json_path = f"{base}_packet.json"
        # Make packet JSON-serialisable
        safe = json.loads(json.dumps(final_packet, default=str))
        with open(json_path, "w") as f:
            json.dump(safe, f, indent=2)
        print(f"   💾 JSON saved → {json_path}")

    # ── Final summary ─────────────────────────────────────────────────────
    blended = final_packet["blended_iv"]
    cmp     = final_packet["cmp"]
    print("\n" + "═" * 62)
    print("  ✅  EQUITYLENS COMPLETE")
    print("═" * 62)
    print(f"  Company   : {final_packet['company']} ({ticker})")
    print(f"  CMP       : ₹{cmp:,.0f}")
    print(f"  IV Range  : ₹{blended['low']:,.0f} – ₹{blended['high']:,.0f}")
    print(f"  Blended IV: ₹{blended['iv']:,.0f}  ({blended['upside_pct']:+.1f}%)")
    print(f"  Verdict   : {blended['verdict']}")
    if qc_notes:
        print(f"\n  🔍 QC flagged {len(qc_notes)} note(s):")
        for note in qc_notes:
            print(f"     • {note[:90]}")
    print(f"\n  Outputs saved to: {os.path.abspath(args.output_dir)}")
    print("\n  ⚠  This is not investment advice. Models are for illustration only.\n")


if __name__ == "__main__":
    main()
