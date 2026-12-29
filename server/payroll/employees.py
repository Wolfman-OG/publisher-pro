"""Employees and their pay details."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy.orm import Session

from server.countries.base import PERIODS_PER_YEAR, money
from server.models import Employee
from server.services import BusinessError
from server.services.numbering import next_number

EXEMPTIONS = ("nis", "nht", "education_tax", "heart", "threshold")
WEEKS_PER_PERIOD = {"weekly": Decimal(1), "fortnightly": Decimal(2), "monthly": Decimal(52) / Decimal(12)}


def check_recurring(items: list) -> list:
    out = []
    for i, it in enumerate(items or [], start=1):
        name = (it.get("name") or "").strip()
        if not name:
            raise BusinessError(f"Allowance/deduction {i}: give it a name")
        if it.get("kind") not in ("earning", "deduction"):
            raise BusinessError(f"{name}: choose earning or deduction")
        amount = money(Decimal(str(it.get("amount") or 0)))
        if amount < 0:
            raise BusinessError(f"{name}: the amount can't be negative")
        out.append({"name": name[:60], "kind": it["kind"], "amount": str(amount),
                    "taxable": bool(it.get("taxable", True)) if it["kind"] == "earning" else False})
    return out


def save_employee(db: Session, payload, emp: Optional[Employee] = None) -> Employee:
    if payload.pay_frequency not in PERIODS_PER_YEAR:
        raise BusinessError("Choose weekly, fortnightly or monthly pay")
    if payload.pay_type == "salary" and payload.annual_salary <= 0:
        raise BusinessError("Enter the yearly salary")
    if payload.pay_type == "hourly" and payload.hourly_rate <= 0:
        raise BusinessError("Enter the hourly rate")
    if payload.leave_date and payload.hire_date and payload.leave_date < payload.hire_date:
        raise BusinessError("The leaving date is before the start date")
    if not (0 <= payload.pension_percent <= 100 and 0 <= payload.employer_pension_percent <= 100):
        raise BusinessError("Pension percentages must be between 0 and 100")
    if emp is None:
        emp = Employee(number=next_number(db, "employee"))
        db.add(emp)
    data = payload.model_dump()
    data["exemptions"] = {k: bool(v) for k, v in (data.get("exemptions") or {}).items() if k in EXEMPTIONS and v}
    data["recurring"] = check_recurring(data.get("recurring"))
    for k, v in data.items():
        setattr(emp, k, v.strip() or None if isinstance(v, str) and k not in ("first_name", "last_name",
                                                                              "pay_frequency", "pay_type") else v)
    db.flush()
    return emp


def hourly_equivalent(emp: Employee) -> Decimal:
    """For overtime on a salary: the salary per hour of a standard week."""
    if emp.pay_type == "hourly":
        return emp.hourly_rate
    hours = emp.standard_hours or Decimal(40)
    return (emp.annual_salary / 52 / hours).quantize(Decimal("0.0001"))


def standard_hours(emp: Employee) -> Decimal:
    return (emp.standard_hours * WEEKS_PER_PERIOD[emp.pay_frequency]).quantize(Decimal("0.01"))


def employed_during(emp: Employee, start: date, end: date) -> bool:
    if not emp.is_active:
        return False
    if emp.hire_date and emp.hire_date > end:
        return False
    if emp.leave_date and emp.leave_date < start:
        return False
    return True
