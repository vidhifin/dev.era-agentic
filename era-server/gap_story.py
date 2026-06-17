"""
gap_story.py — the "Why the gap?" narrative engine
===================================================
Generates a grounded, cited STORY explaining WHY Intrynsic's intrinsic value differs
from the market price. Deterministic evidence-gathering + RAG synthesis.

Sources (ALL internal — no external data, no hallucination):
  • Hard numbers from the valuation/financials (capex %, revenue CAGR, IV/CMP gap)
  • Semantically-retrieved chunks from era_docs.doc_chunks (annual reports,
    concalls, corporate announcements) — reuses doc_chat_route's vector search
  • Structured facts: promise_vs_delivery, forward_outlook, order_company_summary
  • Sector market context: macro_sector_analysis (IMF / RBI / Economic Survey)

The LLM only ever sees the assembled EVIDENCE block and is forbidden from adding
any fact not present in it. Output is strict JSON; numbers are passed verbatim.
A balanced "risks" section is mandatory (decision support, never buy/sell advice).

Cached per symbol in the shared `gap_stories` Postgres table (see
db.engine.resolve_cache_url) — shared across the dev+prod API processes.
"""

import os
import re
import json
import hashlib
from pathlib import Path

import duckdb

# Chunks describing a NEW business line / JV / vertical — the optionality the
# DCF cannot capture and a frequent reason for a market premium.
_DIVERSIFY_RX = re.compile(
    r"semiconductor|OSAT|ATMP|silicon|joint venture|\bJV\b|new subsidiar|foray|"
    r"diversif|new vertical|incorporated .* (?:subsidiary|company)|entered into|Renesas|Sanand",
    re.I,
)

# Tighter, high-signal pattern for the keyword backfill — genuine new-business
# markers that are rarely boilerplate, so the evidence never misses a material
# new vertical that semantic ranking happened to under-weight.
_BACKFILL_RX = (
    r"semiconductor|\bOSAT\b|forayed into|foray into|joint venture|greenfield|"
    r"new vertical|incorporated[^.]{0,60}(subsidiary|private limited)"
)

# ── Reuse retrieval + LLM client from doc_chat_route ──────────────────────────
try:
    from doc_chat_route import (
        _embed_question, _similarity_search, _get_anthropic, HAIKU_MODEL,
    )
    _RAG_OK = True
except Exception as _e:  # pragma: no cover
    _RAG_OK = False
    print(f"[gap_story] doc_chat helpers unavailable: {_e}", flush=True)

try:
    from macro_analysis_route import _slug_to_name      # sector slug → macro name
except Exception:
    def _slug_to_name(slug: str) -> str:                # fallback
        return (slug or "").replace("_", " ").title()

_HERE     = Path(__file__).parent
try:                                                   # shared corpus via the single resolver
    import sys as _sys
    _sys.path.insert(0, str(_HERE.parent))
    import db_config as _dbc
    _DOCS_DB = Path(_dbc.resolve_docs_db())            # read-only → shared era_docs.duckdb
except Exception:
    _DOCS_DB = _HERE.parent / "era_docs.duckdb"        # fallback: checkout symlink

SONNET_MODEL   = "claude-sonnet-4-6"
STORY_MODEL    = os.getenv("GAP_STORY_MODEL", "sonnet").lower()  # 'haiku' | 'sonnet'
STORY_TTL_DAYS = 14
MAX_TOKENS_OUT = 2200     # room for a comprehensive 4-7 section story
MIN_SIM        = 0.22     # drop weak semantic matches

# Semantic retrieval facets — phrased as natural questions for the embedder.
_RETRIEVAL_QUERIES = [
    "diversification into a new business such as semiconductor or OSAT; new growth engine and future optionality",
    "capacity expansion and capital expenditure into new plants, facilities and equipment",
    "order book, order intake and backlog growth providing forward revenue visibility",
    "debt-free balance sheet, return on capital employed, margins and financial strength",
    "industry outlook, market opportunity, demand drivers and government policy support",
]

# ══════════════════════════════════════════════════════════════════════════════
#  Cache (shared Postgres table — see db.engine.resolve_cache_url)
# ══════════════════════════════════════════════════════════════════════════════
def _numbers_hash(numbers: dict) -> str:
    keys = ("iv_avg", "current_price", "capex_pct_latest", "rev_cagr", "implied_growth")
    blob = "|".join(f"{k}={numbers.get(k)}" for k in keys)
    return hashlib.sha256(blob.encode()).hexdigest()[:16]


def _get_cached(symbol: str, numbers_hash: str):
    """Return the cached story dict if a fresh, matching-hash row exists.

    Freshness (TTL) is enforced in SQL so there is no timestamp parsing here.
    Any DB error degrades to a cache miss — never propagates to the caller.
    """
    from sqlalchemy import select, func
    from db.engine import CacheSessionLocal
    from db.models import GapStory
    try:
        with CacheSessionLocal() as s:
            row = s.execute(
                select(GapStory.story_json).where(
                    GapStory.symbol == symbol,
                    GapStory.numbers_hash == numbers_hash,
                    GapStory.computed_at
                    > func.now() - func.make_interval(0, 0, 0, STORY_TTL_DAYS),
                )
            ).first()
    except Exception as e:
        print(f"[gap_story] cache get error: {e}", flush=True)
        return None
    if not row:
        return None
    try:
        return json.loads(row[0])
    except Exception:
        return None


def _save_cached(symbol: str, numbers_hash: str, model: str, story: dict):
    """Upsert the story for a symbol (one row per symbol, latest wins)."""
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    from sqlalchemy import func
    from db.engine import CacheSessionLocal
    from db.models import GapStory
    try:
        with CacheSessionLocal() as s:
            stmt = pg_insert(GapStory).values(
                symbol=symbol, numbers_hash=numbers_hash, model=model,
                story_json=json.dumps(story),
            )
            stmt = stmt.on_conflict_do_update(
                index_elements=["symbol"],
                set_={
                    "numbers_hash": stmt.excluded.numbers_hash,
                    "model": stmt.excluded.model,
                    "story_json": stmt.excluded.story_json,
                    "computed_at": func.now(),
                },
            )
            s.execute(stmt)
            s.commit()
    except Exception as e:
        print(f"[gap_story] cache save error: {e}", flush=True)


# ══════════════════════════════════════════════════════════════════════════════
#  Evidence gathering
# ══════════════════════════════════════════════════════════════════════════════
def _loadj(s):
    try:
        return json.loads(s) if isinstance(s, str) else (s or [])
    except Exception:
        return []


def _clip(t: str, n: int) -> str:
    t = " ".join((t or "").split())
    return t if len(t) <= n else t[:n] + " …"


def _src_label(c: dict) -> str:
    dt = (c.get("doc_type") or "").lower()
    fy = c.get("fiscal_year")
    if dt == "annual_report":
        return f"Annual Report FY{fy}" if fy else "Annual Report"
    if dt == "concall":
        return "Concall"
    if dt == "corp_ann":
        return "Corporate Announcement"
    return c.get("label") or dt or "Filing"


def _retrieve_chunks(symbol: str, max_total: int = 16) -> list:
    seen, out = set(), []
    for q in _RETRIEVAL_QUERIES:
        try:
            emb, _ = _embed_question(q)
            hits = _similarity_search(symbol, emb, top_k=4)
        except Exception as e:
            print(f"[gap_story] retrieval error ({symbol}): {e}", flush=True)
            continue
        for h in hits:
            cid = h.get("chunk_id")
            if cid in seen:
                continue
            if (h.get("score") or 0) < MIN_SIM:
                continue
            seen.add(cid)
            out.append(h)
    sem = out[:max_total]
    seen_ids = {c.get("chunk_id") for c in sem}
    # Keyword backfill: guarantee genuinely material new-business / diversification
    # chunks are present even when semantic ranking under-weights them (e.g. an
    # OSAT/JV passage out-ranked by generic strategy chunks). Completes the EVIDENCE;
    # the model still decides what, if anything, to write about it.
    return sem + _keyword_backfill(symbol, seen_ids, limit=5)


def _keyword_backfill(symbol: str, exclude_ids: set, limit: int = 5) -> list:
    """Pull high-signal new-business chunks straight from doc_chunks (bypassing
    semantic ranking). Read-only; 'ingested' docs only."""
    try:
        con = duckdb.connect(str(_DOCS_DB), read_only=True)
    except Exception:
        return []
    rows = []
    try:
        rows = con.execute(
            "SELECT dc.chunk_id, dc.doc_type, dc.chunk_idx, dc.text, "
            "       dr.label, dr.fiscal_year, dr.doc_date "
            "FROM doc_chunks dc JOIN doc_registry dr ON dc.doc_id = dr.doc_id "
            "WHERE dc.symbol = ? AND dr.status = 'ingested' "
            "  AND regexp_matches(dc.text, ?, 'i') "
            # Prioritise the chunks carrying concrete specifics (JV partners, location,
            # subsidiary name, approval body) so the story can name them.
            "ORDER BY regexp_matches(dc.text, "
            "  'Renesas|Stars Microelectronics|CG Semi|MeitY|Sanand|foundation stone|"
            "joint venture', 'i') DESC, "
            "  (dc.doc_type='annual_report') DESC, dc.chunk_idx LIMIT 25",
            [symbol, _BACKFILL_RX]).fetchall()
    except Exception as e:
        print(f"[gap_story] backfill error: {e}", flush=True)
    finally:
        con.close()
    out = []
    for r in rows:
        if r[0] in exclude_ids:
            continue
        out.append({"chunk_id": r[0], "doc_type": r[1], "chunk_idx": r[2], "text": r[3],
                    "label": r[4], "fiscal_year": r[5], "doc_date": r[6],
                    "score": None, "pool": "keyword"})
        if len(out) >= limit:
            break
    return out


def _read_structured(symbol: str, sector: str) -> dict:
    facts = {"promises": [], "guidance": None, "order_book": None, "macro": None}
    try:
        con = duckdb.connect(str(_DOCS_DB), read_only=True)
    except Exception as e:
        print(f"[gap_story] era_docs open error: {e}", flush=True)
        return facts
    try:
        try:
            pr = con.execute(
                "SELECT metric, target, promise_text, status FROM promise_vs_delivery WHERE symbol=?",
                [symbol]).fetchall()
            facts["promises"] = [{"metric": r[0], "target": r[1], "text": r[2], "status": r[3]} for r in pr]
        except Exception:
            pass
        try:
            fo = con.execute(
                "SELECT outlook, guidance, highlights, transcript_date FROM forward_outlook "
                "WHERE symbol=? ORDER BY transcript_date DESC LIMIT 1", [symbol]).fetchall()
            if fo:
                facts["guidance"] = {
                    "outlook":    fo[0][0],
                    "highlights": _loadj(fo[0][2]),
                    "date":       str(fo[0][3]) if fo[0][3] else None,
                }
        except Exception:
            pass
        try:
            ob = con.execute(
                "SELECT latest_order_book_cr, latest_book_date, inflow_2025_cr, inflow_2026_cr "
                "FROM order_company_summary WHERE symbol=?", [symbol]).fetchall()
            if ob and ob[0][0]:
                facts["order_book"] = {
                    "latest_cr":    ob[0][0],
                    "date":         str(ob[0][1]) if ob[0][1] else None,
                    "inflow_2025":  ob[0][2],
                    "inflow_2026":  ob[0][3],
                }
        except Exception:
            pass
        try:
            name = _slug_to_name(sector or "")
            mr = con.execute(
                "SELECT analysis, key_points, sources_used FROM macro_sector_analysis "
                "WHERE lower(sector)=lower(?) LIMIT 1", [name]).fetchall()
            if not mr and name:
                fw = name.split()[0] if name.split() else name
                mr = con.execute(
                    "SELECT analysis, key_points, sources_used FROM macro_sector_analysis "
                    "WHERE lower(sector) LIKE lower(?) LIMIT 1", [f"%{fw}%"]).fetchall()
            if mr:
                facts["macro"] = {"analysis": mr[0][0], "key_points": _loadj(mr[0][1]),
                                  "sources": _loadj(mr[0][2])}
        except Exception:
            pass
    finally:
        con.close()
    return facts


# ══════════════════════════════════════════════════════════════════════════════
#  Prompt + synthesis
# ══════════════════════════════════════════════════════════════════════════════
_SYSTEM = """You are an equity-research writer for Intrynsic, an Indian stock-analysis platform.
Write a SHORT, honest, decision-useful narrative explaining WHY the market price of {company}
differs from Intrynsic's computed intrinsic value (IV). A user is staring at "IV well below price"
and is confused — your job is to reconcile that gap in plain English so they can decide for themselves.

ABSOLUTE RULES (a violation makes the output unusable):
- Use ONLY facts present in the EVIDENCE block. Do NOT add any number, market-size figure,
  client name, percentage, or claim that is not in the evidence. If you don't have it, omit it.
- Never use outside knowledge or estimates. No invented TAM. If the evidence only supports a
  qualitative point, keep it qualitative.
- Keep every number EXACTLY as written in the evidence. Do not recompute or re-round.
- Cite each section's basis in its "sources" array using the labels shown in the evidence
  (e.g. "Annual Report FY2024", "Concall", "Order data", "Sector macro", "Financials").
- This is DECISION SUPPORT, never a recommendation. Do NOT say buy/sell/hold. You MUST include
  a balanced "risks" section describing what could make the thesis fail.
- If evidence is thin, say so plainly instead of inventing.
- Be COMPREHENSIVE: identify and explain EVERY material reason the evidence supports for the gap
  — strategic, operational, financial, and sector/market. Do NOT omit a significant, evidence-
  backed driver just to keep the story short or to highlight one "main" reason. Each distinct
  driver gets its own section.
- A reason can be FORWARD-LOOKING or QUALITATIVE: a new business line, joint venture, new
  subsidiary, strategic initiative or optionality that the market may already be pricing even
  though it has not yet appeared in revenue or cash flow is a legitimate driver of the gap —
  precisely the kind of thing a backward-looking DCF cannot value. Include such items (clearly
  noting they are early-stage / pre-revenue) rather than excluding them for lacking a number.
  Treat them neither as forced nor as droppable: if the evidence shows them, they belong.
- Where the evidence allows, connect a number to its cause rather than stating it in isolation
  (e.g. explain what a spike in capex is being spent on, if the documents say so).

OUTPUT — strict JSON only, no markdown fences, this exact schema:
{
 "thesis": "2-4 sentence hook that reconciles the IV-vs-price gap in plain English",
 "sections": [
   {"heading": "short heading (<=6 words)", "body": "2-5 grounded sentences", "sources": ["Annual Report FY2024"]}
 ],
 "risks": "3-5 sentences: what could break this thesis (balanced, grounded)",
 "bottom_line": "1-2 sentences framing the gap for the user, WITHOUT advising buy/sell"
}
Write one section per material driver — typically 4 to 7. Order them in whatever sequence tells
the clearest story; do not artificially elevate or omit any evidence-backed reason."""


def _evidence_block(company: str, numbers: dict, chunks: list, facts: dict) -> str:
    L = ["<EVIDENCE>", "## HARD NUMBERS  [Financials]"]
    num_labels = [
        ("iv_avg",            "Intrynsic intrinsic value (blended), ₹/share"),
        ("current_price",     "Current market price, ₹/share"),
        ("gap_pct",           "Market price vs IV gap, %"),
        ("capex_pct_latest",  "Capex as % of operating cash flow (latest year)"),
        ("capex_pct_avg",     "Capex as % of operating cash flow (3-yr avg)"),
        ("rev_cagr",          "Revenue CAGR, % (5-yr)"),
        ("implied_growth",    "Reverse-DCF: FCF growth the current price implies, %/yr"),
        ("roe",               "Return on equity, %"),
        ("fcf_median",        "Median free cash flow last 5 yrs, ₹ Cr"),
        ("debt",              "Total debt, ₹ Cr"),
    ]
    for k, lbl in num_labels:
        v = numbers.get(k)
        if v is not None:
            L.append(f"- {lbl}: {v}")

    if facts.get("promises"):
        L.append("\n## MANAGEMENT COMMITMENTS  [Annual Report]  (promise vs delivery)")
        for p in facts["promises"][:8]:
            L.append(f'- {p.get("metric")}: target={p.get("target")} | status={p.get("status")} '
                     f'| "{_clip(p.get("text") or "", 220)}"')

    g = facts.get("guidance")
    if g and (g.get("outlook") or g.get("highlights")):
        L.append("\n## MANAGEMENT GUIDANCE  [Concall]  (latest earnings call)")
        if g.get("outlook"):
            L.append(f"- Outlook: {g['outlook']}")
        for h in (g.get("highlights") or [])[:6]:
            L.append(f"- {h}")

    ob = facts.get("order_book")
    if ob and ob.get("latest_cr"):
        L.append("\n## ORDER BOOK  [Order data]")
        L.append(f"- Latest order book: ₹{ob['latest_cr']} Cr (as of {ob.get('date')})")
        if ob.get("inflow_2026"):
            L.append(f"- Recent annual inflow: ₹{ob['inflow_2026']} Cr")

    m = facts.get("macro")
    if m and m.get("analysis"):
        srcs = [str(s) for s in (m.get("sources") or []) if s]
        lbl = ("Sector macro: " + ", ".join(srcs[:5])) if srcs else "Sector macro"
        L.append(f"\n## SECTOR / MARKET CONTEXT  [{lbl}]")
        L.append(_clip(m["analysis"], 1100))
        for kp in (m.get("key_points") or [])[:6]:
            L.append(f"- {kp}")

    if chunks:
        L.append("\n## DOCUMENT EXCERPTS (verbatim — quote/paraphrase only these)")
        for c in chunks:
            L.append(f"[{_src_label(c)}] {_clip(c.get('text') or '', 620)}")

    L.append("</EVIDENCE>")
    return "\n".join(L)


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
    except Exception as e:
        print(f"[gap_story] JSON parse failed: {e}", flush=True)
        return None


def _synthesize(company: str, evidence: str, model: str):
    client = _get_anthropic()
    system = _SYSTEM.replace("{company}", company)
    primary = SONNET_MODEL if model == "sonnet" else HAIKU_MODEL
    order = [primary] + ([HAIKU_MODEL] if primary != HAIKU_MODEL else [])
    user_msg = f"{evidence}\n\nWrite the JSON story now."
    last_err = None
    for mdl in order:
        try:
            resp = client.messages.create(
                model=mdl, max_tokens=MAX_TOKENS_OUT, system=system,
                messages=[{"role": "user", "content": user_msg}],
            )
            story = _parse_json(resp.content[0].text)
            if story and story.get("thesis"):
                story["model"] = mdl
                story["_usage"] = {"in": resp.usage.input_tokens, "out": resp.usage.output_tokens}
                return story
        except Exception as e:
            last_err = e
            continue
    print(f"[gap_story] synthesis failed: {last_err}", flush=True)
    return None


# ══════════════════════════════════════════════════════════════════════════════
#  Brand sanitiser — the platform was renamed ERA → Intrynsic. Older cached
#  stories (and the occasional model slip) still say "ERA"; rewrite any standalone
#  all-caps "ERA"/"ERA's" to the current brand. Lowercase "era" (the common noun)
#  is left untouched.
# ══════════════════════════════════════════════════════════════════════════════
def _debrand(obj):
    if isinstance(obj, str):
        s = re.sub(r"\bERA['’]s\b", "Intrynsic's", obj)
        s = re.sub(r"\bERA\b", "Intrynsic", s)
        return s
    if isinstance(obj, list):
        return [_debrand(x) for x in obj]
    if isinstance(obj, dict):
        return {k: _debrand(v) for k, v in obj.items()}
    return obj


# ══════════════════════════════════════════════════════════════════════════════
#  Public entry
# ══════════════════════════════════════════════════════════════════════════════
def build_gap_story(ticker: str, company_name: str, sector: str,
                    numbers: dict, model: str = None, force: bool = False) -> dict | None:
    """Return a structured, grounded gap-story dict (or None if no material/keys)."""
    if not _RAG_OK:
        return None
    symbol = (ticker or "").upper()
    if not symbol:
        return None
    model = (model or STORY_MODEL).lower()
    nh = _numbers_hash(numbers)

    if not force:
        cached = _get_cached(symbol, nh)
        if cached:
            cached = _debrand(cached)
            cached["cached"] = True
            return cached

    chunks = _retrieve_chunks(symbol)
    facts  = _read_structured(symbol, sector)
    if not chunks and not facts.get("promises") and not facts.get("macro"):
        return None   # nothing grounded to build on

    evidence = _evidence_block(company_name or symbol, numbers, chunks, facts)
    story = _synthesize(company_name or symbol, evidence, model)
    if not story:
        return None
    story = _debrand(story)

    _div_hits = [c for c in chunks if _DIVERSIFY_RX.search(c.get("text") or "")]
    story["cached"] = False
    story["evidence_counts"] = {
        "chunks":              len(chunks),
        "promises":            len(facts.get("promises") or []),
        "has_guidance":        bool(facts.get("guidance")),
        "has_order_book":      bool(facts.get("order_book")),
        "has_macro":           bool(facts.get("macro")),
        "diversification_chunks": len(_div_hits),
        "sample_sources":      list(dict.fromkeys(_src_label(c) for c in chunks))[:8],
        "div_samples":         [_clip(c.get("text") or "", 130) for c in _div_hits[:4]],
    }
    _save_cached(symbol, nh, story.get("model", ""), story)
    return story
