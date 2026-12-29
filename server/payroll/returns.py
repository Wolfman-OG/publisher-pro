"""Figures for the statutory payroll returns, from posted pay runs, for the
company's country:
- monthly: each statutory deduction and contribution for pay dated in a month
  (TAJ's S01; the BIR's PAYE/Health Surcharge return and NIS; and so on);
- employee year totals, for year-end certificates and the annual return.
The figures are for filling in the forms; the app doesn't file them."""

from __future__ import annotations

import calendar
from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Optional, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from server.models import PayRun, StatutoryPayment
from server.services import ZERO


def month_bounds(period: str) -> tuple[date, date]:
    y, m = (int(x) for x in period.split("-"))
    return date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1])


def runs_between(db: Session, start: date, end: date) -> list[PayRun]:
    return list(db.scalars(select(PayRun).where(PayRun.status.in_(("posted", "paid")),
                                                PayRun.pay_date.between(start, end)).order_by(PayRun.pay_date)))


def _pack(db: Session):
    from server.countries import pack_for

    return pack_for(db)


def monthly(db: Session, period: str, keys: Optional[Sequence[str]] = None) -> dict:
    pack = _pack(db)
    keys = tuple(keys or pack.KEYS)
    start, end = month_bounds(period)
    ee: dict = defaultdict(lambda: ZERO)
    er: dict = defaultdict(lambda: ZERO)
    gross = ZERO
    employees = set()
    runs = runs_between(db, start, end)
    for run in runs:
        for l in run.lines:
            employees.add(l.employee_id)
            gross += l.gross
            for d in l.deductions:
                if d["key"] in keys:
                    ee[d["key"]] += Decimal(d["amount"])
            for e in l.employer:
                if e["key"] in keys:
                    er[e["key"]] += Decimal(e["amount"])
    paid: dict = defaultdict(lambda: ZERO)
    for p in db.scalars(select(StatutoryPayment).where(StatutoryPayment.period == period,
                                                       StatutoryPayment.status == "posted")):
        for k, v in p.amounts.items():
            paid[k] += Decimal(v)
    rows = []
    for k in keys:
        total = ee[k] + er[k]
        rows.append({"key": k, "label": pack.LABELS[k], "employee": ee[k], "employer": er[k], "total": total,
                     "paid": paid[k], "due": total - paid[k]})
    return {"period": period, "start": start, "end": end, "runs": [r.number for r in runs],
            "employees": len(employees), "gross": gross, "rows": rows,
            "total": sum((r["total"] for r in rows), ZERO), "due": sum((r["due"] for r in rows), ZERO)}


def employee_year(db: Session, year: int) -> list[dict]:
    pack = _pack(db)
    keys = pack.KEYS
    totals: dict[int, dict] = {}
    for run in runs_between(db, date(year, 1, 1), date(year, 12, 31)):
        for l in run.lines:
            t = totals.setdefault(l.employee_id, {"employee_id": l.employee_id, "name": l.employee.name,
                                                  "trn": l.employee.trn, "nis_number": l.employee.nis_number,
                                                  "gross": ZERO, "non_taxable": ZERO, "pension": ZERO, "net": ZERO,
                                                  **{k: ZERO for k in keys},
                                                  **{f"{k}_er": ZERO for k in keys}, "pay_periods": 0})
            t["gross"] += l.gross
            t["non_taxable"] += l.non_taxable
            t["net"] += l.net
            t["pay_periods"] += 1
            for d in l.deductions:
                if d["key"] in keys:
                    t[d["key"]] += Decimal(d["amount"])
                elif d["key"] == "pension":
                    t["pension"] += Decimal(d["amount"])
            for e in l.employer:
                if e["key"] in keys:
                    t[f"{e['key']}_er"] += Decimal(e["amount"])
    return sorted(totals.values(), key=lambda t: t["name"].lower())
