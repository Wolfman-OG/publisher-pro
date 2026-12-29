"""Chart of accounts and GCT codes."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session as DbSession

from server.security.roles import require
from server.services import audit
from server.auth import current_user, get_db
from server.models import Account, JournalLine, TaxCode, User
from server.models.ledger import ACCOUNT_SUBTYPES
from server.services import BusinessError, get_or_404
from server.services import tax as tax_service
from server.services.posting import balances
from shared.schemas import (
    AccountIn,
    AccountOut,
    TaxCodeIn,
    TaxCodeOut,
    TaxRateIn,
    TaxRateOut,
)

router = APIRouter(prefix="/api", dependencies=[Depends(current_user)])


def _check_account(db: DbSession, payload: AccountIn, account: Optional[Account] = None) -> None:
    if payload.subtype not in ACCOUNT_SUBTYPES[payload.type]:
        raise BusinessError(
            f"'{payload.subtype}' is not a valid detail type for {payload.type} accounts"
        )
    clash = db.scalar(select(Account).where(func.lower(Account.code) == payload.code.lower()))
    if clash is not None and (account is None or clash.id != account.id):
        raise BusinessError(f"Account code {payload.code} is already used by {clash.name}")
    from server.services import currency

    payload.currency = currency.foreign(db, payload.currency)
    if payload.currency and payload.subtype not in ("bank", "cash"):
        raise BusinessError("Only bank and cash accounts can be in a foreign currency")
    if account is not None:
        currency.check_account_change(db, account, payload.currency)


@router.get("/account-types")
def account_types():
    return {t: list(subs) for t, subs in ACCOUNT_SUBTYPES.items()}


@router.get("/accounts", response_model=list[AccountOut])
def list_accounts(include_inactive: bool = False, db: DbSession = Depends(get_db)):
    q = select(Account).order_by(Account.code)
    if not include_inactive:
        q = q.where(Account.is_active.is_(True))
    bal = {r.account.id: r.balance for r in balances(db, date.today())}
    out = []
    for a in db.scalars(q):
        item = AccountOut.model_validate(a)
        item.balance = bal.get(a.id, Decimal("0"))
        out.append(item)
    return out


@router.post("/accounts", response_model=AccountOut, status_code=201)
def create_account(payload: AccountIn, db: DbSession = Depends(get_db),
                   user: User = Depends(require("accounts.edit"))):
    _check_account(db, payload)
    account = Account(**payload.model_dump())
    db.add(account)
    db.flush()
    audit.record(db, user, "create", "account", account.id, f"Added account {account.code} {account.name}")
    db.commit()
    return AccountOut.model_validate(account)


@router.put("/accounts/{account_id}", response_model=AccountOut)
def update_account(account_id: int, payload: AccountIn, db: DbSession = Depends(get_db),
                   user: User = Depends(require("accounts.edit"))):
    account = get_or_404(db, Account, account_id, "Account")
    before = audit.snapshot(account, AccountIn.model_fields)
    _check_account(db, payload, account)
    used = db.scalar(select(func.count()).select_from(JournalLine).where(JournalLine.account_id == account.id))
    if used and payload.type != account.type:
        raise BusinessError("This account has transactions, so its type cannot change")
    if account.system_key and not payload.is_active:
        raise BusinessError(f"{account.name} is used by the app automatically and cannot be made inactive")
    if account.system_key and (payload.type != account.type or payload.subtype != account.subtype):
        raise BusinessError(f"{account.name} is used by the app automatically; its type cannot change")
    for key, value in payload.model_dump().items():
        setattr(account, key, value)
    audit.record(db, user, "update", "account", account.id, f"Changed account {account.code} {account.name}",
                 audit.changes(before, payload.model_dump()))
    db.commit()
    return AccountOut.model_validate(account)


def _tax_out(db: DbSession, tc: TaxCode) -> TaxCodeOut:
    out = TaxCodeOut.model_validate(tc)
    out.current_rate = tax_service.current_rate(db, tc)
    out.rates = [TaxRateOut.model_validate(r) for r in tc.rates]
    return out


@router.get("/tax-codes", response_model=list[TaxCodeOut])
def list_tax_codes(include_inactive: bool = False, db: DbSession = Depends(get_db)):
    q = select(TaxCode).order_by(TaxCode.id)
    if not include_inactive:
        q = q.where(TaxCode.is_active.is_(True))
    return [_tax_out(db, tc) for tc in db.scalars(q)]


@router.post("/tax-codes", response_model=TaxCodeOut, status_code=201)
def create_tax_code(payload: TaxCodeIn, db: DbSession = Depends(get_db),
                    user: User = Depends(require("tax.edit"))):
    code = payload.code.strip().upper()
    if db.scalar(select(TaxCode).where(TaxCode.code == code)):
        raise BusinessError(f"Tax code {code} already exists")
    tc = TaxCode(code=code, name=payload.name.strip(), kind=payload.kind, is_active=True)
    db.add(tc)
    db.flush()
    tax_service.add_rate(db, tc, payload.effective_from, payload.rate)
    audit.record(db, user, "create", "tax_code", tc.id,
                 f"Added GCT code {tc.code} at {payload.rate}% from {payload.effective_from}")
    db.commit()
    db.refresh(tc)
    return _tax_out(db, tc)


@router.post("/tax-codes/{tax_code_id}/rates", response_model=TaxCodeOut, status_code=201)
def add_tax_rate(tax_code_id: int, payload: TaxRateIn, db: DbSession = Depends(get_db),
                 user: User = Depends(require("tax.edit"))):
    tc = get_or_404(db, TaxCode, tax_code_id, "Tax code")
    tax_service.add_rate(db, tc, payload.effective_from, payload.rate)
    audit.record(db, user, "update", "tax_code", tc.id,
                 f"New rate for GCT code {tc.code}: {payload.rate}% from {payload.effective_from}")
    db.commit()
    db.refresh(tc)
    return _tax_out(db, tc)


@router.get("/tax-codes/{tax_code_id}/rate")
def tax_rate_on(tax_code_id: int, on: date, db: DbSession = Depends(get_db)):
    get_or_404(db, TaxCode, tax_code_id, "Tax code")
    return {"tax_code_id": tax_code_id, "date": on.isoformat(), "rate": str(tax_service.rate_on(db, tax_code_id, on))}
