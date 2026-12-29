"""Layout shared by printed estimates and invoices (Letter size, ReportLab)."""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Optional
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

ACCENT = colors.HexColor("#1f6f5c")
LIGHT = colors.HexColor("#e8f2ef")


@dataclass
class FormLine:
    description: str
    quantity: Decimal
    unit_price: Decimal
    tax_code: str
    amount: Decimal
    code: str = ""


@dataclass
class FormData:
    title: str  # ESTIMATE / INVOICE
    number: str
    company: dict
    customer: dict
    details: list[tuple[str, str]]  # (label, value) shown top right
    lines: list[FormLine]
    subtotal: Decimal
    tax_lines: list[tuple[str, Decimal]]
    total: Decimal
    after_total: list[tuple[str, Decimal]] = field(default_factory=list)  # paid / balance due
    notes: Optional[str] = None
    footer: Optional[str] = None
    stamp: Optional[str] = None  # VOID / PAID
    currency: str = "JMD"
    tax_word: str = "GCT"      # VAT outside Jamaica
    tax_id: str = "TRN"        # what the tax number is called
    party_label: str = "BILL TO"
    settings: dict = field(default_factory=dict)  # logo, accent colour, footers (forms/templates.py)


def _m(d: Decimal) -> str:
    return f"{Decimal(d):,.2f}"


def _q(d: Decimal) -> str:
    text = f"{Decimal(d).normalize():f}"
    return text


def _p(text: str, style) -> Paragraph:
    return Paragraph(escape(text or "").replace("\n", "<br/>"), style)


def render(form: FormData) -> bytes:
    buf = io.BytesIO()
    styles = getSampleStyleSheet()
    cfg = form.settings or {}
    ACCENT = colors.HexColor(cfg.get("accent") or "#1f6f5c")  # noqa: N806 - the form's own colour
    footer_text = form.footer
    if form.title == "INVOICE" and cfg.get("invoice_footer"):
        footer_text = cfg["invoice_footer"]
    if form.title == "ESTIMATE" and cfg.get("estimate_footer"):
        footer_text = cfg["estimate_footer"]
    show_codes = cfg.get("show_item_codes", True)
    normal = ParagraphStyle("n", parent=styles["Normal"], fontSize=9.5, leading=12)
    small = ParagraphStyle("s", parent=normal, fontSize=8.5, textColor=colors.HexColor("#555555"))
    big = ParagraphStyle("b", parent=normal, fontSize=15, leading=18, fontName="Helvetica-Bold")
    title = ParagraphStyle("t", parent=normal, fontSize=20, leading=24, fontName="Helvetica-Bold",
                           textColor=ACCENT, alignment=TA_RIGHT)
    right = ParagraphStyle("r", parent=normal, alignment=TA_RIGHT)

    def on_page(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.HexColor("#777777"))
        canvas.drawString(0.75 * inch, 0.5 * inch, footer_text or "")
        canvas.drawRightString(LETTER[0] - 0.75 * inch, 0.5 * inch, f"{form.number}  ·  page {doc.page}")
        if form.stamp:
            canvas.setFont("Helvetica-Bold", 72)
            canvas.setFillColor(colors.Color(0.8, 0.1, 0.1, alpha=0.15) if form.stamp == "VOID"
                                else colors.Color(0.1, 0.45, 0.35, alpha=0.15))
            canvas.translate(LETTER[0] / 2, LETTER[1] / 2)
            canvas.rotate(30)
            canvas.drawCentredString(0, 0, form.stamp)
        canvas.restoreState()

    doc = SimpleDocTemplate(buf, pagesize=LETTER, leftMargin=0.75 * inch, rightMargin=0.75 * inch,
                            topMargin=0.7 * inch, bottomMargin=0.8 * inch,
                            title=f"{form.title.title()} {form.number}", author=form.company.get("name", ""))
    story = []

    c = form.company
    company_lines = [c.get("address") or "", " · ".join(x for x in (c.get("phone"), c.get("email")) if x)]
    if c.get("trn"):
        company_lines.append(f"{form.tax_id} {c['trn']}")
    left = [_p(c.get("name", ""), big)] + [_p(x, small) for x in company_lines if x]
    if cfg.get("logo_png"):
        import base64

        from reportlab.lib.utils import ImageReader
        from reportlab.platypus import Image

        raw = base64.b64decode(cfg["logo_png"])
        iw, ih = ImageReader(io.BytesIO(raw)).getSize()
        scale = min(2.2 * inch / iw, 0.85 * inch / ih)
        logo = Image(io.BytesIO(raw), width=iw * scale, height=ih * scale)
        logo.hAlign = "LEFT"
        left = [logo, Spacer(1, 4)] + left
    detail_rows = [[_p(label, small), _p(value, right)] for label, value in form.details]
    details = Table(detail_rows, colWidths=[1.2 * inch, 1.6 * inch])
    details.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
                                 ("TOPPADDING", (0, 0), (-1, -1), 1)]))
    head = Table([[left, [Paragraph(form.title, title), Spacer(1, 6), details]]],
                 colWidths=[3.9 * inch, 3.1 * inch])
    head.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story += [head, Spacer(1, 18)]

    cu = form.customer
    bill = [_p(form.party_label, small), _p(cu.get("name", ""), ParagraphStyle("bn", parent=normal, fontName="Helvetica-Bold"))]
    for x in (cu.get("address"), cu.get("phone"), cu.get("email")):
        if x:
            bill.append(_p(x, normal))
    if cu.get("trn"):
        bill.append(_p(f"{form.tax_id} {cu['trn']}", normal))
    story += [Table([[bill]], colWidths=[7.0 * inch]), Spacer(1, 14)]

    rows = [["Description", "Qty", "Unit price", form.tax_word, f"Amount ({form.currency})"]]
    for l in form.lines:
        desc = f"{l.code}  {l.description}" if l.code and show_codes else l.description
        rows.append([_p(desc, normal), _q(l.quantity), _m(l.unit_price), l.tax_code, _m(l.amount)])
    table = Table(rows, colWidths=[3.45 * inch, 0.7 * inch, 1.0 * inch, 0.55 * inch, 1.3 * inch], repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), ACCENT),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 9.5),
        ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
        ("ALIGN", (3, 0), (3, -1), "CENTER"),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT]),
        ("LINEBELOW", (0, -1), (-1, -1), 0.5, colors.HexColor("#bbbbbb")),
    ]))
    story += [table, Spacer(1, 10)]

    totals = [["Subtotal", _m(form.subtotal)]]
    totals += [[label, _m(value)] for label, value in form.tax_lines]
    totals += [[f"Total ({form.currency})", _m(form.total)]]
    bold_rows = [len(totals) - 1]
    for label, value in form.after_total:
        totals.append([label, _m(value)])
    if form.after_total:
        bold_rows.append(len(totals) - 1)
    t = Table(totals, colWidths=[1.8 * inch, 1.3 * inch], hAlign="RIGHT")
    style = [("ALIGN", (1, 0), (1, -1), "RIGHT"), ("FONTSIZE", (0, 0), (-1, -1), 10)]
    for r in bold_rows:
        style += [("FONTNAME", (0, r), (-1, r), "Helvetica-Bold"), ("LINEABOVE", (0, r), (-1, r), 0.8, ACCENT)]
    t.setStyle(TableStyle(style))
    story.append(t)

    if form.notes:
        story += [Spacer(1, 18), _p("Notes", small), _p(form.notes, normal)]
    if form.title in ("INVOICE", "STATEMENT") and cfg.get("payment_instructions"):
        story += [Spacer(1, 14), _p("How to pay", small), _p(cfg["payment_instructions"], normal)]

    doc.build(story, onFirstPage=on_page, onLaterPages=on_page)
    return buf.getvalue()


def form_words(db) -> dict:
    """The country's words for forms: GCT or VAT, and what the tax number is called."""
    from server.countries.profile import of

    c = of(db)
    return {"tax_word": c.tax_word, "tax_id": c.tax_id}


def tax_summary(lines, tax_codes: dict[int, object], word: str = "GCT") -> list[tuple[str, Decimal]]:
    """'GCT 15%' -> amount, one row per rate actually charged."""
    groups: dict[str, Decimal] = {}
    for l in lines:
        if l.tax_amount and l.tax_amount > 0:
            label = f"{word} {Decimal(l.tax_rate).normalize():f}%"
            groups[label] = groups.get(label, Decimal("0")) + l.tax_amount
    return list(groups.items()) or [(word, Decimal("0"))]
