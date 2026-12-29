"""The report engine: one shape for every report.

A report has columns (each with a kind: text, money, qty, date, percent) and
rows. A row has cells keyed by column, a style (normal, section, subtotal,
total), an indent level, and optionally a link the app can open (an account,
a customer, an invoice...). The app, PDF and Excel export all read this shape.
"""

from __future__ import annotations

import calendar
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Callable, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from server.models import Account, Company, JournalEntry, JournalLine

ZERO = Decimal("0.00")


@dataclass
class Col:
    key: str
    label: str
    kind: str = "text"   # text | money | qty | date | percent


@dataclass
class Row:
    cells: dict
    style: str = "normal"  # normal | section | subtotal | total
    level: int = 0
    link: Optional[dict] = None


@dataclass
class Report:
    key: str
    title: str
    subtitle: str
    columns: list[Col]
    rows: list[Row] = field(default_factory=list)
    params: dict = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    company: str = ""

    def add(self, style: str = "normal", level: int = 0, link: Optional[dict] = None, **cells) -> Row:
        row = Row(cells, style, level, link)
        self.rows.append(row)
        return row

    def to_dict(self) -> dict:
        def clean(v: Any) -> Any:
            if isinstance(v, Decimal):
                return str(v)
            if isinstance(v, date):
                return v.isoformat()
            if isinstance(v, dict):
                return {k: clean(x) for k, x in v.items()}
            if isinstance(v, list):
                return [clean(x) for x in v]
            return v

        return clean(asdict(self))


# -- registry ---------------------------------------------------------------------------------

@dataclass
class ReportDef:
    key: str
    title: str
    category: str
    description: str
    params: list[str]          # date_range | as_of | account | compare | customer | vendor | job | budget
    build: Callable[..., Report]
    permission: str = "reports.view"


REGISTRY: dict[str, ReportDef] = {}


def report(key: str, title: str, category: str, description: str, params: list[str]):
    def wrap(fn):
        REGISTRY[key] = ReportDef(key, title, category, description, params, fn)
        return fn
    return wrap


# -- helpers shared by the reports ------------------------------------------------------------------

def company_name(db: Session) -> str:
    c = db.query(Company).order_by(Company.id).first()
    return c.name if c else ""


def fiscal_year_start(db: Session, on: date) -> date:
    c = db.query(Company).order_by(Company.id).first()
    month = c.fiscal_year_start_month if c else 1
    year = on.year if on.month >= month else on.year - 1
    return date(year, month, 1)


def period_label(date_from: date, date_to: date) -> str:
    if date_from.day == 1 and date_to == date_to.replace(day=calendar.monthrange(date_to.year, date_to.month)[1]):
        if (date_from.year, date_from.month) == (date_to.year, date_to.month):
            return date_from.strftime("%B %Y")
    return f"{date_from:%d %b %Y} to {date_to:%d %b %Y}"


def balances(db: Session, date_from: Optional[date] = None, date_to: Optional[date] = None) -> dict[int, Decimal]:
    """Debits minus credits per account, for posted entries in the range."""
    q = (select(JournalLine.account_id, func.sum(JournalLine.debit - JournalLine.credit))
         .join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
         .where(JournalEntry.status == "posted").group_by(JournalLine.account_id))
    if date_from:
        q = q.where(JournalEntry.entry_date >= date_from)
    if date_to:
        q = q.where(JournalEntry.entry_date <= date_to)
    return {aid: Decimal(v) for aid, v in db.execute(q)}


def accounts(db: Session) -> list[Account]:
    return list(db.scalars(select(Account).order_by(Account.code)))


def previous_period(date_from: date, date_to: date) -> tuple[date, date]:
    days = (date_to - date_from).days + 1
    end = date_from - timedelta(days=1)
    # Whole months compare with the same number of whole months before.
    if date_from.day == 1 and date_to.day == calendar.monthrange(date_to.year, date_to.month)[1]:
        months = (date_to.year - date_from.year) * 12 + date_to.month - date_from.month + 1
        y, m = date_from.year, date_from.month - months
        while m < 1:
            m += 12
            y -= 1
        return date(y, m, 1), end
    return end - timedelta(days=days - 1), end


def previous_year(d: date) -> date:
    try:
        return d.replace(year=d.year - 1)
    except ValueError:  # 29 February
        return d.replace(year=d.year - 1, day=28)


def change_pct(now: Decimal, before: Decimal) -> Optional[Decimal]:
    if before == 0:
        return None
    return (now - before) / abs(before) * 100
