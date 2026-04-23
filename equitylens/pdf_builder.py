"""
EquityLens — PDF Report Builder
Converts the markdown report from Agent 2 into a professional PDF.
Uses reportlab for pure-Python PDF generation (no system dependencies).
"""
from __future__ import annotations
import re
from datetime import date
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import cm
from reportlab.lib import colors
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle,
    HRFlowable, KeepTogether,
)
from reportlab.lib.enums import TA_LEFT, TA_CENTER, TA_RIGHT, TA_JUSTIFY

# ── Colour palette ────────────────────────────────────────────────────────────
NAVY    = colors.HexColor("#1F3864")
BLUE    = colors.HexColor("#2E75B6")
LIGHT   = colors.HexColor("#DCE6F1")
GREEN   = colors.HexColor("#C6EFCE")
RED     = colors.HexColor("#FFC7CE")
YELLOW  = colors.HexColor("#FFEB9C")
GREY    = colors.HexColor("#F2F2F2")
WHITE   = colors.white
BLACK   = colors.black


def _styles():
    base = getSampleStyleSheet()
    styles = {
        "title": ParagraphStyle("title", parent=base["Title"],
                                fontSize=16, textColor=WHITE, spaceAfter=4,
                                alignment=TA_LEFT, fontName="Helvetica-Bold"),
        "subtitle": ParagraphStyle("subtitle", parent=base["Normal"],
                                   fontSize=10, textColor=LIGHT, spaceAfter=2,
                                   alignment=TA_LEFT, fontName="Helvetica"),
        "h1": ParagraphStyle("h1", parent=base["Heading1"],
                              fontSize=12, textColor=NAVY, spaceBefore=14,
                              spaceAfter=4, fontName="Helvetica-Bold",
                              borderPad=2, leading=14),
        "h2": ParagraphStyle("h2", parent=base["Heading2"],
                              fontSize=10, textColor=BLUE, spaceBefore=8,
                              spaceAfter=2, fontName="Helvetica-Bold", leading=12),
        "body": ParagraphStyle("body", parent=base["Normal"],
                               fontSize=9, textColor=BLACK, spaceAfter=4,
                               fontName="Helvetica", leading=13, alignment=TA_JUSTIFY),
        "bullet": ParagraphStyle("bullet", parent=base["Normal"],
                                 fontSize=9, textColor=BLACK, spaceAfter=2,
                                 fontName="Helvetica", leading=12,
                                 leftIndent=12, bulletIndent=0),
        "small": ParagraphStyle("small", parent=base["Normal"],
                                fontSize=7.5, textColor=colors.HexColor("#666666"),
                                fontName="Helvetica", leading=10, alignment=TA_CENTER),
        "table_hdr": ParagraphStyle("table_hdr", parent=base["Normal"],
                                    fontSize=8.5, textColor=WHITE,
                                    fontName="Helvetica-Bold", alignment=TA_CENTER),
        "table_cell": ParagraphStyle("table_cell", parent=base["Normal"],
                                     fontSize=8.5, textColor=BLACK,
                                     fontName="Helvetica", alignment=TA_RIGHT),
        "table_lbl": ParagraphStyle("table_lbl", parent=base["Normal"],
                                    fontSize=8.5, textColor=BLACK,
                                    fontName="Helvetica", alignment=TA_LEFT),
    }
    return styles


def _verdict_color(verdict: str):
    if "UNDER" in verdict: return GREEN
    if "OVER"  in verdict: return RED
    return YELLOW


# ─────────────────────────────────────────────────────────────────────────────
# MARKDOWN → reportlab elements
# ─────────────────────────────────────────────────────────────────────────────

def _md_to_elements(md: str, styles: dict) -> list:
    """
    Simple markdown parser for the report.
    Handles: # headings, ## subheadings, - bullets, | tables, **bold**, plain text.
    """
    elements = []
    lines = md.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i].rstrip()

        # H1
        if line.startswith("# "):
            elements.append(Spacer(1, 6))
            elements.append(Paragraph(line[2:], styles["h1"]))
            elements.append(HRFlowable(width="100%", thickness=1.5,
                                        color=NAVY, spaceAfter=4))
            i += 1

        # H2
        elif line.startswith("## "):
            elements.append(Spacer(1, 4))
            elements.append(Paragraph(line[3:], styles["h2"]))
            i += 1

        # Horizontal rule
        elif line.startswith("---"):
            elements.append(HRFlowable(width="100%", thickness=0.5,
                                        color=colors.HexColor("#BFBFBF"),
                                        spaceBefore=6, spaceAfter=6))
            i += 1

        # Table (lines starting with |)
        elif line.startswith("|"):
            table_lines = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                table_lines.append(lines[i])
                i += 1
            el = _parse_table(table_lines, styles)
            if el:
                elements.append(el)
                elements.append(Spacer(1, 4))

        # Bullet
        elif line.startswith("- ") or line.startswith("* "):
            txt = _md_inline(line[2:])
            elements.append(Paragraph(f"• {txt}", styles["bullet"]))
            i += 1

        # Bold line (entire line is **...**)
        elif line.startswith("**") and line.endswith("**"):
            elements.append(Paragraph(f"<b>{line[2:-2]}</b>", styles["body"]))
            i += 1

        # Empty line
        elif line.strip() == "":
            elements.append(Spacer(1, 3))
            i += 1

        # Normal paragraph
        elif line.strip():
            txt = _md_inline(line)
            elements.append(Paragraph(txt, styles["body"]))
            i += 1

        else:
            i += 1

    return elements


def _md_inline(text: str) -> str:
    """Convert **bold** and *italic* inline markdown to reportlab XML."""
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
    text = re.sub(r"\*(.+?)\*",     r"<i>\1</i>", text)
    return text


def _parse_table(lines: list[str], styles: dict):
    """Parse markdown table into reportlab Table."""
    rows = []
    for line in lines:
        if re.match(r"^\|[-| :]+\|$", line.strip()):
            continue   # separator row
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        rows.append(cells)

    if not rows:
        return None

    col_count = max(len(r) for r in rows)
    # Normalise row lengths
    rows = [r + [""] * (col_count - len(r)) for r in rows]

    # Convert to Paragraphs
    data = []
    for ri, row in enumerate(rows):
        style = styles["table_hdr"] if ri == 0 else styles["table_cell"]
        data.append([Paragraph(_md_inline(c), style) for c in row])

    col_w = [14 * cm / col_count] * col_count
    col_w[0] = 5.5 * cm   # first col wider (labels)

    t = Table(data, colWidths=col_w, repeatRows=1)
    style_cmds = [
        ("BACKGROUND",  (0, 0), (-1, 0),  NAVY),
        ("TEXTCOLOR",   (0, 0), (-1, 0),  WHITE),
        ("FONTNAME",    (0, 0), (-1, 0),  "Helvetica-Bold"),
        ("FONTSIZE",    (0, 0), (-1, -1), 8),
        ("GRID",        (0, 0), (-1, -1), 0.5, colors.HexColor("#BFBFBF")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [WHITE, GREY]),
        ("VALIGN",      (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING",  (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING",(0, 0),(-1, -1), 3),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING",(0, 0), (-1, -1), 4),
    ]
    t.setStyle(TableStyle(style_cmds))
    return t


# ─────────────────────────────────────────────────────────────────────────────
# COVER BAND
# ─────────────────────────────────────────────────────────────────────────────

def _cover_band(packet: dict, styles: dict) -> list:
    """Dark navy header band mimicking a sell-side cover page."""
    blended = packet["blended_iv"]
    fin     = packet["financials"]
    verdict = blended["verdict"]
    v_color = _verdict_color(verdict)

    header_data = [[
        Paragraph(f"<b>{packet['company']} ({packet['ticker']})</b>", styles["title"]),
        Paragraph(
            f"<b>Rating: {verdict}</b><br/>"
            f"Target: ₹{blended['iv']:,.0f} &nbsp;|&nbsp; CMP: ₹{packet['cmp']:,.0f} &nbsp;|&nbsp; "
            f"Upside: {blended['upside_pct']:+.1f}%",
            styles["subtitle"]
        ),
    ]]
    t = Table(header_data, colWidths=[10 * cm, 7.7 * cm])
    t.setStyle(TableStyle([
        ("BACKGROUND",  (0, 0), (-1, -1), NAVY),
        ("VALIGN",      (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING",(0, 0), (-1, -1), 10),
        ("TOPPADDING",  (0, 0), (-1, -1), 12),
        ("BOTTOMPADDING",(0,0), (-1, -1), 12),
        ("BACKGROUND",  (1, 0), (1, 0),   v_color),
    ]))
    return [t, Spacer(1, 8)]


# ─────────────────────────────────────────────────────────────────────────────
# MAIN ENTRY POINT
# ─────────────────────────────────────────────────────────────────────────────

def build_pdf(packet: dict, report_md: str, output_path: str):
    styles = _styles()
    today  = date.today().strftime("%d %B %Y")

    doc = SimpleDocTemplate(
        output_path,
        pagesize    = A4,
        leftMargin  = 1.8 * cm,
        rightMargin = 1.8 * cm,
        topMargin   = 1.5 * cm,
        bottomMargin= 1.5 * cm,
        title       = f"EquityLens — {packet['company']} Equity Research",
        author      = "EquityLens",
    )

    def _footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(colors.HexColor("#666666"))
        canvas.drawString(1.8 * cm, 1.0 * cm,
                          f"EquityLens Research  |  {today}  |  Not investment advice")
        canvas.drawRightString(A4[0] - 1.8 * cm, 1.0 * cm, f"Page {doc.page}")
        canvas.restoreState()

    story = []
    story += _cover_band(packet, styles)
    story += _md_to_elements(report_md, styles)

    doc.build(story, onFirstPage=_footer, onLaterPages=_footer)
    print(f"   📄 PDF saved → {output_path}")
