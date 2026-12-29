"""Stage 3 tables: estimates (quotes to customers). Estimates never post to the ledger."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import Date, DateTime, ForeignKey, Integer, Numeric, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from server.models.base import Base
from server.models.ledger import MONEY, TaxCode
from server.models.lists import Customer, Item

ESTIMATE_STATUSES = ("draft", "sent", "accepted", "declined", "converted")


class Estimate(Base):
    __tablename__ = "estimates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    number: Mapped[str] = mapped_column(String(20), unique=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"))
    estimate_date: Mapped[date] = mapped_column(Date)
    expiry_date: Mapped[Optional[date]] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(12), default="draft")
    job_id: Mapped[Optional[int]] = mapped_column(ForeignKey("jobs.id"))
    reference: Mapped[Optional[str]] = mapped_column(String(60))
    memo: Mapped[Optional[str]] = mapped_column(Text)
    subtotal: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    tax_total: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    total: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    source_filename: Mapped[Optional[str]] = mapped_column(String(255))
    created_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    customer: Mapped[Customer] = relationship()
    lines: Mapped[list["EstimateLine"]] = relationship(
        back_populates="estimate", order_by="EstimateLine.line_no", cascade="all, delete-orphan"
    )


class EstimateLine(Base):
    __tablename__ = "estimate_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    estimate_id: Mapped[int] = mapped_column(ForeignKey("estimates.id", ondelete="CASCADE"))
    line_no: Mapped[int] = mapped_column(Integer)
    item_id: Mapped[Optional[int]] = mapped_column(ForeignKey("items.id"))
    description: Mapped[str] = mapped_column(Text)
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 4))
    unit_price: Mapped[Decimal] = mapped_column(Numeric(14, 4))
    tax_code_id: Mapped[int] = mapped_column(ForeignKey("tax_codes.id"))
    tax_rate: Mapped[Decimal] = mapped_column(Numeric(7, 4), default=Decimal("0"))
    amount: Mapped[Decimal] = mapped_column(MONEY)
    tax_amount: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    quantity_invoiced: Mapped[Decimal] = mapped_column(Numeric(14, 4), default=Decimal("0"))
    unit_id: Mapped[Optional[int]] = mapped_column(ForeignKey("item_units.id"))  # sold or bought in another unit
    unit_factor: Mapped[Decimal] = mapped_column(Numeric(14, 4), default=Decimal("1"))  # base units per unit

    estimate: Mapped[Estimate] = relationship(back_populates="lines")
    item: Mapped[Optional[Item]] = relationship()
    tax_code: Mapped[TaxCode] = relationship()
