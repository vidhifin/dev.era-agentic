"""
macro_analysis_route.py — MACRO Impact & Outlook endpoints
==========================================================
Serves synthesized macro/sector analyses from era_docs.duckdb.

Endpoints:
  GET /api/macro/sector-analysis          → all sectors
  GET /api/macro/sector-analysis?sector=X → one sector (slug or display name)
  GET /api/macro/outlook                  → FY2026-27 economic outlook
"""

import io
import json
import re
from datetime import date, datetime
from pathlib import Path
from xml.sax.saxutils import escape as _xml_escape

import duckdb
from fastapi import APIRouter
from fastapi.responses import JSONResponse, StreamingResponse

router = APIRouter(prefix="/api/macro", tags=["macro-analysis"])

_HERE   = Path(__file__).parent
try:                                                   # shared corpus via the single resolver
    import sys as _sys
    _sys.path.insert(0, str(_HERE.parent))
    import db_config as _dbc
    _DB = Path(_dbc.resolve_docs_db())                 # read-only → shared era_docs.duckdb
except Exception:
    _DB = _HERE.parent / "era_docs.duckdb"             # fallback: checkout symlink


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


# ── Downloadable, formatted PDF of the macro analysis ─────────────────────────
def _parse_md_sections(analysis: str):
    """Split synthesis markdown into (heading, body) sections.

    Handles literal '\\n' escapes, '##' headings and a leading heading line.
    Sections whose body is empty (not fetched) are dropped so nothing renders
    blank in the PDF.
    """
    raw = (analysis or "").replace("\\r", " ").replace("\\n", "\n")
    raw = raw.replace("\r\n", "\n").strip()
    if not raw:
        return []
    parts = re.split(r"\n\s*#{1,4}[ \t]*", raw)
    sections = []
    for part in parts:
        heading = None
        body_lines = []
        for ln in part.split("\n"):
            if heading is None:
                if ln.strip():
                    heading = ln.strip().lstrip("#").strip()
            else:
                body_lines.append(ln)
        body = re.sub(r"\s*\n\s*", " ", "\n".join(body_lines)).strip()
        body = re.sub(r"[ \t]{2,}", " ", body)
        if heading and body:          # skip incomplete / unfetched sections
            sections.append((heading, body))
    return sections


def _pdf_text(s: str) -> str:
    """Make text safe for a reportlab Paragraph: drop the ₹ glyph (Helvetica
    lacks it → 'Rs.'), XML-escape, then re-enable **bold**."""
    s = (s or "").replace("₹", "Rs.").replace("₹", "Rs.")
    s = _xml_escape(s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
    return s


@router.get("/sector-analysis/pdf")
def sector_analysis_pdf(sector: str = ""):
    """Formatted, downloadable PDF of the document-grounded macro analysis."""
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.units import mm
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.enums import TA_JUSTIFY
        from reportlab.lib import colors
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, HRFlowable
    except Exception:
        return JSONResponse({"error": "PDF generation unavailable (reportlab not installed)."}, status_code=503)

    sector = sector.strip()
    try:
        con = _get_db()
        display = _slug_to_name(sector) if sector else ""
        row = None
        if display:
            r = con.execute(
                "SELECT sector, analysis, key_points, sources_used, total_docs, analyzed_at "
                "FROM macro_sector_analysis WHERE lower(sector) = lower(?) LIMIT 1", [display]
            ).fetchall()
            if not r:
                fw = display.split()[0]
                r = con.execute(
                    "SELECT sector, analysis, key_points, sources_used, total_docs, analyzed_at "
                    "FROM macro_sector_analysis WHERE lower(sector) LIKE lower(?) LIMIT 1", [f"%{fw}%"]
                ).fetchall()
            row = r[0] if r else None
        con.close()
    except Exception as e:
        print(f"  /api/macro/sector-analysis/pdf db error: {e}", flush=True)
        return JSONResponse({"error": str(e)}, status_code=500)

    if not row:
        return JSONResponse({"error": f"No macro analysis for '{sector}'."}, status_code=404)

    sector_name  = row[0] or display or "Sector"
    sections     = _parse_md_sections(row[1])
    sources_used = json.loads(row[3]) if row[3] else []
    total_docs   = row[4]
    analyzed_at  = row[5]
    if not sections:
        return JSONResponse({"error": "Analysis text empty."}, status_code=404)

    try:
        dt = analyzed_at if isinstance(analyzed_at, (date, datetime)) else datetime.fromisoformat(str(analyzed_at)[:10])
        date_str = dt.strftime("%d %B %Y")
    except Exception:
        date_str = date.today().strftime("%d %B %Y")

    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.enums import TA_JUSTIFY
    from reportlab.lib import colors
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, HRFlowable

    GOLD = colors.HexColor("#b8860b")
    INK  = colors.HexColor("#1a1a1a")
    MUTE = colors.HexColor("#666666")
    styles = getSampleStyleSheet()
    h_title   = ParagraphStyle("ITitle", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=15, textColor=INK, spaceAfter=2, leading=18)
    h_sub     = ParagraphStyle("ISub", parent=styles["Normal"], fontName="Helvetica", fontSize=9, textColor=MUTE, spaceAfter=2, leading=12)
    h_sect    = ParagraphStyle("ISect", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=11.5, textColor=GOLD, spaceBefore=12, spaceAfter=4, leading=14)
    h_body    = ParagraphStyle("IBody", parent=styles["Normal"], fontName="Helvetica", fontSize=9.5, textColor=INK, alignment=TA_JUSTIFY, leading=14, spaceAfter=4)
    h_eyebrow = ParagraphStyle("IEye", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=8, textColor=MUTE, spaceBefore=8, spaceAfter=6, leading=10)

    def _header_footer(canvas, d):
        # Faint diagonal brand watermark behind the text — "intryns" in ink, "ic.ai"
        # in gold, echoing the Intrynsic wordmark (logo highlights the "ic").
        canvas.saveState()
        canvas.translate(105 * mm, 148 * mm)
        canvas.rotate(45)
        canvas.setFont("Helvetica-Bold", 64)
        w_a = canvas.stringWidth("intryns", "Helvetica-Bold", 64)
        w_b = canvas.stringWidth("ic.ai", "Helvetica-Bold", 64)
        x0 = -(w_a + w_b) / 2.0
        # Pass alpha INTO setFillColor — otherwise the colour resets alpha to 1.0
        # (opaque). ~0.05 keeps it a faint background tint behind the text.
        try:
            canvas.setFillColor(INK, 0.10)
            canvas.drawString(x0, -22, "intryns")
            canvas.setFillColor(GOLD, 0.12)
            canvas.drawString(x0 + w_a, -22, "ic.ai")
        except TypeError:
            # Older reportlab without the alpha arg: use a pre-diluted light grey.
            canvas.setFillColor(colors.HexColor("#eeeae0"))
            canvas.drawString(x0, -22, "intryns")
            canvas.drawString(x0 + w_a, -22, "ic.ai")
        canvas.restoreState()

        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(MUTE)
        canvas.drawString(18 * mm, 287 * mm, f"Intrynsic Research  |  {sector_name} Sector  |  Macro Impact Analysis")
        canvas.drawRightString(192 * mm, 287 * mm, date_str)
        canvas.setStrokeColor(colors.HexColor("#dddddd"))
        canvas.line(18 * mm, 285 * mm, 192 * mm, 285 * mm)
        canvas.drawCentredString(105 * mm, 10 * mm, f"Page {d.page}  ·  intrynsic.ai — generated {date.today().strftime('%d %b %Y')}")
        canvas.restoreState()

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
                            topMargin=22 * mm, bottomMargin=18 * mm,
                            title=f"Intrynsic Macro Analysis — {sector_name}")
    story = [
        Paragraph("Intrynsic Research  |  Macro Impact Analysis", h_title),
        Paragraph(f"{_pdf_text(sector_name)} Sector", h_sub),
    ]
    src_line  = ", ".join(sources_used) if sources_used else "Economic Survey, IBEF, RBI"
    docs_line = f"  |  {total_docs} documents analysed" if total_docs else ""
    story.append(Paragraph(f"Sources: {_pdf_text(src_line)}{docs_line}", h_sub))
    story.append(Spacer(1, 4))
    story.append(HRFlowable(width="100%", thickness=0.8, color=GOLD, spaceAfter=6))
    story.append(Paragraph("SECTOR ANALYSIS", h_eyebrow))
    for heading, body in sections:
        story.append(Paragraph(_pdf_text(heading), h_sect))
        story.append(Paragraph(_pdf_text(body), h_body))
    doc.build(story, onFirstPage=_header_footer, onLaterPages=_header_footer)
    buf.seek(0)

    safe_sector = re.sub(r"[^A-Za-z0-9]+", "_", sector_name).strip("_") or "Sector"
    fname = f"Intrynsic_Macro_{safe_sector}_{date.today().isoformat()}.pdf"
    return StreamingResponse(buf, media_type="application/pdf",
                             headers={"Content-Disposition": f'attachment; filename="{fname}"'})
