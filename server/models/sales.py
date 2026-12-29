"""Stage 4 tables: invoices, payments and how payments are applied."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Integer, Numeric, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from server.models.base import Base
from server.models.ledger import MONEY, Account, JournalEntry, TaxCode
from server.models.lists import Customer, Item

PAYMENT_METHODS = ("cash", "cheque", "bank_transfer", "card", "other")


class Invoice(Base):
    __tablename__ = "invoices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    number: Mapped[str] = mapped_column(String(20), unique=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"))
    invoice_date: Mapped[date] = mapped_column(Date)
    due_date: Mapped[date] = mapped_column(Date)
    warehouse_id: Mapped[Optional[int]] = mapped_column(ForeignKey("warehouses.id"))  # None: the default
    status: Mapped[str] = mapped_column(String(10), default="open")  # open | paid | void
    estimate_id: Mapped[Optional[int]] = mapped_column(ForeignKey("estimates.id"))
    sales_order_id: Mapped[Optional[int]] = mapped_column(ForeignKey("sales_orders.id"))
    job_id: Mapped[Optional[int]] = mapped_column(ForeignKey("jobs.id"))
    reference: Mapped[Optional[str]] = mapped_column(String(60))
    memo: Mapped[Optional[str]] = mapped_column(Text)
    subtotal: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    tax_total: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    total: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    amount_paid: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    currency: Mapped[Optional[str]] = mapped_column(ForeignKey("currencies.code"))  # None: home currency
    exchange_rate: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("1"))  # home per 1 unit
    home_total: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    home_paid: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    journal_entry_id: Mapped[Optional[int]] = mapped_column(ForeignKey("journal_entries.id"))
    created_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    voided_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))

    customer: Mapped[Customer] = relationship()
    journal_entry: Mapped[Optional[JournalEntry]] = relationship()
    lines: Mapped[list["InvoiceLine"]] = relationship(
        back_populates="invoice", order_by="InvoiceLine.line_no", cascade="all, delete-orphan"
    )

    @property
    def balance(self) -> Decimal:
        return (self.total or Decimal("0")) - (self.amount_paid or Decimal("0"))

    @property
    def home_balance(self) -> Decimal:
        """What's still owed, in the home currency at the invoice's rate."""
        if self.status != "open":
            return Decimal("0.00")
        if not self.currency:
            return self.balance
        return (self.home_total or Decimal("0")) - (self.home_paid or Decimal("0"))


class InvoiceLine(Base):
    __tablename__ = "invoice_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id", ondelete="CASCADE"))
    line_no: Mapped[int] = mapped_column(Integer)
    item_id: Mapped[Optional[int]] = mapped_column(ForeignKey("items.id"))
    description: Mapped[str] = mapped_column(Text)
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 4))
    unit_price: Mapped[Decimal] = mapped_column(Numeric(14, 4))
    tax_code_id: Mapped[int] = mapped_column(ForeignKey("tax_codes.id"))
    tax_rate: Mapped[Decimal] = mapped_column(Numeric(7, 4), default=Decimal("0"))
    amount: Mapped[Decimal] = mapped_column(MONEY)
    tax_amount: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    unit_id: Mapped[Optional[int]] = mapped_column(ForeignKey("item_units.id"))  # sold or bought in another unit
    unit_factor: Mapped[Decimal] = mapped_column(Numeric(14, 4), default=Decimal("1"))  # base units per unit
    income_account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    # Where the line came from, so voiding the invoice can give the quantity back.
    estimate_line_id: Mapped[Optional[int]] = mapped_column(ForeignKey("estimate_lines.id"))
    sales_order_line_id: Mapped[Optional[int]] = mapped_column(ForeignKey("sales_order_lines.id"))

    invoice: Mapped[Invoice] = relationship(back_populates="lines")
    item: Mapped[Optional[Item]] = relationship()
    tax_code: Mapped[TaxCode] = relationship()
    income_account: Mapped[Account] = relationship()


class Payment(Base):
    __tablename__ = "payments"
    __table_args__ = (CheckConstraint("amount > 0", name="positive"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    number: Mapped[str] = mapped_column(String(20), unique=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"))
    payment_date: Mapped[date] = mapped_column(Date)
    amount: Mapped[Decimal] = mapped_column(MONEY)
    method: Mapped[str] = mapped_column(String(20))
    reference: Mapped[Optional[str]] = mapped_column(String(60))
    memo: Mapped[Optional[str]] = mapped_column(Text)
    deposit_account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    currency: Mapped[Optional[str]] = mapped_column(ForeignKey("currencies.code"))  # None: home currency
    exchange_rate: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("1"))  # home per 1 unit
    status: Mapped[str] = mapped_column(String(10), default="posted")  # posted | void
    journal_entry_id: Mapped[Optional[int]] = mapped_column(ForeignKey("journal_entries.id"))
    created_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    customer: Mapped[Customer] = relationship()
    deposit_account: Mapped[Account] = relationship()
    allocations: Mapped[list["PaymentAllocation"]] = relationship(
        back_populates="payment", cascade="all, delete-orphan"
    )


class PaymentAllocation(Base):
    __tablename__ = "payment_allocations"
    __table_args__ = (CheckConstraint("amount > 0", name="positive"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    payment_id: Mapped[int] = mapped_column(ForeignKey("payments.id", ondelete="CASCADE"))
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id"))
    amount: Mapped[Decimal] = mapped_column(MONEY)
    home_amount: Mapped[Optional[Decimal]] = mapped_column(MONEY)  # the home-currency value it cleared

    payment: Mapped[Payment] = relationship(back_populates="allocations")
    invoice: Mapped[Invoice] = relationship()
