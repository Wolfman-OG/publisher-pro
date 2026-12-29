"""Sales orders: a customer's confirmed order, invoiced in one go or in parts.
Like estimates, they don't post to the ledger."""

from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from server.models import Customer, Estimate, SalesOrder, SalesOrderLine
from server.services import BusinessError, get_or_404
from server.services.documents import calculate, line_fields
from server.services.jobs import check_job
from server.services.numbering import next_number


def save_order(db: Session, payload, user_id: Optional[int], order: Optional[SalesOrder] = None) -> SalesOrder:
    customer = get_or_404(db, Customer, payload.customer_id, "Customer")
    check_job(db, payload.job_id, customer.id)
    calc = calculate(db, customer, payload.order_date, payload.lines)
    if order is None:
        order = SalesOrder(number=next_number(db, "sales_order"), status="open", created_by=user_id)
        db.add(order)
    elif order.status != "open" or any(l.quantity_invoiced for l in order.lines):
        raise BusinessError(f"Sales order {order.number} has been invoiced and can no longer be changed")
    order.customer_id = customer.id
    order.job_id = payload.job_id
    order.order_date = payload.order_date
    order.reference = (payload.reference or "").strip() or None
    order.memo = (payload.memo or "").strip() or None
    order.subtotal, order.tax_total, order.total = calc.subtotal, calc.tax_total, calc.total
    order.lines = [SalesOrderLine(**line_fields(l)) for l in calc.lines]
    db.flush()
    return order


def order_from_estimate(db: Session, estimate: Estimate, user_id: Optional[int]) -> SalesOrder:
    if estimate.status in ("declined", "converted"):
        raise BusinessError(f"Estimate {estimate.number} is {estimate.status}")

    class P:
        pass

    p = P()
    p.customer_id, p.job_id, p.order_date = estimate.customer_id, estimate.job_id, estimate.estimate_date
    p.reference, p.memo, p.lines = estimate.reference, estimate.memo, estimate.lines
    from datetime import date

    p.order_date = date.today()
    order = save_order(db, p, user_id)
    order.estimate_id = estimate.id
    estimate.status = "converted"
    for line in estimate.lines:
        line.quantity_invoiced = line.quantity  # carried over to the order
    db.flush()
    return order


def cancel_order(db: Session, order: SalesOrder) -> None:
    if order.status in ("closed", "cancelled"):
        raise BusinessError(f"Sales order {order.number} is already {order.status}")
    order.status = "cancelled"  # anything already invoiced stays invoiced
    db.flush()
