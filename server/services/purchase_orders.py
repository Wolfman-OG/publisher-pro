"""Purchase orders: what we have asked a supplier for. They don't post to the
accounts; bills made from them do."""

from __future__ import annotations

from decimal import Decimal
from typing import Optional

from sqlalchemy.orm import Session

from server.models import PurchaseOrder, PurchaseOrderLine, Vendor
from server.services import BusinessError, get_or_404
from server.services.numbering import next_number
from server.services.purchasing import calculate_purchase, line_fields


def save_order(db: Session, payload, user_id: Optional[int], order: Optional[PurchaseOrder] = None) -> PurchaseOrder:
    vendor = get_or_404(db, Vendor, payload.vendor_id, "Supplier")
    if not vendor.is_active:
        raise BusinessError(f"{vendor.name} is inactive")
    if order is not None:
        if order.status != "open" or any(l.quantity_billed for l in order.lines):
            raise BusinessError(f"Purchase order {order.number} has been billed and can't be changed")
    calc = calculate_purchase(db, vendor, payload.order_date, payload.lines)
    if order is None:
        order = PurchaseOrder(number=next_number(db, "purchase_order"), created_by=user_id)
        db.add(order)
    order.vendor_id = vendor.id
    order.order_date = payload.order_date
    order.expected_date = payload.expected_date
    order.reference = (payload.reference or "").strip() or None
    order.ship_to = (payload.ship_to or "").strip() or None
    order.memo = (payload.memo or "").strip() or None
    order.subtotal, order.tax_total, order.total = calc.subtotal, calc.tax_total, calc.total
    order.lines = [PurchaseOrderLine(**line_fields(l)) for l in calc.lines]
    db.flush()
    return order


def remaining(line: PurchaseOrderLine) -> Decimal:
    return max(Decimal("0"), line.quantity - line.quantity_billed)


def update_status(order: PurchaseOrder) -> None:
    if order.status == "cancelled":
        return
    billed = [l.quantity_billed for l in order.lines]
    if all(remaining(l) == 0 for l in order.lines):
        order.status = "closed"
    elif any(b > 0 for b in billed):
        order.status = "partial"
    else:
        order.status = "open"


def cancel_order(db: Session, order: PurchaseOrder) -> None:
    if order.status in ("cancelled", "closed"):
        raise BusinessError(f"Purchase order {order.number} is already {order.status}")
    order.status = "cancelled"
    db.flush()
