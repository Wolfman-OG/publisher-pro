"""Stage 14b-1 reports: fixed asset register, depreciation, loans and a loan's schedule."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from server.models import DepreciationLine, DepreciationRun, FixedAsset, Loan
from server.reports.engine import Col, Report, ZERO, company_name, period_label, report
from server.services import BusinessError
from server.services import fixed_assets as fa
from server.services import loans as ls


@report("fixed_asset_register", "Fixed Asset Register", "Assets and loans",
        "Every asset: cost, depreciation so far and book value.", ["as_of"])
def fixed_asset_register(db: Session, as_of: date) -> Report:
    rep = Report("fixed_asset_register", "Fixed Asset Register", f"As of {as_of:%d %B %Y}",
                 [Col("number", "Number"), Col("name", "Asset"), Col("purchased", "Bought", "date"),
                  Col("method", "Method"), Col("cost", "Cost", "money"), Col("depreciation", "Depreciation", "money"),
                  Col("book_value", "Book value", "money")], params={"as_of": as_of}, company=company_name(db))
    assets = [a for a in db.scalars(select(FixedAsset).order_by(FixedAsset.category, FixedAsset.number))
              if a.purchase_date <= as_of and not (a.disposal_date and a.disposal_date <= as_of)]
    tot = {"cost": ZERO, "depreciation": ZERO}
    for cat in sorted({a.category or "Other" for a in assets}):
        rep.add("section", 0, None, number=cat)
        sub = {"cost": ZERO, "depreciation": ZERO}
        for a in [x for x in assets if (x.category or "Other") == cat]:
            acc = fa.accumulated(db, a, as_of)
            method = (f"Straight line, {a.life_months} months" if a.method == "straight_line"
                      else f"Reducing balance, {Decimal(a.rate_percent):g}%")
            rep.add("normal", 1, None, number=a.number, name=a.name, purchased=a.purchase_date, method=method,
                    cost=a.cost, depreciation=acc, book_value=Decimal(a.cost) - acc)
            sub["cost"] += Decimal(a.cost)
            sub["depreciation"] += acc
        rep.add("subtotal", 0, None, number=f"Total {cat.lower()}", cost=sub["cost"], depreciation=sub["depreciation"],
                book_value=sub["cost"] - sub["depreciation"])
        for k in tot:
            tot[k] += sub[k]
    rep.add("total", 0, None, number="Total", cost=tot["cost"], depreciation=tot["depreciation"],
            book_value=tot["cost"] - tot["depreciation"])
    rep.notes.append("Book depreciation. Capital allowances for income tax are worked out separately.")
    return rep


@report("depreciation_by_asset", "Depreciation", "Assets and loans",
        "Depreciation posted for each asset in a period.", ["date_range"])
def depreciation_by_asset(db: Session, date_from: date, date_to: date) -> Report:
    rep = Report("depreciation_by_asset", "Depreciation", period_label(date_from, date_to),
                 [Col("number", "Number"), Col("name", "Asset"), Col("category", "Category"),
                  Col("amount", "Depreciation", "money")],
                 params={"date_from": date_from, "date_to": date_to}, company=company_name(db))
    rows = db.execute(select(FixedAsset, DepreciationLine.amount)
                      .join(DepreciationLine, DepreciationLine.asset_id == FixedAsset.id)
                      .join(DepreciationRun, DepreciationRun.id == DepreciationLine.run_id)
                      .where(DepreciationRun.status == "posted",
                             DepreciationLine.period_end.between(date_from, date_to)))
    by: dict[int, list] = {}
    for a, amt in rows:
        by.setdefault(a.id, [a, ZERO])[1] += Decimal(amt)
    total = ZERO
    for a, amt in sorted(by.values(), key=lambda x: x[0].number):
        rep.add("normal", 0, None, number=a.number, name=a.name, category=a.category, amount=amt)
        total += amt
    rep.add("total", 0, None, number="Total", amount=total)
    return rep


@report("loans_summary", "Loans", "Assets and loans", "What's owed on each loan, and the next payment.", ["as_of"])
def loans_summary(db: Session, as_of: date) -> Report:
    rep = Report("loans_summary", "Loans", f"As of {as_of:%d %B %Y}",
                 [Col("number", "Number"), Col("name", "Loan"), Col("lender", "Lender"), Col("rate", "Rate", "percent"),
                  Col("owed", "Owed", "money"), Col("next", "Next payment", "date"), Col("payment", "Payment", "money"),
                  Col("interest", "Interest paid", "money")], params={"as_of": as_of}, company=company_name(db))
    total = ZERO
    for l in db.scalars(select(Loan).where(Loan.start_date <= as_of).order_by(Loan.status, Loan.number)):
        paid = [p for p in l.payments if p.status == "posted" and p.payment_date <= as_of]
        start = Decimal(l.opening_balance if l.opening_balance is not None else l.principal)
        owed = start - sum((Decimal(p.principal) for p in paid), ZERO)
        rep.add("normal", 0, {"type": "loan", "id": l.id}, number=l.number, name=l.name, lender=l.lender,
                rate=l.annual_rate, owed=owed, next=ls.next_payment_date(l), payment=l.payment_amount if owed else None,
                interest=sum((Decimal(p.interest) for p in paid), ZERO))
        total += owed
    rep.add("total", 0, None, number="Total", owed=total)
    return rep


@report("loan_schedule", "Loan Schedule", "Assets and loans", "Every payment on a loan: made and still to come.",
        ["loan"])
def loan_schedule(db: Session, loan_id: Optional[int] = None) -> Report:
    l = db.get(Loan, loan_id) if loan_id else db.scalar(select(Loan).order_by(Loan.status, Loan.number).limit(1))
    if l is None:
        raise BusinessError("There are no loans yet (Accounting > Loans)")
    rep = Report("loan_schedule", "Loan Schedule",
                 f"{l.number} {l.name}: {Decimal(l.annual_rate):g}% a year, {l.term_months} months",
                 [Col("no", "No."), Col("date", "Date", "date"), Col("payment", "Payment", "money"),
                  Col("interest", "Interest", "money"), Col("principal", "Principal", "money"),
                  Col("balance", "Owed after", "money"), Col("status", "")], params={"loan_id": l.id},
                 company=company_name(db))
    ti = tp = ZERO
    for r in ls.schedule(l):
        rep.add("normal", 0, None, no=str(r["no"]), date=r["date"], payment=r["payment"], interest=r["interest"],
                principal=r["principal"], balance=r["balance"], status="Paid" if r["paid"] else "")
        ti += r["interest"]
        tp += r["payment"]
    rep.add("total", 0, None, no="Total", payment=tp, interest=ti, principal=tp - ti)
    return rep
