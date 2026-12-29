"""Stage 8 tables (payables): vendors, purchase orders, bills, bill payments
and expenses (money paid out directly, including hand-written cheques)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, Numeric, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from server.models.base import Base
from server.models.ledger import MONEY, Account
from server.models.lists import Item


class VendorType(Base):
    """A supplier type or category (Materials, Subcontractor, ...), for listing and reports."""
    __tablename__ = "vendor_types"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class Vendor(Base):
    """A supplier (QuickBooks calls them vendors)."""
    __tablename__ = "vendors"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    contact_name: Mapped[Optional[str]] = mapped_column(String(120))
    email: Mapped[Optional[str]] = mapped_column(String(200))
    phone: Mapped[Optional[str]] = mapped_column(String(60))
    address: Mapped[Optional[str]] = mapped_column(Text)
    trn: Mapped[Optional[str]] = mapped_column(String(20))
    terms_days: Mapped[int] = mapped_column(Integer, default=30)
    default_account_id: Mapped[Optional[int]] = mapped_column(ForeignKey("accounts.id"))
    tax_code_id: Mapped[Optional[int]] = mapped_column(ForeignKey("tax_codes.id"))
    print_name: Mapped[Optional[str]] = mapped_column(String(200))  # name on cheques, if different
    currency: Mapped[Optional[str]] = mapped_column(ForeignKey("currencies.code"))  # None: home currency
    notes: Mapped[Optional[str]] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    custom: Mapped[dict] = mapped_column(JSONB, default=dict)  # Stage 10 custom fields
    vendor_type_id: Mapped[Optional[int]] = mapped_column(ForeignKey("vendor_types.id"))
    customer_id: Mapped[Optional[int]] = mapped_column(ForeignKey("customers.id"), unique=True)  # to invoice them
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    default_account: Mapped[Optional[Account]] = relationship()
    vendor_type: Mapped[Optional[VendorType]] = relationship()


class _PurchaseLine:
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    line_no: Mapped[int] = mapped_column(Integer)
    item_id: Mapped[Optional[int]] = mapped_column(ForeignKey("items.id"))
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    job_id: Mapped[Optional[int]] = mapped_column(ForeignKey("jobs.id"))
    description: Mapped[str] = mapped_column(Text)
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 4))
    unit_price: Mapped[Decimal] = mapped_column(Numeric(14, 4))
    tax_code_id: Mapped[int] = mapped_column(ForeignKey("tax_codes.id"))
    tax_rate: Mapped[Decimal] = mapped_column(Numeric(7, 4), default=Decimal("0"))
    amount: Mapped[Decimal] = mapped_column(MONEY)
    tax_amount: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    unit_id: Mapped[Optional[int]] = mapped_column(ForeignKey("item_units.id"))  # sold or bought in another unit
    unit_factor: Mapped[Decimal] = mapped_column(Numeric(14, 4), default=Decimal("1"))  # base units per unit


class _PurchaseDoc:
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    number: Mapped[str] = mapped_column(String(20), unique=True)
    memo: Mapped[Optional[str]] = mapped_column(Text)
    subtotal: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    tax_total: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    total: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    created_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PurchaseOrder(_PurchaseDoc, Base):
    __tablename__ = "purchase_orders"
    vendor_id: Mapped[int] = mapped_column(ForeignKey("vendors.id"))
    order_date: Mapped[date] = mapped_column(Date)
    expected_date: Mapped[Optional[date]] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(12), default="open")  # open | partial | closed | cancelled
    reference: Mapped[Optional[str]] = mapped_column(String(60))
    ship_to: Mapped[Optional[str]] = mapped_column(Text)
    vendor: Mapped[Vendor] = relationship()
    lines: Mapped[list["PurchaseOrderLine"]] = relationship(back_populates="order",
                                                            order_by="PurchaseOrderLine.line_no",
                                                            cascade="all, delete-orphan")


class PurchaseOrderLine(_PurchaseLine, Base):
    __tablename__ = "purchase_order_lines"
    purchase_order_id: Mapped[int] = mapped_column(ForeignKey("purchase_orders.id", ondelete="CASCADE"))
    quantity_billed: Mapped[Decimal] = mapped_column(Numeric(14, 4), default=Decimal("0"))
    order: Mapped[PurchaseOrder] = relationship(back_populates="lines")
    item: Mapped[Optional[Item]] = relationship()
    account: Mapped[Account] = relationship()


class Bill(_PurchaseDoc, Base):
    """A supplier's invoice to us: what we owe (accounts payable)."""
    __tablename__ = "bills"
    vendor_id: Mapped[int] = mapped_column(ForeignKey("vendors.id"))
    vendor_ref: Mapped[Optional[str]] = mapped_column(String(60))  # the supplier's invoice number
    warehouse_id: Mapped[Optional[int]] = mapped_column(ForeignKey("warehouses.id"))  # None: the default
    bill_date: Mapped[date] = mapped_column(Date)
    due_date: Mapped[date] = mapped_column(Date)
    purchase_order_id: Mapped[Optional[int]] = mapped_column(ForeignKey("purchase_orders.id"))
    amount_paid: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    status: Mapped[str] = mapped_column(String(10), default="open")  # open | paid | void
    currency: Mapped[Optional[str]] = mapped_column(ForeignKey("currencies.code"))  # None: home currency
    exchange_rate: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("1"))  # home per 1 unit
    home_total: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    home_paid: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    journal_entry_id: Mapped[Optional[int]] = mapped_column(ForeignKey("journal_entries.id"))
    vendor: Mapped[Vendor] = relationship()
    lines: Mapped[list["BillLine"]] = relationship(back_populates="bill", order_by="BillLine.line_no",
                                                   cascade="all, delete-orphan")

    @property
    def balance(self) -> Decimal:
        return Decimal("0") if self.status == "void" else self.total - self.amount_paid

    @property
    def home_balance(self) -> Decimal:
        if self.status != "open":
            return Decimal("0.00")
        if not self.currency:
            return self.balance
        return (self.home_total or Decimal("0")) - (self.home_paid or Decimal("0"))


class BillLine(_PurchaseLine, Base):
    __tablename__ = "bill_lines"
    bill_id: Mapped[int] = mapped_column(ForeignKey("bills.id", ondelete="CASCADE"))
    purchase_order_line_id: Mapped[Optional[int]] = mapped_column(ForeignKey("purchase_order_lines.id"))
    bill: Mapped[Bill] = relationship(back_populates="lines")
    item: Mapped[Optional[Item]] = relationship()
    account: Mapped[Account] = relationship()


class BillPayment(Base):
    """Paying one or more bills, by cheque, transfer, cash or card."""
    __tablename__ = "bill_payments"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    number: Mapped[str] = mapped_column(String(20), unique=True)
    vendor_id: Mapped[int] = mapped_column(ForeignKey("vendors.id"))
    payment_date: Mapped[date] = mapped_column(Date)
    amount: Mapped[Decimal] = mapped_column(MONEY)
    method: Mapped[str] = mapped_column(String(20))
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))  # paid from
    cheque_number: Mapped[Optional[str]] = mapped_column(String(20))
    currency: Mapped[Optional[str]] = mapped_column(ForeignKey("currencies.code"))  # None: home currency
    exchange_rate: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("1"))  # home per 1 unit
    reference: Mapped[Optional[str]] = mapped_column(String(60))
    memo: Mapped[Optional[str]] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(10), default="posted")  # posted | void
    journal_entry_id: Mapped[Optional[int]] = mapped_column(ForeignKey("journal_entries.id"))
    created_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    vendor: Mapped[Vendor] = relationship()
    account: Mapped[Account] = relationship()
    allocations: Mapped[list["BillPaymentAllocation"]] = relationship(back_populates="payment",
                                                                      cascade="all, delete-orphan")


class BillPaymentAllocation(Base):
    __tablename__ = "bill_payment_allocations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    payment_id: Mapped[int] = mapped_column(ForeignKey("bill_payments.id", ondelete="CASCADE"))
    bill_id: Mapped[int] = mapped_column(ForeignKey("bills.id"))
    amount: Mapped[Decimal] = mapped_column(MONEY)
    home_amount: Mapped[Optional[Decimal]] = mapped_column(MONEY)
    payment: Mapped[BillPayment] = relationship(back_populates="allocations")
    bill: Mapped[Bill] = relationship()


class Expense(_PurchaseDoc, Base):
    """Money paid out directly, with no bill first: a cheque written on the spot,
    a card purchase, petty cash."""
    __tablename__ = "expenses"
    vendor_id: Mapped[Optional[int]] = mapped_column(ForeignKey("vendors.id"))
    payee_name: Mapped[Optional[str]] = mapped_column(String(200))  # when not a saved vendor
    expense_date: Mapped[date] = mapped_column(Date)
    warehouse_id: Mapped[Optional[int]] = mapped_column(ForeignKey("warehouses.id"))  # None: the default
    method: Mapped[str] = mapped_column(String(20))
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))  # paid from
    cheque_number: Mapped[Optional[str]] = mapped_column(String(20))
    currency: Mapped[Optional[str]] = mapped_column(ForeignKey("currencies.code"))  # None: home currency
    exchange_rate: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=Decimal("1"))  # home per 1 unit
    reference: Mapped[Optional[str]] = mapped_column(String(60))
    status: Mapped[str] = mapped_column(String(10), default="posted")
    journal_entry_id: Mapped[Optional[int]] = mapped_column(ForeignKey("journal_entries.id"))
    vendor: Mapped[Optional[Vendor]] = relationship()
    account: Mapped[Account] = relationship()
    lines: Mapped[list["ExpenseLine"]] = relationship(back_populates="expense", order_by="ExpenseLine.line_no",
                                                      cascade="all, delete-orphan")

    @property
    def payee(self) -> str:
        if self.vendor is not None:
            return self.vendor.print_name or self.vendor.name
        return self.payee_name or ""


class ExpenseLine(_PurchaseLine, Base):
    __tablename__ = "expense_lines"
    expense_id: Mapped[int] = mapped_column(ForeignKey("expenses.id", ondelete="CASCADE"))
    expense: Mapped[Expense] = relationship(back_populates="lines")
    item: Mapped[Optional[Item]] = relationship()
    account: Mapped[Account] = relationship()


class Offset(Base):
    """What a supplier owes us (invoices) set against what we owe them (bills)."""
    __tablename__ = "offsets"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    number: Mapped[str] = mapped_column(String(20), unique=True)
    vendor_id: Mapped[int] = mapped_column(ForeignKey("vendors.id"))
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"))
    offset_date: Mapped[date] = mapped_column(Date)
    amount: Mapped[Decimal] = mapped_column(MONEY)
    memo: Mapped[Optional[str]] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(10), default="posted")
    journal_entry_id: Mapped[Optional[int]] = mapped_column(ForeignKey("journal_entries.id"))
    created_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    vendor: Mapped[Vendor] = relationship()
    lines: Mapped[list["OffsetLine"]] = relationship(back_populates="offset", cascade="all, delete-orphan")


class OffsetLine(Base):
    __tablename__ = "offset_lines"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    offset_id: Mapped[int] = mapped_column(ForeignKey("offsets.id", ondelete="CASCADE"))
    invoice_id: Mapped[Optional[int]] = mapped_column(ForeignKey("invoices.id"))
    bill_id: Mapped[Optional[int]] = mapped_column(ForeignKey("bills.id"))
    amount: Mapped[Decimal] = mapped_column(MONEY)
    offset: Mapped[Offset] = relationship(back_populates="lines")
