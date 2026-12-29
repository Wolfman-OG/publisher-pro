"""Invoices and customer payments."""

from __future__ import annotations

from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from server.security.roles import require
from server.services import audit
from server.auth import current_user, get_db
from server.forms.invoice_pdf import invoice_pdf
from server.models import Estimate, Invoice, JournalEntry, Payment, PaymentAllocation, User
from server.services import get_or_404
from server.services.invoicing import create_invoice, invoice_from_estimate, void_invoice
from server.services.payments import receive_payment, void_payment
from shared.schemas import (
    AllocationOut,
    DocLineOut,
    InvoiceFromEstimateIn,
    InvoiceIn,
    InvoiceOut,
    PaymentIn,
    PaymentOut,
    PaymentRef,
    VoidIn,
)

router = APIRouter(prefix="/api", dependencies=[Depends(current_user)])


def invoice_out(db: DbSession, inv: Invoice, with_lines: bool = True, names: Optional[dict] = None) -> InvoiceOut:
    """names: numbers looked up in bulk for a list (journal, estimate, job), to save a query per invoice."""
    out = InvoiceOut.model_validate(inv)
    out.customer_name = inv.customer.name
    out.balance = inv.balance
    out.home_balance = inv.home_balance
    if inv.status == "open":
        out.days_overdue = max(0, (date.today() - inv.due_date).days)
    if names is not None:
        out.estimate_number = names["estimate"].get(inv.estimate_id)
        out.job_name = names["job"].get(inv.job_id)
        out.journal_number = names["journal"].get(inv.journal_entry_id)
    else:
        if inv.estimate_id:
            out.estimate_number = db.scalar(select(Estimate.number).where(Estimate.id == inv.estimate_id))
        if getattr(inv, "job_id", None):
            from server.models import Job

            out.job_name = db.scalar(select(Job.name).where(Job.id == inv.job_id))
        if inv.journal_entry_id:
            out.journal_number = db.scalar(select(JournalEntry.number).where(JournalEntry.id == inv.journal_entry_id))
    if with_lines:
        out.lines = [DocLineOut.model_validate(l) for l in inv.lines]
        rows = db.execute(
            select(Payment.id, Payment.number, Payment.payment_date, PaymentAllocation.amount)
            .join(PaymentAllocation, PaymentAllocation.payment_id == Payment.id)
            .where(PaymentAllocation.invoice_id == inv.id, Payment.status == "posted")
            .order_by(Payment.payment_date)
        ).all()
        out.payments = [PaymentRef(payment_id=r[0], number=r[1], payment_date=r[2], amount=r[3]) for r in rows]
    else:
        out.lines = []
    return out


def payment_out(p: Payment) -> PaymentOut:
    fields = {name: getattr(p, name) for name in PaymentOut.model_fields
              if name not in ("customer_name", "allocations")}
    return PaymentOut(
        **fields,
        customer_name=p.customer.name,
        allocations=[AllocationOut(invoice_id=a.invoice_id, invoice_number=a.invoice.number, amount=a.amount)
                     for a in p.allocations],
    )


@router.get("/invoices", response_model=list[InvoiceOut])
def list_invoices(status: Optional[str] = None, customer_id: Optional[int] = None,
                  db: DbSession = Depends(get_db)):
    q = select(Invoice).order_by(Invoice.invoice_date.desc(), Invoice.id.desc())
    if status:
        q = q.where(Invoice.status == status)
    if customer_id:
        q = q.where(Invoice.customer_id == customer_id)
    if status == "open":
        q = select(Invoice).where(Invoice.status == "open").order_by(Invoice.due_date, Invoice.id)
        if customer_id:
            q = q.where(Invoice.customer_id == customer_id)
    from sqlalchemy.orm import selectinload

    from server.models import Job

    invoices = list(db.scalars(q.limit(2000).options(selectinload(Invoice.customer), selectinload(Invoice.lines))))

    def lookup(model, column, ids):
        ids = {i for i in ids if i}
        return dict(db.execute(select(model.id, column).where(model.id.in_(ids))).all()) if ids else {}

    names = {"journal": lookup(JournalEntry, JournalEntry.number, (i.journal_entry_id for i in invoices)),
             "estimate": lookup(Estimate, Estimate.number, (i.estimate_id for i in invoices)),
             "job": lookup(Job, Job.name, (i.job_id for i in invoices))}
    return [invoice_out(db, i, with_lines=False, names=names) for i in invoices]


@router.get("/invoices/{invoice_id}", response_model=InvoiceOut)
def get_invoice(invoice_id: int, db: DbSession = Depends(get_db)):
    return invoice_out(db, get_or_404(db, Invoice, invoice_id, "Invoice"))


@router.post("/invoices", response_model=InvoiceOut, status_code=201)
def new_invoice(payload: InvoiceIn, db: DbSession = Depends(get_db),
                user: User = Depends(require("invoices.post"))):
    inv = create_invoice(db, payload, user.id)
    audit.record(db, user, "post", "invoice", inv.id,
                 f"Posted invoice {inv.number} to {inv.customer.name} for {inv.total:,.2f}")
    db.commit()
    return invoice_out(db, inv)


@router.post("/estimates/{estimate_id}/invoice", response_model=InvoiceOut, status_code=201)
def convert_estimate(estimate_id: int, payload: InvoiceFromEstimateIn, db: DbSession = Depends(get_db),
                     user: User = Depends(require("invoices.post"))):
    estimate = get_or_404(db, Estimate, estimate_id, "Estimate")
    inv = invoice_from_estimate(db, estimate, payload.invoice_date, user.id)
    audit.record(db, user, "post", "invoice", inv.id,
                 f"Posted invoice {inv.number} from estimate {estimate.number} for {inv.total:,.2f}")
    db.commit()
    return invoice_out(db, inv)


@router.post("/invoices/{invoice_id}/void", response_model=InvoiceOut)
def void(invoice_id: int, payload: VoidIn, db: DbSession = Depends(get_db),
         user: User = Depends(require("invoices.post"))):
    inv = get_or_404(db, Invoice, invoice_id, "Invoice")
    void_invoice(db, inv, payload.reason)
    audit.record(db, user, "void", "invoice", inv.id, f"Voided invoice {inv.number} ({inv.total:,.2f})",
                 {"reason": payload.reason})
    db.commit()
    return invoice_out(db, inv)


@router.get("/invoices/{invoice_id}/pdf")
def print_invoice(invoice_id: int, db: DbSession = Depends(get_db)):
    inv = get_or_404(db, Invoice, invoice_id, "Invoice")
    return Response(invoice_pdf(db, inv), media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{inv.number}.pdf"'})


@router.get("/payments", response_model=list[PaymentOut])
def list_payments(customer_id: Optional[int] = None, db: DbSession = Depends(get_db)):
    q = select(Payment).order_by(Payment.payment_date.desc(), Payment.id.desc())
    if customer_id:
        q = q.where(Payment.customer_id == customer_id)
    return [payment_out(p) for p in db.scalars(q.limit(2000))]


@router.get("/payments/{payment_id}", response_model=PaymentOut)
def get_payment(payment_id: int, db: DbSession = Depends(get_db)):
    return payment_out(get_or_404(db, Payment, payment_id, "Payment"))


@router.post("/payments", response_model=PaymentOut, status_code=201)
def new_payment(payload: PaymentIn, db: DbSession = Depends(get_db),
                user: User = Depends(require("payments.post"))):
    p = receive_payment(db, payload, user.id)
    applied = ", ".join(a.invoice.number for a in p.allocations)
    audit.record(db, user, "post", "payment", p.id,
                 f"Recorded payment {p.number} of {p.amount:,.2f} from {p.customer.name} for {applied}")
    db.commit()
    return payment_out(p)


@router.post("/payments/{payment_id}/void", response_model=PaymentOut)
def void_pay(payment_id: int, payload: VoidIn, db: DbSession = Depends(get_db),
             user: User = Depends(require("payments.post"))):
    p = get_or_404(db, Payment, payment_id, "Payment")
    void_payment(db, p, payload.reason)
    audit.record(db, user, "void", "payment", p.id, f"Voided payment {p.number} ({p.amount:,.2f})",
                 {"reason": payload.reason})
    db.commit()
    return payment_out(p)
