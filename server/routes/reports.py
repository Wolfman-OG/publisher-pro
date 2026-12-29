"""Stage 10 report routes: the list of reports, each report as data, and
exports (PDF, Excel, CSV)."""

from __future__ import annotations

from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy.orm import Session as DbSession

from server.auth import current_user, get_db
from server.models import User
from server.reports import assets, currency, extras, financial, inventory2, inventory, payroll, planning, purchases, sales, tax  # noqa: F401  (registers the reports)
from server.reports.engine import REGISTRY
from server.reports.export import to_csv, to_pdf, to_xlsx
from server.security.roles import require
from server.services import BusinessError

router = APIRouter(prefix="/api/reports", dependencies=[Depends(current_user)])

ORDER = ["Financial", "Sales", "Purchases", "Inventory", "Tax", "Payroll", "Planning", "Assets and loans", "Mileage"]


def _allowed(user: User, d) -> bool:
    from server.security.roles import has

    return has(user, d.permission)


@router.get("")
def list_reports(user: User = Depends(current_user), db: DbSession = Depends(get_db)):
    from server.countries.profile import localize, of

    c = of(db)
    return sorted(({"key": d.key, "title": localize(d.title, c), "category": d.category,
                    "description": localize(d.description, c), "params": d.params}
                   for d in REGISTRY.values() if _allowed(user, d)),
                  key=lambda r: (ORDER.index(r["category"]) if r["category"] in ORDER else 99, r["title"]))


def _build(db: DbSession, key: str, date_from: Optional[date], date_to: Optional[date], as_of: Optional[date],
           compare: str, account_id: Optional[int], user: Optional[User] = None, job_id: Optional[int] = None,
           budget_id: Optional[int] = None, loan_id: Optional[int] = None, vendor_type_id: Optional[int] = None):
    d = REGISTRY.get(key)
    if d is None:
        raise HTTPException(404, "No such report")
    if user is not None and not _allowed(user, d):
        raise HTTPException(403, "Your role can't see this report. Ask an administrator.")
    today = date.today()
    kwargs = {}
    if "date_range" in d.params:
        date_from = date_from or today.replace(day=1)
        date_to = date_to or today
        if date_to < date_from:
            raise BusinessError("The end date is before the start date")
        kwargs.update(date_from=date_from, date_to=date_to)
    if "as_of" in d.params:
        kwargs["as_of"] = as_of or today
    if "compare" in d.params:
        kwargs["compare"] = compare
    if "account" in d.params:
        kwargs["account_id"] = account_id
    if "job" in d.params:
        kwargs["job_id"] = job_id
    if "budget" in d.params:
        kwargs["budget_id"] = budget_id
    if "loan" in d.params:
        kwargs["loan_id"] = loan_id
    if "vendor_type" in d.params:
        kwargs["vendor_type_id"] = vendor_type_id
    return localize_report(d.build(db, **kwargs), db)


def localize_report(rep, db: DbSession):
    """Outside Jamaica, GCT becomes VAT and TAJ the country's tax office in titles, columns, rows and notes."""
    from server.countries.profile import localize, of

    c = of(db)
    if c.code == "JM":
        return rep
    rep.title = localize(rep.title, c)
    for col in rep.columns:
        col.label = localize(col.label, c)
    for row in rep.rows:
        for k, v in row.cells.items():
            if isinstance(v, str):
                row.cells[k] = localize(v, c)
    rep.notes = [localize(n, c) for n in rep.notes]
    return rep


@router.get("/run/{key}")
def run_report(key: str, date_from: Optional[date] = None, date_to: Optional[date] = None,
               as_of: Optional[date] = None, compare: str = "none", account_id: Optional[int] = None,
               job_id: Optional[int] = None, budget_id: Optional[int] = None, loan_id: Optional[int] = None,
               vendor_type_id: Optional[int] = None, db: DbSession = Depends(get_db), user: User = Depends(require("reports.view"))):
    return _build(db, key, date_from, date_to, as_of, compare, account_id, user, job_id, budget_id, loan_id, vendor_type_id).to_dict()


@router.get("/export/{key}.{fmt}")
def export_report(key: str, fmt: str, date_from: Optional[date] = None, date_to: Optional[date] = None,
                  as_of: Optional[date] = None, compare: str = "none", account_id: Optional[int] = None,
               job_id: Optional[int] = None, budget_id: Optional[int] = None, loan_id: Optional[int] = None,
               vendor_type_id: Optional[int] = None, db: DbSession = Depends(get_db), user: User = Depends(require("reports.view"))):
    rep = _build(db, key, date_from, date_to, as_of, compare, account_id, user, job_id, budget_id, loan_id, vendor_type_id)
    name = f"{rep.title} {rep.subtitle}".replace("/", "-")
    if fmt == "pdf":
        return Response(to_pdf(rep), media_type="application/pdf",
                        headers={"Content-Disposition": f'inline; filename="{name}.pdf"'})
    if fmt == "xlsx":
        return Response(to_xlsx(rep), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="{name}.xlsx"'})
    if fmt == "csv":
        return Response(to_csv(rep), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="{name}.csv"'})
    raise HTTPException(404, "Unknown format")
