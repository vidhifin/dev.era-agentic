"""
morning_brief.py — Assembles and sends the ERA Morning Brief.
Covers: macro pulse, quality stock ideas, momentum compounders,
        yesterday's notable dips.
        + "Your Radar" section: personalised snapshot of the user's
          Zerodha holdings (if connected) or most-searched stocks from
          the past 7 days (fallback when no portfolio is linked).
"""

import os, sys, yaml
from datetime import datetime, date

# era-server/ and era-agentic/ both need to be on the path
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))           # era-server/
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))  # era-agentic/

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


# ── Personalised radar: portfolio holdings OR top searched stocks ─────

def _get_zerodha_portfolio() -> list:
    """Return Zerodha holdings list, or [] if not connected / no token."""
    try:
        from data_sources.zerodha import get_holdings
        holdings = get_holdings()
        # Only return holdings with quantity > 0
        return [h for h in holdings if h.get("quantity", 0) > 0]
    except Exception as e:
        print(f"[radar] Zerodha unavailable: {e}")
        return []


def _get_top_searched_tickers(days: int = 7, limit: int = 8) -> list[str]:
    """Return most-searched tickers from user_context search history."""
    try:
        from user_context import get_user_context
        results = get_user_context().get_top_searched(days=days, limit=limit)
        return [r["ticker"] for r in results]
    except Exception as e:
        print(f"[radar] user_context unavailable: {e}")
        return []


def get_radar_snapshot(max_stocks: int = 8) -> dict:
    """
    Build the personalised radar section.
    Returns:
        {
          "source":  "portfolio" | "search_history" | "none",
          "stocks":  [ {symbol, company_name, price, day_chg_pct, pe, roe,
                        pct_from_52w_high, sector, avg_price, pnl_pct} ]
        }
    """
    import yfinance as yf

    # ── 1. Try Zerodha portfolio first ────────────────────────────────
    zerodha = _get_zerodha_portfolio()
    if zerodha:
        symbols = [h["tradingsymbol"] for h in zerodha[:max_stocks]]
        source  = "portfolio"
        avg_prices = {h["tradingsymbol"]: h.get("average_price", 0) for h in zerodha}
    else:
        # ── 2. Fall back to top searched tickers ──────────────────────
        symbols = _get_top_searched_tickers(days=7, limit=max_stocks)
        source  = "search_history" if symbols else "none"
        avg_prices = {}

    if not symbols:
        return {"source": "none", "stocks": []}

    # ── Fetch fundamentals from DuckDB ────────────────────────────────
    try:
        from db_connection import get_db
        db = get_db()
        ph  = ",".join(["?" for _ in symbols])
        fin_rows = db.execute(f"""
            SELECT f.symbol, c.company_name, c.sector,
                   f.eps, f.net_profit, f.revenue, f.equity
            FROM financials f
            JOIN companies c ON c.symbol = f.symbol
            WHERE f.symbol IN ({ph})
              AND f.period = 'annual'
              AND f.year = (
                  SELECT MAX(year) FROM financials
                  WHERE symbol = f.symbol AND period = 'annual'
              )
        """, symbols).fetchall()

        w52_rows = db.execute(f"""
            SELECT symbol, MAX(high), MIN(low)
            FROM prices
            WHERE symbol IN ({ph})
              AND date >= date_trunc('year', current_date - INTERVAL '1 year')
            GROUP BY symbol
        """, symbols).fetchall()
        db.close()
    except Exception as e:
        print(f"[radar] DB query failed: {e}")
        fin_rows, w52_rows = [], []

    fin_by_sym  = {r[0]: r for r in fin_rows}
    w52_by_sym  = {r[0]: (r[1], r[2]) for r in w52_rows}

    # ── Fetch live prices via yfinance ────────────────────────────────
    tickers_yf = [s + ".NS" for s in symbols]
    try:
        raw = yf.download(tickers_yf, period="2d", interval="1d",
                          progress=False, auto_adjust=True)
        close_df = raw["Close"] if "Close" in raw.columns else raw
    except Exception as e:
        print(f"[radar] yfinance download failed: {e}")
        close_df = None

    stocks = []
    for sym in symbols:
        ticker_yf = sym + ".NS"
        price, day_chg = None, None
        try:
            if close_df is not None:
                if ticker_yf in close_df.columns:
                    series = close_df[ticker_yf].dropna()
                else:
                    series = yf.download(ticker_yf, period="2d",
                                         progress=False, auto_adjust=True)["Close"].dropna()
                if len(series) >= 2:
                    price   = round(float(series.iloc[-1]), 2)
                    prev    = float(series.iloc[-2])
                    day_chg = round((price - prev) / prev * 100, 2) if prev else None
                elif len(series) == 1:
                    price = round(float(series.iloc[-1]), 2)
        except Exception:
            pass

        fin = fin_by_sym.get(sym)
        company_name = fin[1] if fin else sym
        sector       = fin[2] if fin else "—"
        eps          = fin[3] if fin else None
        pat          = fin[4] if fin else None
        revenue      = fin[5] if fin else None
        equity       = fin[6] if fin else None

        pe  = round(price / eps, 1) if price and eps and eps > 0 else None
        roe = round(pat / equity * 100, 1) if pat and equity and equity > 0 else None

        w52 = w52_by_sym.get(sym)
        pct_from_52w_high = None
        if price and w52 and w52[0]:
            pct_from_52w_high = round((price - w52[0]) / w52[0] * 100, 1)

        avg_px  = avg_prices.get(sym, 0)
        pnl_pct = round((price - avg_px) / avg_px * 100, 1) if avg_px and avg_px > 0 and price else None

        stocks.append({
            "symbol":           sym,
            "company_name":     company_name,
            "sector":           sector,
            "price":            price,
            "day_chg_pct":      day_chg,
            "pe":               pe,
            "roe":              roe,
            "pct_from_52w_high": pct_from_52w_high,
            "avg_price":        avg_px if avg_px else None,
            "pnl_pct":          pnl_pct,
        })

    print(f"[radar] source={source} | {len(stocks)} stocks built", flush=True)
    return {"source": source, "stocks": stocks}


# ── HTML builder ──────────────────────────────────────────────────────

def _build_radar_html(radar: dict) -> str:
    """Build the 'Your Radar' section HTML for the email brief."""
    source = radar.get("source", "none")
    stocks = radar.get("stocks", [])
    if source == "none" or not stocks:
        return ""

    if source == "portfolio":
        title    = "📊 Your Portfolio — Morning Snapshot"
        subtitle = "Live P&amp;L and key metrics for your Zerodha holdings"
    else:
        title    = "🔭 Your Radar — Most Searched This Week"
        subtitle = "Stocks you've been watching on ERA · Connect Zerodha to see live P&amp;L"

    rows = ""
    for s in stocks:
        sym      = s["symbol"]
        name     = (s.get("company_name") or sym)[:22]
        price    = f"₹{s['price']:,.2f}" if s.get("price") else "—"
        day_chg  = s.get("day_chg_pct")
        pe       = f"{s['pe']}x"   if s.get("pe")  else "—"
        roe      = f"{s['roe']}%"  if s.get("roe") else "—"
        w52      = f"{s['pct_from_52w_high']:+.1f}%" if s.get("pct_from_52w_high") is not None else "—"
        pnl      = s.get("pnl_pct")

        def _clr(v):
            if v is None: return "#6b7280"
            return "#16a34a" if float(v) >= 0 else "#dc2626"
        def _sgn(v):
            if v is None: return ""
            return "+" if float(v) >= 0 else ""

        day_cell = (
            f'<span style="color:{_clr(day_chg)}">{_sgn(day_chg)}{day_chg}%</span>'
            if day_chg is not None else "—"
        )
        pnl_cell = (
            f'<span style="color:{_clr(pnl)}">{_sgn(pnl)}{pnl}%</span>'
            if pnl is not None else "—"
        )
        avg_cell = f"₹{s['avg_price']:,.2f}" if s.get("avg_price") else "—"

        rows += f"""<tr>
          <td style="padding:7px 10px;border-bottom:1px solid #f3f4f6;font-weight:600;color:#111827;white-space:nowrap">{sym}</td>
          <td style="padding:7px 10px;border-bottom:1px solid #f3f4f6;color:#6b7280;font-size:.78rem">{name}</td>
          <td style="padding:7px 10px;border-bottom:1px solid #f3f4f6;text-align:right">{price}</td>
          <td style="padding:7px 10px;border-bottom:1px solid #f3f4f6;text-align:right">{day_cell}</td>
          {"<td style='padding:7px 10px;border-bottom:1px solid #f3f4f6;text-align:right'>" + avg_cell + "</td>" if source == "portfolio" else ""}
          {"<td style='padding:7px 10px;border-bottom:1px solid #f3f4f6;text-align:right'>" + pnl_cell + "</td>" if source == "portfolio" else ""}
          <td style="padding:7px 10px;border-bottom:1px solid #f3f4f6;text-align:right;color:#374151">{pe}</td>
          <td style="padding:7px 10px;border-bottom:1px solid #f3f4f6;text-align:right;color:#374151">{roe}</td>
          <td style="padding:7px 10px;border-bottom:1px solid #f3f4f6;text-align:right;color:#6b7280;font-size:.78rem">{w52}</td>
        </tr>"""

    if source == "portfolio":
        header_extra = (
            "<th style='padding:6px 10px;background:#f9fafb;font-size:.7rem;text-transform:uppercase;letter-spacing:.5px;color:#6b7280;border-bottom:2px solid #e5e7eb'>Avg Cost</th>"
            "<th style='padding:6px 10px;background:#f9fafb;font-size:.7rem;text-transform:uppercase;letter-spacing:.5px;color:#6b7280;border-bottom:2px solid #e5e7eb'>P&L</th>"
        )
    else:
        header_extra = ""

    table = f"""<table style="width:100%;border-collapse:collapse;font-size:.82rem">
      <thead><tr>
        <th style="padding:6px 10px;background:#f9fafb;font-size:.7rem;text-transform:uppercase;letter-spacing:.5px;color:#6b7280;border-bottom:2px solid #e5e7eb;text-align:left">Symbol</th>
        <th style="padding:6px 10px;background:#f9fafb;font-size:.7rem;text-transform:uppercase;letter-spacing:.5px;color:#6b7280;border-bottom:2px solid #e5e7eb;text-align:left">Company</th>
        <th style="padding:6px 10px;background:#f9fafb;font-size:.7rem;text-transform:uppercase;letter-spacing:.5px;color:#6b7280;border-bottom:2px solid #e5e7eb;text-align:right">Price</th>
        <th style="padding:6px 10px;background:#f9fafb;font-size:.7rem;text-transform:uppercase;letter-spacing:.5px;color:#6b7280;border-bottom:2px solid #e5e7eb;text-align:right">Today</th>
        {header_extra}
        <th style="padding:6px 10px;background:#f9fafb;font-size:.7rem;text-transform:uppercase;letter-spacing:.5px;color:#6b7280;border-bottom:2px solid #e5e7eb;text-align:right">P/E</th>
        <th style="padding:6px 10px;background:#f9fafb;font-size:.7rem;text-transform:uppercase;letter-spacing:.5px;color:#6b7280;border-bottom:2px solid #e5e7eb;text-align:right">ROE</th>
        <th style="padding:6px 10px;background:#f9fafb;font-size:.7rem;text-transform:uppercase;letter-spacing:.5px;color:#6b7280;border-bottom:2px solid #e5e7eb;text-align:right">vs 52W Hi</th>
      </tr></thead>
      <tbody>{rows}</tbody>
    </table>"""

    return (
        f'<div style="margin-bottom:28px">'
        f'<div style="font-size:.95rem;font-weight:700;color:#111827;margin-bottom:2px">{title}</div>'
        f'<div style="font-size:.72rem;color:#6b7280;margin-bottom:10px">{subtitle}</div>'
        f'{table}</div>'
    )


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
               momentum: list, dips: list, cfg: dict,
               radar: dict = None) -> str:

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

    {_build_radar_html(radar) if radar else ""}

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
                   qarp: list, dips: list, radar: dict = None) -> str:
    today_str = date.today().strftime("%d %b %Y")
    lines = [f"🌅 *ERA Morning Brief — {today_str}*", f"Good morning, {user_name}!", ""]

    if macro:
        lines.append("*📊 Macro Snapshot*")
        for m in macro[:4]:
            sign = "+" if m["chg"] >= 0 else ""
            lines.append(f"  {m['arrow']} {m['label']}: {sign}{m['chg']}%")
        lines.append("")

    # ── Personalised radar section ────────────────────────────────────
    if radar and radar.get("stocks"):
        source  = radar["source"]
        stocks  = radar["stocks"]
        if source == "portfolio":
            lines.append("*📊 Your Portfolio*")
        else:
            lines.append("*🔭 Your Radar (Most Searched)*")
        for s in stocks[:5]:
            sym    = s["symbol"]
            price  = f"₹{s['price']}" if s.get("price") else "—"
            chg    = s.get("day_chg_pct")
            chg_s  = f"{'+' if chg and chg >= 0 else ''}{chg}%" if chg is not None else ""
            pe_s   = f"PE {s['pe']}x" if s.get("pe") else ""
            pnl_s  = f"P&L {'+' if s.get('pnl_pct', 0) >= 0 else ''}{s['pnl_pct']}%" if s.get("pnl_pct") is not None else ""
            parts  = [p for p in [price, chg_s, pe_s, pnl_s] if p]
            lines.append(f"  • *{sym}* — {' · '.join(parts)}")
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

    # Personalised radar — Zerodha portfolio OR top searched this week
    print("[morning_brief] Building personalised radar…")
    radar = get_radar_snapshot(max_stocks=8)
    print(f"[morning_brief] Radar: source={radar['source']} | {len(radar['stocks'])} stocks")

    # Build & send
    subject  = f"ERA Morning Brief — {date.today().strftime('%d %b %Y')}"
    html     = build_html(name, macro, qarp, momentum, dips, cfg, radar=radar)
    wa_text  = build_whatsapp(name, macro, qarp, dips, radar=radar)

    if mb["delivery"]["email"]:
        send_email(subject, html)

    if mb["delivery"]["whatsapp"]:
        send_whatsapp(wa_text)

    print(f"[morning_brief] Done — {datetime.now().strftime('%H:%M:%S')}")


if __name__ == "__main__":
    run()
