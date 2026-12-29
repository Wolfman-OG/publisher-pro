"""The general ledger: balanced posting, voids, reversals and balances.

Rules:
- Every entry has at least two lines and total debits equal total credits.
- Each line is either a debit or a credit, never both, never zero.
- Posted entries are never edited. Mistakes are fixed by voiding (the entry
  stays on file, marked void, and no longer counts) or by reversing (a new
  entry with debits and credits swapped, dated when the correction happens).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Iterable, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from server.models import Account, JournalEntry, JournalLine
from server.models.ledger import DEBIT_NORMAL
from server.services import ZERO, BusinessError, money
from server.services.numbering import next_number


@dataclass
class LineIn:
    account_id: int
    debit: Decimal = ZERO
    credit: Decimal = ZERO
    description: Optional[str] = None
    customer_id: Optional[int] = None
    vendor_id: Optional[int] = None
    job_id: Optional[int] = None
    currency: Optional[str] = None  # a foreign-currency line: its currency
    foreign_amount: Optional[Decimal] = None  # and its amount in that currency (debit positive)


def account_by_key(db: Session, key: str) -> Account:
    account = db.scalar(select(Account).where(Account.system_key == key))
    if account is None:
        raise BusinessError(f"The chart of accounts has no '{key}' account")
    return account


def post_entry(
    db: Session,
    entry_date: date,
    lines: Iterable[LineIn],
    memo: Optional[str] = None,
    source_type: str = "journal",
    source_id: Optional[int] = None,
    user_id: Optional[int] = None,
    reverses_id: Optional[int] = None,
    job_id: Optional[int] = None,
) -> JournalEntry:
    """job_id: the document's job, put on its income and expense lines (job costing)."""
    from server.services.accountant_copy import check as copy_check

    copy_check(db, entry_date, source_type)
    clean: list[LineIn] = []
    for i, line in enumerate(lines, start=1):
        debit, credit = money(line.debit), money(line.credit)
        if debit < 0 or credit < 0:
            raise BusinessError(f"Line {i}: amounts cannot be negative")
        if (debit == 0) == (credit == 0):
            raise BusinessError(f"Line {i}: enter either a debit or a credit")
        clean.append(LineIn(line.account_id, debit, credit, line.description, line.customer_id, line.vendor_id,
                            line.job_id, line.currency,
                            money(line.foreign_amount) if line.foreign_amount is not None else None))

    if len(clean) < 2:
        raise BusinessError("A journal entry needs at least two lines")
    total_dr = sum((l.debit for l in clean), ZERO)
    total_cr = sum((l.credit for l in clean), ZERO)
    if total_dr != total_cr:
        raise BusinessError(
            f"Debits ({total_dr:,.2f}) and credits ({total_cr:,.2f}) must be equal; "
            f"difference {abs(total_dr - total_cr):,.2f}"
        )

    account_ids = {l.account_id for l in clean}
    accounts = {a.id: a for a in db.scalars(select(Account).where(Account.id.in_(account_ids)))}
    for i, line in enumerate(clean, start=1):
        account = accounts.get(line.account_id)
        if account is None:
            raise BusinessError(f"Line {i}: account does not exist")
        if not account.is_active:
            raise BusinessError(f"Line {i}: account {account.code} {account.name} is inactive")
        if job_id and line.job_id is None and account.type in ("income", "expense"):
            line.job_id = job_id

    entry = JournalEntry(
        number=next_number(db, "journal"),
        entry_date=entry_date,
        memo=memo,
        source_type=source_type,
        source_id=source_id,
        status="posted",
        reverses_id=reverses_id,
        created_by=user_id,
    )
    entry.lines = [
        JournalLine(
            line_no=n,
            account_id=l.account_id,
            debit=l.debit,
            credit=l.credit,
            description=l.description,
            customer_id=l.customer_id,
            vendor_id=l.vendor_id,
            job_id=l.job_id,
            currency=l.currency if l.foreign_amount is not None else None,
            foreign_amount=l.foreign_amount,
        )
        for n, l in enumerate(clean, start=1)
    ]
    db.add(entry)
    db.flush()
    return entry


def void_entry(db: Session, entry: JournalEntry, reason: str, allow_source: bool = False) -> None:
    if entry.status == "void":
        raise BusinessError(f"{entry.number} is already void")
    from server.services.accountant_copy import check as copy_check

    copy_check(db, entry.entry_date, entry.source_type, "void")
    if entry.source_type not in ("journal", "reversal") and not allow_source:
        raise BusinessError(
            f"{entry.number} was created by a {entry.source_type}; void the {entry.source_type} instead"
        )
    if db.scalar(select(JournalEntry.id).where(JournalEntry.reverses_id == entry.id,
                                               JournalEntry.status == "posted")):
        raise BusinessError(f"{entry.number} has been reversed; void the reversal first")
    from server.services.reconciliation import guard_void

    guard_void(db, entry)
    entry.status = "void"
    entry.void_reason = (reason or "").strip() or None
    entry.voided_at = datetime.now(timezone.utc)
    db.flush()


def reverse_entry(db: Session, entry: JournalEntry, on: date, user_id: Optional[int] = None,
                  memo: Optional[str] = None) -> JournalEntry:
    if entry.status == "void":
        raise BusinessError(f"{entry.number} is void and cannot be reversed")
    if entry.source_type not in ("journal",):
        raise BusinessError(f"{entry.number} was created by a {entry.source_type}; void the {entry.source_type} instead")
    if db.scalar(select(JournalEntry.id).where(JournalEntry.reverses_id == entry.id,
                                               JournalEntry.status == "posted")):
        raise BusinessError(f"{entry.number} has already been reversed")
    if on < entry.entry_date:
        raise BusinessError("A reversal cannot be dated before the original entry")
    lines = [
        LineIn(l.account_id, debit=l.credit, credit=l.debit, description=l.description, customer_id=l.customer_id,
               vendor_id=l.vendor_id, job_id=l.job_id, currency=l.currency,
               foreign_amount=-l.foreign_amount if l.foreign_amount is not None else None)
        for l in entry.lines
    ]
    return post_entry(
        db, on, lines, memo=memo or f"Reversal of {entry.number}", source_type="reversal",
        user_id=user_id, reverses_id=entry.id,
    )


@dataclass
class BalanceRow:
    account: Account
    debit: Decimal
    credit: Decimal

    @property
    def balance(self) -> Decimal:
        """Positive in the account's normal direction."""
        net = self.debit - self.credit
        return net if self.account.type in DEBIT_NORMAL else -net


def balances(db: Session, as_of: date, include_zero: bool = False) -> list[BalanceRow]:
    """Totals of posted (not void) lines per account up to and including as_of."""
    rows = db.execute(
        select(
            JournalLine.account_id,
            func.coalesce(func.sum(JournalLine.debit), 0),
            func.coalesce(func.sum(JournalLine.credit), 0),
        )
        .join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
        .where(JournalEntry.status == "posted", JournalEntry.entry_date <= as_of)
        .group_by(JournalLine.account_id)
    ).all()
    sums = {r[0]: (Decimal(r[1]), Decimal(r[2])) for r in rows}
    out = []
    for account in db.scalars(select(Account).order_by(Account.code)):
        dr, cr = sums.get(account.id, (ZERO, ZERO))
        if not include_zero and dr == cr:
            continue
        out.append(BalanceRow(account, money(dr), money(cr)))
    return out


def trial_balance(db: Session, as_of: date) -> list[tuple[Account, Decimal, Decimal]]:
    """One column per side: each account's net balance shown as a debit or a credit."""
    result = []
    for row in balances(db, as_of):
        net = row.debit - row.credit
        result.append((row.account, net if net > 0 else ZERO, -net if net < 0 else ZERO))
    return result


def account_balance(db: Session, account_id: int, as_of: date) -> Decimal:
    """Debits minus credits of posted lines for one account up to as_of."""
    value = db.scalar(
        select(func.coalesce(func.sum(JournalLine.debit - JournalLine.credit), 0))
        .join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
        .where(JournalLine.account_id == account_id, JournalEntry.status == "posted",
               JournalEntry.entry_date <= as_of)
    )
    return money(value)
