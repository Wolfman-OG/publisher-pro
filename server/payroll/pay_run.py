"""Pay runs: prepare (draft, change hours and one-off items, recalculate),
approve and post, pay the employees, void.

An accountant must check a pay run before it is approved; approving records
who checked it."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Optional

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from server.countries import get_pack
from server.countries.base import PERIODS_PER_YEAR, PayInputs, money
from server.models import Employee, JournalEntry, PayRun, PayRunLine, TimesheetEntry
from server.payroll import employees as emp_svc
from server.payroll.settings import get_settings, overrides
from server.payroll.timesheets import hours_for
from server.services import ZERO, BusinessError, get_or_404
from server.services.numbering import next_number


def _d(v) -> Decimal:
    return money(Decimal(str(v or 0)))


def calculate_line(db: Session, run: PayRun, line: PayRunLine, settings: Optional[dict] = None,
                   rate_rows: Optional[list] = None) -> None:
    settings = settings or get_settings(db)
    emp: Employee = line.employee or db.get(Employee, line.employee_id)
    periods = PERIODS_PER_YEAR[run.frequency]
    warnings = []
    if emp.pay_type == "salary":
        basic = money(emp.annual_salary / periods)
    else:
        basic = money(line.hours * emp.hourly_rate)
    overtime = money(line.overtime_hours * emp_svc.hourly_equivalent(emp) * emp.overtime_multiplier)
    earnings = [{"name": "Basic pay" if emp.pay_type == "salary" else f"{line.hours.normalize():f} hours",
                 "amount": str(basic), "taxable": True}]
    if overtime:
        earnings.append({"name": f"Overtime {line.overtime_hours.normalize():f} h", "amount": str(overtime),
                         "taxable": True})
    other_deductions = []
    for it in list(emp.recurring or []) + list(line.extras or []):
        if it["kind"] == "earning":
            earnings.append({"name": it["name"], "amount": str(_d(it["amount"])), "taxable": bool(it.get("taxable", True))})
        else:
            other_deductions.append({"key": "other", "name": it["name"], "amount": str(_d(it["amount"]))})
    gross = sum((_d(e["amount"]) for e in earnings if e["taxable"]), ZERO)
    non_taxable = sum((_d(e["amount"]) for e in earnings if not e["taxable"]), ZERO)
    pension_ee = money(gross * emp.pension_percent / 100)
    pension_er = money(gross * emp.employer_pension_percent / 100)
    pack = get_pack(settings.get("country", "JM"))
    result = pack.calculate(PayInputs(run.frequency, run.pay_date, gross, pension_ee, emp.exemptions or {},
                                      settings["company_pays_heart"], run.period_start, run.period_end), rate_rows)
    deductions = [{"key": l.key, "name": l.label, "amount": str(l.amount), "base": str(l.base), "rate": str(l.rate),
                   "note": l.note} for l in result.employee]
    if pension_ee:
        deductions.append({"key": "pension", "name": f"Pension {emp.pension_percent.normalize():f}%",
                           "amount": str(pension_ee)})
    deductions += other_deductions
    employer = [{"key": l.key, "name": l.label, "amount": str(l.amount), "base": str(l.base), "rate": str(l.rate),
                 "note": l.note} for l in result.employer]
    if pension_er:
        employer.append({"key": "pension", "name": f"Pension {emp.employer_pension_percent.normalize():f}%",
                         "amount": str(pension_er)})
    total_ded = sum((_d(d["amount"]) for d in deductions), ZERO)
    net = gross + non_taxable - total_ded
    warnings += result.warnings
    if net < 0:
        warnings.append("Deductions are more than the pay; the net pay is below zero.")
    mw = pack.minimum_wage_weekly(run.pay_date, rate_rows)
    if mw and emp.standard_hours:
        per_hour_min = mw / Decimal(40)
        if emp_svc.hourly_equivalent(emp) < per_hour_min:
            warnings.append(f"Pay is below the minimum wage (${mw:,.0f} for a 40-hour week).")
    line.basic, line.overtime = basic, overtime
    line.earnings, line.deductions, line.employer = earnings, deductions, employer
    line.gross, line.non_taxable, line.statutory_income = gross, non_taxable, result.statutory_income
    line.total_deductions, line.net = total_ded, net
    line.employer_total = sum((_d(e["amount"]) for e in employer), ZERO)
    line.warnings = warnings


def _totals(run: PayRun) -> None:
    run.total_gross = sum((l.gross + l.non_taxable for l in run.lines), ZERO)
    run.total_net = sum((l.net for l in run.lines), ZERO)
    run.total_employer = sum((l.employer_total for l in run.lines), ZERO)


def hours_worked(db: Session, run: PayRun, line: PayRunLine) -> tuple[Decimal, Decimal, bool]:
    """(normal hours, overtime hours, whether they're the standard hours) to show for a payslip.

    Hourly staff: the hours they're paid for. Salaried staff: their timesheets for the period if they
    filled any in, otherwise the standard hours for the period (their pay doesn't depend on it)."""
    recorded, _, entries = hours_for(db, line.employee_id, run.period_start, run.period_end)
    if line.employee.pay_type == "hourly":
        standard = entries == 0 and line.hours == emp_svc.standard_hours(line.employee)
        return line.hours, line.overtime_hours, standard
    if entries:
        return recorded, line.overtime_hours, False
    return emp_svc.standard_hours(line.employee), line.overtime_hours, True


def _new_line(db: Session, run: PayRun, emp: Employee) -> PayRunLine:
    hours, ot, entries = hours_for(db, emp.id, run.period_start, run.period_end)
    if emp.pay_type == "hourly" and entries == 0:
        hours = emp_svc.standard_hours(emp)
    line = PayRunLine(employee_id=emp.id, hours=hours if emp.pay_type == "hourly" else ZERO, overtime_hours=ot,
                      extras=[])
    line.employee = emp
    return line


def create_run(db: Session, payload, user_id: Optional[int]) -> PayRun:
    if payload.frequency not in PERIODS_PER_YEAR:
        raise BusinessError("Choose weekly, fortnightly or monthly")
    if payload.period_end < payload.period_start:
        raise BusinessError("The period ends before it starts")
    clash = db.scalar(select(PayRun).where(PayRun.frequency == payload.frequency, PayRun.status != "void",
                                           PayRun.period_start <= payload.period_end,
                                           PayRun.period_end >= payload.period_start))
    if clash is not None:
        raise BusinessError(f"{clash.number} already covers part of this period")
    run = PayRun(number=next_number(db, "pay_run"), frequency=payload.frequency, period_start=payload.period_start,
                 period_end=payload.period_end, pay_date=payload.pay_date, notes=(payload.notes or "").strip() or None,
                 created_by=user_id)
    db.add(run)
    emps = [e for e in db.scalars(select(Employee).where(Employee.pay_frequency == payload.frequency)
                                  .order_by(Employee.last_name, Employee.first_name))
            if emp_svc.employed_during(e, payload.period_start, payload.period_end)]
    if not emps:
        raise BusinessError(f"No active employees are paid {payload.frequency}")
    settings, rows = get_settings(db), overrides(db)
    for e in emps:
        line = _new_line(db, run, e)
        run.lines.append(line)
        calculate_line(db, run, line, settings, rows)
    _totals(run)
    db.flush()
    return run


def _draft(run: PayRun) -> None:
    if run.status != "draft":
        raise BusinessError(f"{run.number} has been approved; void it to make changes")


def update_line(db: Session, run: PayRun, line: PayRunLine, payload) -> None:
    _draft(run)
    if payload.hours is not None:
        if payload.hours < 0:
            raise BusinessError("Hours can't be negative")
        line.hours = payload.hours
    if payload.overtime_hours is not None:
        if payload.overtime_hours < 0:
            raise BusinessError("Hours can't be negative")
        line.overtime_hours = payload.overtime_hours
    if payload.extras is not None:
        line.extras = emp_svc.check_recurring(payload.extras)
    calculate_line(db, run, line)
    _totals(run)
    db.flush()


def recalculate(db: Session, run: PayRun) -> None:
    """Recalculate every payslip (after changing an employee, a rate or the pay date)."""
    _draft(run)
    settings, rows = get_settings(db), overrides(db)
    for line in run.lines:
        db.refresh(line.employee)
        calculate_line(db, run, line, settings, rows)
    _totals(run)
    db.flush()


def remove_line(db: Session, run: PayRun, line: PayRunLine) -> None:
    _draft(run)
    run.lines.remove(line)
    if not run.lines:
        raise BusinessError("A pay run needs at least one employee")
    _totals(run)
    db.flush()


def add_employee(db: Session, run: PayRun, employee_id: int) -> None:
    _draft(run)
    emp = get_or_404(db, Employee, employee_id, "Employee")
    if emp.pay_frequency != run.frequency:
        raise BusinessError(f"{emp.name} is paid {emp.pay_frequency}, not {run.frequency}")
    if any(l.employee_id == emp.id for l in run.lines):
        raise BusinessError(f"{emp.name} is already in this pay run")
    line = _new_line(db, run, emp)
    run.lines.append(line)
    calculate_line(db, run, line)
    _totals(run)
    db.flush()


def approve(db: Session, run: PayRun, user_id: Optional[int], reviewed_by: str) -> None:
    from server.payroll.posting import post_run

    _draft(run)
    reviewed_by = (reviewed_by or "").strip()
    if not reviewed_by:
        raise BusinessError("Enter the name of the accountant who checked this pay run")
    if any(l.net < 0 for l in run.lines):
        raise BusinessError("A payslip has net pay below zero; fix it before approving")
    recalculate(db, run)
    run.journal_entry_id = post_run(db, run, user_id).id
    run.status = "posted"
    run.approved_by = user_id
    run.approved_at = datetime.now(timezone.utc)
    run.reviewed_by_accountant = reviewed_by[:120]
    ids = [l.employee_id for l in run.lines]
    db.execute(update(TimesheetEntry).where(TimesheetEntry.employee_id.in_(ids),
                                            TimesheetEntry.work_date.between(run.period_start, run.period_end),
                                            TimesheetEntry.pay_run_id.is_(None)).values(pay_run_id=run.id))
    db.flush()


def pay(db: Session, run: PayRun, account_id: int, payment_date: date, user_id: Optional[int]) -> None:
    from server.payroll.posting import post_payment

    if run.status != "posted":
        raise BusinessError("Approve the pay run first" if run.status == "draft" else f"{run.number} is {run.status}")
    run.payment_entry_id = post_payment(db, run, account_id, payment_date, user_id).id
    run.status = "paid"
    db.flush()


def void_run(db: Session, run: PayRun, reason: str) -> None:
    from server.services.posting import void_entry

    if run.status == "void":
        raise BusinessError(f"{run.number} is already void")
    if run.status == "draft":
        db.delete(run)
        db.flush()
        return
    for entry_id in (run.payment_entry_id, run.journal_entry_id):
        if entry_id:
            void_entry(db, db.get(JournalEntry, entry_id), reason or f"{run.number} voided", allow_source=True)
    db.execute(update(TimesheetEntry).where(TimesheetEntry.pay_run_id == run.id).values(pay_run_id=None))
    run.status = "void"
    db.flush()
