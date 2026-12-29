"""Printed customer statement."""

from __future__ import annotations

import io
from decimal import Decimal
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from server.forms.common import ACCENT, LIGHT
from server.models import Company


def _m(v) -> str:
    return f"{Decimal(v):,.2f}"


def statement_pdf(db, customer, data: dict) -> bytes:
    from server.forms.templates import form_settings

    company = db.query(Company).order_by(Company.id).first()
    cfg = form_settings(db)
    ACCENT = colors.HexColor(cfg["accent"])  # noqa: N806
    buf = io.BytesIO()
    styles = getSampleStyleSheet()
    normal = ParagraphStyle("n", parent=styles["Normal"], fontSize=9.5, leading=12)
    big = ParagraphStyle("b", parent=normal, fontSize=15, leading=18, fontName="Helvetica-Bold")
    title = ParagraphStyle("t", parent=normal, fontSize=20, leading=24, fontName="Helvetica-Bold", textColor=ACCENT)
    doc = SimpleDocTemplate(buf, pagesize=LETTER, leftMargin=0.75 * inch, rightMargin=0.75 * inch,
                            topMargin=0.7 * inch, bottomMargin=0.8 * inch, title=f"Statement - {customer.name}")
    d_from, d_to = data["date_from"], data["date_to"]
    who = [Paragraph(escape(company.name if company else ""), big)]
    if company and company.trn:
        who.append(Paragraph(f"TRN {escape(company.trn)}", normal))
    if cfg.get("logo_png"):
        import base64

        from reportlab.lib.utils import ImageReader
        from reportlab.platypus import Image

        raw = base64.b64decode(cfg["logo_png"])
        iw, ih = ImageReader(io.BytesIO(raw)).getSize()
        scale = min(2.2 * inch / iw, 0.85 * inch / ih)
        logo = Image(io.BytesIO(raw), width=iw * scale, height=ih * scale)
        logo.hAlign = "LEFT"
        who = [logo, Spacer(1, 4)] + who
    head = Table([[who, [Paragraph("STATEMENT", title),
                         Paragraph(f"{d_from:%d %b %Y} to {d_to:%d %b %Y}", normal)]]],
                 colWidths=[4.2 * inch, 2.8 * inch])
    bill = [Paragraph("<b>" + escape(customer.name) + "</b>", normal)]
    if customer.address:
        bill.append(Paragraph(escape(customer.address).replace("\n", "<br/>"), normal))
    if data.get("currency"):
        bill.append(Paragraph(f"Amounts in {escape(data['currency'])}", normal))
    story = [head, Spacer(1, 14), *bill, Spacer(1, 14)]
    rows = [["Date", "Type", "Number", "Charges", "Credits", "Balance"],
            [f"{d_from:%d %b %Y}", "Opening balance", "", "", "", _m(data["opening_balance"])]]
    for r in data["rows"]:
        rows.append([f"{r['date']:%d %b %Y}", r["type"], r["number"],
                     _m(r["charges"]) if r["charges"] else "", _m(r["credits"]) if r["credits"] else "",
                     _m(r["balance"])])
    t = Table(rows, colWidths=[0.95 * inch, 1.2 * inch, 1.15 * inch, 1.2 * inch, 1.2 * inch, 1.3 * inch], repeatRows=1)
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), ACCENT), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                           ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("FONTSIZE", (0, 0), (-1, -1), 9),
                           ("ALIGN", (3, 0), (-1, -1), "RIGHT"),
                           ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT])]))
    story += [t, Spacer(1, 12)]
    owing = data["closing_balance"]
    label = "Amount due" if owing >= 0 else "In credit"
    story.append(Table([[label, _m(abs(owing))]], colWidths=[1.8 * inch, 1.3 * inch], hAlign="RIGHT",
                       style=[("FONTNAME", (0, 0), (-1, -1), "Helvetica-Bold"), ("ALIGN", (1, 0), (1, 0), "RIGHT"),
                              ("LINEABOVE", (0, 0), (-1, 0), 0.8, ACCENT)]))
    ag = data["ageing"]
    story += [Spacer(1, 18), Paragraph("Unpaid invoices by how overdue they are", normal), Spacer(1, 4),
              Table([["Current", "1-30 days", "31-60 days", "61-90 days", "Over 90 days"],
                     [_m(ag["current"]), _m(ag["1-30"]), _m(ag["31-60"]), _m(ag["61-90"]), _m(ag["over 90"])]],
                    colWidths=[1.4 * inch] * 5,
                    style=[("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#bbbbbb")),
                           ("ALIGN", (0, 0), (-1, -1), "CENTER"), ("FONTSIZE", (0, 0), (-1, -1), 9),
                           ("BACKGROUND", (0, 0), (-1, 0), LIGHT)])]
    if cfg.get("payment_instructions"):
        story += [Spacer(1, 14), Paragraph("<b>How to pay</b>", normal),
                  Paragraph(escape(cfg["payment_instructions"]).replace("\n", "<br/>"), normal)]
    doc.build(story)
    return buf.getvalue()
