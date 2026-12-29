"""Shared purchase-side logic: line calculation, ledger postings, cheques.

A purchase line is charged to an account (an expense, cost of sales, an asset
such as equipment). The account comes from the line, then the item's expense
account, then cost of sales for items, then the vendor's default account.
GCT on purchases is input tax the business can claim back, so it is debited
to GCT Recoverable.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Optional, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from server.models import Account, BillPayment, Expense, Item, TaxCode, Vendor
from server.services import ZERO, BusinessError, get_or_404, money
from server.services.posting import LineIn, account_by_key
from server.services.tax import rate_on, tax_for

NOT_ALLOWED = {"accounts_receivable", "accounts_payable"}
METHODS = ("cash", "cheque", "bank_transfer", "card", "other")


@dataclass
class PLine:
    line_no: int
    item_id: Optional[int]
    account_id: int
    description: str
    quantity: Decimal
    unit_price: Decimal
    tax_code_id: int
    tax_rate: Decimal
    amount: Decimal
    tax_amount: Decimal
    job_id: Optional[int] = None
    unit_id: Optional[int] = None
    unit_factor: Decimal = Decimal("1")
    lots: Optional[str] = None


@dataclass
class PCalc:
    lines: list[PLine]
    subtotal: Decimal
    tax_total: Decimal
    total: Decimal


def calculate_purchase(db: Session, vendor: Optional[Vendor], on: date, lines: Sequence) -> PCalc:
    if not lines:
        raise BusinessError("Add at least one line")
    standard = db.scalar(select(TaxCode).where(TaxCode.code == "S"))
    cost_of_sales = db.scalar(select(Account).where(Account.system_key == "cost_of_sales"))
    out: list[PLine] = []
    for n, line in enumerate(lines, start=1):
        item = None
        if line.item_id is not None:
            item = db.get(Item, line.item_id)
            if item is None:
                raise BusinessError(f"Line {n}: item does not exist")
            if not item.is_active:
                raise BusinessError(f"Line {n}: item {item.code} is inactive")
        quantity, unit_price = Decimal(line.quantity), Decimal(line.unit_price)
        if quantity <= 0:
            raise BusinessError(f"Line {n}: quantity must be more than zero")
        if unit_price < 0:
            raise BusinessError(f"Line {n}: cost cannot be negative")
        if item is not None and item.track_stock:  # stock items are always bought into Inventory
            from server.services.stock_moves import asset_account_id

            line_account = asset_account_id(db, item)
        else:
            line_account = line.account_id
        account_id = (line_account or (item.expense_account_id if item else None)
                      or (cost_of_sales.id if item and cost_of_sales else None)
                      or (vendor.default_account_id if vendor else None))
        if account_id is None:
            raise BusinessError(f"Line {n}: choose the account to charge it to")
        account = db.get(Account, account_id)
        if account is None or not account.is_active:
            raise BusinessError(f"Line {n}: choose an active account")
        if account.subtype in NOT_ALLOWED:
            raise BusinessError(f"Line {n}: {account.name} can't be used on a purchase line")
        tax_code_id = ((vendor.tax_code_id if vendor else None) or line.tax_code_id
                       or (item.tax_code_id if item else None) or (standard.id if standard else None))
        if tax_code_id is None or db.get(TaxCode, tax_code_id) is None:
            raise BusinessError(f"Line {n}: choose a tax code")
        rate = rate_on(db, tax_code_id, on)
        amount = money(quantity * unit_price)
        job_id = getattr(line, "job_id", None)
        if job_id is not None:
            from server.models import Job

            if db.get(Job, job_id) is None:
                raise BusinessError(f"Line {n}: that job doesn't exist")
        from server.services.documents import unit_for

        uid, factor = unit_for(db, item, getattr(line, "unit_id", None), n)
        out.append(PLine(n, item.id if item else None, account_id,
                         (line.description or (item.name if item else "")).strip(), quantity, unit_price,
                         tax_code_id, rate, amount, tax_for(amount, rate), job_id, uid, factor,
                         getattr(line, "lots", None)))
        if not out[-1].description:
            raise BusinessError(f"Line {n}: enter a description")
    subtotal = sum((l.amount for l in out), ZERO)
    tax_total = sum((l.tax_amount for l in out), ZERO)
    return PCalc(out, subtotal, tax_total, subtotal + tax_total)


def line_fields(l: PLine) -> dict:
    return dict(line_no=l.line_no, item_id=l.item_id, account_id=l.account_id, description=l.description,
                quantity=l.quantity, unit_price=l.unit_price, tax_code_id=l.tax_code_id, tax_rate=l.tax_rate,
                amount=l.amount, tax_amount=l.tax_amount, job_id=getattr(l, "job_id", None),
                unit_id=getattr(l, "unit_id", None), unit_factor=getattr(l, "unit_factor", None) or Decimal("1"))


def cost_postings(db: Session, lines, tax_total: Decimal, description: str) -> list[LineIn]:
    """Debits for what was bought (grouped by account and job) and the GCT to claim back."""
    by_account: dict[tuple, Decimal] = defaultdict(lambda: ZERO)
    for l in lines:
        by_account[(l.account_id, getattr(l, "job_id", None))] += l.amount
    out = [LineIn(acc, debit=amt, description=description, job_id=job)
           for (acc, job), amt in by_account.items() if amt > 0]
    if tax_total > 0:
        out.append(LineIn(account_by_key(db, "gct_recoverable").id, debit=tax_total,
                          description=f"GCT - {description}"))
    return out


def pay_from_account(db: Session, method: str, account_id: Optional[int]) -> Account:
    acc = (account_by_key(db, "cash" if method == "cash" else "bank") if account_id is None
           else get_or_404(db, Account, account_id, "Account"))
    if acc.subtype not in ("bank", "cash") and not (method == "card" and acc.subtype == "current_liability"):
        raise BusinessError("Choose the bank or cash account it is paid from")
    if not acc.is_active:
        raise BusinessError(f"{acc.name} is inactive")
    return acc


# -- cheques --------------------------------------------------------------------------

def _used_numbers(db: Session, account_id: int) -> set[str]:
    used = set(db.scalars(select(BillPayment.cheque_number).where(
        BillPayment.account_id == account_id, BillPayment.cheque_number.is_not(None),
        BillPayment.status != "void")))
    used |= set(db.scalars(select(Expense.cheque_number).where(
        Expense.account_id == account_id, Expense.cheque_number.is_not(None), Expense.status != "void")))
    return used


def next_cheque_number(db: Session, account_id: int) -> str:
    """One more than the highest cheque number used on this account (1001 to start)."""
    numbers = [int(n) for n in _used_numbers(db, account_id) if n.isdigit()]
    return str(max(numbers) + 1 if numbers else 1001)


def cheque_number_for(db: Session, method: str, account_id: int, wanted: Optional[str]) -> Optional[str]:
    wanted = (wanted or "").strip() or None
    if method != "cheque":
        return wanted
    if wanted is None:
        return next_cheque_number(db, account_id)
    if wanted in _used_numbers(db, account_id):
        raise BusinessError(f"Cheque number {wanted} has already been used on this account")
    return wanted


_ONES = ["", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
         "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
_TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]


def _words(n: int) -> str:
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + ("-" + _ONES[n % 10] if n % 10 else "")
    if n < 1000:
        return _ONES[n // 100] + " hundred" + (" and " + _words(n % 100) if n % 100 else "")
    for size, name in ((10 ** 9, "billion"), (10 ** 6, "million"), (1000, "thousand")):
        if n >= size:
            rest = n % size
            joiner = " and " if 0 < rest < 100 else " "
            return _words(n // size) + " " + name + (joiner + _words(rest) if rest else "")
    return ""


def amount_in_words(amount: Decimal) -> str:
    """12345.67 -> 'Twelve thousand three hundred and forty-five dollars and 67/100'."""
    amount = money(amount)
    dollars = int(amount)
    cents = int((amount - dollars) * 100)
    text = _words(dollars) if dollars else "zero"
    return f"{text[0].upper()}{text[1:]} dollar{'s' if dollars != 1 else ''} and {cents:02d}/100"
