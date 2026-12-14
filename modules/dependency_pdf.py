"""Generate a printable PDF for the selected dependency report."""

from functools import lru_cache
from html import escape
from io import BytesIO
from math import atan2, cos, sin, hypot
from pathlib import Path

from reportlab.graphics.shapes import Circle, Drawing, Line, Polygon, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer, TableStyle


ACCENT = colors.HexColor("#6553BD")
INK = colors.HexColor("#30284F")
FONT_DIR = Path(__file__).resolve().parents[1] / "assets" / "fonts"


@lru_cache(maxsize=1)
def register_fonts():
    pdfmetrics.registerFont(TTFont("ReportSans", FONT_DIR / "DejaVuSans.ttf"))
    pdfmetrics.registerFont(TTFont("ReportSansBold", FONT_DIR / "DejaVuSans-Bold.ttf"))


def draw_graph(edges, positions, focus, width):
    height = 265
    drawing = Drawing(width, height)
    xs, ys = zip(*positions.values())
    pad, radius = 30, 13
    coordinates = {
        node: (
            width / 2 if max(xs) == min(xs) else
            pad + (x - min(xs)) / (max(xs) - min(xs)) * (width - 2 * pad),
            height / 2 if max(ys) == min(ys) else
            pad + (y - min(ys)) / (max(ys) - min(ys)) * (height - 2 * pad),
        )
        for node, (x, y) in positions.items()
    }

    pairs = {(edge["source"], edge["target"]) for edge in edges}
    for source, target in sorted(pairs):
        x1, y1 = coordinates[source]
        x2, y2 = coordinates[target]
        angle = atan2(y2 - y1, x2 - x1)
        if hypot(x2 - x1, y2 - y1) <= 2 * radius:
            continue
        dx, dy = cos(angle), sin(angle)
        if (target, source) in pairs:
            x1, y1, x2, y2 = x1 - 4 * dy, y1 + 4 * dx, x2 - 4 * dy, y2 + 4 * dx
        tip_x, tip_y = x2 - radius * dx, y2 - radius * dy
        drawing.add(Line(x1, y1, tip_x, tip_y, strokeColor=ACCENT, strokeWidth=1))
        drawing.add(Polygon(
            [tip_x, tip_y,
             tip_x - 7 * dx - 3 * dy, tip_y - 7 * dy + 3 * dx,
             tip_x - 7 * dx + 3 * dy, tip_y - 7 * dy - 3 * dx],
            fillColor=ACCENT, strokeColor=None,
        ))

    for node, (x, y) in coordinates.items():
        fill = ACCENT if node == focus else colors.HexColor("#F1EDFE")
        drawing.add(Circle(x, y, radius, fillColor=fill, strokeColor=ACCENT))
        drawing.add(String(x, y - 2.5, str(node), textAnchor="middle",
                           fontName="ReportSans", fontSize=7,
                           fillColor=colors.white if node == focus else INK))
    return drawing


def build_dependency_pdf(filename, snapshot, edges, graph_edges, positions, focus):
    register_fonts()
    output = BytesIO()
    doc = SimpleDocTemplate(output, pagesize=landscape(A4), title="MergeFlow | Dependencies",
                            leftMargin=38, rightMargin=38, topMargin=36, bottomMargin=38)
    body = ParagraphStyle("Body", fontName="ReportSans", fontSize=9, leading=13, textColor=INK)
    title = ParagraphStyle("Title", parent=body, fontName="ReportSansBold", fontSize=22, leading=28)
    heading = ParagraphStyle("Heading", parent=body, fontName="ReportSansBold",
                             textColor=colors.white)
    scope = "All links" if focus is None else f"Direct links for MR {focus}"
    story = [
        Paragraph("MergeFlow · Dependencies", title),
        Paragraph(escape(f"{filename}  |  {snapshot}  |  {scope}"), body),
        Spacer(1, 10),
        Paragraph(f"Links in report: {len(edges)} · Links in graph: {len(graph_edges)}", body),
        Paragraph("An arrow points from the required MR to its dependent MR.", body),
        draw_graph(graph_edges, positions, focus, doc.width - 12),
        Spacer(1, 12),
    ]
    rows = [[Paragraph(value, heading) for value in ("Required MR", "Dependent MR", "Type", "Evidence")]]
    for edge in edges:
        rows.append([
            Paragraph(escape(str(edge.get(key) or "—")), body)
            for key in ("source", "target", "type", "evidence")
        ])
    table = LongTable(
        rows, colWidths=[90, 90, 90, doc.width - 282],
        repeatRows=1, splitInRow=1, hAlign="LEFT",
    )
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), ACCENT),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F7F5FC")]),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
    ]))
    story.append(table)

    def footer(canvas, document):
        canvas.setFont("ReportSans", 8)
        canvas.setFillColor(INK)
        canvas.drawRightString(document.pagesize[0] - 38, 21, f"MergeFlow  /  {document.page}")

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return output.getvalue()
