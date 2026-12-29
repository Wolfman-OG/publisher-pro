"""Stage 14b-2: currencies, exchange rates and revaluations."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import JSON, Boolean, Date, DateTime, ForeignKey, Integer, Numeric, String, func
from sqlalchemy.orm import Mapped, mapped_column

from server.models.base import Base
from server.models.ledger import MONEY


class Currency(Base):
    __tablename__ = "currencies"
    code: Mapped[str] = mapped_column(String(3), primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    symbol: Mapped[str] = mapped_column(String(8), default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=False)


class ExchangeRate(Base):
    """How much home currency one unit of the currency was worth on a day."""
    __tablename__ = "exchange_rates"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    currency: Mapped[str] = mapped_column(ForeignKey("currencies.code"))
    rate_date: Mapped[date] = mapped_column(Date)
    rate: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Revaluation(Base):
    """Foreign balances restated at a day's rates (reversed the next day)."""
    __tablename__ = "revaluations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    revalue_date: Mapped[date] = mapped_column(Date)
    rates: Mapped[dict] = mapped_column(JSON, default=dict)
    total: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    journal_entry_id: Mapped[Optional[int]] = mapped_column(ForeignKey("journal_entries.id"))
    reversal_entry_id: Mapped[Optional[int]] = mapped_column(ForeignKey("journal_entries.id"))
    status: Mapped[str] = mapped_column(String(10), default="posted")
    created_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
