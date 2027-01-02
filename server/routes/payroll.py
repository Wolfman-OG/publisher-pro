"""Stage 11 routes: payroll settings and rates, employees, timesheets, pay
runs (prepare, approve and post, pay, void, payslips), statutory payments."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from server.auth import current_user, get_db
from server.countries import pack_for
from server.payroll.returns import monthly as s01
from server.models import Employee, PayrollRate, PayRun, PayRunLine, StatutoryPayment, TimesheetEntry, User
from server.payroll import employees as emp_svc
from server.payroll import pay_run as run_svc
from server.payroll import settings as pay_settings
from server.payroll.timesheets import add_entry, delete_entry
from server.routes.sales2 import plain
from server.security.roles import require
from server.services import BusinessError, audit, get_or_404, money
from server.services.numbering import next_number
from shared.schemas import (ApproveIn, EmployeeIn, PayIn, PayLineIn, PayrollRateIn, PayrollSettingsIn, PayRunIn,
                            StatutoryPaymentIn, TimesheetIn, VoidIn)

router = APIRouter(prefix="/api/payroll", dependencies=[Depends(current_user)])
VIEW = Depends(require("payroll.view"))


# -- settings and rates -----------------------------------------------------------------------

@router.get("/settings", dependencies=[VIEW])
def get_settings(db: DbSession = Depends(get_db)):
    s = pay_settings.get_settings(db)
    return {**s, "labels": pay_settings.account_labels(db), "pack": pack_for(db).describe()}


@router.put("/settings")
def put_settings(payload: PayrollSettingsIn, db: DbSession = Depends(get_db),
                 user: User = Depends(require("payroll.approve"))):
    s = pay_settings.save_settings(db, payload.model_dump())
    audit.record(db, user, "update", "settings", None, "Changed the payroll settings")
    db.commit()
    return s


@router.get("/rates", dependencies=[VIEW])
def list_rates(on: Optional[date] = None, db: DbSession = Depends(get_db)):
    rows = pay_settings.overrides(db)
    pack = pack_for(db)
    return {"table": pack.table(rows), "in_force": pack.rates_on(on or date.today(), rows),
            "on": (on or date.today()).isoformat(), "fields": pack.RATE_FIELDS, "names": pack.RATE_NAMES}


@router.post("/rates", status_code=201)
def add_rate(payload: PayrollRateIn, db: DbSession = Depends(get_db), user: User = Depends(require("payroll.approve"))):
    from server.countries.profile import code_of

    pack = pack_for(db)
    needed = {kind: tuple(f for f, _ in fields) for kind, fields in pack.RATE_FIELDS.items()}
    if payload.kind not in needed:
        raise BusinessError("That rate can't be changed here")
    values = {}
    for k in needed[payload.kind]:
        try:
            v = Decimal(str(payload.values.get(k)))
        except Exception:  # noqa: BLE001
            raise BusinessError(f"Enter {k.replace('_', ' ')}") from None
        if v < 0 or (k in ("employee", "employer", "basic", "higher", "rate", "nis_deductible") and v > 100):
            raise BusinessError(f"{k.replace('_', ' ')} is out of range")
        values[k] = str(v)
    country = code_of(db)
    existing = db.scalar(select(PayrollRate).where(PayrollRate.kind == payload.kind, PayrollRate.country == country,
                                                   PayrollRate.effective_from == payload.effective_from))
    if existing:
        existing.values, existing.source = values, payload.source
    else:
        db.add(PayrollRate(kind=payload.kind, country=country, effective_from=payload.effective_from, values=values,
                           source=(payload.source or "").strip() or None, created_by=user.id))
    audit.record(db, user, "update", "payroll_rate", None,
                 f"Payroll rate {payload.kind} from {payload.effective_from:%d %b %Y}: {values}")
    db.commit()
    return {"ok": True}


# -- employees ------------------------------------------------------------------------------------

EMP_FIELDS = tuple(EmployeeIn.model_fields)


def _emp(e: Employee) -> dict:
    return plain({"id": e.id, "number": e.number, "name": e.name, **{f: getattr(e, f) for f in EMP_FIELDS}})


@router.get("/employees", dependencies=[VIEW])
def list_employees(include_inactive: bool = False, db: DbSession = Depends(get_db)):
    q = select(Employee).order_by(Employee.last_name, Employee.first_name)
    if not include_inactive:
        q = q.where(Employee.is_active.is_(True))
    return [_emp(e) for e in db.scalars(q)]


@router.get("/employees/{eid}", dependencies=[VIEW])
def get_employee(eid: int, db: DbSession = Depends(get_db)):
    return _emp(get_or_404(db, Employee, eid, "Employee"))


@router.post("/employees", status_code=201)
def create_employee(payload: EmployeeIn, db: DbSession = Depends(get_db), user: User = Depends(require("payroll.run"))):
    e = emp_svc.save_employee(db, payload)
    audit.record(db, user, "create", "employee", e.id, f"Added employee {e.number} {e.name}")
    db.commit()
    return _emp(e)


@router.put("/employees/{eid}")
def update_employee(eid: int, payload: EmployeeIn, db: DbSession = Depends(get_db),
                    user: User = Depends(require("payroll.run"))):
    e = get_or_404(db, Employee, eid, "Employee")
    before = audit.snapshot(e, ("annual_salary", "hourly_rate", "pay_frequency", "pay_type", "pension_percent",
                                "is_active"))
    emp_svc.save_employee(db, payload, e)
    audit.record(db, user, "update", "employee", e.id, f"Changed employee {e.number} {e.name}",
                 audit.changes(before, audit.snapshot(e, tuple(before))))
    db.commit()
    return _emp(e)


@router.get("/preview", dependencies=[VIEW])
def preview_pay(gross: Decimal, frequency: str = "monthly", pay_date: Optional[date] = None, pension: Decimal = Decimal("0"),
                db: DbSession = Depends(get_db)):
    """Work out the deductions for an amount of pay (a calculator; nothing is saved)."""
    from server.countries.base import PayInputs

    s = pay_settings.get_settings(db)
    r = pack_for(db).calculate(PayInputs(frequency, pay_date or date.today(), gross, pension, {},
                                         s["company_pays_heart"]), pay_settings.overrides(db))
    return plain({"statutory_income": r.statutory_income, "threshold": r.threshold,
                  "employee": [l.__dict__ for l in r.employee], "employer": [l.__dict__ for l in r.employer],
                  "net": money(gross) - r.employee_total() - money(pension)})


# -- timesheets ---------------------------------------------------------------------------------------

@router.get("/timesheets", dependencies=[VIEW])
def list_timesheets(date_from: date, date_to: date, employee_id: Optional[int] = None, db: DbSession = Depends(get_db)):
    q = (select(TimesheetEntry).where(TimesheetEntry.work_date.between(date_from, date_to))
         .order_by(TimesheetEntry.work_date, TimesheetEntry.id))
    if employee_id:
        q = q.where(TimesheetEntry.employee_id == employee_id)
    out = []
    for t in db.scalars(q):
        run = db.get(PayRun, t.pay_run_id) if t.pay_run_id else None
        out.append(plain({"id": t.id, "employee_id": t.employee_id, "employee_name": t.employee.name,
                          "work_date": t.work_date, "hours": t.hours, "overtime_hours": t.overtime_hours,
                          "note": t.note, "pay_run": run.number if run and run.status != "void" else None,
                          "job_id": t.job_id, "job_name": t.job.name if t.job_id else None}))
    return out


@router.post("/timesheets", status_code=201)
def new_timesheet(payload: TimesheetIn, db: DbSession = Depends(get_db), user: User = Depends(require("payroll.run"))):
    t = add_entry(db, payload, user.id)
    db.commit()
    return {"id": t.id}


@router.delete("/timesheets/{tid}")
def remove_timesheet(tid: int, db: DbSession = Depends(get_db), user: User = Depends(require("payroll.run"))):
    delete_entry(db, get_or_404(db, TimesheetEntry, tid, "Timesheet entry"))
    db.commit()
    return {"deleted": tid}


# -- pay runs -----------------------------------------------------------------------------------------

def _line(l: PayRunLine, keys: tuple = ("paye", "nis", "nht", "education_tax"),
          worked: Optional[tuple] = None) -> dict:
    by: dict = {}
    for d in l.deductions:
        if d["key"] != "other":
            by[d["key"]] = by.get(d["key"], Decimal("0")) + Decimal(d["amount"])
    statutory = {k: by.get(k, Decimal("0")) for k in keys}
    return plain({"statutory": statutory,"id": l.id, "employee_id": l.employee_id, "employee_name": l.employee.name, "employee_email": l.employee.email,
                  "employee_number": l.employee.number, "pay_type": l.employee.pay_type, "hours": l.hours,
                  "overtime_hours": l.overtime_hours, "extras": l.extras, "earnings": l.earnings,
                  "deductions": l.deductions, "employer": l.employer, "gross": l.gross, "non_taxable": l.non_taxable,
                  "statutory_income": l.statutory_income, "nis": by.get("nis", 0), "nht": by.get("nht", 0),
                  "education_tax": by.get("education_tax", 0), "paye": by.get("paye", 0),
                  "other": l.total_deductions - sum(statutory.values()),
                  "total_deductions": l.total_deductions, "net": l.net, "employer_total": l.employer_total,
                  "warnings": l.warnings,
                  **({"worked_hours": worked[0], "worked_overtime": worked[1], "standard_hours_shown": worked[2]}
                     if worked else {})})


def _run(r: PayRun, lines: bool = True, keys: Optional[tuple] = None) -> dict:
    data = {"id": r.id, "number": r.number, "frequency": r.frequency, "period_start": r.period_start,
            "period_end": r.period_end, "pay_date": r.pay_date, "status": r.status, "notes": r.notes,
            "total_gross": r.total_gross, "total_net": r.total_net, "total_employer": r.total_employer,
            "employees": len(r.lines), "reviewed_by_accountant": r.reviewed_by_accountant,
            "approved_at": r.approved_at.isoformat() if r.approved_at else None,
            "journal_entry_id": r.journal_entry_id}
    out = plain(data)
    if lines:
        from sqlalchemy.orm import object_session

        db = object_session(r)
        keys = keys or tuple(pack_for(db).EMPLOYEE_KEYS)
        out["lines"] = [_line(l, keys, run_svc.hours_worked(db, r, l)) for l in r.lines]
        out["keys"] = list(keys)
    return out


def _open(db: DbSession, rid: int) -> PayRun:
    return get_or_404(db, PayRun, rid, "Pay run")


@router.get("/runs", dependencies=[VIEW])
def list_runs(db: DbSession = Depends(get_db)):
    return [_run(r, lines=False) for r in db.scalars(select(PayRun).order_by(PayRun.pay_date.desc(), PayRun.id.desc()))]


@router.get("/runs/{rid}", dependencies=[VIEW])
def get_run(rid: int, db: DbSession = Depends(get_db)):
    return _run(_open(db, rid))


@router.post("/runs", status_code=201)
def new_run(payload: PayRunIn, db: DbSession = Depends(get_db), user: User = Depends(require("payroll.run"))):
    r = run_svc.create_run(db, payload, user.id)
    audit.record(db, user, "create", "pay_run", r.id, f"Prepared pay run {r.number} for {len(r.lines)} employee(s)")
    db.commit()
    return _run(r)


@router.put("/runs/{rid}/lines/{lid}")
def change_line(rid: int, lid: int, payload: PayLineIn, db: DbSession = Depends(get_db),
                user: User = Depends(require("payroll.run"))):
    r = _open(db, rid)
    line = next((l for l in r.lines if l.id == lid), None)
    if line is None:
        raise BusinessError("That payslip isn't in this pay run")
    run_svc.update_line(db, r, line, payload)
    db.commit()
    return _run(r)


@router.delete("/runs/{rid}/lines/{lid}")
def drop_line(rid: int, lid: int, db: DbSession = Depends(get_db), user: User = Depends(require("payroll.run"))):
    r = _open(db, rid)
    line = next((l for l in r.lines if l.id == lid), None)
    if line is None:
        raise BusinessError("That payslip isn't in this pay run")
    run_svc.remove_line(db, r, line)
    db.commit()
    return _run(r)


@router.post("/runs/{rid}/employees/{eid}")
def add_to_run(rid: int, eid: int, db: DbSession = Depends(get_db), user: User = Depends(require("payroll.run"))):
    r = _open(db, rid)
    run_svc.add_employee(db, r, eid)
    db.commit()
    return _run(r)


@router.post("/runs/{rid}/recalculate")
def recalc(rid: int, db: DbSession = Depends(get_db), user: User = Depends(require("payroll.run"))):
    r = _open(db, rid)
    run_svc.recalculate(db, r)
    db.commit()
    return _run(r)


@router.post("/runs/{rid}/approve")
def approve_run(rid: int, payload: ApproveIn, db: DbSession = Depends(get_db),
                user: User = Depends(require("payroll.approve"))):
    r = _open(db, rid)
    run_svc.approve(db, r, user.id, payload.reviewed_by)
    audit.record(db, user, "post", "pay_run", r.id,
                 f"Approved and posted pay run {r.number}: gross {r.total_gross:,.2f}, net {r.total_net:,.2f}; "
                 f"checked by {r.reviewed_by_accountant}")
    db.commit()
    return _run(r)


@router.post("/runs/{rid}/pay")
def pay_run(rid: int, payload: PayIn, db: DbSession = Depends(get_db), user: User = Depends(require("payroll.approve"))):
    r = _open(db, rid)
    run_svc.pay(db, r, payload.account_id, payload.payment_date, user.id)
    audit.record(db, user, "post", "pay_run", r.id, f"Paid net wages {r.total_net:,.2f} for {r.number}")
    db.commit()
    return _run(r)


@router.post("/runs/{rid}/void")
def void_run(rid: int, payload: VoidIn, db: DbSession = Depends(get_db), user: User = Depends(require("payroll.approve"))):
    r = _open(db, rid)
    number, was_draft = r.number, r.status == "draft"
    run_svc.void_run(db, r, payload.reason)
    audit.record(db, user, "delete" if was_draft else "void", "pay_run", rid,
                 f"{'Deleted draft' if was_draft else 'Voided'} pay run {number}", {"reason": payload.reason})
    db.commit()
    return {"id": rid, "status": "deleted" if was_draft else "void"}


@router.get("/runs/{rid}/payslips.pdf", dependencies=[VIEW])
def payslips(rid: int, employee_id: Optional[int] = None, db: DbSession = Depends(get_db)):
    from server.forms.payslip_pdf import payslips_pdf

    r = _open(db, rid)
    lines = [l for l in r.lines if employee_id is None or l.employee_id == employee_id]
    if not lines:
        raise BusinessError("No payslips to print")
    return Response(payslips_pdf(db, r, lines), media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="Payslips {r.number}.pdf"'})


# -- statutory payments ------------------------------------------------------------------------------

@router.get("/statutory/{period}", dependencies=[VIEW])
def statutory_due(period: str, db: DbSession = Depends(get_db)):
    if len(period) != 7:
        raise BusinessError("Choose a month")
    return plain(s01(db, period))


@router.get("/statutory-payments", dependencies=[VIEW])
def list_statutory_payments(db: DbSession = Depends(get_db)):
    return [plain({"id": p.id, "number": p.number, "period": p.period, "payment_date": p.payment_date,
                   "total": p.total, "amounts": p.amounts, "reference": p.reference, "status": p.status})
            for p in db.scalars(select(StatutoryPayment).order_by(StatutoryPayment.payment_date.desc()))]


@router.post("/statutory-payments", status_code=201)
def pay_statutory(payload: StatutoryPaymentIn, db: DbSession = Depends(get_db),
                  user: User = Depends(require("payroll.approve"))):
    from server.payroll.posting import post_statutory_payment

    due = {r["key"]: r["due"] for r in s01(db, payload.period)["rows"]}
    if payload.amounts is None:
        amounts = {k: v for k, v in due.items() if v > 0}
    else:
        amounts = {}
        for k, v in payload.amounts.items():
            if k not in pack_for(db).KEYS:
                raise BusinessError("Unknown deduction")
            amounts[k] = money(Decimal(str(v)))
            if amounts[k] < 0:
                raise BusinessError("Amounts can't be negative")
    p = StatutoryPayment(number=next_number(db, "statutory_payment"), period=payload.period,
                         payment_date=payload.payment_date, account_id=payload.account_id,
                         amounts={k: str(v) for k, v in amounts.items()}, total=sum(amounts.values(), Decimal("0")),
                         reference=(payload.reference or "").strip() or None, created_by=user.id)
    db.add(p)
    db.flush()
    p.journal_entry_id = post_statutory_payment(db, amounts, payload.account_id, payload.payment_date,
                                                f"Statutory deductions {payload.period} ({p.number})", p.id, user.id).id
    audit.record(db, user, "post", "statutory_payment", p.id,
                 f"Paid statutory deductions for {payload.period}: {p.total:,.2f}")
    db.commit()
    return plain({"id": p.id, "number": p.number, "total": p.total, "amounts": p.amounts})
