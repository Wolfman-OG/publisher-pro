"""Stage 14d tables: warehouses, units of measure, FIFO cost layers, lots and
serial numbers, assemblies and builds, and transfers between warehouses."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, Numeric, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from server.models.base import Base
from server.models.ledger import MONEY
from server.models.lists import Item

QTY = Numeric(14, 4)


class Warehouse(Base):
    __tablename__ = "warehouses"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    code: Mapped[Optional[str]] = mapped_column(String(20))
    address: Mapped[Optional[str]] = mapped_column(Text)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ItemUnit(Base):
    """Another unit an item is bought or sold in: a box of 12, a case of 24."""
    __tablename__ = "item_units"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(30))
    factor: Mapped[Decimal] = mapped_column(QTY)
    barcode: Mapped[Optional[str]] = mapped_column(String(60), unique=True)
    price: Mapped[Optional[Decimal]] = mapped_column(Numeric(14, 4))
    cost: Mapped[Optional[Decimal]] = mapped_column(Numeric(14, 4))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class CostLayer(Base):
    """FIFO: a quantity that came in together, at one cost, still partly on hand."""
    __tablename__ = "cost_layers"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"))
    move_id: Mapped[Optional[int]] = mapped_column(ForeignKey("stock_moves.id"))
    layer_date: Mapped[date] = mapped_column(Date)
    qty_in: Mapped[Decimal] = mapped_column(QTY)
    qty_remaining: Mapped[Decimal] = mapped_column(QTY)
    unit_cost: Mapped[Decimal] = mapped_column(QTY)
    value_remaining: Mapped[Decimal] = mapped_column(MONEY)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CostLayerUse(Base):
    __tablename__ = "cost_layer_uses"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    move_id: Mapped[int] = mapped_column(ForeignKey("stock_moves.id"))
    layer_id: Mapped[int] = mapped_column(ForeignKey("cost_layers.id", ondelete="CASCADE"))
    quantity: Mapped[Decimal] = mapped_column(QTY)
    value: Mapped[Decimal] = mapped_column(MONEY)


class StockLot(Base):
    """A lot (batch) or, for serial-numbered items, one serial number."""
    __tablename__ = "stock_lots"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"))
    lot_number: Mapped[str] = mapped_column(String(60))
    expiry_date: Mapped[Optional[date]] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class StockMoveLot(Base):
    __tablename__ = "stock_move_lots"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    move_id: Mapped[int] = mapped_column(ForeignKey("stock_moves.id", ondelete="CASCADE"))
    lot_id: Mapped[int] = mapped_column(ForeignKey("stock_lots.id"))
    quantity: Mapped[Decimal] = mapped_column(QTY)
    lot: Mapped[StockLot] = relationship()


class ItemComponent(Base):
    __tablename__ = "item_components"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    assembly_id: Mapped[int] = mapped_column(ForeignKey("items.id", ondelete="CASCADE"))
    component_id: Mapped[int] = mapped_column(ForeignKey("items.id"))
    quantity: Mapped[Decimal] = mapped_column(QTY)
    component: Mapped[Item] = relationship(foreign_keys=[component_id])


class AssemblyBuild(Base):
    __tablename__ = "assembly_builds"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    number: Mapped[str] = mapped_column(String(20), unique=True)
    build_date: Mapped[date] = mapped_column(Date)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"))
    quantity: Mapped[Decimal] = mapped_column(QTY)
    warehouse_id: Mapped[int] = mapped_column(ForeignKey("warehouses.id"))
    total_cost: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    memo: Mapped[Optional[str]] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(10), default="posted")
    journal_entry_id: Mapped[Optional[int]] = mapped_column(ForeignKey("journal_entries.id"))
    created_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    item: Mapped[Item] = relationship()


class StockTransfer(Base):
    __tablename__ = "stock_transfers"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    number: Mapped[str] = mapped_column(String(20), unique=True)
    transfer_date: Mapped[date] = mapped_column(Date)
    from_warehouse_id: Mapped[int] = mapped_column(ForeignKey("warehouses.id"))
    to_warehouse_id: Mapped[int] = mapped_column(ForeignKey("warehouses.id"))
    memo: Mapped[Optional[str]] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(10), default="posted")
    created_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    lines: Mapped[list["StockTransferLine"]] = relationship(back_populates="transfer", order_by="StockTransferLine.line_no",
                                                            cascade="all, delete-orphan")


class StockTransferLine(Base):
    __tablename__ = "stock_transfer_lines"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    transfer_id: Mapped[int] = mapped_column(ForeignKey("stock_transfers.id", ondelete="CASCADE"))
    line_no: Mapped[int] = mapped_column(Integer)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"))
    quantity: Mapped[Decimal] = mapped_column(QTY)
    lots: Mapped[Optional[str]] = mapped_column(Text)
    transfer: Mapped[StockTransfer] = relationship(back_populates="lines")
    item: Mapped[Item] = relationship()
