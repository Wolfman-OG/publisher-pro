"""Make sample quote PDFs in two different layouts, for tests and demos.

    python -m tests.samples.make_quotes OUTPUT_DIR
"""

from __future__ import annotations

import io
import sys
from decimal import Decimal
from pathlib import Path

from reportlab.lib.pagesizes import LETTER
from reportlab.pdfgen import canvas

TWO = Decimal("0.01")

CODE_FIRST_LINES = [
    ("CEM-42", "Cement 42.5kg bag", Decimal("40"), Decimal("1850.00")),
    ("RB-12", "Rebar 12mm x 6m", Decimal("25"), Decimal("1420.00")),
    ("BLK-6", "Concrete block 6 inch", Decimal("300"), Decimal("185.00")),
    ("SAND-T", "Sand per truck load", Decimal("2"), Decimal("38500.00")),
]

DESCRIPTION_FIRST_LINES = [
    ("Zinc sheet 10ft corrugated", Decimal("30"), Decimal("4250.00")),
    ("Roofing nails 5lb box", Decimal("6"), Decimal("1180.50")),
    ("Labour - roof installation", Decimal("1"), Decimal("65000.00")),
]


def _money(d: Decimal) -> str:
    return f"{d:,.2f}"


def code_first_quote(customer: str = "Blue Mountain Hardware Ltd", number: str = "Q-2026-0145",
                     date_text: str = "12/12/2026", lines=CODE_FIRST_LINES, gct_rate=Decimal("15")) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=LETTER)
    c.setFont("Helvetica-Bold", 16)
    c.drawString(50, 740, "Caribbean Builders Supply")
    c.setFont("Helvetica", 10)
    c.drawString(50, 724, "14 Spanish Town Road, Kingston 11  |  876-555-0123")
    c.setFont("Helvetica-Bold", 14)
    c.drawString(400, 740, "QUOTATION")
    c.setFont("Helvetica", 10)
    c.drawString(400, 724, f"Quote No: {number}")
    c.drawString(400, 710, f"Date: {date_text}")
    c.drawString(50, 690, f"Customer: {customer}")

    y = 650
    c.setFont("Helvetica-Bold", 10)
    for x, text in ((50, "Item Code"), (130, "Description"), (340, "Qty"), (400, "Unit Price"), (490, "Amount")):
        c.drawString(x, y, text)
    c.setFont("Helvetica", 10)
    subtotal = Decimal("0")
    for code, desc, qty, price in lines:
        y -= 18
        amount = (qty * price).quantize(TWO)
        subtotal += amount
        c.drawString(50, y, code)
        c.drawString(130, y, desc)
        c.drawRightString(365, y, f"{qty}")
        c.drawRightString(460, y, _money(price))
        c.drawRightString(550, y, _money(amount))
    tax = (subtotal * gct_rate / 100).quantize(TWO)
    y -= 30
    for label, value in (("Subtotal", subtotal), (f"GCT {gct_rate}%", tax), ("Total", subtotal + tax)):
        c.drawString(400, y, label)
        c.drawRightString(550, y, _money(value))
        y -= 16
    c.drawString(50, y - 20, "Prices valid for 30 days.")
    c.showPage()
    c.save()
    return buf.getvalue()


def description_first_quote(customer: str = "Mandeville Roofing Co", number: str = "1043",
                            date_text: str = "December 12, 2026", lines=DESCRIPTION_FIRST_LINES) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=LETTER)
    c.setFont("Helvetica-Bold", 18)
    c.drawString(50, 740, f"ESTIMATE # {number}")
    c.setFont("Helvetica", 10)
    c.drawString(50, 722, f"Date: {date_text}")
    c.drawString(50, 708, f"Prepared for: {customer}")
    y = 670
    c.setFont("Helvetica-Bold", 10)
    for x, text in ((50, "Description"), (330, "Qty"), (400, "Rate"), (490, "Total")):
        c.drawString(x, y, text)
    c.setFont("Helvetica", 10)
    subtotal = Decimal("0")
    for desc, qty, price in lines:
        y -= 18
        amount = (qty * price).quantize(TWO)
        subtotal += amount
        c.drawString(50, y, desc)
        c.drawRightString(350, y, f"{qty}")
        c.drawRightString(450, y, _money(price))
        c.drawRightString(550, y, _money(amount))
    tax = (subtotal * Decimal("0.15")).quantize(TWO)
    y -= 30
    for label, value in (("Sub-total", subtotal), ("GCT (15%)", tax), ("Grand Total", subtotal + tax)):
        c.drawString(400, y, label)
        c.drawRightString(550, y, _money(value))
        y -= 16
    c.showPage()
    c.save()
    return buf.getvalue()


def main(out: str) -> None:
    folder = Path(out)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "quote_code_first.pdf").write_bytes(code_first_quote())
    (folder / "quote_description_first.pdf").write_bytes(description_first_quote())
    print(f"Wrote sample quotes to {folder}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "sample_quotes")
