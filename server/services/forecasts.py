"""Stage 14a: the cash-flow forecast. Money expected in and out over the coming
weeks, from what the books already know:

- in:  customers' open invoices by their due date (overdue ones in the first week),
       and recurring invoices on their next dates;
- out: unpaid bills by their due date (overdue ones in the first week), payroll
       (each pay frequency's last net pay, repeating), and statutory deductions
       (last month's NIS, NHT, Education Tax, PAYE and HEART, due on the 14th).
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from server.models import Account, Bill, Invoice, JournalEntry, JournalLine, PayRun, RecurringInvoice

ZERO = Decimal("0.00")
WEEKS = 13


def opening_cash(db: Session, as_of: date) -> Decimal:
    v = db.scalar(select(func.coalesce(func.sum(JournalLine.debit - JournalLine.credit), 0))
                  .join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
                  .join(Account, Account.id == JournalLine.account_id)
                  .where(JournalEntry.status == "posted", JournalEntry.entry_date <= as_of,
                         Account.subtype.in_(("bank", "cash"))))
    return Decimal(v)


def _next(d: date, frequency: str) -> date:
    if frequency == "weekly":
        return d + timedelta(days=7)
    if frequency == "fortnightly":
        return d + timedelta(days=14)
    months = {"monthly": 1, "quarterly": 3, "yearly": 12}.get(frequency, 1)
    m = d.month - 1 + months
    y, m = d.year + m // 12, m % 12 + 1
    import calendar

    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def forecast(db: Session, as_of: date, weeks: int = WEEKS) -> dict:
    start = as_of + timedelta(days=1)
    ends = [start + timedelta(days=7 * (i + 1) - 1) for i in range(weeks)]
    horizon = ends[-1]

    def week(d: date) -> Optional[int]:
        if d < start:
            return 0  # overdue: expected in the first week
        for i, e in enumerate(ends):
            if d <= e:
                return i
        return None

    rows: dict[str, list[Decimal]] = defaultdict(lambda: [ZERO] * weeks)
    for inv in db.scalars(select(Invoice).where(Invoice.status == "open")):
        w = week(inv.due_date)
        if w is not None:
            rows["Customers' invoices"][w] += Decimal(inv.total) - Decimal(inv.amount_paid)
    from server.services.documents import calculate
    from server.models import Customer
    from shared.schemas import DocLineIn

    for rec in db.scalars(select(RecurringInvoice).where(RecurringInvoice.is_active.is_(True))):
        d = rec.next_date
        try:
            total = calculate(db, db.get(Customer, rec.customer_id), d, [DocLineIn(**l) for l in rec.lines]).total
        except Exception:  # noqa: BLE001 - a recurring invoice that can't be priced is left out
            continue
        while d <= horizon and (rec.end_date is None or d <= rec.end_date):
            w = week(d)
            if w is not None:
                rows["Recurring invoices"][w] += Decimal(total)
            d = _next(d, rec.frequency)
    for bill in db.scalars(select(Bill).where(Bill.status == "open")):
        w = week(bill.due_date)
        if w is not None:
            rows["Suppliers' bills"][w] -= Decimal(bill.total) - Decimal(bill.amount_paid)
    # Loans: each active loan's scheduled payments.
    from server.models import Loan
    from server.services.loans import schedule as loan_schedule

    for loan in db.scalars(select(Loan).where(Loan.status == "active")):
        try:
            rows_ahead = [r for r in loan_schedule(loan) if not r["paid"]]
        except Exception:  # noqa: BLE001
            continue
        for r in rows_ahead:
            if r["date"] > horizon:
                break
            w = week(r["date"])
            if w is not None:
                rows["Loan payments"][w] -= r["payment"]
    # Payroll: the latest run of each frequency repeats.
    last: dict[str, PayRun] = {}
    for run in db.scalars(select(PayRun).where(PayRun.status.in_(("posted", "paid"))).order_by(PayRun.pay_date)):
        last[run.frequency] = run
    for freq, run in last.items():
        d = _next(run.pay_date, freq)
        while d <= horizon:
            w = week(d)
            if w is not None:
                rows["Payroll (net pay)"][w] -= Decimal(run.total_net)
            d = _next(d, freq)
    if last:
        stat = sum((Decimal(r.total_gross) - Decimal(r.total_net) + Decimal(getattr(r, "total_employer", 0) or 0)
                    for r in last.values()), ZERO)
        d = date(start.year, start.month, 14)
        if d < start:
            d = _next(d, "monthly")
        while d <= horizon:
            w = week(d)
            if w is not None:
                rows["Statutory deductions (S01)"][w] -= stat
            d = _next(d, "monthly")
    return {"start": start, "weeks": ends, "opening": opening_cash(db, as_of), "rows": dict(rows)}
