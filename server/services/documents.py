"""Line and total calculations shared by estimates and invoices.

Each line: amount = quantity x unit price, rounded to cents.
GCT is worked out per line at the rate in force on the document date,
rounded to cents, then the lines are added up.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Optional, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from server.models import Customer, Item, TaxCode
from server.services import ZERO, BusinessError, money
from server.services.tax import rate_on, tax_for


@dataclass
class CalcLine:
    line_no: int
    item_id: Optional[int]
    description: str
    quantity: Decimal
    unit_price: Decimal
    tax_code_id: int
    tax_rate: Decimal
    amount: Decimal
    tax_amount: Decimal
    income_account_id: Optional[int]
    unit_id: Optional[int] = None
    unit_factor: Decimal = Decimal("1")
    lots: Optional[str] = None


def unit_for(db: Session, item, unit_id: Optional[int], n: int):
    """(unit id, factor) for a line sold or bought in another unit of its item."""
    if not unit_id:
        return None, Decimal("1")
    from server.models import ItemUnit

    unit = db.get(ItemUnit, unit_id)
    if unit is None or item is None or unit.item_id != item.id:
        raise BusinessError(f"Line {n}: that unit isn't one of the item's units")
    return unit.id, Decimal(unit.factor)


@dataclass
class CalcResult:
    lines: list[CalcLine]
    subtotal: Decimal
    tax_total: Decimal
    total: Decimal


def calculate(db: Session, customer: Customer, on: date, lines: Sequence) -> CalcResult:
    """lines: objects with item_id, description, quantity, unit_price, tax_code_id."""
    if not lines:
        raise BusinessError("Add at least one line")
    standard = db.scalar(select(TaxCode).where(TaxCode.code == "S"))
    out: list[CalcLine] = []
    for n, line in enumerate(lines, start=1):
        item = None
        if line.item_id is not None:
            item = db.get(Item, line.item_id)
            if item is None:
                raise BusinessError(f"Line {n}: item does not exist")
            if not item.is_active:
                raise BusinessError(f"Line {n}: item {item.code} is inactive")
        quantity = Decimal(line.quantity)
        unit_price = Decimal(line.unit_price)
        if quantity <= 0:
            raise BusinessError(f"Line {n}: quantity must be more than zero")
        if unit_price < 0:
            raise BusinessError(f"Line {n}: price cannot be negative")
        # Tax code: the customer's (e.g. an exempt customer) wins, then the line's, then the item's.
        tax_code_id = (customer.tax_code_id or line.tax_code_id
                       or (item.tax_code_id if item else None) or (standard.id if standard else None))
        if tax_code_id is None or db.get(TaxCode, tax_code_id) is None:
            raise BusinessError(f"Line {n}: choose a tax code")
        rate = rate_on(db, tax_code_id, on)
        amount = money(quantity * unit_price)
        uid, factor = unit_for(db, item, getattr(line, "unit_id", None), n)
        out.append(CalcLine(
            line_no=n,
            item_id=item.id if item else None,
            description=(line.description or (item.name if item else "")).strip(),
            quantity=quantity,
            unit_price=unit_price,
            tax_code_id=tax_code_id,
            tax_rate=rate,
            amount=amount,
            tax_amount=tax_for(amount, rate),
            income_account_id=item.income_account_id if item else None,
            unit_id=uid, unit_factor=factor, lots=getattr(line, "lots", None),
        ))
    subtotal = sum((l.amount for l in out), ZERO)
    tax_total = sum((l.tax_amount for l in out), ZERO)
    return CalcResult(out, subtotal, tax_total, subtotal + tax_total)


def income_postings(db: Session, lines, tax_total: Decimal, description: str, credit: bool = True) -> list:
    """Ledger lines for a document's income (grouped by account) and its GCT.
    credit=True for sales; False reverses them (credit notes)."""
    from collections import defaultdict

    from server.services.posting import LineIn, account_by_key

    by_account: dict[int, Decimal] = defaultdict(lambda: ZERO)
    for line in lines:
        by_account[line.income_account_id] += line.amount
    side = "credit" if credit else "debit"
    out = [LineIn(acc, **{side: amt}, description=description) for acc, amt in by_account.items() if amt > 0]
    if tax_total > 0:
        out.append(LineIn(account_by_key(db, "gct_payable").id, **{side: tax_total}, description=f"GCT - {description}"))
    return out


def line_fields(l: CalcLine, with_account: bool = False) -> dict:
    data = dict(line_no=l.line_no, item_id=l.item_id, description=l.description, quantity=l.quantity,
                unit_price=l.unit_price, tax_code_id=l.tax_code_id, tax_rate=l.tax_rate,
                amount=l.amount, tax_amount=l.tax_amount, unit_id=l.unit_id, unit_factor=l.unit_factor)
    if with_account:
        data["income_account_id"] = l.income_account_id
    return data


def attach_lots(model_lines, calc_lines) -> None:
    """Hand the typed lot or serial numbers to the saved lines, for the stock moves."""
    for m, c in zip(model_lines, calc_lines):
        m._lots = getattr(c, "lots", None)
