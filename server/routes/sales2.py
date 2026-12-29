"""Stage 7 routes: jobs, sales orders, part-invoicing, sales receipts, credit
notes, customer credits and refunds, statements, price levels, recurring invoices."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session as DbSession

from server.auth import current_user, get_db
from server.models import (
    CreditNote,
    Customer,
    Estimate,
    Invoice,
    Item,
    Job,
    PriceLevel,
    PriceLevelItem,
    RecurringInvoice,
    Refund,
    SalesOrder,
    SalesReceipt,
    User,
)
from server.routes.invoices import invoice_out
from server.security.roles import require
from server.services import BusinessError, audit, get_or_404, money
from server.services import credits as credit_service
from server.services.jobs import check_job
from server.services.price_levels import prices_for_customer
from server.services.progress_billing import invoice_from_source, remaining
from server.services.recurring import run_due
from server.services.sales_orders import cancel_order, order_from_estimate, save_order
from server.services.sales_receipts import create_receipt, void_receipt
from server.services.statements import statement
from shared.schemas import (
    ApplyCreditIn,
    CreditNoteIn,
    InvoiceFromSourceIn,
    InvoiceOut,
    JobIn,
    PriceLevelIn,
    RecurringIn,
    RefundIn,
    SalesOrderIn,
    SalesReceiptIn,
    VoidIn,
)

router = APIRouter(prefix="/api", dependencies=[Depends(current_user)])


def plain(value: Any) -> Any:
    """JSON-safe: money as exact text, dates as ISO strings."""
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(v) for v in value]
    return value


LINE_FIELDS = ("line_no", "item_id", "description", "quantity", "unit_price", "tax_code_id", "tax_rate",
               "amount", "tax_amount")


def doc(obj, fields: tuple, lines: bool = True, **extra) -> dict:
    data = {f: getattr(obj, f) for f in fields}
    data["customer_name"] = obj.customer.name
    if lines:
        data["lines"] = [{**{f: getattr(l, f) for f in LINE_FIELDS},
                          **({"quantity_invoiced": l.quantity_invoiced} if hasattr(l, "quantity_invoiced") else {})}
                         for l in obj.lines]
    data.update(extra)
    return plain(data)


# -- jobs ----------------------------------------------------------------------------

def _job(db: DbSession, j: Job) -> dict:
    invoiced = db.scalar(select(func.coalesce(func.sum(Invoice.total), 0))
                         .where(Invoice.job_id == j.id, Invoice.status != "void"))
    return plain({"id": j.id, "customer_id": j.customer_id, "customer_name": j.customer.name, "name": j.name,
                  "description": j.description, "status": j.status, "invoiced": money(invoiced),
                  "estimated_income": j.estimated_income, "estimated_cost": j.estimated_cost,
                  "start_date": j.start_date, "end_date": j.end_date})


@router.get("/jobs")
def list_jobs(customer_id: Optional[int] = None, db: DbSession = Depends(get_db)):
    q = select(Job).order_by(Job.status, Job.name)
    if customer_id:
        q = q.where(Job.customer_id == customer_id)
    return [_job(db, j) for j in db.scalars(q)]


@router.post("/jobs", status_code=201)
def create_job(payload: JobIn, db: DbSession = Depends(get_db), user: User = Depends(require("lists.edit"))):
    get_or_404(db, Customer, payload.customer_id, "Customer")
    j = Job(**payload.model_dump())
    db.add(j)
    db.flush()
    audit.record(db, user, "create", "job", j.id, f"Added job {j.name} for {j.customer.name}")
    db.commit()
    return _job(db, j)


@router.put("/jobs/{job_id}")
def update_job(job_id: int, payload: JobIn, db: DbSession = Depends(get_db),
               user: User = Depends(require("lists.edit"))):
    j = get_or_404(db, Job, job_id, "Job")
    before = audit.snapshot(j, ("name", "description", "status", "estimated_income", "estimated_cost"))
    for k, v in payload.model_dump().items():
        setattr(j, k, v)
    audit.record(db, user, "update", "job", j.id, f"Changed job {j.name}", audit.changes(before, payload.model_dump()))
    db.commit()
    return _job(db, j)


# -- sales orders and part-invoicing ---------------------------------------------------

SO_FIELDS = ("id", "number", "customer_id", "job_id", "estimate_id", "order_date", "status", "reference", "memo",
             "subtotal", "tax_total", "total")


@router.get("/sales-orders")
def list_orders(status: Optional[str] = None, db: DbSession = Depends(get_db)):
    q = select(SalesOrder).order_by(SalesOrder.order_date.desc(), SalesOrder.id.desc())
    if status:
        q = q.where(SalesOrder.status == status)
    return [doc(o, SO_FIELDS, lines=False) for o in db.scalars(q.limit(2000))]


@router.get("/sales-orders/{order_id}")
def get_order(order_id: int, db: DbSession = Depends(get_db)):
    return doc(get_or_404(db, SalesOrder, order_id, "Sales order"), SO_FIELDS)


@router.post("/sales-orders", status_code=201)
def create_order(payload: SalesOrderIn, db: DbSession = Depends(get_db),
                 user: User = Depends(require("estimates.edit"))):
    o = save_order(db, payload, user.id)
    audit.record(db, user, "create", "sales_order", o.id,
                 f"Created sales order {o.number} for {o.customer.name}, total {o.total:,.2f}")
    db.commit()
    return doc(o, SO_FIELDS)


@router.put("/sales-orders/{order_id}")
def update_order(order_id: int, payload: SalesOrderIn, db: DbSession = Depends(get_db),
                 user: User = Depends(require("estimates.edit"))):
    o = get_or_404(db, SalesOrder, order_id, "Sales order")
    save_order(db, payload, user.id, o)
    audit.record(db, user, "update", "sales_order", o.id, f"Changed sales order {o.number}")
    db.commit()
    return doc(o, SO_FIELDS)


@router.post("/sales-orders/{order_id}/cancel")
def cancel(order_id: int, db: DbSession = Depends(get_db), user: User = Depends(require("estimates.edit"))):
    o = get_or_404(db, SalesOrder, order_id, "Sales order")
    cancel_order(db, o)
    audit.record(db, user, "void", "sales_order", o.id, f"Cancelled sales order {o.number}")
    db.commit()
    return doc(o, SO_FIELDS)


@router.post("/estimates/{estimate_id}/sales-order", status_code=201)
def estimate_to_order(estimate_id: int, db: DbSession = Depends(get_db),
                      user: User = Depends(require("estimates.edit"))):
    e = get_or_404(db, Estimate, estimate_id, "Estimate")
    o = order_from_estimate(db, e, user.id)
    audit.record(db, user, "create", "sales_order", o.id, f"Sales order {o.number} from estimate {e.number}")
    db.commit()
    return doc(o, SO_FIELDS)


@router.get("/sources/{source_type}/{source_id}/lines")
def source_lines(source_type: str, source_id: int, db: DbSession = Depends(get_db)):
    """What is left to invoice on an estimate or sales order."""
    model = {"estimate": Estimate, "sales_order": SalesOrder}.get(source_type)
    if model is None:
        raise BusinessError("Unknown source")
    src = get_or_404(db, model, source_id, "Document")
    return plain([{"line_id": l.id, "description": l.description, "quantity": l.quantity,
                   "invoiced": l.quantity_invoiced, "remaining": remaining(l), "unit_price": l.unit_price}
                  for l in src.lines])


@router.post("/invoices/from-source", response_model=InvoiceOut, status_code=201)
def invoice_part(payload: InvoiceFromSourceIn, db: DbSession = Depends(get_db),
                 user: User = Depends(require("invoices.post"))):
    qty = {l.line_id: l.quantity for l in payload.lines} if payload.lines is not None else None
    inv = invoice_from_source(db, payload.source_type, payload.source_id, payload.invoice_date, qty,
                              payload.percent, user.id)
    audit.record(db, user, "post", "invoice", inv.id,
                 f"Posted invoice {inv.number} from {payload.source_type.replace('_', ' ')} for {inv.total:,.2f}")
    db.commit()
    return invoice_out(db, inv)


# -- sales receipts ----------------------------------------------------------------------

SR_FIELDS = ("id", "number", "customer_id", "job_id", "receipt_date", "method", "reference", "memo",
             "deposit_account_id", "subtotal", "tax_total", "total", "status", "journal_entry_id")


@router.get("/sales-receipts")
def list_receipts(db: DbSession = Depends(get_db)):
    q = select(SalesReceipt).order_by(SalesReceipt.receipt_date.desc(), SalesReceipt.id.desc())
    return [doc(r, SR_FIELDS, lines=False) for r in db.scalars(q.limit(2000))]


@router.get("/sales-receipts/{receipt_id}")
def get_receipt(receipt_id: int, db: DbSession = Depends(get_db)):
    return doc(get_or_404(db, SalesReceipt, receipt_id, "Sales receipt"), SR_FIELDS)


@router.post("/sales-receipts", status_code=201)
def new_receipt(payload: SalesReceiptIn, db: DbSession = Depends(get_db),
                user: User = Depends(require("invoices.post"))):
    r = create_receipt(db, payload, user.id)
    audit.record(db, user, "post", "sales_receipt", r.id,
                 f"Posted sales receipt {r.number} to {r.customer.name} for {r.total:,.2f}")
    db.commit()
    return doc(r, SR_FIELDS)


@router.post("/sales-receipts/{receipt_id}/void")
def void_sr(receipt_id: int, payload: VoidIn, db: DbSession = Depends(get_db),
            user: User = Depends(require("invoices.post"))):
    r = get_or_404(db, SalesReceipt, receipt_id, "Sales receipt")
    void_receipt(db, r, payload.reason)
    audit.record(db, user, "void", "sales_receipt", r.id, f"Voided sales receipt {r.number}", {"reason": payload.reason})
    db.commit()
    return doc(r, SR_FIELDS)


# -- credit notes, customer credits, refunds -------------------------------------------------

CN_FIELDS = ("id", "number", "customer_id", "invoice_id", "credit_date", "memo", "subtotal", "tax_total", "total",
             "status", "journal_entry_id")


def _cn(db, cn):
    return doc(cn, CN_FIELDS, unused=credit_service.credit_note_unused(db, cn),
               invoice_number=cn.invoice.number if cn.invoice else None)


@router.get("/credit-notes")
def list_credit_notes(db: DbSession = Depends(get_db)):
    q = select(CreditNote).order_by(CreditNote.credit_date.desc(), CreditNote.id.desc())
    return [doc(c, CN_FIELDS, lines=False, unused=credit_service.credit_note_unused(db, c)) for c in db.scalars(q.limit(2000))]


@router.get("/credit-notes/{cn_id}")
def get_credit_note(cn_id: int, db: DbSession = Depends(get_db)):
    return _cn(db, get_or_404(db, CreditNote, cn_id, "Credit note"))


@router.post("/credit-notes", status_code=201)
def new_credit_note(payload: CreditNoteIn, db: DbSession = Depends(get_db),
                    user: User = Depends(require("invoices.post"))):
    cn = credit_service.create_credit_note(db, payload, user.id)
    audit.record(db, user, "post", "credit_note", cn.id,
                 f"Posted credit note {cn.number} to {cn.customer.name} for {cn.total:,.2f}")
    db.commit()
    return _cn(db, cn)


@router.post("/credit-notes/{cn_id}/void")
def void_cn(cn_id: int, payload: VoidIn, db: DbSession = Depends(get_db),
            user: User = Depends(require("invoices.post"))):
    cn = get_or_404(db, CreditNote, cn_id, "Credit note")
    credit_service.void_credit_note(db, cn, payload.reason)
    audit.record(db, user, "void", "credit_note", cn.id, f"Voided credit note {cn.number}", {"reason": payload.reason})
    db.commit()
    return _cn(db, cn)


@router.get("/customers/{customer_id}/credits")
def customer_credits(customer_id: int, db: DbSession = Depends(get_db)):
    get_or_404(db, Customer, customer_id, "Customer")
    return plain(credit_service.available_credits(db, customer_id))


@router.post("/customers/{customer_id}/apply-credit")
def apply_credit(customer_id: int, payload: ApplyCreditIn, db: DbSession = Depends(get_db),
                 user: User = Depends(require("payments.post"))):
    customer = get_or_404(db, Customer, customer_id, "Customer")
    credit_service.apply_credit(db, customer_id, payload.source_type, payload.source_id, payload.invoice_id,
                                payload.amount, payload.applied_date or date.today())
    inv = db.get(Invoice, payload.invoice_id)
    audit.record(db, user, "post", "credit", None,
                 f"Applied {money(payload.amount):,.2f} of {customer.name}'s credit to invoice {inv.number}")
    db.commit()
    return plain(credit_service.available_credits(db, customer_id))


@router.get("/refunds")
def list_refunds(db: DbSession = Depends(get_db)):
    q = select(Refund).order_by(Refund.refund_date.desc(), Refund.id.desc())
    return [plain({"id": r.id, "number": r.number, "customer_id": r.customer_id, "customer_name": r.customer.name,
                   "refund_date": r.refund_date, "amount": r.amount, "method": r.method,
                   "source_type": r.source_type, "status": r.status}) for r in db.scalars(q.limit(2000))]


@router.post("/refunds", status_code=201)
def new_refund(payload: RefundIn, db: DbSession = Depends(get_db), user: User = Depends(require("payments.post"))):
    r = credit_service.refund(db, payload, user.id)
    audit.record(db, user, "post", "refund", r.id, f"Refunded {r.amount:,.2f} to {r.customer.name} ({r.number})")
    db.commit()
    return plain({"id": r.id, "number": r.number, "amount": r.amount})


# -- printed copies ------------------------------------------------------------------------

@router.get("/sales-orders/{doc_id}/pdf")
def sales_order_pdf_route(doc_id: int, db: DbSession = Depends(get_db)):
    return sales_doc_pdf("sales-orders", doc_id, db)


@router.get("/sales-receipts/{doc_id}/pdf")
def sales_receipt_pdf_route(doc_id: int, db: DbSession = Depends(get_db)):
    return sales_doc_pdf("sales-receipts", doc_id, db)


@router.get("/credit-notes/{doc_id}/pdf")
def credit_note_pdf_route(doc_id: int, db: DbSession = Depends(get_db)):
    return sales_doc_pdf("credit-notes", doc_id, db)


def sales_doc_pdf(kind: str, doc_id: int, db: DbSession):
    from server.forms import sales_docs_pdf as forms

    if kind == "sales-orders":
        d = get_or_404(db, SalesOrder, doc_id, "Sales order")
        pdf = forms.sales_order_pdf(db, d)
    elif kind == "sales-receipts":
        d = get_or_404(db, SalesReceipt, doc_id, "Sales receipt")
        pdf = forms.sales_receipt_pdf(db, d)
    else:
        d = get_or_404(db, CreditNote, doc_id, "Credit note")
        pdf = forms.credit_note_pdf(db, d, credit_service.credit_note_unused(db, d))
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{d.number}.pdf"'})


# -- statements ---------------------------------------------------------------------------

@router.get("/customers/{customer_id}/statement")
def get_statement(customer_id: int, date_from: date, date_to: date, db: DbSession = Depends(get_db)):
    return plain(statement(db, get_or_404(db, Customer, customer_id, "Customer"), date_from, date_to))


@router.get("/customers/{customer_id}/statement/pdf")
def statement_pdf_route(customer_id: int, date_from: date, date_to: date, db: DbSession = Depends(get_db)):
    from server.forms.statement_pdf import statement_pdf

    customer = get_or_404(db, Customer, customer_id, "Customer")
    pdf = statement_pdf(db, customer, statement(db, customer, date_from, date_to))
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="Statement {customer.name}.pdf"'})


# -- price levels ---------------------------------------------------------------------------

def _level(lv: PriceLevel) -> dict:
    return plain({"id": lv.id, "name": lv.name, "percent": lv.percent, "is_active": lv.is_active,
                  "items": [{"item_id": p.item_id, "price": p.price} for p in lv.prices]})


@router.get("/price-levels")
def list_levels(db: DbSession = Depends(get_db)):
    return [_level(lv) for lv in db.scalars(select(PriceLevel).order_by(PriceLevel.name))]


def _save_level(db: DbSession, lv: PriceLevel, payload: PriceLevelIn) -> None:
    clash = db.scalar(select(PriceLevel).where(func.lower(PriceLevel.name) == payload.name.strip().lower()))
    if clash is not None and clash.id != lv.id:
        raise BusinessError(f"There is already a price level called {payload.name}")
    lv.name, lv.percent, lv.is_active = payload.name.strip(), payload.percent, payload.is_active
    for p in payload.items:
        get_or_404(db, Item, p.item_id, "Item")
    lv.prices = [PriceLevelItem(item_id=p.item_id, price=p.price) for p in payload.items]


@router.post("/price-levels", status_code=201)
def create_level(payload: PriceLevelIn, db: DbSession = Depends(get_db), user: User = Depends(require("lists.edit"))):
    lv = PriceLevel()
    _save_level(db, lv, payload)
    db.add(lv)
    db.flush()
    audit.record(db, user, "create", "price_level", lv.id, f"Added price level {lv.name} ({lv.percent}%)")
    db.commit()
    return _level(lv)


@router.put("/price-levels/{level_id}")
def update_level(level_id: int, payload: PriceLevelIn, db: DbSession = Depends(get_db),
                 user: User = Depends(require("lists.edit"))):
    lv = get_or_404(db, PriceLevel, level_id, "Price level")
    _save_level(db, lv, payload)
    audit.record(db, user, "update", "price_level", lv.id, f"Changed price level {lv.name}")
    db.commit()
    return _level(lv)


@router.get("/customers/{customer_id}/prices")
def customer_prices(customer_id: int, db: DbSession = Depends(get_db)):
    """Each item's price for this customer (after their price level)."""
    customer = get_or_404(db, Customer, customer_id, "Customer")
    return {str(k): str(v) for k, v in prices_for_customer(db, customer).items()}


# -- recurring invoices -------------------------------------------------------------------------

def _recurring(t: RecurringInvoice) -> dict:
    return plain({"id": t.id, "name": t.name, "customer_id": t.customer_id, "customer_name": t.customer.name,
                  "job_id": t.job_id, "frequency": t.frequency, "next_date": t.next_date, "end_date": t.end_date,
                  "memo": t.memo, "is_active": t.is_active, "lines": t.lines, "last_invoice_id": t.last_invoice_id})


def _save_recurring(db: DbSession, t: RecurringInvoice, payload: RecurringIn, user: User) -> None:
    get_or_404(db, Customer, payload.customer_id, "Customer")
    check_job(db, payload.job_id, payload.customer_id)
    if payload.end_date and payload.end_date < payload.next_date:
        raise BusinessError("The end date is before the next invoice date")
    data = payload.model_dump()
    data["lines"] = plain(data["lines"])
    for k, v in data.items():
        setattr(t, k, v)
    t.created_by = t.created_by or user.id


@router.get("/recurring")
def list_recurring(db: DbSession = Depends(get_db)):
    return [_recurring(t) for t in db.scalars(select(RecurringInvoice).order_by(RecurringInvoice.next_date))]


@router.post("/recurring", status_code=201)
def create_recurring(payload: RecurringIn, db: DbSession = Depends(get_db),
                     user: User = Depends(require("invoices.post"))):
    t = RecurringInvoice()
    _save_recurring(db, t, payload, user)
    db.add(t)
    db.flush()
    audit.record(db, user, "create", "recurring", t.id, f"Added recurring invoice '{t.name}' ({t.frequency})")
    db.commit()
    return _recurring(t)


@router.put("/recurring/{rec_id}")
def update_recurring(rec_id: int, payload: RecurringIn, db: DbSession = Depends(get_db),
                     user: User = Depends(require("invoices.post"))):
    t = get_or_404(db, RecurringInvoice, rec_id, "Recurring invoice")
    _save_recurring(db, t, payload, user)
    audit.record(db, user, "update", "recurring", t.id, f"Changed recurring invoice '{t.name}'")
    db.commit()
    return _recurring(t)


@router.post("/recurring/run")
def run_recurring_now(db: DbSession = Depends(get_db), user: User = Depends(require("invoices.post"))):
    """Post any recurring invoices due today or earlier (the service also does this by itself)."""
    made = run_due(db)
    db.commit()
    return {"posted": made}

