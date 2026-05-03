"""
morning_brief.py — Assembles and sends the ERA Morning Brief.
Covers: macro pulse, quality stock ideas, momentum compounders,
        yesterday's notable dips.
"""

import os, sys, yaml
from datetime import datetime, date

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from alerts.stock_picker import (
    quality_at_reasonable_price,
    momentum_compounders,
    yesterday_dip_candidates,
)
from alerts.notifier import send_email, send_whatsapp

_CFG_PATH = os.path.join(os.path.dirname(__file__), "config.yaml")


def load_cfg() -> dict:
    with open(_CFG_PATH) as f:
        return yaml.safe_load(f)


# ── Macro pulse via yfinance ──────────────────────────────────────────

def get_macro_pulse(indices: list[dict]) -> list[dict]:
    import yfinance as yf
    results = []
    for idx in indices:
        try:
            t  = yf.Ticker(idx["symbol"])
            h  = t.history(period="2d", interval="1d")
            if len(h) < 2:
                continue
            prev  = float(h["Close"].iloc[-2])
            last  = float(h["Close"].iloc[-1])
            chg   = round((last - prev) / prev * 100, 2)
            results.append({
                "label":  idx["label"],
                "symbol": idx["symbol"],
                "price":  round(last, 2),
                "chg":    chg,
                "arrow":  "▲" if chg >= 0 else "▼",
                "color":  "#16a34a" if chg >= 0 else "#dc2626",
            })
        except Exception as e:
            print(f"[macro] {idx['symbol']}: {e}")
    return results


# ── HTML builder ──────────────────────────────────────────────────────

def _fmt_pct(v, suffix="%") -> str:
    if v is None:
        return "—"
    color = "#16a34a" if float(v) >= 0 else "#dc2626"
    sign  = "+" if float(v) >= 0 else ""
    return f'<span style="color:{color}">{sign}{v}{suffix}</span>'


def _stock_row(s: dict, show_cols: list[str]) -> str:
    cells = ""
    for col in show_cols:
        val = s.get(col, "—")
        if val is None or val == "":
            val = "—"
        cells += f'<td style="padding:6px 10px;border-bottom:1px solid #e5e7eb;white-space:nowrap">{val}</td>'
    return f"<tr>{cells}</tr>"


def _stock_table(stocks: list[dict], cols: list[tuple]) -> str:
    """cols = list of (key, label) tuples."""
    if not stocks:
        return "<p style='color:#6b7280'>No candidates found today.</p>"
    keys   = [k for k, _ in cols]
    labels = [l for _, l in cols]

    header = "".join(
        f'<th style="padding:6px 10px;background:#f9fafb;font-size:.72rem;'
        f'text-transform:uppercase;letter-spacing:.5px;color:#6b7280;'
        f'border-bottom:2px solid #e5e7eb;white-space:nowrap">{l}</th>'
        for l in labels
    )
    rows = ""
    for s in stocks:
        cells = ""
        for k in keys:
            val = s.get(k)
            if val is None:
                disp = "—"
            elif k in ("pe", "de_ratio", "pb"):
                disp = f"{val}x"
            elif k in ("roe", "roce", "pat_margin", "ebitda_margin",
                       "eps_growth", "rev_growth", "pat_growth",
                       "pct_from_52w_high", "pct_from_52w_low", "day_change_pct"):
                color = "#16a34a" if float(val) >= 0 else "#dc2626"
                sign  = "+" if float(val) >= 0 else ""
                disp  = f'<span style="color:{color}">{sign}{val}%</span>'
            elif k in ("market_cap_cr", "revenue", "net_profit"):
                disp = f"₹{val:,.0f}Cr" if val else "—"
            elif k == "price":
                disp = f"₹{val}"
            else:
                disp = str(val)
            cells += (
                f'<td style="padding:6px 10px;border-bottom:1px solid #e5e7eb;'
                f'font-size:.82rem;color:#111827">{disp}</td>'
            )
        rows += f"<tr>{cells}</tr>"

    return (
        f'<table style="width:100%;border-collapse:collapse;font-size:.82rem">'
        f"<thead><tr>{header}</tr></thead>"
        f"<tbody>{rows}</tbody></table>"
    )


def build_html(user_name: str, macro: list, qarp: list,
               momentum: list, dips: list, cfg: dict) -> str:

    today_str = date.today().strftime("%A, %d %b %Y")

    # ── Macro strip
    macro_cells = ""
    for m in macro:
        sign = "+" if m["chg"] >= 0 else ""
        macro_cells += (
            f'<td style="padding:10px 18px;text-align:center">'
            f'<div style="font-size:.7rem;color:#6b7280;margin-bottom:3px">{m["label"]}</div>'
            f'<div style="font-size:1rem;font-weight:700;color:#111827">'
            f'{"₹" if "NSE" in m["symbol"] or "INDIA" in m["symbol"] else ""}{m["price"]:,}</div>'
            f'<div style="font-size:.78rem;color:{m["color"]}">'
            f'{m["arrow"]} {sign}{m["chg"]}%</div>'
            f'</td>'
        )
    macro_html = (
        f'<table style="width:100%;background:#f0fdf4;border-radius:10px;margin-bottom:24px">'
        f'<tr>{macro_cells}</tr></table>'
    ) if macro_cells else ""

    # ── QARP table
    qarp_html = _stock_table(
        qarp[:cfg["morning_brief"]["quality_ideas"]["count"]],
        [
            ("symbol",            "Symbol"),
            ("company_name",      "Company"),
            ("sector",            "Sector"),
            ("price",             "Price"),
            ("pe",                "P/E"),
            ("roe",               "ROE"),
            ("pat_margin",        "PAT%"),
            ("de_ratio",          "D/E"),
            ("pct_from_52w_high", "vs 52W High"),
            ("market_cap_cr",     "Mkt Cap"),
        ],
    )

    # ── Momentum table
    mom_html = _stock_table(
        momentum[:cfg["morning_brief"]["momentum_ideas"]["count"]],
        [
            ("symbol",       "Symbol"),
            ("company_name", "Company"),
            ("sector",       "Sector"),
            ("price",        "Price"),
            ("pe",           "P/E"),
            ("eps_growth",   "EPS Gr%"),
            ("rev_growth",   "Rev Gr%"),
            ("roe",          "ROE"),
            ("market_cap_cr","Mkt Cap"),
        ],
    )

    # ── Dips table
    dip_html = _stock_table(
        dips,
        [
            ("symbol",          "Symbol"),
            ("company_name",    "Company"),
            ("sector",          "Sector"),
            ("price",           "Price"),
            ("day_change_pct",  "Yesterday"),
            ("pe",              "P/E"),
            ("roe",             "ROE"),
            ("pct_from_52w_high","vs 52W Hi"),
        ],
    )

    def section(title: str, subtitle: str, body: str) -> str:
        return (
            f'<div style="margin-bottom:28px">'
            f'<div style="font-size:.95rem;font-weight:700;color:#111827;margin-bottom:2px">{title}</div>'
            f'<div style="font-size:.72rem;color:#6b7280;margin-bottom:10px">{subtitle}</div>'
            f'{body}</div>'
        )

    html = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"></head>
<body style="margin:0;padding:0;background:#f3f4f6;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif">
<table width="100%" cellpadding="0" cellspacing="0" style="background:#f3f4f6;padding:32px 0">
<tr><td align="center">
<table width="640" cellpadding="0" cellspacing="0" style="background:#ffffff;border-radius:16px;overflow:hidden;box-shadow:0 4px 20px rgba(0,0,0,.08)">

  <!-- Header -->
  <tr><td style="background:linear-gradient(135deg,#1e3a8a,#4f46e5);padding:28px 32px">
    <div style="font-size:1.4rem;font-weight:800;color:#fff;letter-spacing:-.02em">ERA Morning Brief</div>
    <div style="font-size:.82rem;color:#bfdbfe;margin-top:4px">{today_str} &nbsp;·&nbsp; Good morning, {user_name}</div>
  </td></tr>

  <!-- Body -->
  <tr><td style="padding:28px 32px">

    {"<!-- Macro -->" + macro_html if macro else ""}

    {section("🎯 Quality at Reasonable Price",
             "Strong fundamentals · Trading in value zone · Sorted by composite quality score",
             qarp_html)}

    {section("🚀 Momentum Compounders",
             "Consistent EPS + revenue growth · Low leverage",
             mom_html)}

    {section("📉 Yesterday's Notable Dips",
             f"Quality stocks that fell ≥{cfg['morning_brief']['yesterday_dips']['min_drop_pct']}% yesterday — watch for entry",
             dip_html)}

  </td></tr>

  <!-- Footer -->
  <tr><td style="background:#f9fafb;padding:16px 32px;border-top:1px solid #e5e7eb">
    <div style="font-size:.7rem;color:#9ca3af">
      ERA · Indian Equity Research Assistant · Data: NSE + Screener.in<br>
      This is not investment advice. Do your own research before investing.
    </div>
  </td></tr>

</table>
</td></tr></table>
</body></html>"""

    return html


def build_whatsapp(user_name: str, macro: list,
                   qarp: list, dips: list) -> str:
    today_str = date.today().strftime("%d %b %Y")
    lines = [f"🌅 *ERA Morning Brief — {today_str}*", f"Good morning, {user_name}!", ""]

    if macro:
        lines.append("*📊 Macro Snapshot*")
        for m in macro[:4]:
            sign = "+" if m["chg"] >= 0 else ""
            lines.append(f"  {m['arrow']} {m['label']}: {sign}{m['chg']}%")
        lines.append("")

    if qarp:
        lines.append("*🎯 Top QARP Ideas*")
        for s in qarp[:3]:
            lines.append(
                f"  • *{s['symbol']}* ({s.get('sector','?')[:15]}) "
                f"₹{s['price']} · PE {s['pe']}x · ROE {s['roe']}%"
            )
        lines.append("")

    if dips:
        lines.append("*📉 Worth Watching (Dipped Yesterday)*")
        for s in dips[:2]:
            chg = s.get("day_change_pct", 0)
            lines.append(f"  • *{s['symbol']}* {chg}% · PE {s['pe']}x · ROE {s['roe']}%")
        lines.append("")

    lines.append("_Not investment advice. Full brief in your email._")
    return "\n".join(lines)


# ── Main ──────────────────────────────────────────────────────────────

def run():
    cfg  = load_cfg()
    name = cfg["user"]["name"]
    mb   = cfg["morning_brief"]

    print(f"[morning_brief] Starting — {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")

    # Macro
    macro = []
    if mb["macro"]["enabled"]:
        print("[morning_brief] Fetching macro pulse…")
        macro = get_macro_pulse(mb["macro"]["indices"])
        print(f"[morning_brief] Macro: {len(macro)} indices fetched")

    # QARP ideas
    qarp = []
    if mb["quality_ideas"]["enabled"]:
        print("[morning_brief] Fetching QARP ideas…")
        qarp = quality_at_reasonable_price(mb["quality_ideas"]["criteria"])
        print(f"[morning_brief] QARP: {len(qarp)} candidates")

    # Momentum
    momentum = []
    if mb["momentum_ideas"]["enabled"]:
        print("[morning_brief] Fetching momentum compounders…")
        momentum = momentum_compounders(mb["momentum_ideas"]["criteria"])
        print(f"[morning_brief] Momentum: {len(momentum)} candidates")

    # Yesterday dips
    dips = []
    if mb["yesterday_dips"]["enabled"]:
        print("[morning_brief] Fetching yesterday's dips…")
        dips = yesterday_dip_candidates(mb["yesterday_dips"])
        print(f"[morning_brief] Dips: {len(dips)} candidates")

    # Build & send
    subject  = f"ERA Morning Brief — {date.today().strftime('%d %b %Y')}"
    html     = build_html(name, macro, qarp, momentum, dips, cfg)
    wa_text  = build_whatsapp(name, macro, qarp, dips)

    if mb["delivery"]["email"]:
        send_email(subject, html)

    if mb["delivery"]["whatsapp"]:
        send_whatsapp(wa_text)

    print(f"[morning_brief] Done — {datetime.now().strftime('%H:%M:%S')}")


if __name__ == "__main__":
    run()
