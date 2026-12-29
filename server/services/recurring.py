"""Recurring invoices: made and posted automatically on their dates by the
background service (rent, service contracts, subscriptions)."""

from __future__ import annotations

import calendar
import logging
from datetime import date, timedelta
from typing import Optional

from sqlalchemy import select

from server.models import RecurringInvoice
from server.services import audit

log = logging.getLogger(__name__)


def add_months(d: date, months: int) -> date:
    month = d.month - 1 + months
    year, month = d.year + month // 12, month % 12 + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


def advance(d: date, frequency: str) -> date:
    return {"weekly": lambda: d + timedelta(days=7), "monthly": lambda: add_months(d, 1),
            "quarterly": lambda: add_months(d, 3), "yearly": lambda: add_months(d, 12)}[frequency]()


class _Line:
    def __init__(self, data: dict):
        self.item_id = data.get("item_id")
        self.description = data["description"]
        self.quantity = data["quantity"]
        self.unit_price = data["unit_price"]
        self.tax_code_id = data.get("tax_code_id")


class _Payload:
    pass


def run_due(db, today: Optional[date] = None) -> list[str]:
    """Post every recurring invoice that has come due (one per missed date). Returns invoice numbers."""
    from server.services.invoicing import create_invoice

    today = today or date.today()
    made = []
    for t in db.scalars(select(RecurringInvoice).where(RecurringInvoice.is_active.is_(True),
                                                      RecurringInvoice.next_date <= today)):
        while t.is_active and t.next_date <= today:
            if t.end_date and t.next_date > t.end_date:
                t.is_active = False
                break
            p = _Payload()
            p.customer_id, p.invoice_date, p.due_date = t.customer_id, t.next_date, None
            p.reference, p.memo, p.job_id = t.name, t.memo, t.job_id
            p.lines = [_Line(l) for l in t.lines]
            invoice = create_invoice(db, p, t.created_by)
            t.last_invoice_id = invoice.id
            audit.record(db, None, "post", "invoice", invoice.id,
                         f"Recurring invoice '{t.name}': posted {invoice.number} for {invoice.total:,.2f}",
                         username="(automatic)")
            made.append(invoice.number)
            t.next_date = advance(t.next_date, t.frequency)
            if t.end_date and t.next_date > t.end_date:
                t.is_active = False
    db.flush()
    return made


def run_for(database) -> list[str]:
    with database.session_factory() as db:
        try:
            made = run_due(db)
            db.commit()
            return made
        except Exception:  # noqa: BLE001 - logged; tried again next minute
            db.rollback()
            log.exception("Recurring invoices failed")
            return []
