"""Stage 11 tables: employees, timesheets, pay runs and payslips, and payroll
rates added in the app."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, Numeric, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from server.models.base import Base
from server.models.ledger import MONEY


class Employee(Base):
    __tablename__ = "employees"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    number: Mapped[str] = mapped_column(String(20), unique=True)
    first_name: Mapped[str] = mapped_column(String(80))
    last_name: Mapped[str] = mapped_column(String(80))
    trn: Mapped[Optional[str]] = mapped_column(String(20))
    nis_number: Mapped[Optional[str]] = mapped_column(String(20))
    job_title: Mapped[Optional[str]] = mapped_column(String(100))
    address: Mapped[Optional[str]] = mapped_column(Text)
    phone: Mapped[Optional[str]] = mapped_column(String(60))
    email: Mapped[Optional[str]] = mapped_column(String(200))
    date_of_birth: Mapped[Optional[date]] = mapped_column(Date)
    hire_date: Mapped[Optional[date]] = mapped_column(Date)
    leave_date: Mapped[Optional[date]] = mapped_column(Date)
    pay_frequency: Mapped[str] = mapped_column(String(12), default="monthly")   # weekly | fortnightly | monthly
    pay_type: Mapped[str] = mapped_column(String(10), default="salary")          # salary | hourly
    annual_salary: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    hourly_rate: Mapped[Decimal] = mapped_column(Numeric(14, 4), default=Decimal("0"))
    standard_hours: Mapped[Decimal] = mapped_column(Numeric(8, 2), default=Decimal("40"))   # per week
    overtime_multiplier: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("1.5"))
    pension_percent: Mapped[Decimal] = mapped_column(Numeric(6, 3), default=Decimal("0"))           # employee, approved scheme
    employer_pension_percent: Mapped[Decimal] = mapped_column(Numeric(6, 3), default=Decimal("0"))
    exemptions: Mapped[dict] = mapped_column(JSONB, default=dict)       # nis, nht, education_tax, heart, threshold
    recurring: Mapped[list] = mapped_column(JSONB, default=list)        # [{name, amount, kind: earning|deduction, taxable}]
    bank_name: Mapped[Optional[str]] = mapped_column(String(100))
    bank_account: Mapped[Optional[str]] = mapped_column(String(40))
    notes: Mapped[Optional[str]] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    @property
    def name(self) -> str:
        return f"{self.first_name} {self.last_name}"


class TimesheetEntry(Base):
    __tablename__ = "timesheet_entries"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), index=True)
    work_date: Mapped[date] = mapped_column(Date)
    hours: Mapped[Decimal] = mapped_column(Numeric(6, 2), default=Decimal("0"))
    overtime_hours: Mapped[Decimal] = mapped_column(Numeric(6, 2), default=Decimal("0"))
    note: Mapped[Optional[str]] = mapped_column(Text)
    job_id: Mapped[Optional[int]] = mapped_column(ForeignKey("jobs.id"))
    job = relationship("Job")
    pay_run_id: Mapped[Optional[int]] = mapped_column(ForeignKey("pay_runs.id", ondelete="SET NULL"))
    created_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    employee: Mapped[Employee] = relationship()


class PayRun(Base):
    __tablename__ = "pay_runs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    number: Mapped[str] = mapped_column(String(20), unique=True)
    frequency: Mapped[str] = mapped_column(String(12))
    period_start: Mapped[date] = mapped_column(Date)
    period_end: Mapped[date] = mapped_column(Date)
    pay_date: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(10), default="draft")   # draft | posted | paid | void
    notes: Mapped[Optional[str]] = mapped_column(Text)
    total_gross: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    total_net: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    total_employer: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    approved_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    reviewed_by_accountant: Mapped[Optional[str]] = mapped_column(String(120))
    journal_entry_id: Mapped[Optional[int]] = mapped_column(ForeignKey("journal_entries.id"))
    payment_entry_id: Mapped[Optional[int]] = mapped_column(ForeignKey("journal_entries.id"))
    created_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    lines: Mapped[list["PayRunLine"]] = relationship(back_populates="run", cascade="all, delete-orphan",
                                                     order_by="PayRunLine.id")


class PayRunLine(Base):
    """One employee's payslip in a pay run."""
    __tablename__ = "pay_run_lines"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    pay_run_id: Mapped[int] = mapped_column(ForeignKey("pay_runs.id", ondelete="CASCADE"))
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"))
    hours: Mapped[Decimal] = mapped_column(Numeric(8, 2), default=Decimal("0"))
    overtime_hours: Mapped[Decimal] = mapped_column(Numeric(8, 2), default=Decimal("0"))
    basic: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    overtime: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    extras: Mapped[list] = mapped_column(JSONB, default=list)          # one-off for this run: [{name, amount, kind, taxable}]
    earnings: Mapped[list] = mapped_column(JSONB, default=list)        # everything paid, worked out
    deductions: Mapped[list] = mapped_column(JSONB, default=list)      # everything taken off, worked out
    employer: Mapped[list] = mapped_column(JSONB, default=list)        # employer contributions
    gross: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))  # taxable gross
    non_taxable: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    statutory_income: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    total_deductions: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    net: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    employer_total: Mapped[Decimal] = mapped_column(MONEY, default=Decimal("0"))
    warnings: Mapped[list] = mapped_column(JSONB, default=list)
    run: Mapped[PayRun] = relationship(back_populates="lines")
    employee: Mapped[Employee] = relationship()


class PayrollRate(Base):
    """A payroll rate added in the app (a new threshold, a corrected rate)."""
    __tablename__ = "payroll_rates"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    country: Mapped[str] = mapped_column(String(2), default="JM")
    kind: Mapped[str] = mapped_column(String(30))
    effective_from: Mapped[date] = mapped_column(Date)
    values: Mapped[dict] = mapped_column(JSONB)
    source: Mapped[Optional[str]] = mapped_column(Text)
    created_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class StatutoryPayment(Base):
    """Paying PAYE, NIS, NHT, Education Tax and HEART to TAJ (the S01)."""
    __tablename__ = "statutory_payments"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    number: Mapped[str] = mapped_column(String(20), unique=True)
    period: Mapped[str] = mapped_column(String(7))          # YYYY-MM the deductions are for
    payment_date: Mapped[date] = mapped_column(Date)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"))
    amounts: Mapped[dict] = mapped_column(JSONB)            # paye, nis, nht, education_tax, heart
    total: Mapped[Decimal] = mapped_column(MONEY)
    reference: Mapped[Optional[str]] = mapped_column(String(60))
    status: Mapped[str] = mapped_column(String(10), default="posted")
    journal_entry_id: Mapped[Optional[int]] = mapped_column(ForeignKey("journal_entries.id"))
    created_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
