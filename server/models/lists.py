"""Stage 2 tables: customers and items."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, Numeric, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from server.models.base import Base
from server.models.ledger import Account, TaxCode

ITEM_KINDS = ("service", "product", "assembly")


class Customer(Base):
    __tablename__ = "customers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    contact_name: Mapped[Optional[str]] = mapped_column(String(120))
    email: Mapped[Optional[str]] = mapped_column(String(200))
    phone: Mapped[Optional[str]] = mapped_column(String(50))
    address: Mapped[Optional[str]] = mapped_column(Text)
    trn: Mapped[Optional[str]] = mapped_column(String(20))
    terms_days: Mapped[int] = mapped_column(Integer, default=30)
    tax_code_id: Mapped[Optional[int]] = mapped_column(ForeignKey("tax_codes.id"))
    price_level_id: Mapped[Optional[int]] = mapped_column(ForeignKey("price_levels.id"))
    currency: Mapped[Optional[str]] = mapped_column(ForeignKey("currencies.code"))  # None: home currency
    notes: Mapped[Optional[str]] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    custom: Mapped[dict] = mapped_column(JSONB, default=dict)  # Stage 10 custom fields
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    tax_code: Mapped[Optional[TaxCode]] = relationship()


class Item(Base):
    __tablename__ = "items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(20), default="product")
    unit: Mapped[str] = mapped_column(String(20), default="each")
    price: Mapped[Decimal] = mapped_column(Numeric(14, 4), default=Decimal("0"))
    income_account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    tax_code_id: Mapped[int] = mapped_column(ForeignKey("tax_codes.id"))
    cost: Mapped[Decimal] = mapped_column(Numeric(14, 4), default=Decimal("0"))  # usual purchase price
    expense_account_id: Mapped[Optional[int]] = mapped_column(ForeignKey("accounts.id"))  # when bought; cost of sales if tracked
    # Stage 9: stock tracking (products only)
    track_stock: Mapped[bool] = mapped_column(Boolean, default=False)
    asset_account_id: Mapped[Optional[int]] = mapped_column(ForeignKey("accounts.id"))  # Inventory if blank
    quantity_on_hand: Mapped[Decimal] = mapped_column(Numeric(14, 4), default=Decimal("0"))
    stock_value: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0"))
    average_cost: Mapped[Decimal] = mapped_column(Numeric(14, 4), default=Decimal("0"))
    reorder_point: Mapped[Optional[Decimal]] = mapped_column(Numeric(14, 4))
    reorder_qty: Mapped[Optional[Decimal]] = mapped_column(Numeric(14, 4))
    preferred_vendor_id: Mapped[Optional[int]] = mapped_column(ForeignKey("vendors.id"))
    barcode: Mapped[Optional[str]] = mapped_column(String(60), unique=True)  # Stage 14d
    tracking: Mapped[str] = mapped_column(String(10), default="none")  # none | lot | serial
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    custom: Mapped[dict] = mapped_column(JSONB, default=dict)  # Stage 10 custom fields
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    income_account: Mapped[Account] = relationship(foreign_keys=[income_account_id])
    tax_code: Mapped[TaxCode] = relationship()
