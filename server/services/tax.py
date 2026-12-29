"""GCT codes with dated rates: the rate used is the one in force on the document date."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from server.models import TaxCode, TaxRate
from server.services import BusinessError, money


def rate_on(db: Session, tax_code_id: int, on: date) -> Decimal:
    rate = db.scalar(
        select(TaxRate.rate)
        .where(TaxRate.tax_code_id == tax_code_id, TaxRate.effective_from <= on)
        .order_by(TaxRate.effective_from.desc())
        .limit(1)
    )
    if rate is None:
        code = db.get(TaxCode, tax_code_id)
        name = code.code if code else str(tax_code_id)
        raise BusinessError(f"Tax code {name} has no rate in force on {on.isoformat()}")
    return Decimal(rate)


def current_rate(db: Session, tax_code: TaxCode, on: Optional[date] = None) -> Optional[Decimal]:
    try:
        return rate_on(db, tax_code.id, on or date.today())
    except BusinessError:
        return None


def tax_for(net: Decimal, rate_percent: Decimal) -> Decimal:
    return money(Decimal(net) * Decimal(rate_percent) / Decimal(100))


def add_rate(db: Session, tax_code: TaxCode, effective_from: date, rate: Decimal) -> TaxRate:
    if rate < 0 or rate >= 100:
        raise BusinessError("Rate must be between 0 and 100 percent")
    if tax_code.kind != "taxable" and rate != 0:
        raise BusinessError("Zero-rated and exempt codes must have a 0% rate")
    existing = db.scalar(
        select(TaxRate).where(TaxRate.tax_code_id == tax_code.id, TaxRate.effective_from == effective_from)
    )
    if existing:
        raise BusinessError(f"{tax_code.code} already has a rate starting {effective_from.isoformat()}")
    tr = TaxRate(tax_code_id=tax_code.id, effective_from=effective_from, rate=rate)
    db.add(tr)
    return tr
