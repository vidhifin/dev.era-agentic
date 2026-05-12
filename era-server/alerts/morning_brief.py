"""
morning_brief.py — Assembles and sends the ERA Morning Brief.

New in this version:
  • Claude-generated personalised narrative — reads your investment history
    from user_context.py, derives your Investor DNA, then writes a tailored
    intro + per-section rationale explaining why each pick suits YOU specifically.
  • Email: elaborate 1-pager with narrative, Investor DNA card, sections with prose.
  • WhatsApp: exactly 6-7 bullets, personalised, name from account / config.
  • Better WhatsApp error logging + clear guidance on Plivo session window.
"""

import json
import os
import sys
from collections import Counter
from datetime import datetime, date

import yaml

# era-server/ and era-agentic/ both need to be on the path
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))                # era-server/
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))  # era-agentic/

from alerts.stock_picker import (
    quality_at_reasonable_price,
    momentum_compounders,
    yesterday_dip_candidates,
)
from alerts.notifier import send_email, send_whatsapp

def _log_picks_to_db(qarp, momentum, dips):
    """Silently log all morning brief picks to the recommendations DB."""
    try:
        from recommendations_route import log_recommendation
        for s in qarp:
            sym = s.get('symbol', '')
            if not sym: continue
            reason = (
                f"QARP pick — Quality at Reasonable Price. "
                f"Sector: {s.get('sector','?')}, P/E: {s.get('pe','?')}x, "
                f"ROE: {s.get('roe','?')}%, PAT margin: {s.get('pat_margin','?')}%, "
                f"D/E: {s.get('de_ratio','?')}x"
            )
            log_recommendation(
                ticker=sym,
                company_name=s.get('company_name', ''),
                reason=reason,
                price=s.get('price'),
                source='morning_brief',
                sector=s.get('sector', ''),
            )
        for s in momentum:
            sym = s.get('symbol', '')
            if not sym: continue
            reason = (
                f"Momentum compounder — consistent growth & strong balance sheet. "
                f"EPS growth: {s.get('eps_growth','?')}%, Rev growth: {s.get('rev_growth','?')}%, "
                f"ROE: {s.get('roe','?')}%"
            )
            log_recommendation(
                ticker=sym,
                company_name=s.get('company_name', ''),
                reason=reason,
                price=s.get('price'),
                source='morning_brief',
                sector=s.get('sector', ''),
            )
        for s in dips:
            sym = s.get('symbol', '')
            if not sym: continue
            reason = (
                f"Yesterday's dip opportunity — quality stock pulled back. "
                f"Day change: {s.get('day_change_pct','?')}%, P/E: {s.get('pe','?')}x, "
                f"ROE: {s.get('roe','?')}%"
            )
            log_recommendation(
                ticker=sym,
                company_name=s.get('company_name', ''),
                reason=reason,
                price=s.get('price'),
                source='morning_brief',
                sector=s.get('sector', ''),
            )
        total = len(qarp) + len(momentum) + len(dips)
        print(f"[morning_brief] Logged {total} picks to recommendations DB", flush=True)
    except Exception as e:
        print(f"[morning_brief] Warning: could not log picks to recommendations DB: {e}", flush=True)

_CFG_PATH = os.path.join(os.path.dirname(__file__), "config.yaml")


def load_cfg() -> dict:
    with open(_CFG_PATH) as f:
        return yaml.safe_load(f)


# ── User name resolution ──────────────────────────────────────────────────────

def _get_user_name(cfg: dict, user_id: str = "default") -> str:
    """
    Try to read user's name from era_user.duckdb (Google sign-in sets this).
    Falls back to config.yaml user.name.
    """
    try:
        import duckdb
        db_path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
            "era_user.duckdb"
        )
        if os.path.exists(db_path):
            con = duckdb.connect(db_path, read_only=True)
            # Check if user_profiles table exists
            tables = [r[0] for r in con.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema='main'"
            ).fetchall()]
            if "user_profiles" in tables:
                row = con.execute(
                    "SELECT name FROM user_profiles WHERE user_id=? LIMIT 1",
                    [user_id]
                ).fetchone()
                con.close()
                if row and row[0]:
                    return row[0].split()[0]  # first name only
            con.close()
    except Exception as e:
        print(f"[brief] user name DB lookup failed: {e}")

    return cfg.get("user", {}).get("name", "there")


# ── Investor DNA derivation ───────────────────────────────────────────────────

def _get_investor_dna(user_id: str = "default") -> dict:
    """
    Read user_context DB to derive investor personality traits.
    Returns a rich dict for use in narrative generation.
    """
    try:
        from user_context import get_user_context
        ctx         = get_user_context(user_id)
        all_ctxs    = ctx.get_all_contexts()
        top_searched = ctx.get_top_searched(days=30, limit=20)

        if not all_ctxs and not top_searched:
            return {"has_data": False}

        holding  = [c for c in all_ctxs if c.get("holding_status") == "holding"]
        watching = [c for c in all_ctxs if c.get("holding_status") == "watchlist"]

        # ── Sector distribution ───────────────────────────────────────────────
        tickers_of_interest = list({
            c["ticker"] for c in all_ctxs[:20]
        } | {
            t["ticker"] for t in top_searched[:15]
        })
        sectors = []
        if tickers_of_interest:
            try:
                from db_connection import get_db
                db  = get_db()
                ph  = ",".join(["?" for _ in tickers_of_interest])
                rows = db.execute(
                    f"SELECT symbol, sector FROM companies WHERE symbol IN ({ph})",
                    tickers_of_interest
                ).fetchall()
                db.close()
                sectors = [r[1] for r in rows if r[1]]
            except Exception:
                pass

        sector_counts = Counter(sectors)
        top_sectors   = [s for s, _ in sector_counts.most_common(3)]

        # ── Time horizon ──────────────────────────────────────────────────────
        horizons = [c.get("time_horizon") for c in all_ctxs if c.get("time_horizon")]
        horizon_counts    = Counter(horizons)
        dominant_horizon  = horizon_counts.most_common(1)[0][0] if horizon_counts else None

        # ── Thesis keyword mining ─────────────────────────────────────────────
        all_thesis = " ".join(c.get("thesis", "") for c in all_ctxs if c.get("thesis"))
        kw_list    = [
            "growth", "value", "turnaround", "dividend", "moat", "technology",
            "banking", "infrastructure", "consumption", "export", "AI", "automation",
            "debt-free", "promoter buying", "re-rating", "margin expansion", "scalable",
            "market leader", "cash-rich", "undervalued",
        ]
        thesis_keywords = [kw for kw in kw_list if kw.lower() in all_thesis.lower()][:6]

        return {
            "has_data":         True,
            "holding_count":    len(holding),
            "watching_count":   len(watching),
            "top_sectors":      top_sectors,
            "dominant_horizon": dominant_horizon,
            "thesis_keywords":  thesis_keywords,
            "top_tickers":      [c["ticker"] for c in all_ctxs[:6]],
            "held_stocks":      [
                {
                    "ticker":       c["ticker"],
                    "thesis":       c.get("thesis", ""),
                    "time_horizon": c.get("time_horizon", ""),
                    "buy_price":    c.get("buy_price"),
                }
                for c in holding[:6]
            ],
            "watched_stocks": [c["ticker"] for c in watching[:6]],
            "raw_contexts":   all_ctxs[:10],
        }
    except Exception as e:
        print(f"[brief] investor DNA error: {e}")
        return {"has_data": False}


# ── Claude narrative generation ───────────────────────────────────────────────

def _call_claude(prompt: str, max_tokens: int = 1200) -> str | None:
    """Single Claude API call. Returns response text or None on failure."""
    try:
        import anthropic
        api_key = os.getenv("ANTHROPIC_API_KEY", "")
        if not api_key:
            print("[brief] ANTHROPIC_API_KEY not set — skipping narrative")
            return None
        client = anthropic.Anthropic(api_key=api_key)
        msg = client.messages.create(
            model      = "claude-haiku-4-5-20251001",
            max_tokens = max_tokens,
            messages   = [{"role": "user", "content": prompt}],
        )
        return msg.content[0].text.strip()
    except Exception as e:
        print(f"[brief] Claude API error: {e}")
        return None


def _generate_personalised_content(
    user_name:  str,
    dna:        dict,
    macro:      list,
    qarp:       list,
    momentum:   list,
    dips:       list,
    radar:      dict,
) -> dict:
    """
    Ask Claude to write a fully personalised brief narrative.
    Returns a dict with keys: dna_label, dna_traits, intro,
    qarp_rationale, momentum_rationale, dips_rationale, whatsapp_bullets.
    Falls back to safe defaults if Claude is unavailable.
    """
    # ── Fallback defaults (used if Claude call fails) ─────────────────────────
    fallback = {
        "dna_label":            "Equity Researcher",
        "dna_traits":           [
            f"Tracks {', '.join(dna.get('top_sectors', ['equities'])[:2])}",
            dna.get("dominant_horizon", "Long-term mindset").capitalize() if dna.get("dominant_horizon") else "Fundamentals-first approach",
        ],
        "intro":                (
            f"Good morning, {user_name}! Here's your ERA brief for today. "
            f"Markets opened with the following macro backdrop — "
            f"scan through for ideas that match your current watchlist."
        ),
        "qarp_rationale":       "These are quality businesses trading in their fair-value zone — solid fundamentals with room to grow.",
        "momentum_rationale":   "Consistent EPS and revenue growers with healthy balance sheets, riding sector tailwinds.",
        "dips_rationale":       "Quality names that slipped yesterday — potential entry opportunities if your thesis still holds.",
        "whatsapp_bullets":     None,  # will be built separately
    }

    if not dna.get("has_data"):
        return fallback

    # ── Compose the prompt ────────────────────────────────────────────────────
    macro_summary = ", ".join(
        f"{m['label']} {('+' if m['chg'] >= 0 else '')}{m['chg']}%"
        for m in macro[:5]
    ) if macro else "macro data unavailable"

    held_summary = "; ".join(
        f"{s['ticker']}"
        + (f" (thesis: {s['thesis'][:80]})" if s.get("thesis") else "")
        + (f" [{s['time_horizon']}]" if s.get("time_horizon") else "")
        for s in dna.get("held_stocks", [])[:5]
    ) or "none"

    watched_summary = ", ".join(dna.get("watched_stocks", [])[:5]) or "none"

    qarp_picks = ", ".join(
        f"{s['symbol']} ({s.get('sector','?')[:12]}, PE {s.get('pe','?')}x, ROE {s.get('roe','?')}%)"
        for s in qarp[:5]
    ) or "none"

    mom_picks = ", ".join(
        f"{s['symbol']} (EPS growth {s.get('eps_growth','?')}%, ROE {s.get('roe','?')}%)"
        for s in momentum[:3]
    ) or "none"

    dip_picks = ", ".join(
        f"{s['symbol']} (dipped {s.get('day_change_pct','?')}%, PE {s.get('pe','?')}x)"
        for s in dips[:3]
    ) or "none"

    radar_tickers = ", ".join(
        s["symbol"] for s in radar.get("stocks", [])[:5]
    ) if radar else "none"

    prompt = f"""You are writing a hyper-personalised morning investment brief for {user_name}.

INVESTOR PROFILE:
- Sectors of interest: {', '.join(dna.get('top_sectors', [])) or 'general'}
- Time horizon: {dna.get('dominant_horizon') or 'not specified'}
- Thesis themes they care about: {', '.join(dna.get('thesis_keywords', [])) or 'fundamentals'}
- Stocks currently held: {held_summary}
- Stocks on watchlist: {watched_summary}
- Recent searches: {', '.join(dna.get('top_tickers', [])) or 'none'}

TODAY'S DATA:
- Macro: {macro_summary}
- QARP picks: {qarp_picks}
- Momentum picks: {mom_picks}
- Dip opportunities: {dip_picks}
- On their radar: {radar_tickers}

Write a JSON response (no markdown, no backticks) with these exact keys:

{{
  "dna_label": "3-5 word personality label e.g. 'Long-Term Quality Compounder' or 'GARP-Driven Value Seeker'",
  "dna_traits": ["trait 1 (7-12 words)", "trait 2 (7-12 words)", "trait 3 (7-12 words)"],
  "intro": "2-3 sentence warm, direct opening paragraph for {user_name}. Reference their specific holdings or interests where relevant. Mention 1-2 macro signals that matter for their portfolio.",
  "qarp_rationale": "1-2 sentences explaining why today's QARP picks are relevant to THIS investor's style and current portfolio.",
  "momentum_rationale": "1-2 sentences explaining why today's momentum picks fit this investor's themes.",
  "dips_rationale": "1-2 sentences on why the dip candidates deserve attention from this specific investor.",
  "whatsapp_bullets": [
    "exactly 6 bullet strings (no bullet symbols) — covering: 1 macro insight, 1 investor personality line, 2 stock picks with brief reason, 1 dip/opportunity, 1 closing thought",
    "each bullet max 12 words",
    "string1", "string2", "string3", "string4", "string5", "string6"
  ]
}}

Tone: Smart, warm, direct — like a trusted analyst friend who knows {user_name}'s style.
No generic disclaimers. No filler phrases. Make every sentence earn its place."""

    raw = _call_claude(prompt, max_tokens=900)
    if not raw:
        return fallback

    try:
        # Strip any accidental markdown fences
        cleaned = raw.strip().lstrip("```json").lstrip("```").rstrip("```").strip()
        data    = json.loads(cleaned)

        # Validate required keys
        required = ["dna_label", "dna_traits", "intro", "qarp_rationale",
                    "momentum_rationale", "dips_rationale", "whatsapp_bullets"]
        for k in required:
            if k not in data:
                raise ValueError(f"Missing key: {k}")

        # Ensure whatsapp_bullets is a list of strings (trim to 6-7)
        bullets = [b for b in data["whatsapp_bullets"] if isinstance(b, str) and len(b) > 5]
        data["whatsapp_bullets"] = bullets[:7]

        print(f"[brief] Narrative generated — label: {data['dna_label']}")
        return data

    except Exception as e:
        print(f"[brief] Narrative JSON parse failed: {e}\nRaw: {raw[:300]}")
        return fallback


# ── Macro pulse via yfinance ──────────────────────────────────────────────────

def get_macro_pulse(indices: list[dict]) -> list[dict]:
    import yfinance as yf
    results = []
    for idx in indices:
        try:
            t = yf.Ticker(idx["symbol"])
            h = t.history(period="2d", interval="1d")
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


# ── Personalised radar ────────────────────────────────────────────────────────

def _get_zerodha_portfolio() -> list:
    try:
        from data_sources.zerodha import get_holdings
        holdings = get_holdings()
        return [h for h in holdings if h.get("quantity", 0) > 0]
    except Exception as e:
        print(f"[radar] Zerodha unavailable: {e}")
        return []


def _get_top_searched_tickers(days: int = 7, limit: int = 8) -> list[str]:
    try:
        from user_context import get_user_context
        results = get_user_context().get_top_searched(days=days, limit=limit)
        return [r["ticker"] for r in results]
    except Exception as e:
        print(f"[radar] user_context unavailable: {e}")
        return []


def get_radar_snapshot(max_stocks: int = 8) -> dict:
    import yfinance as yf

    zerodha = _get_zerodha_portfolio()
    if zerodha:
        symbols    = [h["tradingsymbol"] for h in zerodha[:max_stocks]]
        source     = "portfolio"
        avg_prices = {h["tradingsymbol"]: h.get("average_price", 0) for h in zerodha}
    else:
        symbols    = _get_top_searched_tickers(days=7, limit=max_stocks)
        source     = "search_history" if symbols else "none"
        avg_prices = {}

    if not symbols:
        return {"source": "none", "stocks": []}

    try:
        from db_connection import get_db
        db  = get_db()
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

    fin_by_sym = {r[0]: r for r in fin_rows}
    w52_by_sym = {r[0]: (r[1], r[2]) for r in w52_rows}

    tickers_yf = [s + ".NS" for s in symbols]
    try:
        raw      = yf.download(tickers_yf, period="2d", interval="1d",
                               progress=False, auto_adjust=True)
        close_df = raw["Close"] if "Close" in raw.columns else raw
    except Exception as e:
        print(f"[radar] yfinance download failed: {e}")
        close_df = None

    stocks = []
    for sym in symbols:
        ticker_yf   = sym + ".NS"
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

        fin          = fin_by_sym.get(sym)
        company_name = fin[1] if fin else sym
        sector       = fin[2] if fin else "—"
        eps          = fin[3] if fin else None
        pat          = fin[4] if fin else None
        equity       = fin[6] if fin else None

        pe  = round(price / eps, 1)       if price and eps  and eps  > 0 else None
        roe = round(pat / equity * 100, 1) if pat   and equity and equity > 0 else None

        w52               = w52_by_sym.get(sym)
        pct_from_52w_high = None
        if price and w52 and w52[0]:
            pct_from_52w_high = round((price - w52[0]) / w52[0] * 100, 1)

        avg_px  = avg_prices.get(sym, 0)
        pnl_pct = round((price - avg_px) / avg_px * 100, 1) if avg_px and avg_px > 0 and price else None

        stocks.append({
            "symbol":            sym,
            "company_name":      company_name,
            "sector":            sector,
            "price":             price,
            "day_chg_pct":       day_chg,
            "pe":                pe,
            "roe":               roe,
            "pct_from_52w_high": pct_from_52w_high,
            "avg_price":         avg_px if avg_px else None,
            "pnl_pct":           pnl_pct,
        })

    print(f"[radar] source={source} | {len(stocks)} stocks built", flush=True)
    return {"source": source, "stocks": stocks}


# ── HTML helpers ──────────────────────────────────────────────────────────────

def _build_radar_html(radar: dict) -> str:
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
        pe       = f"{s['pe']}x"  if s.get("pe")  else "—"
        roe      = f"{s['roe']}%" if s.get("roe") else "—"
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
            "<th style='padding:6px 10px;background:#f9fafb;font-size:.7rem;text-transform:uppercase;letter-spacing:.5px;color:#6b7280;border-bottom:2px solid #e5e7eb'>P&amp;L</th>"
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


def _stock_table(stocks: list[dict], cols: list[tuple]) -> str:
    if not stocks:
        return "<p style='color:#6b7280;font-size:.82rem'>No candidates found today.</p>"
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


def _narrative_block(text: str) -> str:
    """Wrap a narrative paragraph in consistent styling."""
    return (
        f'<p style="font-size:.85rem;color:#374151;line-height:1.65;'
        f'margin:0 0 12px 0;border-left:3px solid #e0e7ff;padding-left:12px">'
        f'{text}</p>'
    )


# ── Main HTML builder ─────────────────────────────────────────────────────────

def build_html(
    user_name:  str,
    macro:      list,
    qarp:       list,
    momentum:   list,
    dips:       list,
    cfg:        dict,
    radar:      dict = None,
    narrative:  dict = None,
    dna:        dict = None,
) -> str:

    today_str = date.today().strftime("%A, %d %b %Y")
    n = narrative or {}

    # ── Macro strip ───────────────────────────────────────────────────────────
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

    # ── Investor DNA card ─────────────────────────────────────────────────────
    dna_html = ""
    if dna and dna.get("has_data") and n.get("dna_label"):
        traits_li = "".join(
            f'<li style="margin-bottom:4px">{t}</li>'
            for t in (n.get("dna_traits") or [])[:3]
        )
        dna_html = f"""
        <div style="background:linear-gradient(135deg,#eff6ff,#f0fdf4);border:1px solid #bfdbfe;
                    border-radius:12px;padding:20px 24px;margin-bottom:24px">
          <div style="font-size:.68rem;font-weight:700;text-transform:uppercase;letter-spacing:.8px;
                      color:#1d4ed8;margin-bottom:6px">Your Investor DNA</div>
          <div style="font-size:1.1rem;font-weight:800;color:#1e3a8a;margin-bottom:10px">
            {n['dna_label']}
          </div>
          <ul style="font-size:.8rem;color:#374151;line-height:1.7;padding-left:18px;margin:0 0 14px 0">
            {traits_li}
          </ul>
          {_narrative_block(n.get('intro', ''))}
        </div>"""

    # ── Section builder ───────────────────────────────────────────────────────
    def section(title: str, subtitle: str, rationale: str, body: str) -> str:
        rationale_html = _narrative_block(rationale) if rationale else ""
        return (
            f'<div style="margin-bottom:32px">'
            f'<div style="font-size:.95rem;font-weight:700;color:#111827;margin-bottom:2px">{title}</div>'
            f'<div style="font-size:.72rem;color:#6b7280;margin-bottom:10px">{subtitle}</div>'
            f'{rationale_html}'
            f'{body}</div>'
        )

    # ── Stock tables ──────────────────────────────────────────────────────────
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
    mom_html = _stock_table(
        momentum[:cfg["morning_brief"]["momentum_ideas"]["count"]],
        [
            ("symbol",        "Symbol"),
            ("company_name",  "Company"),
            ("sector",        "Sector"),
            ("price",         "Price"),
            ("pe",            "P/E"),
            ("eps_growth",    "EPS Gr%"),
            ("rev_growth",    "Rev Gr%"),
            ("roe",           "ROE"),
            ("market_cap_cr", "Mkt Cap"),
        ],
    )
    dip_html = _stock_table(
        dips,
        [
            ("symbol",           "Symbol"),
            ("company_name",     "Company"),
            ("sector",           "Sector"),
            ("price",            "Price"),
            ("day_change_pct",   "Yesterday"),
            ("pe",               "P/E"),
            ("roe",              "ROE"),
            ("pct_from_52w_high","vs 52W Hi"),
        ],
    )

    html = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
</head>
<body style="margin:0;padding:0;background:#f3f4f6;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif">
<table width="100%" cellpadding="0" cellspacing="0" style="background:#f3f4f6;padding:32px 0">
<tr><td align="center">
<table width="660" cellpadding="0" cellspacing="0"
       style="background:#ffffff;border-radius:16px;overflow:hidden;box-shadow:0 4px 24px rgba(0,0,0,.09)">

  <!-- Header -->
  <tr><td style="background:linear-gradient(135deg,#1e3a8a,#4f46e5);padding:28px 32px">
    <table width="100%" cellpadding="0" cellspacing="0"><tr>
      <td>
        <div style="font-size:1.45rem;font-weight:800;color:#fff;letter-spacing:-.02em">ERA Morning Brief</div>
        <div style="font-size:.82rem;color:#bfdbfe;margin-top:5px">{today_str} &nbsp;·&nbsp; Good morning, {user_name}!</div>
      </td>
      <td align="right" style="vertical-align:middle">
        <svg width="38" height="38" viewBox="0 0 36 36" fill="none" xmlns="http://www.w3.org/2000/svg">
          <rect width="36" height="36" rx="8" fill="rgba(255,255,255,0.12)"/>
          <polyline points="4,26 10,18 16,22 24,10 32,14" stroke="#f0b429" stroke-width="2.2"
                    stroke-linecap="round" stroke-linejoin="round" fill="none"/>
          <circle cx="32" cy="14" r="2.5" fill="#f0b429"/>
          <line x1="4" y1="29" x2="32" y2="29" stroke="#f0b429" stroke-width="1" opacity="0.35"/>
        </svg>
      </td>
    </tr></table>
  </td></tr>

  <!-- Body -->
  <tr><td style="padding:28px 32px">

    {macro_html}

    {dna_html}

    {_build_radar_html(radar) if radar else ""}

    {section(
        "🎯 Quality at Reasonable Price",
        "Strong fundamentals · Trading in value zone · Sorted by composite quality score",
        n.get("qarp_rationale", ""),
        qarp_html
    )}

    {section(
        "🚀 Momentum Compounders",
        "Consistent EPS + revenue growth · Low leverage",
        n.get("momentum_rationale", ""),
        mom_html
    )}

    {section(
        "📉 Yesterday's Notable Dips",
        f"Quality stocks that fell ≥{cfg['morning_brief']['yesterday_dips']['min_drop_pct']}% yesterday — potential entry opportunities",
        n.get("dips_rationale", ""),
        dip_html
    )}

  </td></tr>

  <!-- Footer -->
  <tr><td style="background:#f9fafb;padding:18px 32px;border-top:1px solid #e5e7eb">
    <div style="font-size:.7rem;color:#9ca3af;line-height:1.6">
      ERA · Indian Equity Research Assistant · Powered by Anthropic Claude<br>
      Data sourced from NSE &amp; Screener.in. This is not investment advice.
      Always consult a SEBI-registered advisor before making investment decisions.
    </div>
  </td></tr>

</table>
</td></tr></table>
</body></html>"""

    return html


# ── WhatsApp builder ──────────────────────────────────────────────────────────

def build_whatsapp(
    user_name:  str,
    macro:      list,
    qarp:       list,
    dips:       list,
    radar:      dict = None,
    narrative:  dict = None,
) -> str:
    today_str = date.today().strftime("%d %b %Y")
    n         = narrative or {}
    bullets   = n.get("whatsapp_bullets")

    # ── Use Claude-generated bullets if available ─────────────────────────────
    if bullets and len(bullets) >= 4:
        dna_label   = n.get("dna_label", "")
        dna_line    = f"You're a _{dna_label}_. Here's what matters for you today:\n" if dna_label else ""
        bullet_text = "\n".join(f"• {b}" for b in bullets[:7])

        return (
            f"🌅 *ERA Morning Brief — {today_str}*\n"
            f"Good morning, {user_name}!\n\n"
            f"{dna_line}"
            f"{bullet_text}\n\n"
            f"_Full brief in your email. Not investment advice._"
        )

    # ── Fallback: rule-based compact brief ───────────────────────────────────
    lines = [f"🌅 *ERA Morning Brief — {today_str}*", f"Good morning, {user_name}!", ""]

    if macro:
        lines.append("*📊 Macro*")
        for m in macro[:3]:
            sign = "+" if m["chg"] >= 0 else ""
            lines.append(f"  {m['arrow']} {m['label']}: {sign}{m['chg']}%")
        lines.append("")

    if radar and radar.get("stocks"):
        src = radar["source"]
        lines.append("*📊 Your Portfolio*" if src == "portfolio" else "*🔭 Your Radar*")
        for s in radar["stocks"][:3]:
            sym  = s["symbol"]
            pr   = f"₹{s['price']}" if s.get("price") else "—"
            chg  = s.get("day_chg_pct")
            chgs = f"{'+' if chg and chg >= 0 else ''}{chg}%" if chg is not None else ""
            lines.append(f"  • *{sym}* — {pr} {chgs}".strip())
        lines.append("")

    if qarp:
        lines.append("*🎯 Top QARP Ideas*")
        for s in qarp[:2]:
            lines.append(
                f"  • *{s['symbol']}* ({s.get('sector','?')[:14]}) "
                f"₹{s['price']} · PE {s['pe']}x · ROE {s['roe']}%"
            )
        lines.append("")

    if dips:
        lines.append("*📉 Watch List (Dipped Yesterday)*")
        for s in dips[:2]:
            chg = s.get("day_change_pct", 0)
            lines.append(f"  • *{s['symbol']}* {chg}% · PE {s['pe']}x · ROE {s['roe']}%")
        lines.append("")

    lines.append("_Full brief in your email. Not investment advice._")
    return "\n".join(lines)


# ── Main ──────────────────────────────────────────────────────────────────────

def run():
    cfg  = load_cfg()
    mb   = cfg["morning_brief"]

    print(f"[morning_brief] Starting — {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")

    # ── User name ─────────────────────────────────────────────────────────────
    name = _get_user_name(cfg)
    print(f"[morning_brief] User name: {name}")

    # ── Macro ─────────────────────────────────────────────────────────────────
    macro = []
    if mb["macro"]["enabled"]:
        print("[morning_brief] Fetching macro pulse…")
        macro = get_macro_pulse(mb["macro"]["indices"])
        print(f"[morning_brief] Macro: {len(macro)} indices fetched")

    # ── Stock picks ───────────────────────────────────────────────────────────
    qarp = []
    if mb["quality_ideas"]["enabled"]:
        print("[morning_brief] Fetching QARP ideas…")
        qarp = quality_at_reasonable_price(mb["quality_ideas"]["criteria"])
        print(f"[morning_brief] QARP: {len(qarp)} candidates")

    momentum = []
    if mb["momentum_ideas"]["enabled"]:
        print("[morning_brief] Fetching momentum compounders…")
        momentum = momentum_compounders(mb["momentum_ideas"]["criteria"])
        print(f"[morning_brief] Momentum: {len(momentum)} candidates")

    dips = []
    if mb["yesterday_dips"]["enabled"]:
        print("[morning_brief] Fetching yesterday's dips…")
        dips = yesterday_dip_candidates(mb["yesterday_dips"])
        print(f"[morning_brief] Dips: {len(dips)} candidates")

    # ── Log picks to recommendations DB ──────────────────────────────────────
    print("[morning_brief] Logging picks to recommendations DB…")
    _log_picks_to_db(qarp, momentum, dips)

    # ── Radar ─────────────────────────────────────────────────────────────────
    print("[morning_brief] Building personalised radar…")
    radar = get_radar_snapshot(max_stocks=8)
    print(f"[morning_brief] Radar: source={radar['source']} | {len(radar['stocks'])} stocks")

    # ── Investor DNA ──────────────────────────────────────────────────────────
    print("[morning_brief] Deriving investor DNA…")
    user_id = cfg.get("user", {}).get("email", "default")
    dna = _get_investor_dna(user_id)
    print(f"[morning_brief] DNA: has_data={dna['has_data']}, "
          f"holding={dna.get('holding_count', 0)}, "
          f"sectors={dna.get('top_sectors', [])}")

    # ── Claude narrative ──────────────────────────────────────────────────────
    print("[morning_brief] Generating personalised narrative with Claude…")
    narrative = _generate_personalised_content(
        user_name = name,
        dna       = dna,
        macro     = macro,
        qarp      = qarp,
        momentum  = momentum,
        dips      = dips,
        radar     = radar,
    )
    print(f"[morning_brief] Narrative ready — '{narrative.get('dna_label', 'n/a')}'")

    # ── Build & send ──────────────────────────────────────────────────────────
    subject = f"ERA Morning Brief — {date.today().strftime('%d %b %Y')}"
    html    = build_html(
        user_name = name,
        macro     = macro,
        qarp      = qarp,
        momentum  = momentum,
        dips      = dips,
        cfg       = cfg,
        radar     = radar,
        narrative = narrative,
        dna       = dna,
    )
    wa_text = build_whatsapp(
        user_name = name,
        macro     = macro,
        qarp      = qarp,
        dips      = dips,
        radar     = radar,
        narrative = narrative,
    )

    if mb["delivery"]["email"]:
        print("[morning_brief] Sending email…")
        send_email(subject, html)

    if mb["delivery"]["whatsapp"]:
        print("[morning_brief] Sending WhatsApp…")
        ok = send_whatsapp(wa_text)
        if not ok:
            print(
                "[morning_brief] ⚠️  WhatsApp FAILED — common causes:\n"
                "  1. Plivo 24-hr session expired: send a WhatsApp message FROM your number\n"
                "     TO the Plivo sandbox number to reopen the session window.\n"
                "  2. ALERT_WHATSAPP_TO must include country code, e.g. +919876543210\n"
                "  3. Verify PLIVO_AUTH_ID, PLIVO_AUTH_TOKEN, PLIVO_WHATSAPP_FROM in .env\n"
            )

    print(f"[morning_brief] Done — {datetime.now().strftime('%H:%M:%S')}")


if __name__ == "__main__":
    run()
