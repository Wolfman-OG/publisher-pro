"""Customers."""

from __future__ import annotations

from decimal import Decimal

from fastapi import APIRouter, Depends
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session as DbSession

from server.security.roles import require
from server.services import audit
from server.auth import current_user, get_db
from server.models import Customer, Invoice, TaxCode, User
from server.services import BusinessError, get_or_404
from shared.schemas import CustomerIn, CustomerOut

router = APIRouter(prefix="/api/customers", dependencies=[Depends(current_user)])


def _balances(db: DbSession) -> dict[int, Decimal]:
    """From the Accounts Receivable ledger: invoices less payments and credits, plus refunds."""
    from server.services.statements import balances

    return balances(db)


def _check(db: DbSession, payload: CustomerIn, c: Customer = None) -> None:
    if payload.tax_code_id is not None and db.get(TaxCode, payload.tax_code_id) is None:
        raise BusinessError("Tax code does not exist")
    from server.services import currency

    payload.currency = currency.foreign(db, payload.currency)
    if c is not None:
        currency.check_party_change(db, c, payload.currency, "customer")


def _out(c: Customer, bal: dict, fb: dict) -> CustomerOut:
    item = CustomerOut.model_validate(c)
    item.balance = bal.get(c.id, Decimal("0"))
    if c.currency:
        item.foreign_balance = fb.get(c.id, Decimal("0.00"))
    return item


def _fb(db: DbSession) -> dict:
    from server.services.currency import party_foreign_balances

    return party_foreign_balances(db, "customer")


@router.get("", response_model=list[CustomerOut])
def list_customers(search: str = "", include_inactive: bool = False, db: DbSession = Depends(get_db)):
    q = select(Customer).order_by(func.lower(Customer.name))
    if not include_inactive:
        q = q.where(Customer.is_active.is_(True))
    if search.strip():
        like = f"%{search.strip()}%"
        q = q.where(or_(Customer.name.ilike(like), Customer.contact_name.ilike(like),
                        Customer.email.ilike(like), Customer.phone.ilike(like)))
    bal, fb = _balances(db), _fb(db)
    return [_out(c, bal, fb) for c in db.scalars(q)]


@router.get("/{customer_id}", response_model=CustomerOut)
def get_customer(customer_id: int, db: DbSession = Depends(get_db)):
    c = get_or_404(db, Customer, customer_id, "Customer")
    return _out(c, _balances(db), _fb(db))


@router.post("", response_model=CustomerOut, status_code=201)
def create_customer(payload: CustomerIn, db: DbSession = Depends(get_db),
                    user: User = Depends(require("lists.edit"))):
    _check(db, payload)
    from server.services.custom_fields import clean_values

    data = payload.model_dump()
    data["custom"] = clean_values(db, "customer", data["custom"])
    c = Customer(**data)
    db.add(c)
    db.flush()
    audit.record(db, user, "create", "customer", c.id, f"Added customer {c.name}")
    db.commit()
    return _out(c, {}, {})


@router.put("/{customer_id}", response_model=CustomerOut)
def update_customer(customer_id: int, payload: CustomerIn, db: DbSession = Depends(get_db),
                    user: User = Depends(require("lists.edit"))):
    c = get_or_404(db, Customer, customer_id, "Customer")
    before = audit.snapshot(c, CustomerIn.model_fields)
    _check(db, payload, c)
    if not payload.is_active and _balances(db).get(c.id, 0) > 0:
        raise BusinessError("This customer has unpaid invoices and cannot be made inactive")
    from server.services.custom_fields import clean_values

    data = payload.model_dump()
    data["custom"] = clean_values(db, "customer", data["custom"], c.custom)
    for key, value in data.items():
        setattr(c, key, value)
    audit.record(db, user, "update", "customer", c.id, f"Changed customer {c.name}",
                 audit.changes(before, payload.model_dump()))
    db.commit()
    return _out(c, _balances(db), _fb(db))
