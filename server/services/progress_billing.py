"""Invoicing part of an estimate or sales order (progress billing).

Each source line remembers how much has been invoiced. An invoice can take any
quantity up to what is left, line by line, or a percentage of every line.
Voiding the invoice gives the quantities back.
"""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Optional

from sqlalchemy.orm import Session

from server.models import Estimate, EstimateLine, Invoice, SalesOrder, SalesOrderLine
from server.services import BusinessError, get_or_404
from server.services.invoicing import create_invoice

Q4 = Decimal("0.0001")


class _Line:
    def __init__(self, src, quantity: Decimal):
        self.item_id = src.item_id
        self.description = src.description
        self.quantity = quantity
        self.unit_price = src.unit_price
        self.tax_code_id = src.tax_code_id
        self.unit_id = getattr(src, "unit_id", None)
        self.estimate_line_id = src.id if isinstance(src, EstimateLine) else None
        self.sales_order_line_id = src.id if isinstance(src, SalesOrderLine) else None


class _Payload:
    pass


def remaining(line) -> Decimal:
    return Decimal(line.quantity) - Decimal(line.quantity_invoiced or 0)


def invoice_from_source(db: Session, source_type: str, source_id: int, invoice_date: Optional[date],
                        quantities: Optional[dict[int, Decimal]], percent: Optional[Decimal],
                        user_id: Optional[int]) -> Invoice:
    """quantities: {source line id: quantity}; or percent of each line's full quantity;
    neither: everything still to invoice."""
    if source_type == "estimate":
        source = get_or_404(db, Estimate, source_id, "Estimate")
        if source.status == "declined":
            raise BusinessError(f"Estimate {source.number} was declined")
    elif source_type == "sales_order":
        source = get_or_404(db, SalesOrder, source_id, "Sales order")
        if source.status in ("closed", "cancelled"):
            raise BusinessError(f"Sales order {source.number} is {source.status}")
    else:
        raise BusinessError("Unknown source")

    lines = []
    for src in source.lines:
        left = remaining(src)
        if quantities is not None:
            qty = Decimal(quantities.get(src.id, 0))
        elif percent is not None:
            if not (0 < percent <= 100):
                raise BusinessError("The percentage must be between 0 and 100")
            qty = (Decimal(src.quantity) * percent / 100).quantize(Q4, rounding=ROUND_HALF_UP)
        else:
            qty = left
        if qty < 0:
            raise BusinessError("Quantities can't be negative")
        if qty > left:
            raise BusinessError(f"'{src.description}': only {left.normalize():f} left to invoice")
        if qty > 0:
            lines.append(_Line(src, qty))
            src.quantity_invoiced = Decimal(src.quantity_invoiced or 0) + qty
    if not lines:
        raise BusinessError(f"Nothing left to invoice on {source.number}")

    p = _Payload()
    p.customer_id = source.customer_id
    p.invoice_date = invoice_date or date.today()
    p.due_date = None
    p.reference = source.reference
    p.memo = source.memo
    p.lines = lines
    p.job_id = source.job_id
    invoice = create_invoice(db, p, user_id, estimate=source if source_type == "estimate" else None)
    if source_type == "sales_order":
        invoice.sales_order_id = source.id
    for inv_line, src_line in zip(invoice.lines, lines):
        inv_line.estimate_line_id = src_line.estimate_line_id
        inv_line.sales_order_line_id = src_line.sales_order_line_id
    _update_status(source, source_type)
    db.flush()
    return invoice


def _update_status(source, source_type: str) -> None:
    done = all(remaining(l) <= 0 for l in source.lines)
    started = any(Decimal(l.quantity_invoiced or 0) > 0 for l in source.lines)
    if source_type == "estimate":
        source.status = "converted" if done else ("accepted" if started or source.status == "converted"
                                                  else source.status)
    else:
        source.status = "closed" if done else ("partial" if started else "open")


def give_back(db: Session, invoice: Invoice) -> None:
    """Invoice voided: its quantities can be invoiced again."""
    touched = {}
    for line in invoice.lines:
        for model, key, kind in ((EstimateLine, line.estimate_line_id, "estimate"),
                                 (SalesOrderLine, line.sales_order_line_id, "sales_order")):
            if key:
                src = db.get(model, key)
                src.quantity_invoiced = max(Decimal("0"), Decimal(src.quantity_invoiced) - Decimal(line.quantity))
                parent = src.estimate if kind == "estimate" else src.order
                touched[(kind, parent.id)] = parent
    for (kind, _), parent in touched.items():
        _update_status(parent, kind)
