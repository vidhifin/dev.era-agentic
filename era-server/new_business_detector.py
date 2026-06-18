#!/usr/bin/env python3
"""
new_business_detector.py — populate per-company NEW-business legs at scale
=========================================================================
Finds companies that have a disclosed alternate / new business a backward-looking
DCF cannot see (semiconductor/OSAT, EV/battery, data-centre, new JV/subsidiary,
etc.), sizes it on that business's OWN peers, and writes a per-share value so the
valuation page can fold it into the DCF intrinsic value (see fair_value_gap.py).

It does NOT touch the live store. It writes CANDIDATES to
    new_business_legs_candidates.json
for human review; you promote approved entries into new_business_legs.json.
Each candidate carries its confidence, raw evidence, and peer medians so a
reviewer can sanity-check before it moves a verdict.

Pipeline
--------
0. PRE-FILTER (cheap SQL): only symbols whose ingested presentation/filing chunks
   actually mention new-business markers — keeps the LLM bill tiny.
1. EXTRACT (1 Haiku call/symbol): strict JSON — is there a genuinely NEW business,
   its capex, the company's stake, stage, and the peer set to value it against.
2. SIZE (yfinance peer medians): capex x asset-turnover x net-margin x exit-P/E
   x stake / shares  ->  a single per-share value, with a stepwise trace + sources.
3. WRITE candidates for review.

Run (server, venv with yfinance + keys in /home/ubuntu/.env):
  cd ~/era-agentic/era-server && source ../venv/bin/activate
  python3 new_business_detector.py --limit 30           # pilot
  python3 new_business_detector.py --symbols CGPOWER,DIXON,KAYNES
  python3 new_business_detector.py                       # full pre-filtered universe
"""
import argparse, json, os, re, sys, statistics as st
from datetime import date
from pathlib import Path

import duckdb

_HERE = Path(__file__).parent

# ── reuse the corpus resolver + RAG/LLM helpers already used by gap_story ──────
try:
    sys.path.insert(0, str(_HERE.parent))
    import db_config as _dbc
    _DOCS_DB = Path(_dbc.resolve_docs_db())
except Exception:
    _DOCS_DB = _HERE.parent / "era_docs.duckdb"

try:
    from doc_chat_route import _get_anthropic, HAIKU_MODEL, _embed_question, _similarity_search
    from gap_story import _retrieve_chunks, _src_label, _clip
    _OK = True
except Exception as e:
    print(f"[detector] helpers unavailable: {e}", flush=True)
    _OK = False

try:
    import yfinance as yf
except ImportError:
    yf = None

CANDIDATES_OUT = _HERE / "new_business_legs_candidates.json"

# Symbols whose chunks mention any of these are worth an LLM look. High-signal,
# rarely boilerplate. (Pre-filter only — the LLM makes the real call.)
_PREFILTER_RX = (
    r"semiconductor|\bOSAT\b|\bATMP\b|fab\b|wafer|"
    r"electric vehicle|\bEV\b|battery|gigafactory|cell manufacturing|"
    r"data cent(er|re)|hyperscale|"
    r"green hydrogen|electrolyser|renewable|solar module|"
    r"joint venture|\bJV\b|new subsidiary|incorporated[^.]{0,60}(subsidiary|private limited)|"
    r"foray|forayed into|new vertical|greenfield|defence|aerospace"
)

# Curated peer cohorts the LLM can pick by name (it may also propose tickers).
PEER_COHORTS = {
    "global_osat":   ["AMKR", "ASX", "IMOS", "6239.TW"],
    "ev_battery":    ["TSLA", "BYDDY", "CATL.SW", "QS"],
    "data_centre":   ["EQIX", "DLR", "SRVR"],
    "solar_module":  ["FSLR", "CSIQ", "JKS"],
    "green_h2":      ["PLUG", "BE", "NEL.OL"],
    "defence":       ["LMT", "RTX", "BA"],
}

SONNET = "claude-sonnet-4-6"

# Pilot preset — liquid large- and mid-caps that plausibly trade above DCF and may
# carry a new business. The CMP >= gap-min x DCF IV test decides who actually runs.
PRESET_LARGE = ["ADANIENT", "TRENT", "DMART", "TITAN", "TATAPOWER"]
PRESET_MID   = ["KAYNES", "DIXON", "SYRMA", "AMBER", "DATAPATTNS"]


def _dcf_gap(symbol: str):
    """Pure DCF IV + live CMP for a symbol via the valuation engine. Returns
    {dcf_iv, cmp, ratio} or None. This is the gap-first screen (CMP vs DCF IV)."""
    try:
        for _p in (str(_HERE.parent / "equity_analyst"), str(_HERE.parent), str(_HERE)):
            if _p not in sys.path:
                sys.path.insert(0, _p)
        from local_db_fetcher import LocalDBFetcher
        from equity_analyst import (FinancialDataExtractor, classify_company,
                                    VALUATION_METHODS, run_all_models,
                                    select_models_with_rationale)
        raw = LocalDBFetcher(symbol).fetch()
        cmp = (raw.get("key_metrics") or {}).get("current_price")
        ctype = classify_company(raw["company_info"])
        ext = FinancialDataExtractor(raw)
        sel = select_models_with_rationale(ext, ctype, raw)
        methods = sel.get("selected") or VALUATION_METHODS.get(ctype, ["DCF"])
        results = run_all_models(ext, ctype, methods)
        dcf = next((r for r in results if r.method in ("DCF", "Bank FCFE DCF")), None)
        if not dcf or not cmp or not dcf.iv:
            return None
        return {"dcf_iv": round(dcf.iv, 1), "cmp": round(cmp, 1), "ratio": cmp / dcf.iv}
    except Exception as e:
        print(f"  [{symbol}] gap screen error: {e}", flush=True)
        return None

_SYSTEM = """You are an equity analyst screening Indian companies for a NEW or ALTERNATE
business line that a standard discounted-cash-flow model cannot value yet — because
it is pre-revenue, recently announced, or a separate joint venture/subsidiary.

You are given verbatim excerpts from the company's own investor presentations and
filings. Decide, using ONLY these excerpts, whether the company has such a new business.

A qualifying NEW business is something MATERIALLY DIFFERENT from the core operations,
with a concrete commitment in the documents — e.g. a semiconductor/OSAT fab, an EV or
battery-cell plant, a data-centre build-out, a green-hydrogen unit, a defence/aerospace
foray, or a newly incorporated JV/subsidiary with disclosed capex. Ordinary capacity
expansion of the EXISTING business does NOT qualify.

CRITICAL — only flag a new business when MOST of its value is still in the FUTURE: the
plant/capacity is being built or is in early ramp and large spending is still ahead. This
is true EVEN IF the business already books some small early revenue (e.g. a fab that just
started with tiny sales but is ramping to many times that). Do NOT flag a business that is
already MATURE and running at full scale — its earnings are already in the company's
financials, so counting it again would double-count. Set "stage" accordingly:
  "pre-revenue" = not earning yet
  "ramping"     = early, small sales today, growing toward a much bigger build-out
  "scaled"      = already mature / at full scale (in this case set has_new_business=false)

Return STRICT JSON, no markdown:
{
 "has_new_business": true/false,
 "label": "short name, e.g. 'Semiconductor (OSAT)'",
 "description": "one sentence on what it is",
 "capex_cr": number or null,          // total disclosed project cost / investment / capital outlay for the new business, Rs crore. ANY of these phrasings count: "investment of Rs X cr", "project cost", "capital outlay", "Rs X crore facility/fab/plant", "total outlay". Convert "Rs X,XXX crore" to the number X,XXX. If a range, take the upper figure.
 "stake_pct": number or null,         // company's % ownership of the venture (100 if wholly-owned)
 "stage": "pre-revenue | ramping | scaled",
 "peer_cohort": one of ["global_osat","ev_battery","data_centre","solar_module","green_h2","defence","other"],
 "peer_tickers": ["TICKER", ...],     // if peer_cohort is "other", suggest 2-4 listed peers (yfinance tickers)
 "story": "3-5 sentence grounded narrative of the new business built from the excerpts: what it is, the investment/capacity, the stake, partners, and timeline — using ONLY facts in the excerpts",
 "evidence_quote": "<=200 chars verbatim from the excerpts that proves it",
 "confidence": 0.0-1.0
}
Rules:
- has_new_business=false unless the excerpts clearly support a distinct new business.
- Never invent a number. If capex or stake isn't in the excerpts, use null.
- Keep every number exactly as written in the excerpts."""


# era_docs.duckdb is large and the box is memory-constrained (prod + dev + workers
# resident). Cap DuckDB RAM and let it SPILL to disk so a big scan can't OOM-kill us.
_DDB_SPILL = os.environ.get("DDB_SPILL_DIR", "/tmp/ddb_spill")
_DDB_MEM   = os.environ.get("DDB_MEM_LIMIT", "512MB")


def _connect_docs():
    os.makedirs(_DDB_SPILL, exist_ok=True)
    return duckdb.connect(str(_DOCS_DB), read_only=True, config={
        "memory_limit": _DDB_MEM, "threads": "1", "temp_directory": _DDB_SPILL,
    })


def _candidate_symbols(limit=None, only=None):
    """Symbols whose ingested chunks hit the pre-filter (or an explicit list)."""
    con = _connect_docs()
    try:
        if only:
            syms = [s.strip().upper() for s in only if s.strip()]
            q = ("SELECT DISTINCT symbol FROM doc_chunks WHERE upper(symbol) = ANY(?) ")
            rows = con.execute(q, [syms]).fetchall()
        else:
            rows = con.execute(
                "SELECT DISTINCT symbol FROM doc_chunks "
                "WHERE regexp_matches(text, ?, 'i') ORDER BY symbol",
                [_PREFILTER_RX]).fetchall()
    finally:
        con.close()
    syms = [r[0] for r in rows]
    return syms[:limit] if limit else syms


def _capex_chunks(symbol: str, limit: int = 6):
    """Pull chunks that carry a rupee investment figure next to a new-business term,
    straight from SQL — guarantees the capex sentence is in the evidence even when
    semantic ranking under-weights it."""
    con = _connect_docs()
    try:
        rows = con.execute(
            "SELECT dc.text FROM doc_chunks dc JOIN doc_registry dr ON dc.doc_id = dr.doc_id "
            "WHERE dc.symbol = ? AND dr.status = 'ingested' "
            "  AND regexp_matches(dc.text, '(?i)(rs\\.?|₹|inr)\\s?[0-9][0-9,]*\\s?(cr|crore|bn|billion|lakh crore)') "
            "  AND regexp_matches(dc.text, '(?i)(invest|capex|capital expenditure|project cost|outlay|"
            "semiconductor|osat|atmp|fab|wafer|joint venture|gigafact|battery|data cent|greenfield)') "
            "ORDER BY (dr.doc_type = 'presentation') DESC, dc.chunk_idx LIMIT ?",
            [symbol, limit]).fetchall()
    except Exception as e:
        print(f"  [{symbol}] capex-chunk pull error: {e}", flush=True)
        rows = []
    finally:
        con.close()
    return [r[0] for r in rows]


def _parse_json(txt: str):
    t = (txt or "").strip()
    if t.startswith("```"):
        t = t.lstrip("`")
        if t[:4].lower() == "json":
            t = t[4:]
    i, j = t.find("{"), t.rfind("}")
    if i >= 0 and j > i:
        t = t[i:j + 1]
    try:
        return json.loads(t)
    except Exception:
        return None


def _extract(symbol: str, model: str):
    """One LLM call → new-business extraction dict (or None)."""
    # Pull broadly from ALL of the company's ingested documents (annual reports,
    # concalls, corporate announcements, presentations) — the new-business facts
    # are scattered across them, so cast a wide net with several retrieval angles.
    chunks = list(_retrieve_chunks(symbol) or [])
    _EXTRA_QUERIES = [
        "total investment, project cost or capital outlay for the new business or facility, in rupees crore",
        "company's shareholding or equity stake percentage in the new joint venture or subsidiary",
        "production capacity, commissioning timeline and commercial start of the new plant or facility",
        "anchor customers, technology partners and offtake agreements for the new business",
    ]
    seen_ids = {c.get("chunk_id") for c in chunks}
    for q in _EXTRA_QUERIES:
        try:
            emb, _ = _embed_question(q)
            for h in _similarity_search(symbol, emb, top_k=5):
                if h.get("chunk_id") in seen_ids:
                    continue
                seen_ids.add(h.get("chunk_id"))
                chunks.append(h)
        except Exception:
            continue

    ev, seen = [], set()
    for c in chunks[:28]:
        txt = c.get("text") or ""
        ev.append(f"[{_src_label(c)}] {_clip(txt, 650)}")
        seen.add(txt[:80])
    # Guarantee any rupee investment sentence is present (semantic ranking misses it).
    for txt in _capex_chunks(symbol):
        if txt[:80] in seen:
            continue
        ev.append(f"[Filing — investment figure] {_clip(txt, 650)}")
        seen.add(txt[:80])
    if not ev:
        return None, []
    evidence = "\n".join(ev)
    client = _get_anthropic()
    try:
        resp = client.messages.create(
            model=model, max_tokens=1100, system=_SYSTEM,
            messages=[{"role": "user",
                       "content": f"<EXCERPTS>\n{evidence}\n</EXCERPTS>\n\nReturn the JSON now."}],
        )
        out = _parse_json(resp.content[0].text)
    except Exception as e:
        print(f"  [{symbol}] extract error: {e}", flush=True)
        return None, chunks
    return out, chunks


def _median(xs):
    xs = [x for x in xs if isinstance(x, (int, float))]
    return st.median(xs) if xs else None


def _pull_peer(ticker: str) -> dict:
    tk = yf.Ticker(ticker)
    info = {}
    try:
        info = tk.info or {}
    except Exception:
        pass
    nm, pe = info.get("profitMargins"), info.get("trailingPE")
    rev, ni = info.get("totalRevenue"), info.get("netIncomeToCommon")
    ta = None
    try:
        bs = tk.balance_sheet
        for k in ("Total Assets", "TotalAssets"):
            if k in bs.index:
                ta = float(bs.loc[k].iloc[0]); break
    except Exception:
        pass
    if nm is None and rev and ni:
        nm = ni / rev
    return {"ticker": ticker, "net_margin": nm,
            "asset_turnover": (rev / ta) if (rev and ta) else None, "pe": pe}


def _shares_cr(symbol: str):
    """Shares outstanding in crore, via yfinance (.NS then .BO)."""
    if not yf:
        return None
    for suf in (".NS", ".BO"):
        try:
            so = (yf.Ticker(symbol + suf).info or {}).get("sharesOutstanding")
            if so:
                return so / 1e7
        except Exception:
            continue
    return None


def _size(symbol: str, ext: dict):
    """Turn an extraction into a per-share value + stepwise trace, on peer medians."""
    capex = ext.get("capex_cr")
    stake = (ext.get("stake_pct") or 100) / 100.0
    if not capex or capex <= 0:
        return None, "no disclosed capex"
    cohort = ext.get("peer_cohort") or "other"
    # Only auto-size against VETTED peer cohorts. If the model fell back to "other"
    # it guessed the peer tickers itself (often wrong/made-up), so we don't trust a
    # number from them — leave it for human review instead of fabricating a value.
    if cohort not in PEER_COHORTS:
        return None, "needs real peers (auto-suggested ones not vetted)"
    peers = PEER_COHORTS[cohort]
    if not yf:
        return None, "yfinance unavailable"

    pdata = [_pull_peer(p) for p in peers]
    m_ato = _median([d["asset_turnover"] for d in pdata])
    m_nm  = _median([d["net_margin"]     for d in pdata])
    m_pe  = _median([d["pe"]             for d in pdata])
    if not (m_ato and m_nm and m_pe):
        return None, f"incomplete peer medians (ato={m_ato}, nm={m_nm}, pe={m_pe})"

    shares = _shares_cr(symbol)
    if not shares:
        return None, "no share count"

    revenue = capex * m_ato
    profit  = revenue * m_nm
    equity  = profit * m_pe
    co_eq   = equity * stake
    per_sh  = co_eq / shares
    if per_sh <= 0:
        return None, "non-positive value"

    label = ext.get("label", "New business")
    peers_used = [d["ticker"] for d in pdata]
    steps = [
        {"label": "Plant investment to steady-state revenue",
         "formula": f"Rs {capex:,.0f} cr x {m_ato:.2f}x peer asset turnover",
         "value": f"Rs {revenue:,.0f} cr revenue",
         "note": "Revenue the investment can generate once fully ramped, using how much revenue the peer set earns per rupee of assets.",
         "source": f"Capex Rs {capex:,.0f} cr: company filings/presentation. Asset turnover {m_ato:.2f}x: median of peers {', '.join(peers_used)} (yfinance)."},
        {"label": "Revenue to net profit",
         "formula": f"Rs {revenue:,.0f} cr x {m_nm*100:.1f}% peer net margin",
         "value": f"Rs {profit:,.0f} cr profit",
         "note": "Applying the peer set's typical net margin.",
         "source": f"Net margin {m_nm*100:.1f}%: median of peers {', '.join(peers_used)} (yfinance)."},
        {"label": "Profit to business value",
         "formula": f"Rs {profit:,.0f} cr x {m_pe:.1f}x peer exit P/E",
         "value": f"Rs {equity:,.0f} cr",
         "note": "Value of the whole new business on the earnings multiple peers trade at.",
         "source": f"Exit P/E {m_pe:.1f}x: trailing P/E median of peers {', '.join(peers_used)} (yfinance)."},
        {"label": "Company's share of the business",
         "formula": f"Rs {equity:,.0f} cr x {stake*100:.0f}% stake",
         "value": f"Rs {co_eq:,.0f} cr",
         "note": "The company's disclosed ownership of the venture.",
         "source": f"Stake {stake*100:.0f}%: company disclosure."},
        {"label": "Per share",
         "formula": f"Rs {co_eq:,.0f} cr / {shares:,.0f} cr shares",
         "value": f"Rs {per_sh:,.0f} / share",
         "note": "Spread across all shares, added on top of the core DCF value.",
         "source": f"Share count ~{shares:,.0f} cr: yfinance."},
    ]
    leg = {
        "label": label,
        "per_share": round(per_sh),
        "method": f"{cohort} peer build-up",
        "basis": f"Disclosed capex valued on {cohort.replace('_', ' ')} peer economics (asset turnover x net margin x exit P/E), at the company's stake",
        "stage": ext.get("stage", "pre-revenue"),
        "peers": peers_used,
        "story": ext.get("story", ""),
        "evidence": ext.get("evidence_quote", ""),
        "simple": (f"We value this new {label} business the way the market values comparable "
                   f"listed peers. At full capacity it could earn ~Rs {profit:,.0f} cr a year; on "
                   f"those peers' multiples, the company's stake works out to about Rs {per_sh:,.0f} "
                   f"per share on top of the core business."),
        "steps": steps,
        "updated": str(date.today()),
        "_review": {
            "confidence": ext.get("confidence"),
            "capex_cr": capex, "stake_pct": ext.get("stake_pct"),
            "shares_cr": round(shares, 2),
            "peer_medians": {"asset_turnover": round(m_ato, 3),
                             "net_margin": round(m_nm, 4), "exit_pe": round(m_pe, 1)},
            "description": ext.get("description", ""),
        },
    }
    return leg, None


def main():
    if not _OK:
        print("RAG/LLM helpers not importable — run inside era-server with keys set.")
        sys.exit(1)
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--symbols", default=None, help="comma-separated; bypasses the pre-filter")
    ap.add_argument("--preset", default=None, choices=["pilot"],
                    help="pilot = 5 large + 5 mid caps, gap-screened")
    ap.add_argument("--gap-first", action="store_true",
                    help="keep only symbols with CMP >= gap-min x DCF IV before detecting")
    ap.add_argument("--gap-min", type=float, default=1.30)
    ap.add_argument("--model", default="haiku", choices=["haiku", "sonnet"])
    ap.add_argument("--min-confidence", type=float, default=0.55)
    args = ap.parse_args()
    model = SONNET if args.model == "sonnet" else HAIKU_MODEL

    if args.preset == "pilot":
        syms = PRESET_LARGE + PRESET_MID
        args.gap_first = True
    elif args.symbols:
        syms = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    else:
        syms = _candidate_symbols(limit=args.limit, only=None)

    # ── Gap-first screen: keep only CMP >= gap-min x DCF IV ──────────────────
    if args.gap_first:
        print(f"Gap screen — keep CMP >= {args.gap_min:.2f} x DCF IV\n", flush=True)
        print(f"  {'symbol':<12}{'DCF IV':>10}{'CMP':>10}{'CMP/DCF':>10}   status", flush=True)
        passed = []
        for s in syms:
            g = _dcf_gap(s)
            if not g:
                print(f"  {s:<12}{'—':>10}{'—':>10}{'—':>10}   no data", flush=True)
                continue
            ok = g["ratio"] >= args.gap_min
            print(f"  {s:<12}{g['dcf_iv']:>10}{g['cmp']:>10}{g['ratio']:>9.2f}x   "
                  f"{'PASS' if ok else 'skip'}", flush=True)
            if ok:
                passed.append(s)
        syms = passed
        print(f"\n{len(syms)} of the set pass the gap screen → detecting new business.\n", flush=True)

    print(f"Screening {len(syms)} symbols with {model}\n", flush=True)

    out = {}
    if CANDIDATES_OUT.exists():
        try:
            out = json.load(open(CANDIDATES_OUT))
        except Exception:
            out = {}

    kept = skipped = 0
    for i, sym in enumerate(syms, 1):
        ext, _ = _extract(sym, model)
        if not ext or not ext.get("has_new_business"):
            skipped += 1
            print(f"[{i}/{len(syms)}] {sym:<12} no new business", flush=True)
            continue
        conf = ext.get("confidence") or 0
        if conf < args.min_confidence:
            skipped += 1
            print(f"[{i}/{len(syms)}] {sym:<12} low confidence {conf:.2f} ({ext.get('label')})", flush=True)
            continue
        # Skip already-mature businesses — they're already in the financials, so
        # adding a peer leg would double-count.
        if (ext.get("stage") or "").lower() in ("scaled", "mature", "fully ramped", "fully-ramped"):
            skipped += 1
            print(f"[{i}/{len(syms)}] {sym:<12} skip — '{ext.get('label')}' already mature (already in the numbers)", flush=True)
            continue
        leg, why = _size(sym, ext)
        if not leg:
            # New business found but not auto-sizable (usually no capex in the docs).
            # Still write a candidate WITH the story so a reviewer can supply the
            # missing number — the detector never fabricates it.
            out[sym.upper()] = {
                "label": ext.get("label", "New business"),
                "per_share": None,
                "needs_review": why,
                "stage": ext.get("stage", ""),
                "peer_cohort": ext.get("peer_cohort", ""),
                "peers": PEER_COHORTS.get(ext.get("peer_cohort"), ext.get("peer_tickers", [])),
                "story": ext.get("story", ""),
                "evidence": ext.get("evidence_quote", ""),
                "_review": {"confidence": conf, "capex_cr": ext.get("capex_cr"),
                            "stake_pct": ext.get("stake_pct"), "description": ext.get("description", "")},
                "updated": str(date.today()),
            }
            skipped += 1
            print(f"[{i}/{len(syms)}] {sym:<12} ~ {ext.get('label')} — needs capex ({why})", flush=True)
            json.dump(out, open(CANDIDATES_OUT, "w"), indent=2, ensure_ascii=False)
            continue
        out[sym.upper()] = leg
        kept += 1
        print(f"[{i}/{len(syms)}] {sym:<12} ✓ {leg['label']} = Rs {leg['per_share']}/sh "
              f"(conf {conf:.2f})", flush=True)
        json.dump(out, open(CANDIDATES_OUT, "w"), indent=2, ensure_ascii=False)

    print(f"\nDone. kept={kept}  skipped={skipped}  →  {CANDIDATES_OUT}", flush=True)
    print("Review the file, then move approved entries into new_business_legs.json.", flush=True)


if __name__ == "__main__":
    main()
