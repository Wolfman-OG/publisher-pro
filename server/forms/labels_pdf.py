"""Barcode labels (Code 128) on A4 sheets: 3 across, 8 down."""

from __future__ import annotations

import io

from reportlab.graphics.barcode import code128
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

COLS, ROWS = 3, 8
MARGIN_X, MARGIN_Y = 8 * mm, 12 * mm


def labels_pdf(items, copies: int = 1, show_price: bool = True) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    w, h = A4
    cw, ch = (w - 2 * MARGIN_X) / COLS, (h - 2 * MARGIN_Y) / ROWS
    n = 0
    for item in items:
        for _ in range(copies):
            if n and n % (COLS * ROWS) == 0:
                c.showPage()
            col, row = n % COLS, (n // COLS) % ROWS
            x, y = MARGIN_X + col * cw, h - MARGIN_Y - (row + 1) * ch
            c.setFont("Helvetica-Bold", 8)
            c.drawString(x + 3 * mm, y + ch - 5 * mm, item.name[:38])
            bc = code128.Code128(item.barcode, barHeight=ch * 0.42, barWidth=0.32 * mm, humanReadable=True)
            bc.drawOn(c, x + max(2 * mm, (cw - bc.width) / 2), y + 6 * mm)
            c.setFont("Helvetica", 7)
            c.drawString(x + 3 * mm, y + 2.5 * mm, item.code)
            if show_price:
                c.setFont("Helvetica-Bold", 9)
                c.drawRightString(x + cw - 3 * mm, y + 2.5 * mm, f"$ {item.price:,.2f}")
            n += 1
    c.save()
    return buf.getvalue()
