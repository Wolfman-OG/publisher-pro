"""Stage 14a routes: budgets."""

from __future__ import annotations

from decimal import Decimal

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from server.auth import current_user, get_db
from server.models import Account, Budget, User
from server.security.roles import require
from server.services import BusinessError, audit, get_or_404
from server.services import budgets as bsvc
from shared.schemas import BudgetIn, BudgetUpdateIn

router = APIRouter(prefix="/api", dependencies=[Depends(current_user)])


def _summary(db: DbSession, b: Budget) -> dict:
    start, end = bsvc.year_bounds(db, b.fiscal_year)
    income = sum((Decimal(l.amount) for l in b.lines if l.account_id in _ids(db, "income")), Decimal("0"))
    expense = sum((Decimal(l.amount) for l in b.lines if l.account_id in _ids(db, "expense")), Decimal("0"))
    return {"id": b.id, "name": b.name, "fiscal_year": b.fiscal_year, "notes": b.notes, "is_active": b.is_active,
            "start": start.isoformat(), "end": end.isoformat(), "income": str(income), "expenses": str(expense),
            "profit": str(income - expense)}


def _ids(db: DbSession, typ: str) -> set[int]:
    return set(db.scalars(select(Account.id).where(Account.type == typ)))


def _full(db: DbSession, b: Budget) -> dict:
    g = bsvc.grid(db, b)
    actual = bsvc.actuals_by_month(db, b.fiscal_year - 1)
    months = [bsvc.month_start(db, b.fiscal_year, m).strftime("%b %Y") for m in range(1, 13)]
    rows = []
    for a in db.scalars(select(Account).where(Account.type.in_(bsvc.BUDGET_TYPES)).order_by(Account.code)):
        if not a.is_active and a.id not in g:
            continue
        vals = g.get(a.id, [Decimal("0")] * 12)
        rows.append({"account_id": a.id, "code": a.code, "name": a.name, "type": a.type,
                     "months": [str(v) for v in vals], "total": str(sum(vals, Decimal("0"))),
                     "last_year": str(sum(actual.get(a.id, [Decimal("0")] * 12), Decimal("0")))})
    return {**_summary(db, b), "months": months, "rows": rows}


@router.get("/budgets")
def list_budgets(db: DbSession = Depends(get_db), user: User = Depends(require("reports.view"))):
    return [_summary(db, b) for b in db.scalars(select(Budget).order_by(Budget.fiscal_year.desc(), Budget.name))]


@router.get("/budgets/{bid}")
def get_budget(bid: int, db: DbSession = Depends(get_db), user: User = Depends(require("reports.view"))):
    return _full(db, get_or_404(db, Budget, bid, "Budget"))


@router.post("/budgets", status_code=201)
def create_budget(payload: BudgetIn, db: DbSession = Depends(get_db), user: User = Depends(require("budgets.edit"))):
    b = bsvc.create(db, payload.name, payload.fiscal_year, payload.copy_from, payload.increase_percent,
                    payload.from_budget_id)
    audit.record(db, user, "create", "budget", b.id, f"Made budget {b.name} ({b.fiscal_year})")
    db.commit()
    return _full(db, b)


@router.put("/budgets/{bid}")
def update_budget(bid: int, payload: BudgetUpdateIn, db: DbSession = Depends(get_db),
                  user: User = Depends(require("budgets.edit"))):
    b = get_or_404(db, Budget, bid, "Budget")
    if payload.name is not None:
        b.name = payload.name.strip()
    if payload.notes is not None:
        b.notes = payload.notes.strip() or None
    if payload.is_active is not None:
        b.is_active = payload.is_active
    if payload.rows is not None:
        bsvc.save_grid(db, b, [r.model_dump() for r in payload.rows])
    audit.record(db, user, "update", "budget", b.id, f"Changed budget {b.name}")
    db.commit()
    return _full(db, b)


@router.delete("/budgets/{bid}")
def delete_budget(bid: int, db: DbSession = Depends(get_db), user: User = Depends(require("budgets.edit"))):
    b = get_or_404(db, Budget, bid, "Budget")
    audit.record(db, user, "delete", "budget", b.id, f"Deleted budget {b.name}")
    db.delete(b)
    db.commit()
    return {"ok": True}
