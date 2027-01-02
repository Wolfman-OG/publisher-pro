"""Payslips: one page per employee, for one pay period: hours worked, earnings, deductions, net pay."""

from __future__ import annotations

import base64
import io
from decimal import Decimal
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from server.models import Company


def _m(v) -> str:
    return f"{Decimal(v):,.2f}"


def payslips_pdf(db, run, lines) -> bytes:
    from server.countries import pack_for
    from server.countries.profile import of
    from server.forms.templates import form_settings
    from server.payroll.pay_run import hours_worked

    company = db.query(Company).order_by(Company.id).first()
    pack, country = pack_for(db), of(db)
    cfg = form_settings(db)
    accent = colors.HexColor(cfg["accent"])
    light = colors.HexColor("#eef4f2")
    buf = io.BytesIO()
    styles = getSampleStyleSheet()
    n = ParagraphStyle("n", parent=styles["Normal"], fontSize=9.5, leading=12)
    small = ParagraphStyle("s", parent=n, fontSize=8, textColor=colors.HexColor("#555555"))
    big = ParagraphStyle("b", parent=n, fontSize=14, leading=17, fontName="Helvetica-Bold")
    title = ParagraphStyle("t", parent=n, fontSize=18, leading=22, fontName="Helvetica-Bold", textColor=accent,
                           alignment=2)
    doc = SimpleDocTemplate(buf, pagesize=LETTER, leftMargin=0.75 * inch, rightMargin=0.75 * inch,
                            topMargin=0.6 * inch, bottomMargin=0.6 * inch, title=f"Payslips {run.number}")
    story = []
    for i, l in enumerate(lines):
        e = l.employee
        who = []
        if cfg.get("logo_png"):
            from reportlab.lib.utils import ImageReader
            from reportlab.platypus import Image

            raw = base64.b64decode(cfg["logo_png"])
            iw, ih = ImageReader(io.BytesIO(raw)).getSize()
            s = min(1.8 * inch / iw, 0.6 * inch / ih)
            img = Image(io.BytesIO(raw), width=iw * s, height=ih * s)
            img.hAlign = "LEFT"
            who.append(img)
        who.append(Paragraph(escape(company.name if company else ""), big))
        head = Table([[who, [Paragraph("PAYSLIP", title),
                             Paragraph(f"Pay date {run.pay_date:%d %b %Y}", ParagraphStyle("r", parent=n, alignment=2)),
                             Paragraph(f"Period {run.period_start:%d %b} - {run.period_end:%d %b %Y}",
                                       ParagraphStyle("r2", parent=n, alignment=2))]]],
                     colWidths=[4.0 * inch, 3.0 * inch])
        head.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))
        info = Table([[Paragraph(f"<b>{escape(e.name)}</b><br/>{escape(e.job_title or '')}", n),
                       Paragraph(f"Employee no. {escape(e.number)}<br/>{escape(country.tax_id)} {escape(e.trn or '—')}<br/>"
                                 f"NIS {escape(e.nis_number or '—')}", n)]], colWidths=[3.5 * inch, 3.5 * inch])
        info.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), light), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                                  ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
        earn = [["Earnings", "Amount"]] + [[x["name"] + ("" if x["taxable"] else " (not taxed)"), _m(x["amount"])]
                                            for x in l.earnings]
        earn.append(["Total earnings", _m(l.gross + l.non_taxable)])
        ded = [["Deductions", "Amount"]] + [[x["name"], _m(x["amount"])] for x in l.deductions
                                             if Decimal(x["amount"]) or x["key"] in pack.EMPLOYEE_KEYS]
        ded.append(["Total deductions", _m(l.total_deductions)])

        def table(rows):
            t = Table(rows, colWidths=[2.3 * inch, 1.1 * inch])
            t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), accent), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                                   ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("FONTSIZE", (0, 0), (-1, -1), 9),
                                   ("ALIGN", (1, 0), (1, -1), "RIGHT"), ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                                   ("LINEABOVE", (0, -1), (-1, -1), 0.6, accent), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
            return t

        pair = Table([[table(earn), table(ded)]], colWidths=[3.5 * inch, 3.5 * inch])
        pair.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))
        net = Table([["NET PAY", _m(l.net)]], colWidths=[5.2 * inch, 1.8 * inch])
        net.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), accent), ("TEXTCOLOR", (0, 0), (-1, -1), colors.white),
                                 ("FONTNAME", (0, 0), (-1, -1), "Helvetica-Bold"), ("FONTSIZE", (0, 0), (-1, -1), 13),
                                 ("ALIGN", (1, 0), (1, 0), "RIGHT"), ("TOPPADDING", (0, 0), (-1, -1), 7),
                                 ("BOTTOMPADDING", (0, 0), (-1, -1), 7)]))
        normal, extra, standard = hours_worked(db, run, l)
        rows = [["Hours this pay period", "Normal", "Overtime", "Total"],
                ["Standard hours" if standard else "Hours worked", f"{normal:,.2f}", f"{extra:,.2f}",
                 f"{normal + extra:,.2f}"]]
        hours = Table(rows, colWidths=[3.4 * inch, 1.2 * inch, 1.2 * inch, 1.2 * inch])
        hours.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 9), ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
                                   ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                                   ("LINEBELOW", (0, 0), (-1, 0), 0.5, colors.HexColor("#999999"))]))
        er = ", ".join(f"{x['name']} {_m(x['amount'])}" for x in l.employer if Decimal(x["amount"]))
        bank = f"Paid to {escape(e.bank_name)} account ending {escape(e.bank_account[-4:])}." if e.bank_name and e.bank_account else ""
        story += [head, Spacer(1, 10), info, Spacer(1, 10), hours, Spacer(1, 12), pair, Spacer(1, 12), net, Spacer(1, 12),
                  Paragraph(f"Your employer also paid on your behalf: {escape(er)}." if er else "", small),
                  Paragraph(bank, small),
                  Paragraph(f"Statutory income {_m(l.statutory_income)}. {escape(pack.THRESHOLD_NOTE)}", small)]
        if i < len(lines) - 1:
            story.append(PageBreak())
    doc.build(story)
    return buf.getvalue()
