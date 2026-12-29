"""Hours worked, for employees paid by the hour (and overtime for anyone)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from server.models import Employee, TimesheetEntry
from server.services import BusinessError, get_or_404


def add_entry(db: Session, payload, user_id) -> TimesheetEntry:
    get_or_404(db, Employee, payload.employee_id, "Employee")
    if payload.hours < 0 or payload.overtime_hours < 0 or payload.hours + payload.overtime_hours > 24:
        raise BusinessError("Hours must be between 0 and 24 a day")
    job_id = getattr(payload, "job_id", None)
    if job_id is not None:
        from server.models import Job

        get_or_404(db, Job, job_id, "Job")
    e = TimesheetEntry(employee_id=payload.employee_id, work_date=payload.work_date, hours=payload.hours,
                       overtime_hours=payload.overtime_hours, note=(payload.note or "").strip() or None,
                       job_id=job_id, created_by=user_id)
    db.add(e)
    db.flush()
    return e


def delete_entry(db: Session, entry: TimesheetEntry) -> None:
    if entry.pay_run_id is not None:
        from server.models import PayRun

        run = db.get(PayRun, entry.pay_run_id)
        if run is not None and run.status != "draft":
            raise BusinessError(f"These hours were paid in {run.number}")
    db.delete(entry)
    db.flush()


def hours_for(db: Session, employee_id: int, start: date, end: date) -> tuple[Decimal, Decimal, int]:
    """(hours, overtime, number of entries) not yet paid in a posted pay run."""
    from server.models import PayRun

    row = db.execute(select(func.coalesce(func.sum(TimesheetEntry.hours), 0),
                            func.coalesce(func.sum(TimesheetEntry.overtime_hours), 0), func.count())
                     .outerjoin(PayRun, PayRun.id == TimesheetEntry.pay_run_id)
                     .where(TimesheetEntry.employee_id == employee_id, TimesheetEntry.work_date.between(start, end),
                            (TimesheetEntry.pay_run_id.is_(None)) | (PayRun.status.in_(("draft", "void"))))).one()
    return Decimal(row[0]), Decimal(row[1]), row[2]
