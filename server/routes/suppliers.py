"""Supplier types, invoicing suppliers and offsets."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session as DbSession

from server.auth import current_user, get_db
from server.models import Customer, Offset, User, Vendor, VendorType
from server.routes.sales2 import plain
from server.security.roles import require
from server.services import BusinessError, audit, get_or_404
from server.services import supplier_customers as sc
from shared.schemas import OffsetIn, VendorTypeIn, VoidIn

router = APIRouter(prefix="/api", dependencies=[Depends(current_user)])


def _type(db: DbSession, t: VendorType) -> dict:
    n = db.scalar(select(func.count(Vendor.id)).where(Vendor.vendor_type_id == t.id))
    return {"id": t.id, "name": t.name, "is_active": t.is_active, "suppliers": n}


@router.get("/vendor-types")
def list_types(include_inactive: bool = False, db: DbSession = Depends(get_db)):
    q = select(VendorType).order_by(func.lower(VendorType.name))
    if not include_inactive:
        q = q.where(VendorType.is_active.is_(True))
    return [_type(db, t) for t in db.scalars(q)]


def _check_name(db: DbSession, name: str, t: Optional[VendorType] = None) -> str:
    name = name.strip()
    if not name:
        raise BusinessError("Enter a name")
    clash = db.scalar(select(VendorType).where(func.lower(VendorType.name) == name.lower()))
    if clash is not None and clash is not t:
        raise BusinessError(f"There is already a supplier type called {clash.name}")
    return name


@router.post("/vendor-types", status_code=201)
def create_type(payload: VendorTypeIn, db: DbSession = Depends(get_db), user: User = Depends(require("lists.edit"))):
    t = VendorType(name=_check_name(db, payload.name), is_active=payload.is_active)
    db.add(t)
    db.flush()
    audit.record(db, user, "create", "vendor_type", t.id, f"Added supplier type {t.name}")
    db.commit()
    return _type(db, t)


@router.put("/vendor-types/{tid}")
def update_type(tid: int, payload: VendorTypeIn, db: DbSession = Depends(get_db),
                user: User = Depends(require("lists.edit"))):
    t = get_or_404(db, VendorType, tid, "Supplier type")
    old = t.name
    t.name, t.is_active = _check_name(db, payload.name, t), payload.is_active
    audit.record(db, user, "update", "vendor_type", t.id, f"Changed supplier type {old}"
                 + (f" to {t.name}" if old != t.name else "") + ("" if t.is_active else " (inactive)"))
    db.commit()
    return _type(db, t)


@router.delete("/vendor-types/{tid}")
def delete_type(tid: int, db: DbSession = Depends(get_db), user: User = Depends(require("lists.edit"))):
    t = get_or_404(db, VendorType, tid, "Supplier type")
    if db.scalar(select(Vendor.id).where(Vendor.vendor_type_id == t.id).limit(1)):
        raise BusinessError(f"Suppliers are marked as {t.name}; change them first, or make the type inactive")
    audit.record(db, user, "delete", "vendor_type", t.id, f"Deleted supplier type {t.name}")
    db.delete(t)
    db.commit()
    return {"ok": True}


# -- invoicing a supplier -------------------------------------------------------------------------

@router.post("/vendors/{vendor_id}/customer")
def link_customer(vendor_id: int, db: DbSession = Depends(get_db), user: User = Depends(require("lists.edit"))):
    """The supplier's customer record (made from their details the first time), to invoice them."""
    v = get_or_404(db, Vendor, vendor_id, "Supplier")
    had = v.customer_id
    c = sc.customer_for(db, v)
    if not had:
        audit.record(db, user, "update", "vendor", v.id, f"Set up {v.name} to be invoiced as a customer ({c.name})")
    db.commit()
    return plain({"customer_id": c.id, "name": c.name, "currency": c.currency, "terms_days": c.terms_days,
                  "tax_code_id": c.tax_code_id})


@router.get("/vendors/{vendor_id}/offset-documents")
def offset_documents(vendor_id: int, db: DbSession = Depends(get_db)):
    v = get_or_404(db, Vendor, vendor_id, "Supplier")
    docs = sc.open_documents(db, v)
    return plain({
        "vendor_id": v.id, "vendor_name": v.name, "customer_id": v.customer_id, "currency": v.currency,
        "invoices": [{"id": i.id, "number": i.number, "date": i.invoice_date, "due_date": i.due_date,
                      "total": i.total, "balance": i.balance} for i in docs["invoices"]],
        "bills": [{"id": b.id, "number": b.number, "vendor_ref": b.vendor_ref, "date": b.bill_date,
                   "due_date": b.due_date, "total": b.total, "balance": b.balance} for b in docs["bills"]]})


def _offset(db: DbSession, o: Offset) -> dict:
    from server.models import Bill, Invoice, JournalEntry

    lines = []
    for l in o.lines:
        doc = db.get(Invoice, l.invoice_id) if l.invoice_id else db.get(Bill, l.bill_id)
        lines.append({"kind": "invoice" if l.invoice_id else "bill", "id": doc.id, "number": doc.number,
                      "amount": l.amount})
    return plain({"id": o.id, "number": o.number, "vendor_id": o.vendor_id, "vendor_name": o.vendor.name,
                  "customer_id": o.customer_id, "offset_date": o.offset_date, "amount": o.amount, "memo": o.memo,
                  "status": o.status, "journal_entry_id": o.journal_entry_id,
                  "journal_number": db.scalar(select(JournalEntry.number).where(JournalEntry.id == o.journal_entry_id)),
                  "lines": lines})


@router.get("/offsets")
def list_offsets(vendor_id: Optional[int] = None, db: DbSession = Depends(get_db)):
    q = select(Offset).order_by(Offset.offset_date.desc(), Offset.id.desc())
    if vendor_id:
        q = q.where(Offset.vendor_id == vendor_id)
    return [_offset(db, o) for o in db.scalars(q.limit(5000))]


@router.get("/offsets/{oid}")
def get_offset(oid: int, db: DbSession = Depends(get_db)):
    return _offset(db, get_or_404(db, Offset, oid, "Offset"))


@router.post("/vendors/{vendor_id}/offsets", status_code=201)
def create_offset(vendor_id: int, payload: OffsetIn, db: DbSession = Depends(get_db),
                  user: User = Depends(require("purchases.post"))):
    v = get_or_404(db, Vendor, vendor_id, "Supplier")
    o = sc.create_offset(db, v, payload.offset_date, [i.model_dump() for i in payload.invoices],
                         [b.model_dump() for b in payload.bills], payload.memo, user.id)
    audit.record(db, user, "post", "offset", o.id,
                 f"Offset {o.number}: {o.amount:,.2f} that {v.name} owes us set against our bills")
    db.commit()
    return _offset(db, o)


@router.post("/offsets/{oid}/void")
def void_offset(oid: int, payload: VoidIn, db: DbSession = Depends(get_db),
                user: User = Depends(require("purchases.post"))):
    o = get_or_404(db, Offset, oid, "Offset")
    sc.void_offset(db, o, payload.reason)
    audit.record(db, user, "void", "offset", o.id, f"Voided offset {o.number}", {"reason": payload.reason})
    db.commit()
    return _offset(db, o)
