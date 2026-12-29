"""Stage 7 tables: jobs, sales orders, sales receipts, credit notes, refunds,
price levels and recurring invoices."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, Numeric, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from server.models.base import Base
from server.models.ledger import MONEY
from server.models.lists import Customer, Item


class Job(Base):
    __tablename__ = "jobs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"))
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[Optional[str]] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(10), default="active")  # active | closed
    estimated_income: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0"))
    estimated_cost: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0"))
    start_date: Mapped[Optional[date]] = mapped_column(Date)
    end_date: Mapped[Optional[date]] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    customer: Mapped[Customer] = relationship()


class _DocLine:
    """Columns shared by every document line."""
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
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


class SalesOrder(Base):
    __tablename__ = "sales_orders"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    number: Mapped[str] = mapped_column(String(20), unique=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"))
    job_id: Mapped[Optional[int]] = mapped_column(ForeignKey("jobs.id"))
    estimate_id: Mapped[Optional[int]] = mapped_column(ForeignKey("estimates.id"))
    order_date: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(12), default="open")  # open | partial | closed | cancelled
    reference: Mapped[Optional[str]] = mapped_column(String(60))
    memo: Mapped[Optional[str]] = mapped_column(Text)
    subtotal: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    tax_total: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    total: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    created_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    customer: Mapped[Customer] = relationship()
    lines: Mapped[list["SalesOrderLine"]] = relationship(back_populates="order", order_by="SalesOrderLine.line_no",
                                                         cascade="all, delete-orphan")


class SalesOrderLine(_DocLine, Base):
    __tablename__ = "sales_order_lines"
    order_id: Mapped[int] = mapped_column(ForeignKey("sales_orders.id", ondelete="CASCADE"))
    quantity_invoiced: Mapped[Decimal] = mapped_column(Numeric(14, 4), default=Decimal("0"))
    order: Mapped[SalesOrder] = relationship(back_populates="lines")
    item: Mapped[Optional[Item]] = relationship()


class SalesReceipt(Base):
    """A cash sale: invoice and payment in one."""
    __tablename__ = "sales_receipts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    number: Mapped[str] = mapped_column(String(20), unique=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"))
    job_id: Mapped[Optional[int]] = mapped_column(ForeignKey("jobs.id"))
    receipt_date: Mapped[date] = mapped_column(Date)
    warehouse_id: Mapped[Optional[int]] = mapped_column(ForeignKey("warehouses.id"))  # None: the default
    method: Mapped[str] = mapped_column(String(20))
    reference: Mapped[Optional[str]] = mapped_column(String(60))
    memo: Mapped[Optional[str]] = mapped_column(Text)
    deposit_account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    subtotal: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    tax_total: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    total: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    status: Mapped[str] = mapped_column(String(10), default="posted")
    journal_entry_id: Mapped[Optional[int]] = mapped_column(ForeignKey("journal_entries.id"))
    created_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    customer: Mapped[Customer] = relationship()
    lines: Mapped[list["SalesReceiptLine"]] = relationship(back_populates="receipt",
                                                           order_by="SalesReceiptLine.line_no",
                                                           cascade="all, delete-orphan")


class SalesReceiptLine(_DocLine, Base):
    __tablename__ = "sales_receipt_lines"
    receipt_id: Mapped[int] = mapped_column(ForeignKey("sales_receipts.id", ondelete="CASCADE"))
    income_account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    receipt: Mapped[SalesReceipt] = relationship(back_populates="lines")
    item: Mapped[Optional[Item]] = relationship()


class CreditNote(Base):
    """Reduces what a customer owes (returns, discounts, corrections)."""
    __tablename__ = "credit_notes"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    number: Mapped[str] = mapped_column(String(20), unique=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"))
    invoice_id: Mapped[Optional[int]] = mapped_column(ForeignKey("invoices.id"))
    credit_date: Mapped[date] = mapped_column(Date)
    warehouse_id: Mapped[Optional[int]] = mapped_column(ForeignKey("warehouses.id"))  # None: the default
    memo: Mapped[Optional[str]] = mapped_column(Text)
    subtotal: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    tax_total: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    total: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    status: Mapped[str] = mapped_column(String(10), default="posted")  # posted | void
    journal_entry_id: Mapped[Optional[int]] = mapped_column(ForeignKey("journal_entries.id"))
    created_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    customer: Mapped[Customer] = relationship()
    invoice: Mapped[Optional["Invoice"]] = relationship("Invoice")
    lines: Mapped[list["CreditNoteLine"]] = relationship(back_populates="credit_note",
                                                         order_by="CreditNoteLine.line_no",
                                                         cascade="all, delete-orphan")


class CreditNoteLine(_DocLine, Base):
    __tablename__ = "credit_note_lines"
    credit_note_id: Mapped[int] = mapped_column(ForeignKey("credit_notes.id", ondelete="CASCADE"))
    income_account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    credit_note: Mapped[CreditNote] = relationship(back_populates="lines")
    item: Mapped[Optional[Item]] = relationship()


class CreditApplication(Base):
    """Part of a credit note used to pay an invoice."""
    __tablename__ = "credit_applications"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    credit_note_id: Mapped[int] = mapped_column(ForeignKey("credit_notes.id"))
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id"))
    amount: Mapped[Decimal] = mapped_column(MONEY)
    applied_date: Mapped[date] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Refund(Base):
    """Money paid back to a customer from an unused payment or credit note."""
    __tablename__ = "refunds"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    number: Mapped[str] = mapped_column(String(20), unique=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"))
    refund_date: Mapped[date] = mapped_column(Date)
    amount: Mapped[Decimal] = mapped_column(MONEY)
    method: Mapped[str] = mapped_column(String(20))
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    source_type: Mapped[str] = mapped_column(String(12))  # payment | credit_note
    source_id: Mapped[int] = mapped_column(Integer)
    reference: Mapped[Optional[str]] = mapped_column(String(60))
    status: Mapped[str] = mapped_column(String(10), default="posted")
    journal_entry_id: Mapped[Optional[int]] = mapped_column(ForeignKey("journal_entries.id"))
    created_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    customer: Mapped[Customer] = relationship()


class PriceLevel(Base):
    __tablename__ = "price_levels"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(60), unique=True)
    percent: Mapped[Decimal] = mapped_column(Numeric(6, 2), default=Decimal("0"))  # -10 = 10% off
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    prices: Mapped[list["PriceLevelItem"]] = relationship(cascade="all, delete-orphan")


class PriceLevelItem(Base):
    __tablename__ = "price_level_items"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    price_level_id: Mapped[int] = mapped_column(ForeignKey("price_levels.id", ondelete="CASCADE"))
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"))
    price: Mapped[Decimal] = mapped_column(Numeric(14, 4))


class RecurringInvoice(Base):
    __tablename__ = "recurring_invoices"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"))
    job_id: Mapped[Optional[int]] = mapped_column(ForeignKey("jobs.id"))
    frequency: Mapped[str] = mapped_column(String(12))  # weekly | monthly | quarterly | yearly
    next_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[Optional[date]] = mapped_column(Date)
    lines: Mapped[list] = mapped_column(JSONB)
    memo: Mapped[Optional[str]] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_invoice_id: Mapped[Optional[int]] = mapped_column(ForeignKey("invoices.id"))
    created_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    customer: Mapped[Customer] = relationship()

