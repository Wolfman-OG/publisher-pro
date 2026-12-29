"""Reports as PDF (to print or save), Excel and CSV."""

from __future__ import annotations

import csv
import io
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from xml.sax.saxutils import escape

from server.reports.engine import Report

RIGHT_KINDS = {"money", "qty", "percent"}


def text(value: Any, kind: str) -> str:
    if value is None or value == "":
        return ""
    if kind == "money":
        d = Decimal(value)
        return f"({abs(d):,.2f})" if d < 0 else f"{d:,.2f}"
    if kind == "qty":
        d = Decimal(value).normalize()
        return f"{d:,f}" if d == d.to_integral() else f"{d:f}"
    if kind == "percent":
        return f"{Decimal(value):,.1f}%"
    if kind == "date":
        d = date.fromisoformat(value) if isinstance(value, str) else value
        return d.strftime("%d %b %Y")
    return str(value)


def to_csv(rep: Report) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([rep.company])
    w.writerow([rep.title, rep.subtitle])
    w.writerow([])
    w.writerow([c.label for c in rep.columns])
    for r in rep.rows:
        cells = []
        for i, c in enumerate(rep.columns):
            v = r.cells.get(c.key)
            if c.kind in RIGHT_KINDS and v is not None:
                cells.append(str(v))
            else:
                cells.append(("  " * r.level if i == 0 else "") + text(v, c.kind))
        w.writerow(cells)
    for n in rep.notes:
        w.writerow([n])
    return buf.getvalue().encode("utf-8-sig")


def to_xlsx(rep: Report) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = rep.title[:31]
    ws.append([rep.company])
    ws.append([rep.title])
    ws.append([rep.subtitle])
    ws.append([])
    ws["A1"].font = Font(bold=True, size=12)
    ws["A2"].font = Font(bold=True, size=14, color="1F6F5C")
    ws.append([c.label for c in rep.columns])
    head = ws.max_row
    fill = PatternFill("solid", fgColor="1F6F5C")
    for i, c in enumerate(rep.columns, start=1):
        cell = ws.cell(head, i)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = fill
        if c.kind in RIGHT_KINDS:
            cell.alignment = Alignment(horizontal="right")
    formats = {"money": "#,##0.00;(#,##0.00)", "qty": "#,##0.####", "percent": '0.0"%"', "date": "dd mmm yyyy"}
    thin = Side(style="thin", color="888888")
    for r in rep.rows:
        values = []
        for c in rep.columns:
            v = r.cells.get(c.key)
            if v is None:
                values.append(None)
            elif c.kind in ("money", "qty", "percent"):
                values.append(float(Decimal(v)))
            elif c.kind == "date":
                values.append(date.fromisoformat(v) if isinstance(v, str) else v)
            else:
                values.append(str(v))
        ws.append(values)
        n = ws.max_row
        for i, c in enumerate(rep.columns, start=1):
            cell = ws.cell(n, i)
            if c.kind in formats:
                cell.number_format = formats[c.kind]
            if r.style in ("section", "subtotal", "total"):
                cell.font = Font(bold=True)
            if r.style in ("subtotal", "total") and c.kind == "money":
                cell.border = Border(top=thin, bottom=Side(style="double", color="888888") if r.style == "total" else None)
        ws.cell(n, 1).alignment = Alignment(indent=r.level * 2)
    for n in rep.notes:
        ws.append([])
        ws.append([n])
    for i, c in enumerate(rep.columns, start=1):
        width = max([len(c.label)] + [len(text(r.cells.get(c.key), c.kind)) + r.level * 2 * (i == 1)
                                      for r in rep.rows] + [10])
        ws.column_dimensions[get_column_letter(i)].width = min(60, width + 2)
    ws.freeze_panes = ws.cell(head + 1, 1)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def to_pdf(rep: Report) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import LETTER, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import inch
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    from server.forms.common import ACCENT, LIGHT

    wide = len(rep.columns) > 6
    size = landscape(LETTER) if wide else LETTER
    buf = io.BytesIO()
    styles = getSampleStyleSheet()
    small = ParagraphStyle("s", parent=styles["Normal"], fontSize=8.5, leading=10.5)
    bold = ParagraphStyle("b", parent=small, fontName="Helvetica-Bold")

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(colors.HexColor("#666666"))
        canvas.drawString(0.6 * inch, 0.45 * inch, f"Printed {datetime.now():%d %b %Y %H:%M}")
        canvas.drawRightString(size[0] - 0.6 * inch, 0.45 * inch, f"Page {doc.page}")
        canvas.restoreState()

    doc = SimpleDocTemplate(buf, pagesize=size, leftMargin=0.6 * inch, rightMargin=0.6 * inch, topMargin=0.6 * inch,
                            bottomMargin=0.75 * inch, title=f"{rep.title} - {rep.subtitle}")
    story = [Paragraph(escape(rep.company), ParagraphStyle("c", parent=styles["Normal"], fontSize=11,
                                                           fontName="Helvetica-Bold")),
             Paragraph(escape(rep.title), ParagraphStyle("t", parent=styles["Title"], fontSize=17, alignment=0,
                                                         textColor=ACCENT, spaceAfter=2)),
             Paragraph(escape(rep.subtitle), styles["Normal"]), Spacer(1, 10)]
    data = [[Paragraph(f"<b>{escape(c.label)}</b>", ParagraphStyle("h", parent=small, textColor=colors.white,
                                                                   alignment=2 if c.kind in RIGHT_KINDS else 0))
             for c in rep.columns]]
    style = [("BACKGROUND", (0, 0), (-1, 0), ACCENT), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
             ("FONTSIZE", (0, 0), (-1, -1), 8.5), ("TOPPADDING", (0, 0), (-1, -1), 2.5),
             ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5)]
    for i, r in enumerate(rep.rows, start=1):
        row = []
        for j, c in enumerate(rep.columns):
            t = escape(text(r.cells.get(c.key), c.kind))
            if j == 0 and r.level:
                t = "&nbsp;" * (4 * r.level) + t
            st = bold if r.style in ("section", "subtotal", "total") else small
            if c.kind in RIGHT_KINDS:
                st = ParagraphStyle(f"r{i}{j}", parent=st, alignment=2)
            row.append(Paragraph(t, st))
        data.append(row)
        if r.style == "subtotal":
            style.append(("LINEABOVE", (1, i), (-1, i), 0.5, colors.HexColor("#999999")))
        if r.style == "total":
            style += [("LINEABOVE", (0, i), (-1, i), 0.8, ACCENT), ("BACKGROUND", (0, i), (-1, i), LIGHT)]
    usable = size[0] - 1.2 * inch
    first = usable * (0.34 if len(rep.columns) > 3 else 0.55)
    rest = (usable - first) / max(1, len(rep.columns) - 1)
    widths = [first] + [rest] * (len(rep.columns) - 1)
    table = Table(data, colWidths=widths, repeatRows=1)
    table.setStyle(TableStyle(style))
    story.append(table)
    for n in rep.notes:
        story += [Spacer(1, 6), Paragraph(escape(n), ParagraphStyle("n", parent=small, textColor=colors.HexColor("#555555")))]
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()
