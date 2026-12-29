"""Printed cheque on a standard voucher cheque (Letter: cheque at the top,
two stubs below for the supplier and our records)."""

from __future__ import annotations

import io
from decimal import Decimal

from reportlab.lib import colors
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.units import inch
from reportlab.pdfgen import canvas

from server.models import BillPayment, Company
from server.services.purchasing import amount_in_words


def _m(v) -> str:
    return f"{Decimal(v):,.2f}"


def _details(doc) -> tuple[str, list[tuple[str, str, str]]]:
    """Payee and the lines the stub lists: (reference, description, amount)."""
    if isinstance(doc, BillPayment):
        payee = doc.vendor.print_name or doc.vendor.name
        rows = [(a.bill.vendor_ref or a.bill.number, f"Bill {a.bill.number} dated {a.bill.bill_date:%d %b %Y}",
                 _m(a.amount)) for a in doc.allocations]
    else:
        payee = doc.payee
        rows = [(l.account.code, l.description, _m(l.amount + l.tax_amount)) for l in doc.lines]
    return payee, rows


def _stub(c: canvas.Canvas, top: float, title: str, doc, payee: str, rows, company_name: str) -> None:
    w = LETTER[0]
    date = getattr(doc, "payment_date", None) or doc.expense_date
    c.setFont("Helvetica-Bold", 10)
    c.drawString(0.6 * inch, top, f"{company_name}  -  {title}")
    c.setFont("Helvetica", 9)
    c.drawRightString(w - 0.6 * inch, top, f"Cheque {doc.cheque_number}   {date:%d %b %Y}")
    c.drawString(0.6 * inch, top - 16, f"Paid to: {payee}")
    y = top - 36
    c.setFont("Helvetica-Bold", 8.5)
    c.drawString(0.6 * inch, y, "Reference")
    c.drawString(1.9 * inch, y, "Details")
    c.drawRightString(w - 0.6 * inch, y, "Amount")
    c.setStrokeColor(colors.HexColor("#999999"))
    c.line(0.6 * inch, y - 3, w - 0.6 * inch, y - 3)
    c.setFont("Helvetica", 8.5)
    for ref, text, amt in rows[:9]:
        y -= 13
        c.drawString(0.6 * inch, y, str(ref)[:18])
        c.drawString(1.9 * inch, y, str(text)[:80])
        c.drawRightString(w - 0.6 * inch, y, amt)
    if len(rows) > 9:
        y -= 13
        c.drawString(1.9 * inch, y, f"... and {len(rows) - 9} more")
    y -= 18
    c.setFont("Helvetica-Bold", 9)
    c.drawRightString(w - 0.6 * inch, y, f"Total {_m(doc.amount if isinstance(doc, BillPayment) else doc.total)}")


def cheque_pdf(db, doc) -> bytes:
    company = db.query(Company).order_by(Company.id).first()
    name = company.name if company else ""
    payee, rows = _details(doc)
    amount = doc.amount if isinstance(doc, BillPayment) else doc.total
    date = getattr(doc, "payment_date", None) or doc.expense_date
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=LETTER)
    c.setTitle(f"Cheque {doc.cheque_number}")
    w, h = LETTER
    third = h / 3
    if doc.status == "void":
        c.saveState()
        c.setFont("Helvetica-Bold", 90)
        c.setFillColor(colors.Color(0.8, 0.1, 0.1, alpha=0.25))
        c.translate(w / 2, h / 2)
        c.rotate(30)
        c.drawCentredString(0, 0, "VOID")
        c.restoreState()

    # Cheque (top third). Positions suit common Jamaican voucher cheques; the bank's
    # own name, MICR line and cheque number are already printed on the stock.
    top = h - 0.55 * inch
    c.setFont("Helvetica", 10)
    c.drawRightString(w - 0.7 * inch, top - 0.45 * inch, f"Date  {date:%d/%m/%Y}")
    c.drawString(0.7 * inch, top - 1.0 * inch, "Pay")
    c.setFont("Helvetica-Bold", 11)
    c.drawString(1.1 * inch, top - 1.0 * inch, payee)
    c.drawRightString(w - 0.7 * inch, top - 1.0 * inch, f"**{_m(amount)}**")
    c.setFont("Helvetica", 10)
    words = amount_in_words(amount) + " " + "*" * 8
    c.drawString(0.7 * inch, top - 1.35 * inch, words[:110])
    if doc.memo:
        c.setFont("Helvetica", 8.5)
        c.drawString(0.7 * inch, top - 2.2 * inch, f"Memo: {doc.memo[:70]}")
    c.setStrokeColor(colors.HexColor("#555555"))
    c.line(w - 3.4 * inch, top - 2.15 * inch, w - 0.7 * inch, top - 2.15 * inch)
    c.setFont("Helvetica", 7.5)
    c.drawCentredString(w - 2.05 * inch, top - 2.3 * inch, "Authorised signature")
    c.setDash(2, 3)
    c.line(0.3 * inch, h - third, w - 0.3 * inch, h - third)
    c.line(0.3 * inch, h - 2 * third, w - 0.3 * inch, h - 2 * third)
    c.setDash()
    _stub(c, h - third - 0.45 * inch, "Supplier copy", doc, payee, rows, name)
    _stub(c, h - 2 * third - 0.45 * inch, "Our copy", doc, payee, rows, name)
    c.showPage()
    c.save()
    return buf.getvalue()
