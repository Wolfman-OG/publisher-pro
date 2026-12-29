"""Stage 8 routes (payables): suppliers, purchase orders, bills, bill payments,
expenses and cheques, unpaid bills."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session as DbSession

from server.auth import current_user, get_db
from server.models import (Account, Bill, BillPayment, Expense, PurchaseOrder, TaxCode, User, Vendor, VendorType)
from server.routes.sales2 import plain
from server.security.roles import require
from server.services import BusinessError, audit, get_or_404
from server.services import bills as bill_service
from server.services import vendors as vendor_service
from server.services.expenses import create_expense, void_expense
from server.services.purchase_orders import cancel_order, remaining, save_order
from server.services.purchasing import amount_in_words, next_cheque_number, pay_from_account
from shared.schemas import (BillFromOrderIn, BillIn, BillPaymentIn, ExpenseIn, PurchaseOrderIn, VendorIn, VoidIn)

router = APIRouter(prefix="/api", dependencies=[Depends(current_user)])

LINE_FIELDS = ("id", "line_no", "item_id", "account_id", "description", "quantity", "unit_price", "tax_code_id",
               "tax_rate", "amount", "tax_amount", "job_id", "unit_id", "unit_factor")


def _lines(doc) -> list[dict]:
    out = []
    for l in doc.lines:
        row = {f: getattr(l, f) for f in LINE_FIELDS}
        row["account_name"] = f"{l.account.code} {l.account.name}"
        if hasattr(l, "quantity_billed"):
            row["quantity_billed"] = l.quantity_billed
        out.append(row)
    return out


# -- vendors -------------------------------------------------------------------------------

VENDOR_FIELDS = ("id", "name", "contact_name", "email", "phone", "address", "trn", "terms_days",
                 "default_account_id", "tax_code_id", "print_name", "currency", "vendor_type_id", "customer_id", "notes",
                 "is_active", "custom")


def _vendor(v: Vendor, balance=None, foreign=None, owes_us=None) -> dict:
    return plain({**{f: getattr(v, f) for f in VENDOR_FIELDS},
                  "vendor_type": v.vendor_type.name if v.vendor_type else None,
                  "balance": balance if balance is not None else Decimal("0.00"),
                  "owes_us": (owes_us or {}).get(v.id, Decimal("0.00")) if v.customer_id else None,
                  "foreign_balance": (foreign or {}).get(v.id) if v.currency else None})


@router.get("/vendors")
def list_vendors(search: str = "", include_inactive: bool = False, vendor_type_id: Optional[int] = None,
                 db: DbSession = Depends(get_db)):
    q = select(Vendor).order_by(func.lower(Vendor.name))
    if not include_inactive:
        q = q.where(Vendor.is_active.is_(True))
    if vendor_type_id is not None:
        q = q.where(Vendor.vendor_type_id == (vendor_type_id or None)) if vendor_type_id else \
            q.where(Vendor.vendor_type_id.is_(None))
    if search.strip():
        like = f"%{search.strip()}%"
        q = q.where(or_(Vendor.name.ilike(like), Vendor.contact_name.ilike(like)))
    bal = vendor_service.balances(db)
    from server.services.currency import party_foreign_balances

    fb = party_foreign_balances(db, "vendor")
    from server.services.supplier_customers import owed_by

    ob = owed_by(db)
    return [_vendor(v, bal.get(v.id, 0), fb, ob) for v in db.scalars(q)]


@router.get("/vendors/{vendor_id}")
def get_vendor(vendor_id: int, db: DbSession = Depends(get_db)):
    v = get_or_404(db, Vendor, vendor_id, "Supplier")
    from server.services.currency import party_foreign_balances

    from server.services.supplier_customers import owed_by

    return _vendor(v, vendor_service.balances(db).get(v.id, 0), party_foreign_balances(db, "vendor"), owed_by(db))


def _apply_vendor(db: DbSession, v: Vendor, payload: VendorIn) -> None:
    clash = db.scalar(select(Vendor).where(func.lower(Vendor.name) == payload.name.lower()))
    if clash is not None and clash.id != v.id:
        raise BusinessError(f"There is already a supplier called {clash.name}")
    if payload.default_account_id is not None:
        acc = db.get(Account, payload.default_account_id)
        if acc is None or acc.subtype in ("accounts_receivable", "accounts_payable", "bank", "cash"):
            raise BusinessError("Choose an expense, cost of sales or asset account as the usual account")
    if payload.tax_code_id is not None and db.get(TaxCode, payload.tax_code_id) is None:
        raise BusinessError("Tax code does not exist")
    from server.services.custom_fields import clean_values

    data = payload.model_dump()
    from server.services import currency

    data["currency"] = currency.foreign(db, data.get("currency"))
    currency.check_party_change(db, v, data["currency"], "vendor")
    if data.get("vendor_type_id") is not None and db.get(VendorType, data["vendor_type_id"]) is None:
        raise BusinessError("That supplier type doesn't exist")
    if v.customer_id and data["currency"] != (v.currency or None):
        raise BusinessError("This supplier is also invoiced as a customer, so its currency can't change")
    data["custom"] = clean_values(db, "vendor", data["custom"], v.custom)
    for k, val in data.items():
        setattr(v, k, val.strip() or None if isinstance(val, str) and k != "name" else val)


@router.post("/vendors", status_code=201)
def create_vendor(payload: VendorIn, db: DbSession = Depends(get_db), user: User = Depends(require("lists.edit"))):
    v = Vendor()
    _apply_vendor(db, v, payload)
    db.add(v)
    db.flush()
    audit.record(db, user, "create", "vendor", v.id, f"Added supplier {v.name}")
    db.commit()
    return _vendor(v)


@router.put("/vendors/{vendor_id}")
def update_vendor(vendor_id: int, payload: VendorIn, db: DbSession = Depends(get_db),
                  user: User = Depends(require("lists.edit"))):
    v = get_or_404(db, Vendor, vendor_id, "Supplier")
    fields = VENDOR_FIELDS[1:-1]
    before = audit.snapshot(v, fields)
    _apply_vendor(db, v, payload)
    audit.record(db, user, "update", "vendor", v.id, f"Changed supplier {v.name}",
                 audit.changes(before, audit.snapshot(v, fields)))
    db.commit()
    return _vendor(v, vendor_service.balances(db).get(v.id, 0))


# -- purchase orders ------------------------------------------------------------------------------

PO_FIELDS = ("id", "number", "vendor_id", "order_date", "expected_date", "status", "reference", "ship_to", "memo",
             "subtotal", "tax_total", "total")


def _po(o: PurchaseOrder, lines: bool = True) -> dict:
    data = {**{f: getattr(o, f) for f in PO_FIELDS}, "vendor_name": o.vendor.name}
    if lines:
        data["lines"] = _lines(o)
    return plain(data)


@router.get("/purchase-orders")
def list_pos(status: Optional[str] = None, db: DbSession = Depends(get_db)):
    q = select(PurchaseOrder).order_by(PurchaseOrder.order_date.desc(), PurchaseOrder.id.desc())
    if status:
        q = q.where(PurchaseOrder.status == status)
    return [_po(o, lines=False) for o in db.scalars(q.limit(2000))]


@router.get("/purchase-orders/{po_id}")
def get_po(po_id: int, db: DbSession = Depends(get_db)):
    return _po(get_or_404(db, PurchaseOrder, po_id, "Purchase order"))


@router.post("/purchase-orders", status_code=201)
def create_po(payload: PurchaseOrderIn, db: DbSession = Depends(get_db),
              user: User = Depends(require("purchases.post"))):
    o = save_order(db, payload, user.id)
    audit.record(db, user, "create", "purchase_order", o.id,
                 f"Created purchase order {o.number} to {o.vendor.name}, total {o.total:,.2f}")
    db.commit()
    return _po(o)


@router.put("/purchase-orders/{po_id}")
def update_po(po_id: int, payload: PurchaseOrderIn, db: DbSession = Depends(get_db),
              user: User = Depends(require("purchases.post"))):
    o = get_or_404(db, PurchaseOrder, po_id, "Purchase order")
    save_order(db, payload, user.id, o)
    audit.record(db, user, "update", "purchase_order", o.id, f"Changed purchase order {o.number}")
    db.commit()
    return _po(o)


@router.post("/purchase-orders/{po_id}/cancel")
def cancel_po(po_id: int, db: DbSession = Depends(get_db), user: User = Depends(require("purchases.post"))):
    o = get_or_404(db, PurchaseOrder, po_id, "Purchase order")
    cancel_order(db, o)
    audit.record(db, user, "void", "purchase_order", o.id, f"Cancelled purchase order {o.number}")
    db.commit()
    return _po(o)


@router.get("/purchase-orders/{po_id}/remaining")
def po_remaining(po_id: int, db: DbSession = Depends(get_db)):
    o = get_or_404(db, PurchaseOrder, po_id, "Purchase order")
    return plain([{"line_id": l.id, "description": l.description, "quantity": l.quantity,
                   "billed": l.quantity_billed, "remaining": remaining(l), "unit_price": l.unit_price}
                  for l in o.lines])


@router.get("/purchase-orders/{po_id}/pdf")
def po_pdf(po_id: int, db: DbSession = Depends(get_db)):
    from server.forms.purchase_order_pdf import purchase_order_pdf

    o = get_or_404(db, PurchaseOrder, po_id, "Purchase order")
    return Response(purchase_order_pdf(db, o), media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{o.number}.pdf"'})


# -- bills ---------------------------------------------------------------------------------------------

BILL_FIELDS = ("id", "number", "vendor_id", "vendor_ref", "bill_date", "due_date", "purchase_order_id", "memo",
               "subtotal", "tax_total", "total", "amount_paid", "status", "journal_entry_id", "currency",
               "exchange_rate", "home_total")


def _bill(db: DbSession, b: Bill, lines: bool = True) -> dict:
    data = {**{f: getattr(b, f) for f in BILL_FIELDS}, "vendor_name": b.vendor.name, "balance": b.balance,
            "home_balance": b.home_balance,
            "days_overdue": max(0, (date.today() - b.due_date).days) if b.status == "open" else 0}
    if lines:
        data["lines"] = _lines(b)
        data["payments"] = _payments(db, b)
        if b.purchase_order_id:
            data["purchase_order_number"] = db.get(PurchaseOrder, b.purchase_order_id).number
    return plain(data)


def _payments(db: DbSession, b: Bill) -> list[dict]:
    from server.models import BillPaymentAllocation

    rows = db.execute(select(BillPaymentAllocation, BillPayment)
                      .join(BillPayment, BillPayment.id == BillPaymentAllocation.payment_id)
                      .where(BillPaymentAllocation.bill_id == b.id, BillPayment.status == "posted"))
    return [{"id": p.id, "number": p.number, "date": p.payment_date, "amount": a.amount,
             "cheque_number": p.cheque_number} for a, p in rows]


@router.get("/bills")
def list_bills(status: Optional[str] = None, vendor_id: Optional[int] = None, db: DbSession = Depends(get_db)):
    q = select(Bill).order_by(Bill.bill_date.desc(), Bill.id.desc())
    if status:
        q = q.where(Bill.status == status)
    if vendor_id:
        q = q.where(Bill.vendor_id == vendor_id)
    return [_bill(db, b, lines=False) for b in db.scalars(q.limit(5000))]


@router.get("/bills/{bill_id}")
def get_bill(bill_id: int, db: DbSession = Depends(get_db)):
    return _bill(db, get_or_404(db, Bill, bill_id, "Bill"))


@router.post("/bills", status_code=201)
def create_bill(payload: BillIn, db: DbSession = Depends(get_db), user: User = Depends(require("purchases.post"))):
    b = bill_service.create_bill(db, payload, user.id)
    audit.record(db, user, "post", "bill", b.id, f"Entered bill {b.number} from {b.vendor.name}"
                 + (f" (their invoice {b.vendor_ref})" if b.vendor_ref else "") + f" for {b.total:,.2f}")
    db.commit()
    return _bill(db, b)


@router.post("/bills/from-order", status_code=201)
def bill_from_order(payload: BillFromOrderIn, db: DbSession = Depends(get_db),
                    user: User = Depends(require("purchases.post"))):
    o = get_or_404(db, PurchaseOrder, payload.purchase_order_id, "Purchase order")
    qty = {l.line_id: l.quantity for l in payload.lines} if payload.lines is not None else None
    lots = {l.line_id: l.lots for l in payload.lines if getattr(l, "lots", None)} if payload.lines else None
    b = bill_service.bill_from_order(db, o, payload.bill_date, qty, payload.vendor_ref, payload.due_date, user.id,
                                     lots, payload.warehouse_id)
    audit.record(db, user, "post", "bill", b.id,
                 f"Entered bill {b.number} from purchase order {o.number} for {b.total:,.2f}")
    db.commit()
    return _bill(db, b)


@router.post("/bills/{bill_id}/void")
def void_bill(bill_id: int, payload: VoidIn, db: DbSession = Depends(get_db),
              user: User = Depends(require("purchases.post"))):
    b = get_or_404(db, Bill, bill_id, "Bill")
    bill_service.void_bill(db, b, payload.reason)
    audit.record(db, user, "void", "bill", b.id, f"Voided bill {b.number}", {"reason": payload.reason})
    db.commit()
    return _bill(db, b)


@router.get("/reports/unpaid-bills")
def unpaid_bills(as_of: Optional[date] = None, db: DbSession = Depends(get_db)):
    return plain(vendor_service.unpaid_bills(db, as_of or date.today()))


# -- bill payments ----------------------------------------------------------------------------------------

def _bp(p: BillPayment) -> dict:
    return plain({"id": p.id, "number": p.number, "vendor_id": p.vendor_id, "vendor_name": p.vendor.name,
                  "payment_date": p.payment_date, "amount": p.amount, "method": p.method,
                  "account_id": p.account_id, "account_name": p.account.name, "cheque_number": p.cheque_number,
                  "reference": p.reference, "memo": p.memo, "status": p.status, "currency": p.currency,
                  "exchange_rate": p.exchange_rate,
                  "allocations": [{"bill_id": a.bill_id, "bill_number": a.bill.number,
                                   "vendor_ref": a.bill.vendor_ref, "amount": a.amount} for a in p.allocations]})


@router.get("/bill-payments")
def list_bill_payments(db: DbSession = Depends(get_db)):
    q = select(BillPayment).order_by(BillPayment.payment_date.desc(), BillPayment.id.desc())
    return [_bp(p) for p in db.scalars(q.limit(5000))]


@router.get("/bill-payments/{pid}")
def get_bill_payment(pid: int, db: DbSession = Depends(get_db)):
    return _bp(get_or_404(db, BillPayment, pid, "Bill payment"))


@router.post("/bill-payments", status_code=201)
def pay_bills(payload: BillPaymentIn, db: DbSession = Depends(get_db),
              user: User = Depends(require("purchases.post"))):
    p = bill_service.pay_bills(db, payload, user.id)
    how = f"cheque {p.cheque_number}" if p.method == "cheque" else p.method.replace("_", " ")
    audit.record(db, user, "post", "bill_payment", p.id,
                 f"Paid {p.vendor.name} {p.amount:,.2f} by {how} ({p.number}): "
                 + ", ".join(a.bill.number for a in p.allocations))
    db.commit()
    return _bp(p)


@router.post("/bill-payments/{pid}/void")
def void_bill_payment(pid: int, payload: VoidIn, db: DbSession = Depends(get_db),
                      user: User = Depends(require("purchases.post"))):
    p = get_or_404(db, BillPayment, pid, "Bill payment")
    bill_service.void_payment(db, p, payload.reason)
    audit.record(db, user, "void", "bill_payment", p.id, f"Voided bill payment {p.number}",
                 {"reason": payload.reason})
    db.commit()
    return _bp(p)


# -- expenses -------------------------------------------------------------------------------------------------

EXP_FIELDS = ("id", "number", "vendor_id", "payee_name", "expense_date", "method", "account_id", "cheque_number",
              "reference", "memo", "subtotal", "tax_total", "total", "status", "journal_entry_id", "currency", "exchange_rate")


def _exp(e: Expense, lines: bool = True) -> dict:
    data = {**{f: getattr(e, f) for f in EXP_FIELDS}, "payee": e.payee, "account_name": e.account.name}
    if lines:
        data["lines"] = _lines(e)
    return plain(data)


@router.get("/expenses")
def list_expenses(db: DbSession = Depends(get_db)):
    q = select(Expense).order_by(Expense.expense_date.desc(), Expense.id.desc())
    return [_exp(e, lines=False) for e in db.scalars(q.limit(5000))]


@router.get("/expenses/{eid}")
def get_expense(eid: int, db: DbSession = Depends(get_db)):
    return _exp(get_or_404(db, Expense, eid, "Expense"))


@router.post("/expenses", status_code=201)
def new_expense(payload: ExpenseIn, db: DbSession = Depends(get_db), user: User = Depends(require("purchases.post"))):
    e = create_expense(db, payload, user.id)
    how = f"cheque {e.cheque_number}" if e.method == "cheque" else e.method.replace("_", " ")
    audit.record(db, user, "post", "expense", e.id, f"Paid {e.payee} {e.total:,.2f} by {how} ({e.number})")
    db.commit()
    return _exp(e)


@router.post("/expenses/{eid}/void")
def void_exp(eid: int, payload: VoidIn, db: DbSession = Depends(get_db), user: User = Depends(require("purchases.post"))):
    e = get_or_404(db, Expense, eid, "Expense")
    void_expense(db, e, payload.reason)
    audit.record(db, user, "void", "expense", e.id, f"Voided {e.number}", {"reason": payload.reason})
    db.commit()
    return _exp(e)


# -- cheques ----------------------------------------------------------------------------------------------------

@router.get("/cheques/next-number")
def cheque_next(account_id: Optional[int] = None, db: DbSession = Depends(get_db)):
    acc = pay_from_account(db, "cheque", account_id)
    return {"account_id": acc.id, "next_number": next_cheque_number(db, acc.id)}


@router.get("/cheques/words")
def cheque_words(amount: str):
    from decimal import Decimal, InvalidOperation

    try:
        return {"words": amount_in_words(Decimal(amount))}
    except InvalidOperation:
        raise BusinessError("Not an amount") from None


@router.get("/cheques/{kind}/{doc_id}/pdf")
def cheque_pdf_route(kind: str, doc_id: int, db: DbSession = Depends(get_db)):
    from server.forms.cheque_pdf import cheque_pdf

    model = {"bill-payment": BillPayment, "expense": Expense}.get(kind)
    if model is None:
        raise BusinessError("Unknown cheque")
    doc = get_or_404(db, model, doc_id, "Cheque")
    if doc.method != "cheque":
        raise BusinessError(f"{doc.number} was not paid by cheque")
    return Response(cheque_pdf(db, doc), media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="Cheque {doc.cheque_number}.pdf"'})
