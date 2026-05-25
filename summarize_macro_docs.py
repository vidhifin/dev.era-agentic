"""
summarize_macro_docs.py — Haiku-powered Document Summarizer
============================================================

Reads chunks from macro_doc_chunks + metadata from macro_doc_registry,
generates structured summaries using Claude Haiku with a map-reduce strategy
for large documents, and stores results in macro_doc_summaries.

Map-reduce strategy:
  - Small docs  (≤ 8 chunks):  single-pass summarization
  - Medium docs (9–40 chunks): batch chunks into groups of 8,
                                summarize each group, combine
  - Large docs  (> 40 chunks): 3-level hierarchy:
                                chunks → batch summaries → section summaries → final

Output table: macro_doc_summaries
  One row per document with: summary, key_points (JSON), sectors_mentioned (JSON),
  haiku_tokens_used, model, created_at.

Run modes:
  python summarize_macro_docs.py                          # all un-summarized docs
  python summarize_macro_docs.py --source ibef            # one source
  python summarize_macro_docs.py --sector "Power"         # by sector
  python summarize_macro_docs.py --doc-id <id>            # single document
  python summarize_macro_docs.py --status                 # show summary stats
  python summarize_macro_docs.py --force                  # re-summarize already done docs
  python summarize_macro_docs.py --dry-run                # print what would be summarized

Cost note: Haiku is ~$0.80/1M input tokens. A 400-chunk doc ≈ 160k tokens input
across batches. Use --source or --sector to run incrementally.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import anthropic
import duckdb
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent.parent / ".env", override=False)

# ─────────────────────────────────────────────────────────────────────────────
#  CONFIG
# ─────────────────────────────────────────────────────────────────────────────
_HERE   = Path(__file__).parent
DB_PATH = _HERE / "era_docs.duckdb"

HAIKU_MODEL       = "claude-haiku-4-5-20251001"
BATCH_CHUNKS      = 8     # chunks per batch-summary call
MAX_CHARS_PER_CALL = 60_000  # ~15k tokens of text per Haiku call
INTER_CALL_SLEEP  = 0.4   # seconds between API calls (rate limit headroom)

# Safe print for Windows cp1252 terminals
def _p(*args, **kwargs):
    text = " ".join(str(a) for a in args)
    try:
        print(text, **kwargs)
    except UnicodeEncodeError:
        print(text.encode("ascii", "replace").decode("ascii"), **kwargs)


# ─────────────────────────────────────────────────────────────────────────────
#  DATABASE
# ─────────────────────────────────────────────────────────────────────────────
def get_db() -> duckdb.DuckDBPyConnection:
    return duckdb.connect(str(DB_PATH))


def init_db():
    con = get_db()
    con.execute("""
        CREATE TABLE IF NOT EXISTS macro_doc_summaries (
            summary_id        VARCHAR PRIMARY KEY,
            doc_id            VARCHAR NOT NULL,
            sector            VARCHAR NOT NULL,
            source_name       VARCHAR NOT NULL,
            doc_type          VARCHAR,
            doc_year          INTEGER,
            title             VARCHAR,
            summary           VARCHAR NOT NULL,
            key_points        VARCHAR,   -- JSON array of strings
            sectors_mentioned VARCHAR,   -- JSON array of sector names
            total_chunks      INTEGER,
            haiku_tokens_in   INTEGER,
            haiku_tokens_out  INTEGER,
            model             VARCHAR,
            summarized_at     TIMESTAMP
        )
    """)
    try:
        con.execute("CREATE INDEX IF NOT EXISTS idx_mds_sector ON macro_doc_summaries (sector)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_mds_source ON macro_doc_summaries (source_name)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_mds_doc    ON macro_doc_summaries (doc_id)")
    except Exception:
        pass
    con.commit()
    con.close()


def summary_exists(doc_id: str) -> bool:
    con = get_db()
    row = con.execute(
        "SELECT summary_id FROM macro_doc_summaries WHERE doc_id=?", [doc_id]
    ).fetchone()
    con.close()
    return row is not None


def upsert_summary(
    doc_id: str, sector: str, source_name: str, doc_type: str,
    doc_year: int, title: str, summary: str, key_points: list[str],
    sectors_mentioned: list[str], total_chunks: int,
    tokens_in: int, tokens_out: int,
):
    summary_id = f"sum_{doc_id}"
    con = get_db()
    con.execute("""
        INSERT OR REPLACE INTO macro_doc_summaries
            (summary_id, doc_id, sector, source_name, doc_type, doc_year,
             title, summary, key_points, sectors_mentioned,
             total_chunks, haiku_tokens_in, haiku_tokens_out, model, summarized_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
    """, [
        summary_id, doc_id, sector, source_name, doc_type, doc_year,
        title, summary, json.dumps(key_points), json.dumps(sectors_mentioned),
        total_chunks, tokens_in, tokens_out, HAIKU_MODEL,
        datetime.now(timezone.utc),
    ])
    con.commit()
    con.close()


def fetch_pending_docs(
    source_filter: Optional[str] = None,
    sector_filter: Optional[str] = None,
    doc_id_filter: Optional[str] = None,
    force: bool = False,
) -> list[dict]:
    """Return docs from macro_doc_registry that are done but not yet summarized."""
    con = get_db()

    where_parts = ["r.status = 'done'"]
    params = []

    if source_filter:
        where_parts.append("LOWER(r.source_name) = LOWER(?)")
        params.append(source_filter.replace("_", " "))
    if sector_filter:
        where_parts.append("r.sector = ?")
        params.append(sector_filter)
    if doc_id_filter:
        where_parts.append("r.doc_id = ?")
        params.append(doc_id_filter)

    if not force:
        where_parts.append("""
            r.doc_id NOT IN (SELECT doc_id FROM macro_doc_summaries)
        """)

    where_clause = " AND ".join(where_parts)
    rows = con.execute(f"""
        SELECT r.doc_id, r.sector, r.source_name, r.doc_type,
               r.doc_year, r.title, r.chunks
        FROM macro_doc_registry r
        WHERE {where_clause}
        ORDER BY r.source_name, r.sector, r.doc_id
    """, params).fetchall()
    con.close()

    return [
        {
            "doc_id":      r[0],
            "sector":      r[1],
            "source_name": r[2],
            "doc_type":    r[3],
            "doc_year":    r[4],
            "title":       r[5],
            "chunks":      r[6] or 0,
        }
        for r in rows
    ]


def fetch_chunks(doc_id: str) -> list[str]:
    """Return ordered chunk texts for a document."""
    con = get_db()
    rows = con.execute("""
        SELECT text FROM macro_doc_chunks
        WHERE doc_id = ?
        ORDER BY chunk_idx
    """, [doc_id]).fetchall()
    con.close()
    return [r[0] for r in rows]


# ─────────────────────────────────────────────────────────────────────────────
#  ANTHROPIC CLIENT
# ─────────────────────────────────────────────────────────────────────────────
_client: Optional[anthropic.Anthropic] = None

def get_client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        api_key = os.getenv("ANTHROPIC_API_KEY")
        if not api_key:
            raise RuntimeError("ANTHROPIC_API_KEY not set")
        _client = anthropic.Anthropic(api_key=api_key)
    return _client


# Shared system prompt — sent once and cached by Anthropic's prompt cache
_SYSTEM_PROMPT = """\
You are a senior financial analyst at an Indian equity research firm. \
You specialize in summarizing macro-economic, regulatory, and sector research documents \
relevant to NSE-listed companies. Be precise, data-driven, and concise. \
Always mention specific numbers, percentages, or growth rates when present in the text.\
"""


def _haiku_call(prompt: str) -> tuple[str, int, int]:
    """Call Haiku and return (response_text, input_tokens, output_tokens)."""
    client = get_client()
    resp = client.messages.create(
        model=HAIKU_MODEL,
        max_tokens=1024,
        system=[
            {
                "type": "text",
                "text": _SYSTEM_PROMPT,
                "cache_control": {"type": "ephemeral"},  # cache system prompt
            }
        ],
        messages=[{"role": "user", "content": prompt}],
    )
    text = resp.content[0].text.strip()
    return text, resp.usage.input_tokens, resp.usage.output_tokens


# ─────────────────────────────────────────────────────────────────────────────
#  SUMMARIZATION LOGIC
# ─────────────────────────────────────────────────────────────────────────────

def _batch_summary(chunks: list[str], title: str, sector: str,
                   batch_idx: int, total_batches: int) -> tuple[str, int, int]:
    """Summarize one batch of chunks. Returns (summary, in_tokens, out_tokens)."""
    combined = "\n\n---\n\n".join(chunks)
    # Truncate if absurdly long (shouldn't happen with 400-token chunks)
    if len(combined) > MAX_CHARS_PER_CALL:
        combined = combined[:MAX_CHARS_PER_CALL] + "\n[truncated]"

    part_note = (
        f"(Part {batch_idx + 1} of {total_batches})"
        if total_batches > 1
        else ""
    )
    prompt = f"""Document: {title}
Sector: {sector}
{part_note}

Text excerpt:
{combined}

Summarize this excerpt in 3-5 sentences. Focus on:
- Key data points, numbers, growth rates
- Policy/regulatory changes
- Sector-specific insights
- Any forward-looking statements or forecasts

Write only the summary paragraph, no headings or preamble."""

    return _haiku_call(prompt)


def _combine_summaries(batch_summaries: list[str], title: str,
                       sector: str) -> tuple[str, int, int]:
    """Combine batch summaries into one final summary."""
    combined = "\n\n".join(
        f"[Part {i+1}] {s}" for i, s in enumerate(batch_summaries)
    )
    prompt = f"""Document: {title}
Sector: {sector}

Below are summaries of different sections of the same document. \
Synthesize them into a single coherent summary of 200-300 words.

{combined}

Write only the final summary, no headings or preamble."""

    return _haiku_call(prompt)


def _extract_key_points(summary: str, title: str,
                        sector: str) -> tuple[list[str], list[str], int, int]:
    """Extract key bullet points and sectors mentioned from the final summary."""
    prompt = f"""Document: {title}
Sector: {sector}

Summary:
{summary}

Return a JSON object with exactly two keys:
1. "key_points": array of 5-7 concise bullet points (strings, no bullet character)
2. "sectors_mentioned": array of sector names from this list that are relevant:
   Information Technology, Financial Services, Pharmaceuticals, Healthcare Services,
   Fast Moving Consumer Goods, Automobile, Auto Components, Oil & Gas, Power,
   Capital Goods, Metals & Mining, Cement, Chemicals, Consumer Durables,
   Consumer Services, Media & Entertainment, Telecommunication, Realty,
   Retailing, Textiles, Infrastructure, MACRO

Return only the JSON object, no markdown fences."""

    raw, in_t, out_t = _haiku_call(prompt)

    # Parse JSON robustly
    try:
        start, end = raw.find("{"), raw.rfind("}")
        if start != -1 and end > start:
            data = json.loads(raw[start:end + 1])
            key_points = data.get("key_points", [])
            sectors    = data.get("sectors_mentioned", [])
            return key_points, sectors, in_t, out_t
    except Exception:
        pass

    # Fallback: extract bullet-like lines
    lines = [l.strip("•-– ").strip() for l in raw.split("\n") if l.strip()]
    return lines[:7], [sector], in_t, out_t


def summarize_document(doc: dict, dry_run: bool = False) -> bool:
    """
    Full summarization pipeline for one document.
    Returns True on success.
    """
    doc_id      = doc["doc_id"]
    title       = doc["title"] or doc_id
    sector      = doc["sector"]
    source_name = doc["source_name"]
    doc_type    = doc["doc_type"]
    doc_year    = doc["doc_year"]

    _p(f"  [sum] {source_name} | {sector} | {title[:70]}", flush=True)

    if dry_run:
        _p(f"        dry-run: would summarize ({doc['chunks']} chunks)", flush=True)
        return True

    chunks = fetch_chunks(doc_id)
    if not chunks:
        _p(f"        no chunks found — skipping", flush=True)
        return False

    total_chunks = len(chunks)
    total_in_tokens  = 0
    total_out_tokens = 0

    # ── MAP: batch summarize ──────────────────────────────────────────────
    batch_summaries: list[str] = []
    batches = [chunks[i:i + BATCH_CHUNKS] for i in range(0, len(chunks), BATCH_CHUNKS)]
    total_batches = len(batches)

    for idx, batch in enumerate(batches):
        try:
            batch_sum, in_t, out_t = _batch_summary(
                batch, title, sector, idx, total_batches
            )
            batch_summaries.append(batch_sum)
            total_in_tokens  += in_t
            total_out_tokens += out_t
        except Exception as e:
            _p(f"        batch {idx+1} error: {e}", flush=True)
            return False
        time.sleep(INTER_CALL_SLEEP)

    # ── REDUCE: combine batch summaries ──────────────────────────────────
    if len(batch_summaries) == 1:
        final_summary = batch_summaries[0]
    else:
        # If we have many batch summaries, do a second-level reduce
        if len(batch_summaries) > 8:
            # Combine in groups of 8 first
            second_level = []
            for i in range(0, len(batch_summaries), 8):
                group = batch_summaries[i:i + 8]
                combined_text = "\n\n".join(
                    f"[Section {i+j+1}] {s}" for j, s in enumerate(group)
                )
                combined_prompt = f"""Document: {title}
Sector: {sector}

Combine these section summaries into one coherent 100-150 word summary:

{combined_text}

Write only the combined summary, no headings."""
                sec_sum, in_t, out_t = _haiku_call(combined_prompt)
                second_level.append(sec_sum)
                total_in_tokens  += in_t
                total_out_tokens += out_t
                time.sleep(INTER_CALL_SLEEP)
            batch_summaries = second_level

        try:
            final_summary, in_t, out_t = _combine_summaries(
                batch_summaries, title, sector
            )
            total_in_tokens  += in_t
            total_out_tokens += out_t
        except Exception as e:
            _p(f"        combine error: {e}", flush=True)
            # Fall back to concatenated batch summaries
            final_summary = " ".join(batch_summaries)
        time.sleep(INTER_CALL_SLEEP)

    # ── EXTRACT key points ────────────────────────────────────────────────
    try:
        key_points, sectors_mentioned, in_t, out_t = _extract_key_points(
            final_summary, title, sector
        )
        total_in_tokens  += in_t
        total_out_tokens += out_t
    except Exception as e:
        _p(f"        key_points error: {e}", flush=True)
        key_points        = []
        sectors_mentioned = [sector]
    time.sleep(INTER_CALL_SLEEP)

    # ── STORE ─────────────────────────────────────────────────────────────
    upsert_summary(
        doc_id=doc_id, sector=sector, source_name=source_name,
        doc_type=doc_type, doc_year=doc_year, title=title,
        summary=final_summary, key_points=key_points,
        sectors_mentioned=sectors_mentioned, total_chunks=total_chunks,
        tokens_in=total_in_tokens, tokens_out=total_out_tokens,
    )

    _p(
        f"        done — {total_chunks} chunks, "
        f"{total_in_tokens:,} in / {total_out_tokens:,} out tokens",
        flush=True,
    )
    return True


# ─────────────────────────────────────────────────────────────────────────────
#  STATUS
# ─────────────────────────────────────────────────────────────────────────────
def show_status():
    con = get_db()

    try:
        rows = con.execute("""
            SELECT s.source_name, s.sector, COUNT(*) as n,
                   SUM(s.haiku_tokens_in) as total_in,
                   SUM(s.haiku_tokens_out) as total_out,
                   MAX(s.summarized_at) as last_run
            FROM macro_doc_summaries s
            GROUP BY s.source_name, s.sector
            ORDER BY s.source_name, s.sector
        """).fetchall()
    except Exception:
        _p("No macro_doc_summaries table yet. Run summarization first.")
        con.close()
        return

    _p(f"\n{'='*85}")
    _p(f"{'Source':<20} {'Sector':<28} {'Docs':>5}  {'Tokens In':>12}  {'Tokens Out':>11}  Last Run")
    _p(f"{'='*85}")
    for r in rows:
        _p(
            f"{str(r[0]):<20} {str(r[1]):<28} {r[2]:>5}"
            f"  {(r[3] or 0):>12,}  {(r[4] or 0):>11,}"
            f"  {str(r[5])[:19] if r[5] else 'never'}"
        )

    totals = con.execute("""
        SELECT COUNT(*), SUM(haiku_tokens_in), SUM(haiku_tokens_out)
        FROM macro_doc_summaries
    """).fetchone()
    con.close()

    _p(f"{'='*85}")
    n, t_in, t_out = totals
    t_in  = t_in  or 0
    t_out = t_out or 0
    cost_usd = (t_in / 1_000_000 * 0.80) + (t_out / 1_000_000 * 4.00)
    _p(
        f"Total: {n} summaries | "
        f"{t_in:,} in-tokens | {t_out:,} out-tokens | "
        f"~${cost_usd:.3f} Haiku cost\n"
    )

    # Show pending
    try:
        pending = con.execute("""
            SELECT COUNT(*) FROM macro_doc_registry r
            WHERE r.status = 'done'
              AND r.doc_id NOT IN (SELECT doc_id FROM macro_doc_summaries)
        """).fetchone()
        if pending and pending[0]:
            _p(f"Pending (ingested but not yet summarized): {pending[0]} docs\n")
    except Exception:
        pass


# ─────────────────────────────────────────────────────────────────────────────
#  CLI
# ─────────────────────────────────────────────────────────────────────────────
def main():
    parser = argparse.ArgumentParser(
        description="Summarize macro docs using Claude Haiku"
    )
    parser.add_argument("--source",   type=str, default=None,
                        help="Filter by source (e.g. ibef, rbi, economic_survey)")
    parser.add_argument("--sector",   type=str, default=None,
                        help='Filter by sector (e.g. "Power", "MACRO")')
    parser.add_argument("--doc-id",   type=str, default=None,
                        help="Summarize a single document by doc_id")
    parser.add_argument("--status",   action="store_true",
                        help="Show summary stats and exit")
    parser.add_argument("--force",    action="store_true",
                        help="Re-summarize docs that already have summaries")
    parser.add_argument("--dry-run",  action="store_true",
                        help="Print what would be summarized without calling API")
    args = parser.parse_args()

    init_db()

    if args.status:
        show_status()
        return

    if not os.getenv("ANTHROPIC_API_KEY") and not args.dry_run:
        _p("ERROR: ANTHROPIC_API_KEY not set. Use --dry-run to test without API.")
        sys.exit(1)

    docs = fetch_pending_docs(
        source_filter=args.source,
        sector_filter=args.sector,
        doc_id_filter=args.doc_id,
        force=args.force,
    )

    if not docs:
        _p("No documents to summarize. Run ingest_macro_docs_2026.py first, or use --force.")
        show_status()
        return

    _p(f"\n[summarize] {len(docs)} documents to process\n", flush=True)

    success = 0
    for i, doc in enumerate(docs, 1):
        _p(f"[{i}/{len(docs)}]", flush=True)
        ok = summarize_document(doc, dry_run=args.dry_run)
        if ok:
            success += 1

    _p(f"\n[done] {success}/{len(docs)} documents summarized successfully")
    if not args.dry_run:
        show_status()


if __name__ == "__main__":
    main()
