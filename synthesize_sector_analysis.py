"""
synthesize_sector_analysis.py — Synthesize Macro Analysis & Outlook
====================================================================

Reads macro_doc_summaries table and calls Claude Haiku to:
1. Generate sector-level MACRO IMPACT analysis (all sources except CRISIL/ICRA/CARE)
2. Generate OUTLOOK summary (CRISIL/ICRA/CARE only — ratings agencies + research)

Stores results in:
- macro_sector_analysis: one row per sector with synthesis + key_points
- macro_outlook: one row total with combined outlook + key_points

Run:
  python synthesize_sector_analysis.py                  # all sectors
  python synthesize_sector_analysis.py --sector Power   # one sector
  python synthesize_sector_analysis.py --outlook-only   # just outlook
  python synthesize_sector_analysis.py --status         # show progress
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import anthropic
import duckdb

_HERE = Path(__file__).parent
DB_PATH = _HERE / "era_docs.duckdb"

# Load .env from parent directory (era-agentic/.env)
_ENV_PATH = _HERE.parent / ".env"
if _ENV_PATH.exists():
    with open(_ENV_PATH) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = val

HAIKU_MODEL = "claude-haiku-4-5-20251001"

# Safe print for Windows
def _p(*args, **kwargs):
    text = " ".join(str(a) for a in args)
    try:
        print(text, **kwargs)
    except UnicodeEncodeError:
        print(text.encode("ascii", "replace").decode("ascii"), **kwargs)

# Verify API key is available
if not os.getenv("ANTHROPIC_API_KEY"):
    _p("\n❌ ANTHROPIC_API_KEY not found!")
    _p("Set it in PowerShell:")
    _p('  $env:ANTHROPIC_API_KEY = "sk-ant-..."')
    _p("\nOr create .env file in era-agentic/:")
    _p('  echo ANTHROPIC_API_KEY=sk-ant-... > .env')
    sys.exit(1)


def get_db() -> duckdb.DuckDBPyConnection:
    return duckdb.connect(str(DB_PATH))


def init_db():
    """Create analysis tables if missing."""
    con = get_db()
    con.execute("""
        CREATE TABLE IF NOT EXISTS macro_sector_analysis (
            analysis_id       VARCHAR PRIMARY KEY,
            sector            VARCHAR NOT NULL UNIQUE,
            analysis          VARCHAR NOT NULL,
            key_points        VARCHAR,   -- JSON array of strings
            sources_used      VARCHAR,   -- JSON array of source names
            total_docs        INTEGER,
            haiku_tokens_in   INTEGER,
            haiku_tokens_out  INTEGER,
            model             VARCHAR,
            analyzed_at       TIMESTAMP
        )
    """)
    con.execute("""
        CREATE TABLE IF NOT EXISTS macro_outlook (
            outlook_id        VARCHAR PRIMARY KEY,
            analysis          VARCHAR NOT NULL,
            key_points        VARCHAR,   -- JSON array of strings
            sources_used      VARCHAR,   -- JSON array of source names
            total_docs        INTEGER,
            haiku_tokens_in   INTEGER,
            haiku_tokens_out  INTEGER,
            model             VARCHAR,
            analyzed_at       TIMESTAMP
        )
    """)
    con.commit()
    con.close()


def get_sector_summaries(sector: str) -> list[dict]:
    """Get summaries for synthesis — two pools merged:
    1. All docs tagged directly to this sector (IBEF, Invest India sector reports).
    2. Top 3 most-recent MACRO docs per source (Economic Survey, RBI, NITI Aayog, etc.)
       so every sector benefits from economy-wide context regardless of how MACRO docs
       were tagged internally.
    Ratings agencies (CRISIL, ICRA, CARE) excluded — they feed outlook synthesis instead.
    """
    con = get_db()

    # Pool 1: sector-specific docs
    sector_rows = con.execute("""
        SELECT source_name, title, summary, key_points, doc_year
        FROM macro_doc_summaries
        WHERE lower(sector) = lower(?)
          AND source_name NOT IN ('CRISIL', 'ICRA', 'CARE Ratings')
          AND summary IS NOT NULL
        ORDER BY source_name, doc_year DESC
    """, [sector]).fetchall()

    # Pool 2: top 3 per source from MACRO-tagged docs
    macro_rows = con.execute("""
        WITH ranked AS (
            SELECT source_name, title, summary, key_points, doc_year,
                   ROW_NUMBER() OVER (PARTITION BY source_name ORDER BY doc_year DESC) AS rn
            FROM macro_doc_summaries
            WHERE sector = 'MACRO'
              AND source_name NOT IN ('CRISIL', 'ICRA', 'CARE Ratings')
              AND summary IS NOT NULL
        )
        SELECT source_name, title, summary, key_points, doc_year
        FROM ranked WHERE rn <= 3
        ORDER BY source_name, doc_year DESC
    """).fetchall()

    con.close()

    seen, result = set(), []
    for r in sector_rows + macro_rows:
        key = (r[0], r[1])
        if key not in seen:
            seen.add(key)
            result.append({"source": r[0], "title": r[1], "summary": r[2],
                           "key_points": r[3], "year": r[4]})
    return result


def get_outlook_summaries() -> list[dict]:
    """Get all summaries from CRISIL, ICRA, CARE (ratings/outlook)."""
    con = get_db()
    rows = con.execute("""
        SELECT
            source_name,
            title,
            summary,
            key_points,
            doc_year
        FROM macro_doc_summaries
        WHERE source_name IN ('CRISIL', 'ICRA', 'CARE Ratings')
            AND summary IS NOT NULL
        ORDER BY source_name, doc_year DESC
    """).fetchall()
    con.close()

    return [
        {
            "source": r[0],
            "title": r[1],
            "summary": r[2],
            "key_points": r[3],
            "year": r[4],
        }
        for r in rows
    ]


def get_all_sectors() -> list[str]:
    """Get list of all real (non-MACRO) sectors that have summaries."""
    con = get_db()
    rows = con.execute("""
        SELECT DISTINCT sector
        FROM macro_doc_summaries
        WHERE summary IS NOT NULL
          AND sector != 'MACRO'
        ORDER BY sector
    """).fetchall()
    con.close()
    return [r[0] for r in rows]


def _safe_parse_json(text: str) -> dict:
    """Parse Haiku JSON response, handling truncation and common formatting issues."""
    if "{" not in text:
        return {"analysis": text, "key_points": []}
    start = text.index("{")
    raw = text[start:]
    # Try direct parse first
    try:
        return json.loads(raw)
    except Exception:
        pass
    # Try closing truncated JSON by appending missing brackets
    for suffix in [']}', '"]}}', '"]}', '}']:
        try:
            return json.loads(raw + suffix)
        except Exception:
            pass
    # Last resort: extract just the analysis paragraph if present
    analysis = ""
    kp = []
    try:
        m = re.search(r'"analysis"\s*:\s*"(.*?)"(?=\s*[,}])', raw, re.DOTALL)
        if m:
            analysis = m.group(1).replace('\\"', '"')
    except Exception:
        pass
    return {"analysis": analysis, "key_points": kp}


def _ensure_all_sources(
    key_points: list, summaries: list[dict], sources_used: list[str]
) -> list:
    """After Haiku generates key_points, check which sources are missing.
    For each missing source, inject its top stored per-doc key_point as fallback.
    """
    # Normalise whatever Haiku returned to list of dicts
    normalised = []
    for p in key_points:
        if isinstance(p, dict) and p.get("point"):
            normalised.append(p)
        elif isinstance(p, str) and p.strip():
            normalised.append({"point": p.strip(), "source": ""})

    covered = {p["source"] for p in normalised if p.get("source")}
    missing = [s for s in sources_used if s not in covered]

    if not missing:
        return normalised

    # Build fallback pool from stored per-doc key_points
    fallback: dict[str, str] = {}
    for s in summaries:
        src = s["source"]
        if src not in missing or src in fallback:
            continue
        raw = s.get("key_points")
        if not raw:
            continue
        try:
            pts = json.loads(raw) if isinstance(raw, str) else raw
            first = next((p for p in pts if isinstance(p, str) and p.strip()), None)
            if first:
                fallback[src] = first.strip()
        except Exception:
            continue

    for src in missing:
        if src in fallback:
            normalised.append({"point": fallback[src], "source": src})

    return normalised


def synthesize_sector(sector: str, dry_run: bool = False) -> dict | None:
    """Synthesize sector-level analysis from all source summaries."""
    summaries = get_sector_summaries(sector)
    if not summaries:
        _p(f"  [skip] No summaries for {sector}")
        return None

    # Ratings agencies already excluded by get_sector_summaries() SQL
    sources_used = sorted(set(s["source"] for s in summaries))
    if not sources_used:
        _p(f"  [skip] {sector} has no non-ratings-agency summaries")
        return None

    # Format for Haiku
    docs_text = "\n\n".join([
        f"**{s['source']}** ({s['year']}): {s['title']}\n{s['summary']}"
        for s in summaries
    ])

    if dry_run:
        _p(f"  [dry-run] {sector}: {len(summaries)} docs from {len(sources_used)} sources")
        return {"sector": sector, "docs": len(summaries), "sources": len(sources_used)}

    prompt = f"""You are a financial analyst synthesizing macro/sector analysis from multiple research sources.

Given the following sector research summaries from {len(sources_used)} sources, provide:

1. A concise 2-3 paragraph sector analysis covering:
   - Current state & recent developments
   - Key trends & headwinds
   - Outlook for FY2026-27

2. 5-8 key bullet points — each as a JSON object with "point" and "source" keys

Return ONLY a JSON object:
{{
  "analysis": "2-3 paragraph sector analysis",
  "key_points": [
    {{"point": "finding", "source": "SourceName"}}
  ]
}}

=== SECTOR: {sector} ===

{docs_text}

Now provide the synthesis:"""

    _p(f"  [haiku] {sector}: {len(summaries)} docs → synthesis")
    client = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))

    try:
        msg = client.messages.create(
            model=HAIKU_MODEL,
            max_tokens=2000,
            messages=[{"role": "user", "content": prompt}],
        )
        text = msg.content[0].text
        result = _safe_parse_json(text)
        key_points = result.get("key_points", [])
        # Ensure every source has at least one point — inject from stored per-doc key_points
        key_points = _ensure_all_sources(key_points, summaries, sources_used)

        return {
            "sector": sector,
            "analysis": result.get("analysis", ""),
            "key_points": key_points,
            "sources_used": sources_used,
            "total_docs": len(summaries),
            "tokens_in": msg.usage.input_tokens,
            "tokens_out": msg.usage.output_tokens,
        }
    except Exception as e:
        _p(f"  [error] {sector}: {e}")
        return None


def synthesize_outlook(dry_run: bool = False) -> dict | None:
    """Synthesize outlook from CRISIL, ICRA, CARE."""
    summaries = get_outlook_summaries()
    if not summaries:
        _p("  [skip] No ratings agency summaries")
        return None

    sources_used = sorted(set(s["source"] for s in summaries))

    docs_text = "\n\n".join([
        f"**{s['source']}** ({s['year']}): {s['title']}\n{s['summary']}"
        for s in summaries
    ])

    if dry_run:
        _p(f"  [dry-run] Outlook: {len(summaries)} docs from {len(sources_used)} sources")
        return {"total": len(summaries), "sources": len(sources_used)}

    prompt = f"""You are a financial analyst synthesizing outlooks from major Indian credit rating agencies.

Given the following summaries from {len(sources_used)} rating agencies, provide:

1. A concise 2-3 paragraph outlook for the Indian economy/sectors for FY2026-27 covering:
   - Key economic themes per the agencies
   - Major risks & opportunities identified
   - Overall growth & sentiment outlook

2. 5-8 key bullet points — each as a JSON object with "point" and "source" keys

Return ONLY a JSON object:
{{
  "analysis": "2-3 paragraph outlook synthesis",
  "key_points": [
    {{"point": "finding", "source": "CRISIL"}},
    {{"point": "finding", "source": "ICRA"}},
    {{"point": "finding", "source": "CARE Ratings"}}
  ]
}}

=== OUTLOOK FROM CRISIL, ICRA, CARE ===

{docs_text}

Now provide the synthesis:"""

    _p("  [haiku] Outlook: synthesizing from rating agencies")
    client = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))

    try:
        msg = client.messages.create(
            model=HAIKU_MODEL,
            max_tokens=1200,
            messages=[{"role": "user", "content": prompt}],
        )
        text = msg.content[0].text
        if "{" in text and "}" in text:
            start = text.index("{")
            end = text.rindex("}") + 1
            result = json.loads(text[start:end])
        else:
            result = {"analysis": text, "key_points": []}

        key_points = result.get("key_points", [])
        # Inject fallback points for any agency Haiku missed
        key_points = _ensure_all_sources(key_points, summaries, sources_used)

        return {
            "analysis": result.get("analysis", ""),
            "key_points": key_points,
            "sources_used": sources_used,
            "total_docs": len(summaries),
            "tokens_in": msg.usage.input_tokens,
            "tokens_out": msg.usage.output_tokens,
        }
    except Exception as e:
        _p(f"  [error] Outlook: {e}")
        return None


def save_sector_analysis(data: dict):
    """Save sector analysis to DB."""
    con = get_db()
    con.execute("DELETE FROM macro_sector_analysis WHERE sector = ?", [data["sector"]])
    con.execute("""
        INSERT INTO macro_sector_analysis
        (analysis_id, sector, analysis, key_points, sources_used, total_docs, haiku_tokens_in, haiku_tokens_out, model, analyzed_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, [
        f"sector_{data['sector']}",
        data["sector"],
        data["analysis"],
        json.dumps(data["key_points"]),
        json.dumps(data["sources_used"]),
        data["total_docs"],
        data["tokens_in"],
        data["tokens_out"],
        HAIKU_MODEL,
        datetime.now(timezone.utc).isoformat(),
    ])
    con.commit()
    con.close()
    _p(f"    ✓ {data['sector']} → {data['total_docs']} docs, {len(data['key_points'])} key points")


def save_outlook(data: dict):
    """Save outlook to DB."""
    con = get_db()
    con.execute("DELETE FROM macro_outlook")
    con.execute("""
        INSERT INTO macro_outlook
        (outlook_id, analysis, key_points, sources_used, total_docs, haiku_tokens_in, haiku_tokens_out, model, analyzed_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, [
        "outlook_2026",
        data["analysis"],
        json.dumps(data["key_points"]),
        json.dumps(data["sources_used"]),
        data["total_docs"],
        data["tokens_in"],
        data["tokens_out"],
        HAIKU_MODEL,
        datetime.now(timezone.utc).isoformat(),
    ])
    con.commit()
    con.close()
    _p(f"    ✓ Outlook → {data['total_docs']} docs, {len(data['key_points'])} key points")


def show_status():
    """Show synthesis progress."""
    con = get_db()
    sectors = con.execute("SELECT COUNT(*) FROM macro_sector_analysis").fetchone()[0]
    outlook = con.execute("SELECT COUNT(*) FROM macro_outlook").fetchone()[0]
    con.close()
    _p(f"\nAnalysis status: {sectors} sectors, {1 if outlook else 0} outlooks")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sector", help="Synthesize one sector only")
    parser.add_argument("--outlook-only", action="store_true", help="Only synthesize outlook")
    parser.add_argument("--status", action="store_true", help="Show progress")
    parser.add_argument("--dry-run", action="store_true", help="Preview what would be synthesized")
    args = parser.parse_args()

    init_db()

    if args.status:
        show_status()
        return

    if args.outlook_only:
        _p("\n[Outlook] Synthesizing rating agencies…")
        result = synthesize_outlook(dry_run=args.dry_run)
        if result and not args.dry_run:
            save_outlook(result)
        return

    if args.sector:
        _p(f"\n[{args.sector}] Synthesizing sector analysis…")
        result = synthesize_sector(args.sector, dry_run=args.dry_run)
        if result and not args.dry_run:
            save_sector_analysis(result)
        return

    # All sectors + outlook
    sectors = get_all_sectors()
    _p(f"\n[Macro Analysis] Synthesizing {len(sectors)} sectors + outlook…")

    for sector in sectors:
        result = synthesize_sector(sector, dry_run=args.dry_run)
        if result and not args.dry_run:
            save_sector_analysis(result)

    result = synthesize_outlook(dry_run=args.dry_run)
    if result and not args.dry_run:
        save_outlook(result)

    _p(f"\n[done] Synthesis complete.")


if __name__ == "__main__":
    main()
