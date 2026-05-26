"""
macro_analysis_route.py — MACRO Impact & Outlook endpoints
==========================================================
Serves synthesized macro/sector analyses from era_docs.duckdb.

Endpoints:
  GET /api/macro/sector-analysis          → all sectors
  GET /api/macro/sector-analysis?sector=X → one sector (slug or display name)
  GET /api/macro/outlook                  → FY2026-27 economic outlook
"""

import json
from pathlib import Path

import duckdb
from fastapi import APIRouter
from fastapi.responses import JSONResponse

router = APIRouter(prefix="/api/macro", tags=["macro-analysis"])

_HERE   = Path(__file__).parent
_DB     = _HERE.parent / "era_docs.duckdb"   # era-agentic/era_docs.duckdb


def _get_db():
    return duckdb.connect(str(_DB), read_only=True)


# Maps india_market.duckdb sector slugs → era_docs.duckdb sector names
_SECTOR_MAP = {
    # Finance / banking
    "banks":                    "Financial Services",
    "finance":                  "Financial Services",
    "financial_services":       "Financial Services",
    "insurance":                "Financial Services",
    "insurance_diversified":    "Financial Services",
    "nbfc":                     "Financial Services",
    # IT / Tech
    "it":                       "Information Technology",
    "software":                 "Information Technology",
    "technology":               "Information Technology",
    # Infrastructure / construction
    "construction":             "Infrastructure",
    "construction_material":    "Infrastructure",
    "construction_materials":   "Infrastructure",
    "infrastructure":           "Infrastructure",
    # Energy
    "utilities":                "Power",
    "power":                    "Power",
    "energy":                   "Power",
    # Materials
    "forest_material":          "Metals & Mining",
    "forest_materials":         "Metals & Mining",
    "metals":                   "Metals & Mining",
    "metals_mining":            "Metals & Mining",
    "mining":                   "Metals & Mining",
    # Consumer
    "fmcg":                     "Fast Moving Consumer Goods",
    "consumer_staples":         "Fast Moving Consumer Goods",
    "consumer_goods":           "Fast Moving Consumer Goods",
    "consumer_durables":        "Consumer Durables",
    "consumer_services":        "Consumer Services",
    # Media
    "media":                    "Media & Entertainment",
    "media_entertainment":      "Media & Entertainment",
    "entertainment":            "Media & Entertainment",
    # Telecom
    "telecom":                  "Telecommunication",
    "telecommunications":       "Telecommunication",
    # Healthcare
    "healthcare":               "Healthcare Services",
    "pharma":                   "Pharmaceuticals",
    "pharmaceuticals":          "Pharmaceuticals",
    # Auto
    "auto":                     "Automobile",
    "automobile":               "Automobile",
    "auto_components":          "Auto Components",
    # Other
    "oil_gas":                  "Oil & Gas",
    "oil_and_gas":              "Oil & Gas",
    "realty":                   "Realty",
    "real_estate":              "Realty",
    "retail":                   "Retailing",
    "retailing":                "Retailing",
    "textiles":                 "Textiles",
    "textile":                  "Textiles",
    "chemicals":                "Chemicals",
    "cement":                   "Cement",
    "capital_goods":            "Capital Goods",
}


def _slug_to_name(slug: str) -> str:
    """Convert UI sector slug to macro DB sector name."""
    slug_lower = slug.lower().strip()
    if slug_lower in _SECTOR_MAP:
        return _SECTOR_MAP[slug_lower]
    return slug.replace("_", " ").title()


@router.get("/sector-analysis")
def get_sector_analysis(sector: str = ""):
    sector = sector.strip()
    try:
        con = _get_db()
        if sector:
            display = _slug_to_name(sector)
            # Try exact case-insensitive match first
            rows = con.execute(
                "SELECT sector, analysis, key_points, sources_used, total_docs, analyzed_at "
                "FROM macro_sector_analysis WHERE lower(sector) = lower(?) LIMIT 1",
                [display]
            ).fetchall()
            # Fall back to partial match on first word
            if not rows:
                first_word = display.split()[0]
                rows = con.execute(
                    "SELECT sector, analysis, key_points, sources_used, total_docs, analyzed_at "
                    "FROM macro_sector_analysis WHERE lower(sector) LIKE lower(?) LIMIT 1",
                    [f"%{first_word}%"]
                ).fetchall()
        else:
            rows = con.execute(
                "SELECT sector, analysis, key_points, sources_used, total_docs, analyzed_at "
                "FROM macro_sector_analysis ORDER BY sector"
            ).fetchall()
        con.close()

        if not rows:
            return JSONResponse({"sectors": [], "note": "No sector analysis — run synthesize_sector_analysis.py"})

        sectors = [
            {
                "sector":      r[0],
                "analysis":    r[1],
                "key_points":  json.loads(r[2]) if r[2] else [],
                "sources_used": json.loads(r[3]) if r[3] else [],
                "total_docs":  r[4],
                "analyzed_at": str(r[5]) if r[5] else None,
            }
            for r in rows
        ]
        return JSONResponse({"sectors": sectors})

    except Exception as e:
        print(f"  /api/macro/sector-analysis error: {e}", flush=True)
        return JSONResponse({"error": str(e)}, status_code=500)


@router.get("/outlook")
def get_macro_outlook(sector: str = ""):
    sector = sector.strip()
    try:
        con = _get_db()
        if sector:
            display = _slug_to_name(sector)
            rows = con.execute(
                "SELECT analysis, key_points, sources_used, total_docs, analyzed_at "
                "FROM macro_outlook WHERE lower(sector) = lower(?) LIMIT 1",
                [display]
            ).fetchall()
            if not rows:
                first_word = display.split()[0]
                rows = con.execute(
                    "SELECT analysis, key_points, sources_used, total_docs, analyzed_at "
                    "FROM macro_outlook WHERE lower(sector) LIKE lower(?) LIMIT 1",
                    [f"%{first_word}%"]
                ).fetchall()
        else:
            rows = con.execute(
                "SELECT analysis, key_points, sources_used, total_docs, analyzed_at "
                "FROM macro_outlook LIMIT 1"
            ).fetchall()
        con.close()

        if not rows:
            return JSONResponse({"outlook": None, "note": "No outlook — run synthesize_sector_analysis.py"})

        r = rows[0]
        outlook = {
            "analysis":    r[0],
            "key_points":  json.loads(r[1]) if r[1] else [],
            "sources_used": json.loads(r[2]) if r[2] else [],
            "total_docs":  r[3],
            "analyzed_at": str(r[4]) if r[4] else None,
        }
        return JSONResponse({"outlook": outlook})

    except Exception as e:
        print(f"  /api/macro/outlook error: {e}", flush=True)
        return JSONResponse({"error": str(e)}, status_code=500)


@router.get("/source-info")
def macro_source_info(sector: str = ""):
    """Return URL+title for each source_name that has docs for this sector or MACRO sector."""
    sector = sector.strip()
    _URL_FILTER = "url IS NOT NULL AND url != '' AND status = 'done'"
    try:
        con = _get_db()
        if sector:
            display = _slug_to_name(sector)
            # Always include MACRO-sector docs (CRISIL/ICRA/CARE are stored there)
            rows = con.execute(
                f"SELECT source_name, url, title FROM macro_doc_registry "
                f"WHERE (lower(sector) = lower(?) OR lower(sector) = 'macro') AND {_URL_FILTER} "
                f"ORDER BY source_name",
                [display]
            ).fetchall()
            if not rows:
                first_word = display.split()[0]
                rows = con.execute(
                    f"SELECT source_name, url, title FROM macro_doc_registry "
                    f"WHERE (lower(sector) LIKE lower(?) OR lower(sector) = 'macro') AND {_URL_FILTER} "
                    f"ORDER BY source_name",
                    [f"%{first_word}%"]
                ).fetchall()
        else:
            rows = con.execute(
                f"SELECT source_name, url, title FROM macro_doc_registry "
                f"WHERE {_URL_FILTER} ORDER BY source_name"
            ).fetchall()
        con.close()

        sources = {}
        for r in rows:
            sn = r[0]
            if sn not in sources:
                sources[sn] = {"url": r[1], "title": r[2] or sn}
        return JSONResponse({"sources": sources})

    except Exception as e:
        print(f"  /api/macro/source-info error: {e}", flush=True)
        return JSONResponse({"error": str(e)}, status_code=500)
