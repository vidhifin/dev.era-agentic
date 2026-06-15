"""
screen_theme_context.py — grounded, cited per-company "why it fits the theme" lines
====================================================================================
When a user runs a THEMATIC screen (e.g. "IT companies with projects in AI",
"defence stocks", "solar plays"), the structured screener already returns the right
companies but says nothing about WHY each one fits the theme. This module fills that
gap with a SHORT, GROUNDED, CITED sentence per company, plus one theme/sector-outlook
line at the top.

Strict no-hallucination contract:
  • A company is only described as involved in the theme when an actually-retrieved
    document chunk (annual report / concall / corporate announcement) supports it.
  • If no relevant chunk exists, the line is exactly:
        "No specific <theme> disclosure found in recent filings."
    and source is null. We NEVER invent involvement.

Infra is 100% REUSED from doc_chat_route / gap_story:
  • doc-chunk table:  era_docs.duckdb → doc_chunks (cols: chunk_id, doc_id, symbol,
    doc_type, chunk_idx, text, tokens, embedding FLOAT[512]) joined to doc_registry
    (label, fiscal_year, doc_date, url, status).
  • embeddings:       OpenAI text-embedding-3-small @ 512 dims via _embed_question.
  • retrieval:        _similarity_search(symbol, embedding, top_k) — cosine sim.
  • LLM:              Anthropic Haiku via _get_anthropic() / HAIKU_MODEL.
  • sector macro:     era_docs.macro_sector_analysis (reused like gap_story does).

All generation is best-effort: any failure returns a safe/empty value so the screen
itself never breaks.
"""

import json
import re
import time

# ── Reuse retrieval + LLM client from doc_chat_route (same as gap_story) ──────
try:
    from doc_chat_route import (
        _embed_question, _similarity_search, _get_anthropic, HAIKU_MODEL,
    )
    _RAG_OK = True
except Exception as _e:  # pragma: no cover
    _RAG_OK = False
    print(f"[theme_ctx] doc_chat helpers unavailable: {_e}", flush=True)

try:
    import duckdb
    from doc_chat_route import DB_PATH as _DOCS_DB
except Exception:
    _DOCS_DB = None

try:
    from macro_analysis_route import _slug_to_name
except Exception:
    def _slug_to_name(slug: str) -> str:
        return (slug or "").replace("_", " ").title()


# ── Tunables ──────────────────────────────────────────────────────────────────
MAX_SYMBOLS   = 50      # only annotate visible results (bound cost/latency)
TOP_K         = 4       # chunks retrieved per symbol
MIN_SIM       = 0.24    # drop weak semantic matches (slightly stricter than gap_story)
LINE_TTL_SEC  = 7 * 24 * 3600   # 7-day in-memory cache TTL
MAX_WORDS     = 30

# ── Evidence-driven thematic basket tunables ──────────────────────────────────
# Cross-symbol candidate-pool search over doc_chunks: per-symbol score = mean of
# its top-N chunk cosine similarities to the theme embedding. A symbol survives
# only if that score clears POOL_MIN_SIM.
POOL_TOP_CHUNKS = 3      # chunks averaged per symbol for the candidate score
POOL_MIN_SIM    = 0.30   # cosine threshold for "this filing actually discusses the theme"
POOL_LIMIT      = 200    # max candidate symbols to pull from the cross-symbol scan
BASKET_MAX      = 15     # default cap on the final evidenced basket

# Category label (from screen_route._CATEGORY_MAP) → a clean theme term for the
# embedding query and the "No specific <theme> disclosure" fallback. Only genuinely
# QUALITATIVE / cross-sector themes are listed; coarse index/bank baskets are omitted
# so a pure "PSU banks" screen does NOT get theme lines.
_LABEL_TO_THEME = {
    "Green Hydrogen":  "green hydrogen",
    "Solar":           "solar energy",
    "Wind":            "wind energy",
    "Renewables":      "renewable energy",
    "Data Center":     "data centre",
    "Semiconductors":  "semiconductors",
    "EV":              "electric vehicles",
    "Drones":          "drones / UAVs",
    "Defence":         "defence",
    "Railways":        "railways",
    "Shipbuilding":    "shipbuilding",
    "Fintech":         "fintech / digital payments",
    "Quick Commerce":  "quick commerce",
}

# Free-text theme keywords that are NOT in the category map but are common
# qualitative remainders (e.g. "IT companies with projects in AI"). Detected from
# the raw query when no category label matched a theme above.
_FREETEXT_THEMES = [
    (r"\bartificial\s+intelligence\b|\bgen\s*ai\b|\bgenerative\s+ai\b|\bmachine\s+learning\b|\bai\b", "AI"),
    (r"\bcloud\s+comput|\bcloud\b",                                  "cloud computing"),
    (r"\bblockchain\b|\bweb3\b|\bcrypto\b",                          "blockchain"),
    (r"\bcybersecurity\b|\bcyber\s+security\b",                      "cybersecurity"),
    (r"\b5g\b",                                                      "5G"),
    (r"\bethanol\b|\bbiofuel\b",                                     "ethanol / biofuels"),
    (r"\bspace\b|\bsatellite\b",                                     "space / satellites"),
    (r"\belectric\s+vehicle|\be-?mobility\b",                        "electric vehicles"),
    (r"\bgreen\s+hydrogen\b|\bhydrogen\b",                           "green hydrogen"),
    (r"\bbattery\b|\benergy\s+storage\b",                            "battery / energy storage"),
    (r"\bnuclear\b",                                                 "nuclear power"),
]


def detect_theme(query: str, category_label: str | None) -> str | None:
    """Return a clean theme term if the query has a qualitative theme, else None.

    Priority:
      1. A genuinely thematic category label (solar, defence, EV …) → its theme term.
      2. A free-text theme keyword in the raw query (AI, cloud, cybersecurity …).
    Pure numeric / sector / index screens (no qualitative remainder) → None.
    """
    if category_label and category_label in _LABEL_TO_THEME:
        return _LABEL_TO_THEME[category_label]
    q = (query or "").lower()
    for pattern, theme in _FREETEXT_THEMES:
        if re.search(pattern, q):
            return theme
    return None


# ══════════════════════════════════════════════════════════════════════════════
#  In-memory cache (keyed by symbol+theme). Process-local with a TTL — cheap and
#  enough to dedupe repeated screens within a session; mirrors the spirit of
#  gap_story's cache without needing the Postgres cache table.
# ══════════════════════════════════════════════════════════════════════════════
_LINE_CACHE: dict[str, tuple[float, dict]] = {}


def _cache_key(symbol: str, theme: str) -> str:
    return f"{symbol.upper()}::{theme.lower()}"


def _cache_get(symbol: str, theme: str):
    item = _LINE_CACHE.get(_cache_key(symbol, theme))
    if not item:
        return None
    ts, val = item
    if time.time() - ts > LINE_TTL_SEC:
        _LINE_CACHE.pop(_cache_key(symbol, theme), None)
        return None
    return val


def _cache_put(symbol: str, theme: str, val: dict):
    _LINE_CACHE[_cache_key(symbol, theme)] = (time.time(), val)


# ══════════════════════════════════════════════════════════════════════════════
#  Helpers
# ══════════════════════════════════════════════════════════════════════════════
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


def _no_disclosure(theme: str) -> str:
    return f"No specific {theme} disclosure found in recent filings."


# ══════════════════════════════════════════════════════════════════════════════
#  Per-symbol line
# ══════════════════════════════════════════════════════════════════════════════
_LINE_SYSTEM = """You write ONE short sentence explaining what an Indian company is \
actually doing on a specific investment theme, for a stock screener result card.

ABSOLUTE RULES (a violation makes the output unusable):
- Use ONLY facts stated in the provided DOCUMENT EXCERPTS. Never use outside knowledge.
- If the excerpts do NOT clearly show this company is involved in the theme, reply with
  exactly the single token: NONE
- Do NOT invent projects, partners, numbers, capacities or clients. Keep any number
  exactly as written in the excerpts.
- Maximum 30 words. One sentence. Plain, factual, no hype, no buy/sell language.
- Start with the company doing something concrete (e.g. "Building a 1 GW solar module
  plant in Gujarat" or "Developing AI-based loan underwriting per its FY2024 report").

OUTPUT: just the sentence (or the token NONE). No JSON, no quotes, no markdown."""


def _theme_queries(theme: str) -> list[str]:
    return [
        f"the company's involvement, projects, capacity, partnerships or investments in {theme}",
        f"{theme} strategy, new business line, order book or revenue contribution from {theme}",
    ]


def _retrieve_for_symbol(symbol: str, theme: str) -> list[dict]:
    """Embed the theme and pull this symbol's top chunks (filtered to the symbol)."""
    if not _RAG_OK:
        return []
    seen, out = set(), []
    for q in _theme_queries(theme):
        try:
            emb, _ = _embed_question(q)
            hits = _similarity_search(symbol, emb, top_k=TOP_K)
        except Exception as e:
            print(f"[theme_ctx] retrieval error ({symbol}): {e}", flush=True)
            continue
        for h in hits:
            cid = h.get("chunk_id")
            if cid in seen:
                continue
            if (h.get("score") or 0) < MIN_SIM:
                continue
            seen.add(cid)
            out.append(h)
    out.sort(key=lambda c: (c.get("score") or 0), reverse=True)
    return out[:TOP_K]


def _word_cap(s: str, n: int = MAX_WORDS) -> str:
    words = s.split()
    if len(words) <= n:
        return s
    return " ".join(words[:n]).rstrip(",;:") + " …"


def build_symbol_line(symbol: str, theme: str) -> dict:
    """Return {symbol, line, source} for one company. Grounded or explicit fallback."""
    symbol = (symbol or "").upper()
    cached = _cache_get(symbol, theme)
    if cached is not None:
        return cached

    result = {"symbol": symbol, "line": _no_disclosure(theme), "source": None}
    try:
        chunks = _retrieve_for_symbol(symbol, theme)
        if not chunks:
            _cache_put(symbol, theme, result)
            return result

        excerpts = "\n".join(
            f"[{_src_label(c)}] {_clip(c.get('text') or '', 600)}" for c in chunks
        )
        user_msg = (
            f"THEME: {theme}\nCOMPANY: {symbol}\n\n"
            f"DOCUMENT EXCERPTS:\n{excerpts}\n\n"
            f"Write the one-sentence theme line (or NONE)."
        )
        client = _get_anthropic()
        resp = client.messages.create(
            model=HAIKU_MODEL, max_tokens=120, system=_LINE_SYSTEM,
            messages=[{"role": "user", "content": user_msg}],
        )
        text = (resp.content[0].text or "").strip().strip('"')
        if not text or text.upper() == "NONE" or len(text) < 8:
            _cache_put(symbol, theme, result)
            return result
        result = {
            "symbol": symbol,
            "line":   _word_cap(text),
            "source": _src_label(chunks[0]),
        }
    except Exception as e:
        print(f"[theme_ctx] line gen error ({symbol}): {e}", flush=True)
        # leave the safe fallback in place
    _cache_put(symbol, theme, result)
    return result


# ══════════════════════════════════════════════════════════════════════════════
#  Top-level theme / sector outlook line (one sentence, from macro data)
# ══════════════════════════════════════════════════════════════════════════════
_OUTLOOK_SYSTEM = """You write ONE short, neutral sentence summarising the outlook for \
an investment theme in India, for a stock screener header.

RULES:
- Use ONLY the SECTOR CONTEXT provided. If none is provided, reply with the single
  token: NONE
- Maximum 30 words, one sentence, factual, no buy/sell advice, no invented numbers.
OUTPUT: just the sentence (or NONE). No quotes, no markdown."""


def _read_sector_macro(sector: str) -> dict | None:
    """Reuse gap_story's macro_sector_analysis lookup (era_docs) for the theme header."""
    if _DOCS_DB is None:
        return None
    try:
        con = duckdb.connect(str(_DOCS_DB), read_only=True)
    except Exception:
        return None
    try:
        name = _slug_to_name(sector or "")
        if not name:
            return None
        rows = con.execute(
            "SELECT analysis, key_points, sources_used FROM macro_sector_analysis "
            "WHERE lower(sector)=lower(?) LIMIT 1", [name]).fetchall()
        if not rows:
            fw = name.split()[0] if name.split() else name
            rows = con.execute(
                "SELECT analysis, key_points, sources_used FROM macro_sector_analysis "
                "WHERE lower(sector) LIKE lower(?) LIMIT 1", [f"%{fw}%"]).fetchall()
        if not rows:
            return None
        return {"analysis": rows[0][0], "sources": rows[0][2]}
    except Exception as e:
        print(f"[theme_ctx] macro read error: {e}", flush=True)
        return None
    finally:
        con.close()


def build_theme_outlook(theme: str, sector: str | None) -> str | None:
    """Return a one-line theme/sector outlook, or None if no grounded context exists."""
    if not _RAG_OK:
        return None
    cached = _cache_get(f"__outlook__{sector or ''}", theme)
    if cached is not None:
        return cached.get("line")
    macro = _read_sector_macro(sector or "")
    if not macro or not macro.get("analysis"):
        _cache_put(f"__outlook__{sector or ''}", theme, {"line": None})
        return None
    try:
        client = _get_anthropic()
        user_msg = (
            f"THEME: {theme}\n\nSECTOR CONTEXT:\n{_clip(macro['analysis'], 1400)}\n\n"
            f"Write the one-sentence outlook (or NONE)."
        )
        resp = client.messages.create(
            model=HAIKU_MODEL, max_tokens=120, system=_OUTLOOK_SYSTEM,
            messages=[{"role": "user", "content": user_msg}],
        )
        text = (resp.content[0].text or "").strip().strip('"')
        line = None if (not text or text.upper() == "NONE" or len(text) < 8) else _word_cap(text)
    except Exception as e:
        print(f"[theme_ctx] outlook gen error: {e}", flush=True)
        line = None
    _cache_put(f"__outlook__{sector or ''}", theme, {"line": line})
    return line


# ══════════════════════════════════════════════════════════════════════════════
#  Evidence-driven thematic basket
#  --------------------------------
#  1. _theme_symbols — ONE cross-symbol cosine scan over doc_chunks to find every
#     company whose ingested filings actually discuss the theme (candidate pool).
#  2. _classify_symbol — ONE grounded Haiku call per surviving symbol returning a
#     line + a tier (project / adoption / none).
#  3. screen_theme_basket — public entry: builds the pool, classifies, drops
#     `none`, ranks (projects first, then adoption, each by score), caps the list.
# ══════════════════════════════════════════════════════════════════════════════
def _theme_symbols(
    theme: str,
    candidate_symbols: list[str] | None = None,
    limit: int = POOL_LIMIT,
) -> list[dict]:
    """Cross-symbol candidate pool: embed the theme ONCE, score every symbol by the
    mean of its top-N chunk cosine similarities, keep those above POOL_MIN_SIM.

    Returns [{symbol, score}] sorted by score desc. If `candidate_symbols` is given
    (e.g. the structured screen already narrowed to a sector), restrict to those.
    Best-effort: any failure returns []."""
    if not _RAG_OK or _DOCS_DB is None:
        return []
    try:
        emb, _ = _embed_question(
            f"the company's involvement, projects, capacity, partnerships, products "
            f"or investments in {theme}"
        )
    except Exception as e:
        print(f"[theme_ctx] pool embed error: {e}", flush=True)
        return []

    cand = None
    if candidate_symbols:
        cand = sorted({(s or "").upper() for s in candidate_symbols if s})
        if not cand:
            return []

    try:
        con = duckdb.connect(str(_DOCS_DB), read_only=True)
    except Exception as e:
        print(f"[theme_ctx] pool db connect error: {e}", flush=True)
        return []
    try:
        # Per-chunk cosine, then per-symbol mean of its top-N chunks. We rank
        # chunks within each symbol via a window function and average the best N.
        where_sym = ""
        params: list = [emb]
        if cand is not None:
            placeholders = ",".join("?" for _ in cand)
            where_sym = f"AND dc.symbol IN ({placeholders})"
            params += cand
        params += [POOL_TOP_CHUNKS, POOL_MIN_SIM, limit]

        rows = con.execute(f"""
            WITH scored AS (
                SELECT
                    dc.symbol AS symbol,
                    array_cosine_similarity(
                        dc.embedding::FLOAT[512], ?::FLOAT[512]
                    ) AS score,
                    ROW_NUMBER() OVER (
                        PARTITION BY dc.symbol
                        ORDER BY array_cosine_similarity(
                            dc.embedding::FLOAT[512], ?::FLOAT[512]
                        ) DESC
                    ) AS rk
                FROM doc_chunks dc
                JOIN doc_registry dr ON dc.doc_id = dr.doc_id
                WHERE dr.status = 'ingested'
                  {where_sym}
            )
            SELECT symbol, AVG(score) AS sym_score
            FROM scored
            WHERE rk <= ?
            GROUP BY symbol
            HAVING AVG(score) >= ?
            ORDER BY sym_score DESC
            LIMIT ?
        """, [emb, emb] + params[1:]).fetchall()
        return [{"symbol": r[0], "score": round(float(r[1]), 4)} for r in rows if r[0]]
    except Exception as e:
        print(f"[theme_ctx] pool query error: {e}", flush=True)
        return []
    finally:
        try:
            con.close()
        except Exception:
            pass


_CLASSIFY_SYSTEM = """You judge whether an Indian company is genuinely involved in a \
specific investment theme, for a stock screener, and write one short grounded line.

You are given DOCUMENT EXCERPTS from the company's own filings. Reply with ONLY a \
JSON object (no markdown) of the form:
  {"tier": "project|adoption|none", "line": "<one sentence, <=30 words>"}

TIER definitions (be strict — base it ONLY on the excerpts):
- "project"  = the company BUILDS, SELLS, or DELIVERS products/services in the theme,
               OR has dedicated projects, platforms, JVs, capacity, an order book or
               revenue attributable to the theme.
- "adoption" = the company merely USES the theme internally for efficiency/automation
               (e.g. "deploying AI to improve operations") with no theme product/project.
- "none"     = the excerpts do NOT actually show involvement in the theme. Use this
               whenever evidence is absent, vague, or boilerplate.

ABSOLUTE RULES:
- Use ONLY facts in the excerpts. Never use outside knowledge. Never invent projects,
  partners, numbers, capacities or clients. Keep any number exactly as written.
- If tier is "none", set "line" to "".
- The line must be one plain factual sentence, <=30 words, no hype, no buy/sell language,
  starting with the concrete thing the company does (e.g. "Builds AI-based loan
  underwriting platforms per its FY2024 annual report")."""


def _classify_symbol(symbol: str, theme: str, score: float | None = None) -> dict | None:
    """ONE grounded Haiku call: returns {symbol, line, source, tier, score} or None.

    `tier` is one of project / adoption / none; callers drop `none`. Cached per
    (symbol, theme) under a tier-aware key so it composes with build_symbol_line."""
    symbol = (symbol or "").upper()
    cache_key_theme = f"{theme}::basket"
    cached = _cache_get(symbol, cache_key_theme)
    if cached is not None:
        return cached if cached.get("tier") in ("project", "adoption") else None

    out: dict | None = None
    try:
        chunks = _retrieve_for_symbol(symbol, theme)
        if not chunks:
            _cache_put(symbol, cache_key_theme, {"symbol": symbol, "tier": "none"})
            return None

        excerpts = "\n".join(
            f"[{_src_label(c)}] {_clip(c.get('text') or '', 600)}" for c in chunks
        )
        user_msg = (
            f"THEME: {theme}\nCOMPANY: {symbol}\n\n"
            f"DOCUMENT EXCERPTS:\n{excerpts}\n\n"
            f"Return the JSON object."
        )
        client = _get_anthropic()
        resp = client.messages.create(
            model=HAIKU_MODEL, max_tokens=160, system=_CLASSIFY_SYSTEM,
            messages=[{"role": "user", "content": user_msg}],
        )
        raw = (resp.content[0].text or "").strip()
        if raw.startswith("```"):
            raw = raw.split("```")[1]
            if raw.startswith("json"):
                raw = raw[4:]
        data = json.loads(raw.strip())
        tier = (data.get("tier") or "none").strip().lower()
        line = _word_cap((data.get("line") or "").strip().strip('"'))
        if tier not in ("project", "adoption") or not line or len(line) < 8:
            _cache_put(symbol, cache_key_theme, {"symbol": symbol, "tier": "none"})
            return None
        out = {
            "symbol": symbol,
            "line":   line,
            "source": _src_label(chunks[0]),
            "tier":   tier,
            "score":  score if score is not None else (chunks[0].get("score") or 0.0),
        }
    except Exception as e:
        print(f"[theme_ctx] classify error ({symbol}): {e}", flush=True)
        return None
    _cache_put(symbol, cache_key_theme, out)
    return out


def screen_theme_basket(
    query: str,
    category_label: str | None,
    structured_symbols: list[str] | None = None,
    primary_sector: str | None = None,
    max_results: int = BASKET_MAX,
) -> dict | None:
    """Evidence-driven thematic basket.

    Returns None when there is NO qualitative theme (caller keeps the normal screen).
    Otherwise returns:
        {
          "theme": "<theme term>",
          "theme_outlook": "<one line>" | None,
          "results": [ {symbol, line, source, tier}, ... ]   # ranked & capped
        }
    where `results` are ONLY the symbols whose filings actually evidence the theme,
    ordered: all tier=='project' first (by score desc), then tier=='adoption'
    (by score desc), capped at `max_results`.
    Never raises: any internal failure degrades to None so the caller falls back."""
    try:
        theme = detect_theme(query, category_label)
        if not theme:
            return None
        if not _RAG_OK:
            return {"theme": theme, "theme_outlook": None, "results": []}

        # Build the candidate pool. If the structured screen meaningfully narrowed
        # the universe (sector/numeric), classify only within that set; otherwise
        # scan the whole ingested universe.
        cand = [s.upper() for s in (structured_symbols or []) if s] or None
        pool = _theme_symbols(theme, candidate_symbols=cand, limit=POOL_LIMIT)
        score_by_sym = {p["symbol"]: p["score"] for p in pool}
        pool_syms = [p["symbol"] for p in pool]

        # Cap how many symbols we LLM-classify (cost/latency); pool is already
        # sorted by similarity so we take the strongest candidates.
        classify_syms = pool_syms[:MAX_SYMBOLS]

        results: list[dict] = []
        for sym in classify_syms:
            try:
                r = _classify_symbol(sym, theme, score=score_by_sym.get(sym))
            except Exception as e:
                print(f"[theme_ctx] basket classify {sym} failed: {e}", flush=True)
                r = None
            if r and r.get("tier") in ("project", "adoption"):
                results.append(r)

        # Rank: projects first, then adoption; within each, score desc.
        tier_rank = {"project": 0, "adoption": 1}
        results.sort(key=lambda r: (tier_rank.get(r.get("tier"), 9), -(r.get("score") or 0.0)))
        results = results[:max_results]

        outlook = None
        try:
            outlook = build_theme_outlook(theme, primary_sector)
        except Exception as e:
            print(f"[theme_ctx] basket outlook failed: {e}", flush=True)

        return {"theme": theme, "theme_outlook": outlook, "results": results}
    except Exception as e:
        print(f"[theme_ctx] screen_theme_basket fatal (ignored): {e}", flush=True)
        return None


# ══════════════════════════════════════════════════════════════════════════════
#  Public entry — called from screen_route after results are assembled
# ══════════════════════════════════════════════════════════════════════════════
def annotate_theme(
    query: str,
    category_label: str | None,
    symbols: list[str],
    primary_sector: str | None = None,
) -> dict | None:
    """
    Best-effort theme annotation for a screen result.

    Returns None when there is NO qualitative theme (pure numeric/sector screen) —
    the caller then adds nothing. Otherwise returns:
        {
          "theme": "<theme term>",
          "theme_outlook": "<one line>" | None,
          "theme_context": { "<SYMBOL>": {"symbol","line","source"}, ... }
        }
    Never raises: any internal failure degrades to a usable/partial result.
    """
    try:
        theme = detect_theme(query, category_label)
        if not theme:
            return None
        if not _RAG_OK:
            return {"theme": theme, "theme_outlook": None, "theme_context": {}}

        capped = [s.upper() for s in (symbols or []) if s][:MAX_SYMBOLS]
        context: dict[str, dict] = {}
        for sym in capped:
            try:
                context[sym] = build_symbol_line(sym, theme)
            except Exception as e:
                print(f"[theme_ctx] symbol {sym} failed: {e}", flush=True)
                context[sym] = {"symbol": sym, "line": _no_disclosure(theme), "source": None}

        outlook = None
        try:
            outlook = build_theme_outlook(theme, primary_sector)
        except Exception as e:
            print(f"[theme_ctx] outlook failed: {e}", flush=True)

        return {"theme": theme, "theme_outlook": outlook, "theme_context": context}
    except Exception as e:
        print(f"[theme_ctx] annotate_theme fatal (ignored): {e}", flush=True)
        return None
