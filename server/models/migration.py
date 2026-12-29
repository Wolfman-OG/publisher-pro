"""Stage 12: QuickBooks import sessions and the read-only QuickBooks archive."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import (Date, DateTime, ForeignKey, Integer, LargeBinary, String, Text, UniqueConstraint, func)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from server.models.base import Base
from server.models.ledger import MONEY


class MigrationSession(Base):
    """One import from QuickBooks: its files, choices, progress and result."""
    __tablename__ = "migration_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(40), default="QuickBooks Desktop 2024")
    status: Mapped[str] = mapped_column(String(12), default="draft")  # draft | loading | loaded | finished
    cutover_date: Mapped[Optional[date]] = mapped_column(Date)
    date_order: Mapped[Optional[str]] = mapped_column(String(8))     # dmy | mdy
    settings: Mapped[dict] = mapped_column(JSONB, default=dict)        # account and tax code mapping, options
    progress: Mapped[dict] = mapped_column(JSONB, default=dict)        # step, counts, log
    result: Mapped[dict] = mapped_column(JSONB, default=dict)          # the comparison
    created_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))

    files: Mapped[list["MigrationFile"]] = relationship(cascade="all, delete-orphan", order_by="MigrationFile.id")


class MigrationFile(Base):
    __tablename__ = "migration_files"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("migration_sessions.id", ondelete="CASCADE"))
    filename: Mapped[str] = mapped_column(String(255))
    kind: Mapped[str] = mapped_column(String(30))
    size: Mapped[int] = mapped_column(Integer)
    data: Mapped[bytes] = mapped_column(LargeBinary)
    parsed: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class MigrationRecord(Base):
    """What each QuickBooks record became here, so a stopped import carries on where it was."""
    __tablename__ = "migration_records"
    __table_args__ = (UniqueConstraint("session_id", "kind", "qb_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("migration_sessions.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(20))
    qb_key: Mapped[str] = mapped_column(String(400))
    app_id: Mapped[Optional[int]] = mapped_column(Integer)


class QbArchiveEntry(Base):
    """A QuickBooks transaction kept for reference. Read-only: it isn't part of these books."""
    __tablename__ = "qb_archive_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("migration_sessions.id", ondelete="CASCADE"))
    trans_no: Mapped[str] = mapped_column(String(30))
    txn_type: Mapped[Optional[str]] = mapped_column(String(40))
    txn_date: Mapped[date] = mapped_column(Date, index=True)
    num: Mapped[Optional[str]] = mapped_column(String(60))
    name: Mapped[Optional[str]] = mapped_column(String(300))
    memo: Mapped[Optional[str]] = mapped_column(Text)
    amount: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))

    lines: Mapped[list["QbArchiveLine"]] = relationship(cascade="all, delete-orphan", order_by="QbArchiveLine.line_no")


class QbArchiveLine(Base):
    __tablename__ = "qb_archive_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    entry_id: Mapped[int] = mapped_column(ForeignKey("qb_archive_entries.id", ondelete="CASCADE"), index=True)
    line_no: Mapped[int] = mapped_column(Integer)
    account: Mapped[str] = mapped_column(String(300))
    account_id: Mapped[Optional[int]] = mapped_column(ForeignKey("accounts.id"))
    name: Mapped[Optional[str]] = mapped_column(String(300))
    memo: Mapped[Optional[str]] = mapped_column(Text)
    debit: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    credit: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
