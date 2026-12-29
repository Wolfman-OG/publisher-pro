"""Stage 14b-2 routes: currencies, exchange rates and revaluation."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from server.auth import current_user, get_db
from server.models import Currency, ExchangeRate, JournalEntry, Revaluation, User
from server.security.roles import require
from server.services import BusinessError, audit, currency, get_or_404
from server.routes.sales2 import plain

router = APIRouter(prefix="/api", dependencies=[Depends(current_user)])


class CurrencyIn(BaseModel):
    is_active: bool
    symbol: Optional[str] = Field(default=None, max_length=8)


class RateIn(BaseModel):
    currency: str = Field(min_length=3, max_length=3)
    rate_date: date
    rate: Decimal = Field(gt=0)


class RevalueIn(BaseModel):
    revalue_date: date
    rates: dict[str, Decimal] = {}


def _cur(db: DbSession, c: Currency, home: str) -> dict:
    latest = db.scalar(select(ExchangeRate).where(ExchangeRate.currency == c.code)
                       .order_by(ExchangeRate.rate_date.desc()).limit(1))
    return plain({"code": c.code, "name": c.name, "symbol": c.symbol, "is_active": c.is_active or c.code == home,
                  "home": c.code == home, "rate": latest.rate if latest else None,
                  "rate_date": latest.rate_date if latest else None, "in_use": currency.in_use(db, c.code)})


@router.get("/currencies")
def list_currencies(active_only: bool = False, db: DbSession = Depends(get_db)):
    home = currency.home(db)
    rows = [_cur(db, c, home) for c in db.scalars(select(Currency))]
    rows.sort(key=lambda r: (not r["home"], not r["is_active"], r["code"]))
    return [r for r in rows if r["is_active"]] if active_only else rows


@router.put("/currencies/{code}")
def update_currency(code: str, payload: CurrencyIn, db: DbSession = Depends(get_db),
                    user: User = Depends(require("accounts.edit"))):
    c = get_or_404(db, Currency, code.upper(), "Currency")
    home = currency.home(db)
    if c.code == home and not payload.is_active:
        raise BusinessError("The home currency is always on")
    if not payload.is_active and currency.in_use(db, c.code):
        raise BusinessError(f"{c.name} is used by customers, suppliers or accounts, so it can't be turned off")
    c.is_active = payload.is_active
    if payload.symbol is not None:
        c.symbol = payload.symbol.strip()
    audit.record(db, user, "update", "currency", None,
                 f"{'Turned on' if c.is_active else 'Turned off'} {c.name} ({c.code})")
    db.commit()
    return _cur(db, c, home)


@router.get("/currencies/{code}/rates")
def list_rates(code: str, db: DbSession = Depends(get_db)):
    rows = db.scalars(select(ExchangeRate).where(ExchangeRate.currency == code.upper())
                      .order_by(ExchangeRate.rate_date.desc()).limit(1000))
    return [plain({"id": r.id, "currency": r.currency, "rate_date": r.rate_date, "rate": r.rate}) for r in rows]


@router.get("/exchange-rate")
def rate_for(currency_code: str, on: date, db: DbSession = Depends(get_db)):
    code = currency.foreign(db, currency_code)
    r = currency.rate_on(db, code, on) if code else Decimal("1")
    return plain({"currency": currency_code.upper(), "date": on, "rate": r, "home": currency.home(db)})


@router.post("/exchange-rates", status_code=201)
def add_rate(payload: RateIn, db: DbSession = Depends(get_db), user: User = Depends(require("accounts.edit"))):
    r = currency.set_rate(db, payload.currency, payload.rate_date, payload.rate)
    audit.record(db, user, "update", "exchange_rate", r.id,
                 f"Exchange rate {r.currency} {r.rate_date:%d %b %Y}: {r.rate.normalize():f}")
    db.commit()
    return plain({"id": r.id, "currency": r.currency, "rate_date": r.rate_date, "rate": r.rate})


@router.delete("/exchange-rates/{rate_id}")
def delete_rate(rate_id: int, db: DbSession = Depends(get_db), user: User = Depends(require("accounts.edit"))):
    r = get_or_404(db, ExchangeRate, rate_id, "Exchange rate")
    audit.record(db, user, "delete", "exchange_rate", r.id, f"Deleted exchange rate {r.currency} {r.rate_date:%d %b %Y}")
    db.delete(r)
    db.commit()
    return {"ok": True}


@router.get("/foreign-balances")
def foreign_balances(as_of: Optional[date] = None, db: DbSession = Depends(get_db),
                     user: User = Depends(require("reports.view"))):
    return plain(currency.revaluation_preview(db, as_of or date.today()))


@router.post("/revaluations/preview")
def preview(payload: RevalueIn, db: DbSession = Depends(get_db), user: User = Depends(require("journal.post"))):
    return plain(currency.revaluation_preview(db, payload.revalue_date, payload.rates))


def _rv(db: DbSession, r: Revaluation) -> dict:
    num = db.scalar(select(JournalEntry.number).where(JournalEntry.id == r.journal_entry_id))
    return plain({"id": r.id, "revalue_date": r.revalue_date, "rates": r.rates, "total": r.total, "status": r.status,
                  "journal_entry_id": r.journal_entry_id, "journal_number": num,
                  "reversal_entry_id": r.reversal_entry_id})


@router.get("/revaluations")
def list_revaluations(db: DbSession = Depends(get_db)):
    return [_rv(db, r) for r in db.scalars(select(Revaluation).order_by(Revaluation.revalue_date.desc(),
                                                                         Revaluation.id.desc()))]


@router.post("/revaluations", status_code=201)
def revalue(payload: RevalueIn, db: DbSession = Depends(get_db), user: User = Depends(require("journal.post"))):
    for code, rate in payload.rates.items():  # save the rates used, for next time
        if rate and currency.rate_on(db, code.upper(), payload.revalue_date) != rate:
            currency.set_rate(db, code, payload.revalue_date, rate)
    r = currency.revalue(db, payload.revalue_date, payload.rates, user.id)
    audit.record(db, user, "post", "revaluation", r.id,
                 f"Revalued foreign balances at {r.revalue_date:%d %b %Y}: {'gain' if r.total >= 0 else 'loss'} "
                 f"{abs(r.total):,.2f}")
    db.commit()
    return _rv(db, r)


@router.post("/revaluations/{rid}/undo")
def undo(rid: int, db: DbSession = Depends(get_db), user: User = Depends(require("journal.post"))):
    r = get_or_404(db, Revaluation, rid, "Revaluation")
    currency.undo_revaluation(db, r)
    audit.record(db, user, "void", "revaluation", r.id, f"Undid the revaluation at {r.revalue_date:%d %b %Y}")
    db.commit()
    return _rv(db, r)
