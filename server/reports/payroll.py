"""Payroll reports (need the payroll.view permission)."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal

from sqlalchemy.orm import Session

from server.countries import pack_for
from server.payroll.returns import employee_year, runs_between
from server.payroll.returns import monthly as s01
from server.reports.engine import REGISTRY, ZERO, Col, Report, company_name, period_label, report


def _payroll(key):
    REGISTRY[key].permission = "payroll.view"


@report("payroll_register", "Payroll Register", "Payroll",
        "Every payslip in pay runs paid in the period: earnings, deductions, net pay and employer cost.", ["date_range"])
def payroll_register(db: Session, date_from: date, date_to: date) -> Report:
    pack = pack_for(db)
    keys = pack.EMPLOYEE_KEYS
    rep = Report("payroll_register", "Payroll Register", period_label(date_from, date_to),
                 [Col("name", "Employee"), Col("gross", "Gross", "money"),
                  *[Col(k, pack.SHORT[k], "money") for k in keys],
                  Col("other", "Other", "money"), Col("net", "Net pay", "money"), Col("employer", "Employer cost", "money")],
                 params={"date_from": date_from, "date_to": date_to}, company=company_name(db))
    grand = defaultdict(lambda: ZERO)
    for run in runs_between(db, date_from, date_to):
        rep.add("section", 0, {"type": "pay_run", "id": run.id},
                name=f"{run.number}  paid {run.pay_date:%d %b %Y} ({run.frequency})")
        for l in run.lines:
            d = defaultdict(lambda: ZERO)
            for x in l.deductions:
                d[x["key"] if x["key"] in keys else "other"] += Decimal(x["amount"])
            row = {"gross": l.gross + l.non_taxable, **{k: d[k] for k in keys},
                   "other": d["other"], "net": l.net, "employer": l.employer_total}
            for k, v in row.items():
                grand[k] += v
            rep.add("normal", 1, {"type": "employee", "id": l.employee_id}, name=l.employee.name, **row)
    rep.add("total", 0, None, name="Total", **grand)
    return rep


@report("s01_figures", "Monthly Statutory Deductions (S01)", "Payroll",
        "PAYE, NIS, NHT, Education Tax and HEART for pay dated in a month: employee and employer shares, "
        "paid and still due.", ["as_of"])
def s01_figures(db: Session, as_of: date) -> Report:
    period = f"{as_of:%Y-%m}"
    data = s01(db, period)
    rep = Report("s01_figures", "Monthly Statutory Deductions (S01)", f"{data['start']:%B %Y}",
                 [Col("name", "Deduction"), Col("employee", "Employees' share", "money"),
                  Col("employer", "Employer's share", "money"), Col("total", "Total", "money"),
                  Col("paid", "Paid", "money"), Col("due", "Still due", "money")],
                 params={"as_of": as_of}, company=company_name(db))
    for r in data["rows"]:
        rep.add("normal", 0, None, name=r["label"], employee=r["employee"], employer=r["employer"], total=r["total"],
                paid=r["paid"], due=r["due"])
    rep.add("total", 0, None, name="Total", employee=sum((r["employee"] for r in data["rows"]), ZERO),
            employer=sum((r["employer"] for r in data["rows"]), ZERO), total=data["total"],
            paid=sum((r["paid"] for r in data["rows"]), ZERO), due=data["due"])
    rep.notes.append(f"{data['employees']} employee(s); gross pay {data['gross']:,.2f}; pay runs: "
                     f"{', '.join(data['runs']) or 'none'}. Choose any date in the month.")
    if pack_for(db).code == "JM":
        rep.notes.append("Figures for TAJ's S01 return, due by the 14th of the following month. Check them against "
                         "the form before filing.")
    else:
        rep.notes.append("Figures for the monthly payroll returns (see Accounting > Tax Filing for each return and "
                         "its due date). Check them against the forms before filing.")
    return rep


@report("employee_year_totals", "Employee Year Totals (P24)", "Payroll",
        "Each employee's pay and deductions for a calendar year: the figures for P24 certificates and the annual "
        "return.", ["as_of"])
def employee_year_totals(db: Session, as_of: date) -> Report:
    year = as_of.year
    pack = pack_for(db)
    keys = pack.EMPLOYEE_KEYS
    fields = ("gross", *keys, "pension", "net")
    rep = Report("employee_year_totals", "Employee Year Totals (P24)", f"Calendar year {year}",
                 [Col("name", "Employee"), Col("trn", "TRN"), Col("gross", "Gross (taxable)", "money"),
                  *[Col(k, pack.SHORT[k], "money") for k in keys],
                  Col("pension", "Pension", "money"), Col("net", "Net pay", "money")],
                 params={"as_of": as_of}, company=company_name(db))
    grand = defaultdict(lambda: ZERO)
    for t in employee_year(db, year):
        for k in fields:
            grand[k] += t[k]
        rep.add("normal", 0, {"type": "employee", "id": t["employee_id"]}, name=t["name"], trn=t["trn"] or "",
                **{k: t[k] for k in fields})
    rep.add("total", 0, None, name="Total", trn="", **grand)
    rep.notes.append("Choose any date in the year. Employees' shares only; check against TAJ's forms before issuing.")
    return rep


for _k in ("payroll_register", "s01_figures", "employee_year_totals"):
    _payroll(_k)
