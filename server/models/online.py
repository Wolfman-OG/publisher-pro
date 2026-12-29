"""Stage 15a tables: the email log, bank feeds, and tax filing records."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, Numeric, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from server.models.base import Base


class EmailLog(Base):
    __tablename__ = "email_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    to_address: Mapped[str] = mapped_column(Text)
    cc: Mapped[Optional[str]] = mapped_column(Text)
    subject: Mapped[str] = mapped_column(String(300))
    doc_type: Mapped[Optional[str]] = mapped_column(String(30))
    doc_id: Mapped[Optional[int]] = mapped_column(Integer)
    doc_number: Mapped[Optional[str]] = mapped_column(String(40))
    attachment: Mapped[Optional[str]] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(10))
    error: Mapped[Optional[str]] = mapped_column(Text)
    username: Mapped[Optional[str]] = mapped_column(String(32))


class BankFeed(Base):
    """A folder on one computer where a bank account's statement downloads are saved."""
    __tablename__ = "bank_feeds"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    name: Mapped[str] = mapped_column(String(120))
    computer: Mapped[str] = mapped_column(String(120))
    folder: Mapped[str] = mapped_column(Text)
    pattern: Mapped[str] = mapped_column(String(200), default="*.csv;*.ofx;*.qfx")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    last_checked: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    last_result: Mapped[Optional[str]] = mapped_column(Text)
    created_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class BankFeedFile(Base):
    __tablename__ = "bank_feed_files"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    feed_id: Mapped[int] = mapped_column(ForeignKey("bank_feeds.id", ondelete="CASCADE"))
    filename: Mapped[str] = mapped_column(String(255))
    sha256: Mapped[str] = mapped_column(String(64))
    size: Mapped[int] = mapped_column(Integer)
    import_id: Mapped[Optional[int]] = mapped_column(ForeignKey("statement_imports.id"))
    added: Mapped[int] = mapped_column(Integer, default=0)
    matched: Mapped[int] = mapped_column(Integer, default=0)
    result: Mapped[Optional[str]] = mapped_column(Text)
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TaxFiling(Base):
    __tablename__ = "tax_filings"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    return_type: Mapped[str] = mapped_column(String(20))
    period: Mapped[str] = mapped_column(String(7))
    filed_on: Mapped[date] = mapped_column(Date)
    reference: Mapped[Optional[str]] = mapped_column(String(80))
    amount: Mapped[Optional[Decimal]] = mapped_column(Numeric(14, 2))
    notes: Mapped[Optional[str]] = mapped_column(Text)
    filed_by: Mapped[Optional[str]] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
