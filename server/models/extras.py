"""Stage 14c tables: intercompany entries and vehicle mileage."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, Numeric, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from server.models.base import Base
from server.models.ledger import MONEY


class IntercompanyEntry(Base):
    """One company's side of a transaction with another company in this install."""
    __tablename__ = "intercompany_entries"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    number: Mapped[str] = mapped_column(String(20), unique=True)
    link_id: Mapped[str] = mapped_column(String(36))
    counterpart_id: Mapped[str] = mapped_column(String(80))
    counterpart_name: Mapped[str] = mapped_column(String(200))
    counterpart_number: Mapped[Optional[str]] = mapped_column(String(20))
    kind: Mapped[str] = mapped_column(String(20))
    entry_date: Mapped[date] = mapped_column(Date)
    amount: Mapped[Decimal] = mapped_column(MONEY)  # + they owe us more, - we owe them more
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    memo: Mapped[Optional[str]] = mapped_column(Text)
    started_here: Mapped[bool] = mapped_column(Boolean, default=True)
    status: Mapped[str] = mapped_column(String(10), default="posted")
    journal_entry_id: Mapped[Optional[int]] = mapped_column(ForeignKey("journal_entries.id"))
    created_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Vehicle(Base):
    __tablename__ = "vehicles"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    plate: Mapped[Optional[str]] = mapped_column(String(20))
    notes: Mapped[Optional[str]] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class MileageRate(Base):
    __tablename__ = "mileage_rates"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    effective_from: Mapped[date] = mapped_column(Date, unique=True)
    cost_rate: Mapped[Decimal] = mapped_column(Numeric(10, 4))
    billing_rate: Mapped[Decimal] = mapped_column(Numeric(10, 4))


class MileageTrip(Base):
    __tablename__ = "mileage_trips"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    trip_date: Mapped[date] = mapped_column(Date)
    vehicle_id: Mapped[int] = mapped_column(ForeignKey("vehicles.id"))
    driver: Mapped[Optional[str]] = mapped_column(String(120))
    start_odometer: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 1))
    end_odometer: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 1))
    distance: Mapped[Decimal] = mapped_column(Numeric(10, 1))
    purpose: Mapped[str] = mapped_column(String(300))
    customer_id: Mapped[Optional[int]] = mapped_column(ForeignKey("customers.id"))
    job_id: Mapped[Optional[int]] = mapped_column(ForeignKey("jobs.id"))
    billable: Mapped[bool] = mapped_column(Boolean, default=False)
    invoice_id: Mapped[Optional[int]] = mapped_column(ForeignKey("invoices.id"))
    notes: Mapped[Optional[str]] = mapped_column(Text)
    created_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    vehicle: Mapped[Vehicle] = relationship()
