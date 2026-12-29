"""Stage 14a: job costing. What each job has earned and cost.

Income and costs come from the ledger: invoice, sales receipt and credit note
lines carry their document's job onto income and cost-of-sales lines; bill,
cheque and journal lines carry the job chosen on each line. Labour comes from
timesheet hours charged to the job, costed at each employee's pay rate (an
estimate: employer contributions aren't included)."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from server.models import Account, Employee, Job, JournalEntry, JournalLine, TimesheetEntry

ZERO = Decimal("0.00")


def money(v) -> Decimal:
    return Decimal(v).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def hourly_cost(e: Employee) -> Decimal:
    """What an hour of this person's time costs in pay."""
    if e.pay_type == "hourly":
        return Decimal(e.hourly_rate)
    hours = Decimal(e.standard_hours or 40) * 52
    return (Decimal(e.annual_salary) / hours) if hours else Decimal("0")


@dataclass
class JobFigures:
    job: Job
    income: Decimal = ZERO
    costs: Decimal = ZERO
    labour: Decimal = ZERO
    hours: Decimal = Decimal("0")
    income_lines: list = field(default_factory=list)
    cost_lines: list = field(default_factory=list)
    labour_lines: list = field(default_factory=list)

    @property
    def total_cost(self) -> Decimal:
        return self.costs + self.labour

    @property
    def profit(self) -> Decimal:
        return self.income - self.total_cost

    @property
    def margin(self) -> Optional[Decimal]:
        return (self.profit / self.income * 100).quantize(Decimal("0.1")) if self.income else None


def figures(db: Session, as_of: date, job_ids: Optional[list[int]] = None, detail: bool = False) -> dict[int, JobFigures]:
    jobs = db.scalars(select(Job).order_by(Job.status, Job.name) if job_ids is None else
                      select(Job).where(Job.id.in_(job_ids)))
    out = {j.id: JobFigures(j) for j in jobs}
    if not out:
        return out
    q = (select(JournalLine, JournalEntry, Account)
         .join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
         .join(Account, Account.id == JournalLine.account_id)
         .where(JournalLine.job_id.in_(list(out)), JournalEntry.status == "posted", JournalEntry.entry_date <= as_of,
                Account.type.in_(("income", "expense")))
         .order_by(JournalEntry.entry_date, JournalEntry.id))
    for line, entry, acc in db.execute(q):
        f = out[line.job_id]
        if acc.type == "income":
            amt = line.credit - line.debit
            f.income += amt
            if detail:
                f.income_lines.append((entry, acc, line, amt))
        else:
            amt = line.debit - line.credit
            f.costs += amt
            if detail:
                f.cost_lines.append((entry, acc, line, amt))
    rates: dict[int, Decimal] = {}
    q = (select(TimesheetEntry).where(TimesheetEntry.job_id.in_(list(out)), TimesheetEntry.work_date <= as_of)
         .order_by(TimesheetEntry.work_date))
    for t in db.scalars(q):
        emp = t.employee
        if emp.id not in rates:
            rates[emp.id] = hourly_cost(emp)
        cost = money(rates[emp.id] * (Decimal(t.hours) + Decimal(t.overtime_hours) * Decimal(emp.overtime_multiplier)))
        f = out[t.job_id]
        f.labour += cost
        f.hours += Decimal(t.hours) + Decimal(t.overtime_hours)
        if detail:
            f.labour_lines.append((t, emp, cost))
    return out
