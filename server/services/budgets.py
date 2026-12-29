"""Stage 14a: budgets. An amount for each income and expense account in each
month of a financial year, and how much of it falls in any period."""

from __future__ import annotations

import calendar
from collections import defaultdict
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from server.models import Account, Budget, BudgetLine, Company, JournalEntry, JournalLine
from server.services import BusinessError

ZERO = Decimal("0.00")
BUDGET_TYPES = ("income", "expense")


def money(v) -> Decimal:
    return Decimal(v).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def start_month(db: Session) -> int:
    c = db.scalar(select(Company).order_by(Company.id).limit(1))
    return (c.fiscal_year_start_month if c else 1) or 1


def year_bounds(db: Session, fiscal_year: int) -> tuple[date, date]:
    m = start_month(db)
    start = date(fiscal_year, m, 1)
    end_year, end_month = (fiscal_year + 1, m - 1) if m > 1 else (fiscal_year, 12)
    return start, date(end_year, end_month, calendar.monthrange(end_year, end_month)[1])


def fiscal_year_of(db: Session, d: date) -> int:
    m = start_month(db)
    return d.year if d.month >= m else d.year - 1


def month_start(db: Session, fiscal_year: int, month: int) -> date:
    m = start_month(db) + month - 1
    y = fiscal_year + (m - 1) // 12
    return date(y, (m - 1) % 12 + 1, 1)


def grid(db: Session, budget: Budget) -> dict[int, list[Decimal]]:
    out: dict[int, list[Decimal]] = defaultdict(lambda: [ZERO] * 12)
    for l in budget.lines:
        out[l.account_id][l.month - 1] = Decimal(l.amount)
    return out


def save_grid(db: Session, budget: Budget, rows: list[dict]) -> None:
    """rows: [{'account_id': .., 'months': [12 amounts]}]. Replaces what was there."""
    allowed = {a.id for a in db.scalars(select(Account).where(Account.type.in_(BUDGET_TYPES)))}
    budget.lines.clear()
    db.flush()
    for r in rows:
        if r["account_id"] not in allowed:
            raise BusinessError("Budgets are for income and expense accounts")
        months = list(r["months"])
        if len(months) != 12:
            raise BusinessError("A budget line needs 12 months")
        for m, amt in enumerate(months, start=1):
            amt = money(amt or 0)
            if amt:
                budget.lines.append(BudgetLine(account_id=r["account_id"], month=m, amount=amt))
    db.flush()


def actuals_by_month(db: Session, fiscal_year: int) -> dict[int, list[Decimal]]:
    """Each income and expense account's actual figure in each month of a financial year
    (income as a positive amount, expenses as positive costs)."""
    start, end = year_bounds(db, fiscal_year)
    q = (select(JournalLine.account_id, Account.type, JournalEntry.entry_date,
                func.sum(JournalLine.debit - JournalLine.credit))
         .join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
         .join(Account, Account.id == JournalLine.account_id)
         .where(JournalEntry.status == "posted", JournalEntry.entry_date.between(start, end),
                Account.type.in_(BUDGET_TYPES))
         .group_by(JournalLine.account_id, Account.type, JournalEntry.entry_date))
    out: dict[int, list[Decimal]] = defaultdict(lambda: [ZERO] * 12)
    for aid, typ, d, net in db.execute(q):
        idx = (d.year - start.year) * 12 + d.month - start.month
        out[aid][idx] += -Decimal(net) if typ == "income" else Decimal(net)
    return out


def create(db: Session, name: str, fiscal_year: int, copy_from: str = "none", increase_percent: Decimal = ZERO,
           from_budget_id: Optional[int] = None) -> Budget:
    b = Budget(name=name.strip(), fiscal_year=fiscal_year)
    db.add(b)
    db.flush()
    rows: dict[int, list[Decimal]] = {}
    factor = 1 + Decimal(increase_percent or 0) / 100
    if copy_from == "last_year":
        rows = actuals_by_month(db, fiscal_year - 1)
    elif copy_from == "budget" and from_budget_id:
        src = db.get(Budget, from_budget_id)
        if src is None:
            raise BusinessError("That budget doesn't exist")
        rows = grid(db, src)
    if rows:
        save_grid(db, b, [{"account_id": a, "months": [money(v * factor) for v in m]} for a, m in rows.items()])
    return b


def amount_in(db: Session, budget: Budget, date_from: date, date_to: date) -> dict[int, Decimal]:
    """Each account's budget for a period, sharing a month by days when the period covers part of it."""
    out: dict[int, Decimal] = defaultdict(lambda: ZERO)
    for l in budget.lines:
        m0 = month_start(db, budget.fiscal_year, l.month)
        days = calendar.monthrange(m0.year, m0.month)[1]
        m1 = m0 + timedelta(days=days - 1)
        lo, hi = max(m0, date_from), min(m1, date_to)
        if lo > hi:
            continue
        share = Decimal((hi - lo).days + 1) / days
        out[l.account_id] += Decimal(l.amount) * share
    return {k: money(v) for k, v in out.items()}


def default_budget(db: Session, on: date) -> Optional[Budget]:
    fy = fiscal_year_of(db, on)
    return db.scalar(select(Budget).where(Budget.fiscal_year == fy, Budget.is_active.is_(True))
                     .order_by(Budget.id.desc()).limit(1)) or \
        db.scalar(select(Budget).where(Budget.is_active.is_(True)).order_by(Budget.fiscal_year.desc(), Budget.id.desc())
                  .limit(1))
