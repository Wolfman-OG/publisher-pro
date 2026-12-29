"""Stage 14b-1: loans the business has taken (bank loans, vehicle loans, hire purchase).

Interest is charged monthly at the yearly rate / 12 on what's still owed. The
regular payment is worked out so the loan is paid off over its term (unless a
payment amount is given). Each payment splits into interest (an expense) and
principal (which reduces the loan): debit the loan and interest, credit the bank.
The schedule ahead is worked out from what's owed now, so an extra payment
shortens it.
"""

from __future__ import annotations

import calendar
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from server.models import Account, JournalEntry, Loan, LoanPayment
from server.services import BusinessError
from server.services.numbering import next_number
from server.services.posting import LineIn, post_entry, void_entry

ZERO = Decimal("0.00")


def money(v) -> Decimal:
    return Decimal(v).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def add_months(d: date, n: int) -> date:
    m = d.month - 1 + n
    y, m = d.year + m // 12, m % 12 + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def level_payment(principal: Decimal, annual_rate: Decimal, months: int) -> Decimal:
    if months <= 0:
        raise BusinessError("The term must be at least one month")
    r = Decimal(annual_rate) / 100 / 12
    if r == 0:
        return money(Decimal(principal) / months)
    return money(Decimal(principal) * r / (1 - (1 + r) ** -months))


def balance(loan: Loan) -> Decimal:
    start = Decimal(loan.opening_balance if loan.opening_balance is not None else loan.principal)
    return start - sum((Decimal(p.principal) for p in loan.payments if p.status == "posted"), ZERO)


def interest_due(loan: Loan) -> Decimal:
    return money(balance(loan) * Decimal(loan.annual_rate) / 100 / 12)


def next_payment_date(loan: Loan) -> Optional[date]:
    made = sum(1 for p in loan.payments if p.status == "posted")
    return add_months(loan.first_payment_date, made) if balance(loan) > 0 else None


def schedule(loan: Loan) -> list[dict]:
    """Payments made, then the payments still to come."""
    rows = []
    owed = Decimal(loan.opening_balance if loan.opening_balance is not None else loan.principal)
    n = 0
    for p in loan.payments:
        if p.status != "posted":
            continue
        n += 1
        owed -= Decimal(p.principal)
        rows.append({"no": n, "date": p.payment_date, "payment": Decimal(p.amount), "interest": Decimal(p.interest),
                     "principal": Decimal(p.principal), "balance": owed, "paid": True})
    r = Decimal(loan.annual_rate) / 100 / 12
    d = next_payment_date(loan)
    guard = 0
    while owed > 0 and d is not None and guard < 1200:
        guard += 1
        n += 1
        interest = money(owed * r)
        pay = min(Decimal(loan.payment_amount), owed + interest)
        if owed + interest - pay < Decimal(loan.payment_amount) / 100:
            pay = owed + interest   # the last payment takes the few cents left by rounding
        if pay <= interest:
            raise BusinessError("The payment doesn't cover the interest, so the loan would never be paid off")
        principal = pay - interest
        owed -= principal
        rows.append({"no": n, "date": d, "payment": pay, "interest": interest, "principal": principal,
                     "balance": owed, "paid": False})
        d = add_months(d, 1)
    return rows


def create(db: Session, data: dict, received_into: Optional[int], user_id: Optional[int]) -> Loan:
    principal = money(data["principal"])
    if principal <= 0:
        raise BusinessError("Enter the amount borrowed")
    if Decimal(data["annual_rate"]) < 0:
        raise BusinessError("The interest rate can't be negative")
    for aid, typ, label in ((data["liability_account_id"], "liability", "loan account (a liability)"),
                            (data["interest_account_id"], "expense", "interest expense account")):
        a = db.get(Account, aid)
        if a is None or a.type != typ:
            raise BusinessError(f"Choose the {label}")
    data = dict(data)
    owed = Decimal(data.get("opening_balance") or principal)
    months_left = data["term_months"]
    if not data.get("payment_amount"):
        data["payment_amount"] = level_payment(owed, Decimal(data["annual_rate"]), months_left)
    loan = Loan(number=next_number(db, "loan"), **data)
    db.add(loan)
    db.flush()
    if received_into:
        acc = db.get(Account, received_into)
        if acc is None or acc.subtype not in ("bank", "cash"):
            raise BusinessError("Choose the bank account the loan was paid into")
        label = f"Loan {loan.number} received: {loan.name}"
        loan.received_entry_id = post_entry(db, loan.start_date, [
            LineIn(acc.id, debit=principal, description=label),
            LineIn(loan.liability_account_id, credit=principal, description=label)],
            memo=label, source_type="loan", source_id=loan.id, user_id=user_id).id
    schedule(loan)  # checks the payment covers the interest
    db.flush()
    return loan


def pay(db: Session, loan: Loan, on: date, amount: Optional[Decimal], account_id: int,
        interest: Optional[Decimal] = None, reference: Optional[str] = None, user_id: Optional[int] = None) -> LoanPayment:
    if loan.status != "active":
        raise BusinessError("This loan is paid off")
    acc = db.get(Account, account_id)
    if acc is None or acc.subtype not in ("bank", "cash"):
        raise BusinessError("Choose the bank account it was paid from")
    owed = balance(loan)
    interest = money(interest if interest is not None else interest_due(loan))
    amount = money(amount if amount is not None else min(Decimal(loan.payment_amount), owed + interest))
    if amount <= 0:
        raise BusinessError("Enter the amount paid")
    if interest < 0 or interest > amount:
        raise BusinessError("The interest must be between zero and the amount paid")
    principal = amount - interest
    if principal > owed:
        raise BusinessError(f"That pays more than is owed ({owed:,.2f} plus interest)")
    p = LoanPayment(loan_id=loan.id, payment_date=on, amount=amount, interest=interest, principal=principal,
                    account_id=acc.id, reference=(reference or "").strip() or None, created_by=user_id)
    db.add(p)
    db.flush()
    label = f"Loan {loan.number} payment: {loan.name}"
    lines = [LineIn(acc.id, credit=amount, description=label)]
    if principal:
        lines.append(LineIn(loan.liability_account_id, debit=principal, description=label))
    if interest:
        lines.append(LineIn(loan.interest_account_id, debit=interest, description=f"Interest - {label}"))
    p.journal_entry_id = post_entry(db, on, lines, memo=label, source_type="loan_payment", source_id=p.id,
                                    user_id=user_id).id
    db.refresh(loan)
    if balance(loan) <= 0:
        loan.status = "paid"
    db.flush()
    return p


def void_payment(db: Session, p: LoanPayment, reason: str) -> None:
    if p.status != "posted":
        raise BusinessError("This payment is already void")
    void_entry(db, db.get(JournalEntry, p.journal_entry_id), reason or "Loan payment voided", allow_source=True)
    p.status = "void"
    loan = db.get(Loan, p.loan_id)
    loan.status = "active"
    db.flush()
