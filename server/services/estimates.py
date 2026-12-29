"""Estimates. These are offers to a customer: nothing here touches the ledger."""

from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from server.models import Customer, Estimate, EstimateLine
from server.services import BusinessError, get_or_404, money
from server.services.documents import calculate, line_fields
from server.services.numbering import next_number

EDITABLE = ("draft", "sent")
ALLOWED_MOVES = {
    "draft": {"sent", "accepted", "declined"},
    "sent": {"draft", "accepted", "declined"},
    "accepted": {"sent", "declined"},
    "declined": {"draft", "sent"},
    "converted": set(),
}


def save_estimate(db: Session, payload, user_id: Optional[int], estimate: Optional[Estimate] = None) -> Estimate:
    customer = get_or_404(db, Customer, payload.customer_id, "Customer")
    if not customer.is_active:
        raise BusinessError(f"{customer.name} is inactive")
    if payload.expiry_date and payload.expiry_date < payload.estimate_date:
        raise BusinessError("The expiry date is before the estimate date")
    calc = calculate(db, customer, payload.estimate_date, payload.lines)

    if payload.expected_subtotal is not None and money(payload.expected_subtotal) != calc.subtotal:
        raise BusinessError(
            f"The lines add up to {calc.subtotal:,.2f} but the PDF subtotal is "
            f"{money(payload.expected_subtotal):,.2f}. Check the quantities and prices."
        )

    if estimate is None:
        estimate = Estimate(number=next_number(db, "estimate"), status="draft", created_by=user_id)
        db.add(estimate)
    elif estimate.status not in EDITABLE:
        raise BusinessError(f"Estimate {estimate.number} is {estimate.status} and can no longer be changed")

    from server.services.jobs import check_job

    check_job(db, payload.job_id, customer.id)
    estimate.customer_id = customer.id
    estimate.job_id = payload.job_id
    estimate.estimate_date = payload.estimate_date
    estimate.expiry_date = payload.expiry_date
    estimate.reference = (payload.reference or "").strip() or None
    estimate.memo = (payload.memo or "").strip() or None
    if payload.source_filename:
        estimate.source_filename = payload.source_filename
    estimate.subtotal, estimate.tax_total, estimate.total = calc.subtotal, calc.tax_total, calc.total
    estimate.lines = [EstimateLine(**line_fields(l)) for l in calc.lines]
    db.flush()
    return estimate


def set_status(db: Session, estimate: Estimate, status: str) -> None:
    if status == estimate.status:
        return
    if status not in ALLOWED_MOVES.get(estimate.status, set()):
        raise BusinessError(f"An estimate that is {estimate.status} cannot be marked {status}")
    estimate.status = status
    db.flush()
