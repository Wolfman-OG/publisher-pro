"""Stage 14b-1: fixed assets (with depreciation) and loans."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import Date, DateTime, ForeignKey, Integer, Numeric, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from server.models.base import Base
from server.models.ledger import MONEY


class FixedAsset(Base):
    __tablename__ = "fixed_assets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    number: Mapped[str] = mapped_column(String(20), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    category: Mapped[Optional[str]] = mapped_column(String(80))
    serial_number: Mapped[Optional[str]] = mapped_column(String(80))
    location: Mapped[Optional[str]] = mapped_column(String(120))
    asset_account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    depreciation_account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))   # accumulated depreciation
    expense_account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))        # depreciation expense
    purchase_date: Mapped[date] = mapped_column(Date)
    cost: Mapped[Decimal] = mapped_column(MONEY)
    salvage_value: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    method: Mapped[str] = mapped_column(String(20), default="straight_line")  # straight_line | reducing_balance
    life_months: Mapped[Optional[int]] = mapped_column(Integer)
    rate_percent: Mapped[Optional[Decimal]] = mapped_column(Numeric(7, 3))
    depreciation_start: Mapped[date] = mapped_column(Date)
    opening_depreciation: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))  # before this app
    status: Mapped[str] = mapped_column(String(10), default="active")          # active | disposed
    disposal_date: Mapped[Optional[date]] = mapped_column(Date)
    disposal_proceeds: Mapped[Optional[Decimal]] = mapped_column(MONEY)
    disposal_entry_id: Mapped[Optional[int]] = mapped_column(ForeignKey("journal_entries.id"))
    notes: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class DepreciationRun(Base):
    __tablename__ = "depreciation_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    period_end: Mapped[date] = mapped_column(Date)
    journal_entry_id: Mapped[Optional[int]] = mapped_column(ForeignKey("journal_entries.id"))
    total: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    status: Mapped[str] = mapped_column(String(10), default="posted")   # posted | void
    created_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    lines: Mapped[list["DepreciationLine"]] = relationship(cascade="all, delete-orphan")


class DepreciationLine(Base):
    __tablename__ = "depreciation_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("depreciation_runs.id", ondelete="CASCADE"))
    asset_id: Mapped[int] = mapped_column(ForeignKey("fixed_assets.id"), index=True)
    period_end: Mapped[date] = mapped_column(Date)
    amount: Mapped[Decimal] = mapped_column(MONEY)


class Loan(Base):
    __tablename__ = "loans"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    number: Mapped[str] = mapped_column(String(20), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    lender: Mapped[Optional[str]] = mapped_column(String(200))
    vendor_id: Mapped[Optional[int]] = mapped_column(ForeignKey("vendors.id"))
    liability_account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    interest_account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    principal: Mapped[Decimal] = mapped_column(MONEY)
    annual_rate: Mapped[Decimal] = mapped_column(Numeric(7, 4))
    start_date: Mapped[date] = mapped_column(Date)
    first_payment_date: Mapped[date] = mapped_column(Date)
    term_months: Mapped[int] = mapped_column(Integer)
    payment_amount: Mapped[Decimal] = mapped_column(MONEY)
    opening_balance: Mapped[Optional[Decimal]] = mapped_column(MONEY)   # owed when brought into this app
    received_entry_id: Mapped[Optional[int]] = mapped_column(ForeignKey("journal_entries.id"))
    status: Mapped[str] = mapped_column(String(10), default="active")   # active | paid
    notes: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    payments: Mapped[list["LoanPayment"]] = relationship(order_by="LoanPayment.payment_date")


class LoanPayment(Base):
    __tablename__ = "loan_payments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    loan_id: Mapped[int] = mapped_column(ForeignKey("loans.id"), index=True)
    payment_date: Mapped[date] = mapped_column(Date)
    amount: Mapped[Decimal] = mapped_column(MONEY)
    interest: Mapped[Decimal] = mapped_column(MONEY)
    principal: Mapped[Decimal] = mapped_column(MONEY)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    reference: Mapped[Optional[str]] = mapped_column(String(60))
    journal_entry_id: Mapped[Optional[int]] = mapped_column(ForeignKey("journal_entries.id"))
    status: Mapped[str] = mapped_column(String(10), default="posted")
    created_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
