"""Stage 14b-1 routes: fixed assets, depreciation and loans."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from server.auth import current_user, get_db
from server.models import Account, DepreciationRun, FixedAsset, Loan, LoanPayment, User
from server.security.roles import require
from server.services import BusinessError, audit, get_or_404
from server.services import fixed_assets as fa
from server.services import loans as ls
from shared.schemas import DepreciationRunIn, DisposeIn, FixedAssetIn, LoanIn, LoanPaymentIn, VoidIn

router = APIRouter(prefix="/api", dependencies=[Depends(current_user)])


def _s(v):
    return None if v is None else (str(v) if isinstance(v, (Decimal, date)) else v)


def _asset(db: DbSession, a: FixedAsset, detail: bool = False) -> dict:
    acc = fa.money(fa.accumulated(db, a))
    out = {k: _s(getattr(a, k)) for k in ("id", "number", "name", "category", "serial_number", "location",
                                          "asset_account_id", "depreciation_account_id", "expense_account_id",
                                          "purchase_date", "cost", "salvage_value", "method", "life_months",
                                          "rate_percent", "depreciation_start", "opening_depreciation", "status",
                                          "disposal_date", "disposal_proceeds", "notes")}
    out.update(accumulated=str(acc), book_value=str(Decimal(a.cost) - acc))
    if detail:
        through = fa.month_end(a.disposal_date) if a.disposal_date else date(date.today().year + 30, 12, 31)
        out["schedule"] = [{k: _s(v) for k, v in r.items()} for r in fa.schedule(a, through, fa.posted(db, a))][:600]
    return out


@router.get("/fixed-assets")
def list_assets(db: DbSession = Depends(get_db), user: User = Depends(require("reports.view"))):
    return [_asset(db, a) for a in db.scalars(select(FixedAsset).order_by(FixedAsset.status, FixedAsset.number))]


@router.get("/fixed-assets/{aid}")
def get_asset(aid: int, db: DbSession = Depends(get_db), user: User = Depends(require("reports.view"))):
    return _asset(db, get_or_404(db, FixedAsset, aid, "Asset"), detail=True)


@router.post("/fixed-assets", status_code=201)
def add_asset(payload: FixedAssetIn, db: DbSession = Depends(get_db), user: User = Depends(require("journal.post"))):
    a = fa.create(db, payload.model_dump())
    audit.record(db, user, "create", "fixed_asset", a.id, f"Added fixed asset {a.number} {a.name} ({a.cost:,.2f})")
    db.commit()
    return _asset(db, a, detail=True)


@router.put("/fixed-assets/{aid}")
def change_asset(aid: int, payload: FixedAssetIn, db: DbSession = Depends(get_db),
                 user: User = Depends(require("journal.post"))):
    a = get_or_404(db, FixedAsset, aid, "Asset")
    data = payload.model_dump()
    if fa.posted(db, a):  # once depreciated, only descriptive details can change
        locked = ("cost", "salvage_value", "method", "life_months", "rate_percent", "depreciation_start",
                  "opening_depreciation", "asset_account_id", "depreciation_account_id", "expense_account_id",
                  "purchase_date")
        if any(_s(data[k]) != _s(getattr(a, k)) and not (k == "depreciation_start" and data[k] is None)
               and not (isinstance(getattr(a, k), Decimal) and Decimal(data[k] or 0) == getattr(a, k))
               for k in locked):
            raise BusinessError("Depreciation has been posted for this asset, so its cost, method and accounts "
                                "can't change. Undo the depreciation runs first.")
    for k, v in data.items():
        if v is not None or k in ("category", "serial_number", "location", "notes"):
            setattr(a, k, v)
    audit.record(db, user, "update", "fixed_asset", a.id, f"Changed fixed asset {a.number}")
    db.commit()
    return _asset(db, a, detail=True)


@router.get("/depreciation/due")
def depreciation_due(through: date, db: DbSession = Depends(get_db), user: User = Depends(require("reports.view"))):
    items = fa.due(db, through)
    return {"through": str(fa.month_end(through)), "total": str(sum((x[2] for x in items), Decimal("0"))),
            "months": len({x[1] for x in items}), "assets": len({x[0].id for x in items}),
            "lines": [{"asset": a.number, "name": a.name, "period_end": str(d), "amount": str(amt)} for a, d, amt in items]}


@router.post("/depreciation/run")
def depreciation_run(payload: DepreciationRunIn, db: DbSession = Depends(get_db),
                     user: User = Depends(require("journal.post"))):
    runs = fa.run(db, payload.through, user.id)
    total = sum((r.total for r in runs), Decimal("0"))
    audit.record(db, user, "create", "depreciation", runs[-1].id,
                 f"Posted depreciation up to {payload.through:%b %Y}: {total:,.2f}")
    db.commit()
    return {"runs": len(runs), "total": str(total)}


@router.get("/depreciation/runs")
def depreciation_runs(db: DbSession = Depends(get_db), user: User = Depends(require("reports.view"))):
    return [{"id": r.id, "period_end": str(r.period_end), "total": str(r.total), "status": r.status}
            for r in db.scalars(select(DepreciationRun).order_by(DepreciationRun.period_end.desc()))]


@router.post("/depreciation/undo")
def depreciation_undo(db: DbSession = Depends(get_db), user: User = Depends(require("journal.post"))):
    r = fa.undo_last_run(db)
    audit.record(db, user, "delete", "depreciation", r.id, f"Undid depreciation for {r.period_end:%b %Y}")
    db.commit()
    return {"period_end": str(r.period_end), "total": str(r.total)}


@router.post("/fixed-assets/{aid}/dispose")
def dispose_asset(aid: int, payload: DisposeIn, db: DbSession = Depends(get_db),
                  user: User = Depends(require("journal.post"))):
    a = get_or_404(db, FixedAsset, aid, "Asset")
    fa.dispose(db, a, payload.disposal_date, payload.proceeds, payload.account_id, user.id)
    audit.record(db, user, "update", "fixed_asset", a.id, f"Disposed of {a.number} {a.name} for {payload.proceeds:,.2f}")
    db.commit()
    return _asset(db, a, detail=True)


# -- loans ------------------------------------------------------------------------------------

def _loan(db: DbSession, l: Loan, detail: bool = False) -> dict:
    out = {k: _s(getattr(l, k)) for k in ("id", "number", "name", "lender", "vendor_id", "liability_account_id",
                                          "interest_account_id", "principal", "annual_rate", "start_date",
                                          "first_payment_date", "term_months", "payment_amount", "opening_balance",
                                          "status", "notes")}
    nxt = ls.next_payment_date(l)
    out.update(balance=str(ls.balance(l)), next_payment=_s(nxt), interest_due=str(ls.interest_due(l)),
               paid_interest=str(sum((Decimal(p.interest) for p in l.payments if p.status == "posted"), Decimal("0"))))
    if detail:
        out["schedule"] = [{k: _s(v) for k, v in r.items()} for r in ls.schedule(l)]
        out["payments"] = [{"id": p.id, "date": str(p.payment_date), "amount": str(p.amount), "interest": str(p.interest),
                            "principal": str(p.principal), "reference": p.reference, "status": p.status}
                           for p in l.payments]
    return out


@router.get("/loans")
def list_loans(db: DbSession = Depends(get_db), user: User = Depends(require("reports.view"))):
    return [_loan(db, l) for l in db.scalars(select(Loan).order_by(Loan.status, Loan.number))]


@router.get("/loans/{lid}")
def get_loan(lid: int, db: DbSession = Depends(get_db), user: User = Depends(require("reports.view"))):
    return _loan(db, get_or_404(db, Loan, lid, "Loan"), detail=True)


@router.post("/loans", status_code=201)
def add_loan(payload: LoanIn, db: DbSession = Depends(get_db), user: User = Depends(require("journal.post"))):
    data = payload.model_dump()
    received = data.pop("received_into_account_id")
    l = ls.create(db, data, received, user.id)
    audit.record(db, user, "create", "loan", l.id, f"Added loan {l.number} {l.name} ({l.principal:,.2f})")
    db.commit()
    return _loan(db, l, detail=True)


@router.post("/loans/{lid}/payments", status_code=201)
def pay_loan(lid: int, payload: LoanPaymentIn, db: DbSession = Depends(get_db),
             user: User = Depends(require("journal.post"))):
    l = get_or_404(db, Loan, lid, "Loan")
    p = ls.pay(db, l, payload.payment_date, payload.amount, payload.account_id, payload.interest, payload.reference,
               user.id)
    audit.record(db, user, "create", "loan_payment", p.id,
                 f"Paid {p.amount:,.2f} on loan {l.number} ({p.interest:,.2f} interest)")
    db.commit()
    return _loan(db, l, detail=True)


@router.post("/loan-payments/{pid}/void")
def void_loan_payment(pid: int, payload: VoidIn, db: DbSession = Depends(get_db),
                      user: User = Depends(require("journal.post"))):
    p = get_or_404(db, LoanPayment, pid, "Loan payment")
    ls.void_payment(db, p, payload.reason)
    audit.record(db, user, "delete", "loan_payment", p.id, f"Voided a loan payment: {payload.reason}")
    db.commit()
    return _loan(db, get_or_404(db, Loan, p.loan_id, "Loan"), detail=True)
