"""Vehicle mileage (Stage 14c): trips by vehicle, dated rates per kilometre, and
billing customers for billable trips on an invoice."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from server.models import Customer, Job, MileageRate, MileageTrip, Vehicle
from server.services import ZERO, BusinessError, get_or_404, money

KM = Decimal("0.1")


def rate_on(db: Session, on: date) -> Optional[MileageRate]:
    return db.scalar(select(MileageRate).where(MileageRate.effective_from <= on)
                     .order_by(MileageRate.effective_from.desc()).limit(1))


def set_rate(db: Session, effective_from: date, cost_rate, billing_rate) -> MileageRate:
    cost, bill = Decimal(str(cost_rate)), Decimal(str(billing_rate))
    if cost < 0 or bill < 0:
        raise BusinessError("Rates can't be negative")
    r = db.scalar(select(MileageRate).where(MileageRate.effective_from == effective_from))
    if r is None:
        r = MileageRate(effective_from=effective_from)
        db.add(r)
    r.cost_rate, r.billing_rate = cost, bill
    db.flush()
    return r


def apply(db: Session, trip: MileageTrip, payload) -> MileageTrip:
    if trip.invoice_id:
        raise BusinessError("This trip has been invoiced; void the invoice to change it")
    vehicle = get_or_404(db, Vehicle, payload.vehicle_id, "Vehicle")
    if not vehicle.is_active and vehicle.id != trip.vehicle_id:
        raise BusinessError(f"{vehicle.name} is inactive")
    start, end = payload.start_odometer, payload.end_odometer
    if start is not None and end is not None:
        if Decimal(str(end)) <= Decimal(str(start)):
            raise BusinessError("The odometer at the end must be more than at the start")
        distance = Decimal(str(end)) - Decimal(str(start))
    else:
        distance = Decimal(str(payload.distance or 0))
    distance = distance.quantize(KM)
    if distance <= 0:
        raise BusinessError("Enter the distance, or the odometer readings at the start and end")
    purpose = (payload.purpose or "").strip()
    if not purpose:
        raise BusinessError("Enter what the trip was for")
    customer = get_or_404(db, Customer, payload.customer_id, "Customer") if payload.customer_id else None
    if payload.job_id:
        job = get_or_404(db, Job, payload.job_id, "Job")
        if customer is None:
            customer = db.get(Customer, job.customer_id)
        elif job.customer_id != customer.id:
            raise BusinessError("That job is for another customer")
    if payload.billable and customer is None:
        raise BusinessError("Choose the customer to bill for this trip")
    trip.trip_date, trip.vehicle_id, trip.driver = payload.trip_date, vehicle.id, (payload.driver or "").strip() or None
    trip.start_odometer, trip.end_odometer, trip.distance = start, end, distance
    trip.purpose, trip.customer_id, trip.job_id = purpose, customer.id if customer else None, payload.job_id
    trip.billable, trip.notes = bool(payload.billable), (payload.notes or "").strip() or None
    db.flush()
    return trip


def value(db: Session, trip: MileageTrip) -> tuple[Optional[Decimal], Optional[Decimal]]:
    r = rate_on(db, trip.trip_date)
    if r is None:
        return None, None
    return money(trip.distance * r.cost_rate), money(trip.distance * r.billing_rate)


def unbilled(db: Session, customer_id: Optional[int] = None) -> list[MileageTrip]:
    q = select(MileageTrip).where(MileageTrip.billable.is_(True), MileageTrip.invoice_id.is_(None)) \
        .order_by(MileageTrip.trip_date, MileageTrip.id)
    if customer_id:
        q = q.where(MileageTrip.customer_id == customer_id)
    return list(db.scalars(q))


class _Line:
    def __init__(self, **kw):
        self.__dict__.update(kw)


def invoice_trips(db: Session, customer_id: int, trip_ids: list[int], invoice_date: date,
                  user_id: Optional[int]):
    """One invoice line per trip, at the billing rate on the trip's date."""
    from server.services import currency
    from server.services.invoicing import create_invoice

    customer = get_or_404(db, Customer, customer_id, "Customer")
    trips = []
    for tid in trip_ids:
        t = get_or_404(db, MileageTrip, tid, "Trip")
        if t.customer_id != customer.id or not t.billable:
            raise BusinessError(f"The trip on {t.trip_date:%d %b %Y} isn't billable to {customer.name}")
        if t.invoice_id:
            raise BusinessError(f"The trip on {t.trip_date:%d %b %Y} has already been invoiced")
        trips.append(t)
    if not trips:
        raise BusinessError("Choose the trips to invoice")
    cur = currency.foreign(db, customer.currency)
    conv = currency.resolve_rate(db, cur, invoice_date) if cur else Decimal("1")
    lines, jobs = [], {t.job_id for t in trips}
    for t in trips:
        r = rate_on(db, t.trip_date)
        if r is None or r.billing_rate <= 0:
            raise BusinessError(f"There is no billing rate for {t.trip_date:%d %b %Y}; set one under Mileage rates")
        price = (r.billing_rate / conv).quantize(Decimal("0.0001"))
        lines.append(_Line(item_id=None, description=f"Mileage {t.trip_date:%d %b %Y}: {t.purpose} "
                                                     f"({t.vehicle.name}, {t.distance.normalize():f} km)",
                           quantity=t.distance, unit_price=price, tax_code_id=None))
    payload = _Line(customer_id=customer.id, job_id=jobs.pop() if len(jobs) == 1 else None, invoice_date=invoice_date,
                    due_date=None, reference=None, memo="Mileage", lines=lines, exchange_rate=None)
    inv = create_invoice(db, payload, user_id)
    for t in trips:
        t.invoice_id = inv.id
    db.flush()
    return inv


def release_invoice(db: Session, invoice_id: int) -> None:
    """A voided invoice gives its trips back to bill again."""
    for t in db.scalars(select(MileageTrip).where(MileageTrip.invoice_id == invoice_id)):
        t.invoice_id = None
    db.flush()


def totals(trips) -> dict:
    return {"trips": len(trips), "distance": sum((t.distance for t in trips), ZERO)}
