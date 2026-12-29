"""Reorder alerts: tracked items whose stock (on hand plus already on order)
has fallen to their reorder point, and purchase orders made from the list."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
from types import SimpleNamespace as NS
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from server.models import Item, PurchaseOrder, PurchaseOrderLine, Vendor
from server.services import ZERO, BusinessError, get_or_404


def on_order(db: Session) -> dict[int, Decimal]:
    out: dict[int, Decimal] = defaultdict(lambda: ZERO)
    rows = db.execute(select(PurchaseOrderLine.item_id, PurchaseOrderLine.quantity, PurchaseOrderLine.quantity_billed)
                      .join(PurchaseOrder, PurchaseOrder.id == PurchaseOrderLine.purchase_order_id)
                      .where(PurchaseOrder.status.in_(("open", "partial")), PurchaseOrderLine.item_id.is_not(None)))
    for item_id, qty, billed in rows:
        out[item_id] += max(ZERO, qty - billed)
    return out


def suggestion(item: Item, available: Decimal) -> Decimal:
    if item.reorder_qty:
        return item.reorder_qty
    return max(Decimal("1"), item.reorder_point * 2 - available)


def needing_reorder(db: Session) -> list[dict]:
    ordered = on_order(db)
    out = []
    for item in db.scalars(select(Item).where(Item.track_stock.is_(True), Item.is_active.is_(True),
                                              Item.reorder_point.is_not(None)).order_by(Item.code)):
        available = item.quantity_on_hand + ordered.get(item.id, ZERO)
        if available <= item.reorder_point:
            vendor = db.get(Vendor, item.preferred_vendor_id) if item.preferred_vendor_id else None
            out.append({"item_id": item.id, "code": item.code, "name": item.name, "on_hand": item.quantity_on_hand,
                        "on_order": ordered.get(item.id, ZERO), "reorder_point": item.reorder_point,
                        "suggested": suggestion(item, available), "cost": item.cost or item.average_cost,
                        "vendor_id": vendor.id if vendor else None, "vendor_name": vendor.name if vendor else None})
    return out


def create_orders(db: Session, lines: list, order_date: date, user_id: Optional[int]) -> list[PurchaseOrder]:
    """One purchase order per supplier for the chosen items."""
    from server.services.purchase_orders import save_order

    by_vendor: dict[int, list] = defaultdict(list)
    for l in lines:
        if l.vendor_id is None:
            item = get_or_404(db, Item, l.item_id, "Item")
            raise BusinessError(f"Choose a supplier for {item.code}")
        if l.quantity <= 0:
            continue
        by_vendor[l.vendor_id].append(l)
    if not by_vendor:
        raise BusinessError("Enter a quantity to order for at least one item")
    orders = []
    for vendor_id, items in by_vendor.items():
        po_lines = []
        for l in items:
            item = get_or_404(db, Item, l.item_id, "Item")
            po_lines.append(NS(item_id=item.id, account_id=None, description=item.name, quantity=l.quantity,
                               unit_price=item.cost or item.average_cost, tax_code_id=None))
        orders.append(save_order(db, NS(vendor_id=vendor_id, order_date=order_date, expected_date=None,
                                        reference=None, ship_to=None, memo="Reorder", lines=po_lines), user_id))
    return orders
