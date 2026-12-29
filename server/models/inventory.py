"""Stage 9 tables: stock movements and inventory adjustments.

Each tracked item keeps its quantity on hand and the total value of that stock
(on the items table). Every change is a StockMove: positive quantity in,
negative out, with the value it added to or took from stock. The sum of all
posted moves' values equals the Inventory account in the ledger.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import Date, DateTime, ForeignKey, Integer, Numeric, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from server.models.base import Base
from server.models.ledger import MONEY, Account
from server.models.lists import Item


class StockMove(Base):
    __tablename__ = "stock_moves"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), index=True)
    warehouse_id: Mapped[Optional[int]] = mapped_column(ForeignKey("warehouses.id"))
    move_date: Mapped[date] = mapped_column(Date)
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 4))   # + in, - out
    value: Mapped[Decimal] = mapped_column(MONEY)               # + added to stock value, - taken out
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(14, 4))
    qty_after: Mapped[Decimal] = mapped_column(Numeric(14, 4))
    value_after: Mapped[Decimal] = mapped_column(MONEY)
    source_type: Mapped[str] = mapped_column(String(20))        # invoice, sales_receipt, credit_note, bill, expense, adjustment
    source_id: Mapped[int] = mapped_column(Integer)
    source_line_id: Mapped[Optional[int]] = mapped_column(Integer)
    journal_entry_id: Mapped[Optional[int]] = mapped_column(ForeignKey("journal_entries.id"))
    status: Mapped[str] = mapped_column(String(10), default="posted")  # posted | void
    memo: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    item: Mapped[Item] = relationship()


class InventoryAdjustment(Base):
    """A stock count or correction (damage, theft, opening stock, a cost change)."""
    __tablename__ = "inventory_adjustments"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    number: Mapped[str] = mapped_column(String(20), unique=True)
    adjustment_date: Mapped[date] = mapped_column(Date)
    warehouse_id: Mapped[Optional[int]] = mapped_column(ForeignKey("warehouses.id"))  # None: the default
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))  # the other side of the entry
    reason: Mapped[Optional[str]] = mapped_column(String(60))
    memo: Mapped[Optional[str]] = mapped_column(Text)
    total_value: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    status: Mapped[str] = mapped_column(String(10), default="posted")
    journal_entry_id: Mapped[Optional[int]] = mapped_column(ForeignKey("journal_entries.id"))
    created_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    account: Mapped[Account] = relationship()
    lines: Mapped[list["InventoryAdjustmentLine"]] = relationship(
        back_populates="adjustment", order_by="InventoryAdjustmentLine.line_no", cascade="all, delete-orphan")


class InventoryAdjustmentLine(Base):
    __tablename__ = "inventory_adjustment_lines"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    adjustment_id: Mapped[int] = mapped_column(ForeignKey("inventory_adjustments.id", ondelete="CASCADE"))
    line_no: Mapped[int] = mapped_column(Integer)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"))
    qty_before: Mapped[Decimal] = mapped_column(Numeric(14, 4))
    qty_change: Mapped[Decimal] = mapped_column(Numeric(14, 4))
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(14, 4))
    value: Mapped[Decimal] = mapped_column(MONEY)
    adjustment: Mapped[InventoryAdjustment] = relationship(back_populates="lines")
    item: Mapped[Item] = relationship()
