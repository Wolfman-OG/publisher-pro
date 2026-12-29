"""Stage 2 tables: chart of accounts, GCT codes, journal entries, numbering."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from server.models.base import Base

MONEY = Numeric(14, 2)

ACCOUNT_TYPES = ("asset", "liability", "equity", "income", "expense")
ACCOUNT_SUBTYPES = {
    "asset": ("bank", "cash", "accounts_receivable", "current_asset", "inventory", "fixed_asset", "other_asset"),
    "liability": ("accounts_payable", "current_liability", "tax_payable", "long_term_liability"),
    "equity": ("equity", "retained_earnings"),
    "income": ("income", "other_income"),
    "expense": ("cost_of_sales", "expense", "other_expense"),
}
DEBIT_NORMAL = {"asset", "expense"}


class Account(Base):
    __tablename__ = "accounts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(20), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    type: Mapped[str] = mapped_column(String(20))
    subtype: Mapped[str] = mapped_column(String(40))
    system_key: Mapped[Optional[str]] = mapped_column(String(40), unique=True)
    currency: Mapped[Optional[str]] = mapped_column(ForeignKey("currencies.code"))  # bank accounts in another currency
    description: Mapped[Optional[str]] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TaxCode(Base):
    """A GCT code. Its rate is looked up by date from TaxRate."""

    __tablename__ = "tax_codes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(10), unique=True)
    name: Mapped[str] = mapped_column(String(80))
    kind: Mapped[str] = mapped_column(String(10))  # taxable | zero | exempt
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    rates: Mapped[list["TaxRate"]] = relationship(
        back_populates="tax_code", order_by="TaxRate.effective_from", cascade="all, delete-orphan"
    )


class TaxRate(Base):
    __tablename__ = "tax_rates"
    __table_args__ = (UniqueConstraint("tax_code_id", "effective_from", name="uq_tax_rates_code_date"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tax_code_id: Mapped[int] = mapped_column(ForeignKey("tax_codes.id", ondelete="CASCADE"))
    effective_from: Mapped[date] = mapped_column(Date)
    rate: Mapped[Decimal] = mapped_column(Numeric(7, 4))  # percent, e.g. 15.0000

    tax_code: Mapped[TaxCode] = relationship(back_populates="rates")


class JournalEntry(Base):
    __tablename__ = "journal_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    number: Mapped[str] = mapped_column(String(20), unique=True)
    entry_date: Mapped[date] = mapped_column(Date)
    memo: Mapped[Optional[str]] = mapped_column(Text)
    source_type: Mapped[str] = mapped_column(String(20), default="journal")
    source_id: Mapped[Optional[int]] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(10), default="posted")  # posted | void
    reverses_id: Mapped[Optional[int]] = mapped_column(ForeignKey("journal_entries.id"))
    void_reason: Mapped[Optional[str]] = mapped_column(Text)
    voided_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    lines: Mapped[list["JournalLine"]] = relationship(
        back_populates="entry", order_by="JournalLine.line_no", cascade="all, delete-orphan"
    )


class JournalLine(Base):
    __tablename__ = "journal_lines"
    __table_args__ = (
        CheckConstraint("debit >= 0 AND credit >= 0", name="non_negative"),
        CheckConstraint("(debit = 0) <> (credit = 0)", name="one_side"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    entry_id: Mapped[int] = mapped_column(ForeignKey("journal_entries.id", ondelete="CASCADE"))
    line_no: Mapped[int] = mapped_column(Integer)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    debit: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    credit: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    description: Mapped[Optional[str]] = mapped_column(Text)
    customer_id: Mapped[Optional[int]] = mapped_column(ForeignKey("customers.id"))
    vendor_id: Mapped[Optional[int]] = mapped_column(ForeignKey("vendors.id"))
    job_id: Mapped[Optional[int]] = mapped_column(ForeignKey("jobs.id"))  # job costing (stage 14a)
    currency: Mapped[Optional[str]] = mapped_column(String(3))  # foreign currency of the amount below
    foreign_amount: Mapped[Optional[Decimal]] = mapped_column(MONEY)  # debit positive, credit negative
    reconciliation_id: Mapped[Optional[int]] = mapped_column(ForeignKey("reconciliations.id", ondelete="SET NULL"))

    entry: Mapped[JournalEntry] = relationship(back_populates="lines")
    account: Mapped[Account] = relationship()


class Sequence(Base):
    """Document numbering: JE-00001, EST-00001, INV-00001, PMT-00001."""

    __tablename__ = "sequences"

    name: Mapped[str] = mapped_column(String(20), primary_key=True)
    prefix: Mapped[str] = mapped_column(String(10))
    next_value: Mapped[int] = mapped_column(Integer, default=1)
