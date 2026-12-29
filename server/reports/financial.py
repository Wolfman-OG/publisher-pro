"""Financial statements: profit and loss, balance sheet, cash flow, trial
balance and general ledger."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from server.models import Account, JournalEntry, JournalLine
from server.reports.engine import (ZERO, Col, Report, accounts, balances, change_pct, company_name, fiscal_year_start,
                                   period_label, previous_period, previous_year, report)

INCOME_SIGN = {"income": -1, "other_income": -1, "cost_of_sales": 1, "expense": 1, "other_expense": 1}
PL_SECTIONS = [("Income", ("income",)), ("Cost of sales", ("cost_of_sales",)), ("Expenses", ("expense",)),
               ("Other income", ("other_income",)), ("Other expenses", ("other_expense",))]


def _pl_amounts(db: Session, date_from: date, date_to: date) -> dict[int, Decimal]:
    """Each income/expense account's amount, shown positive the way it normally reads."""
    bal = balances(db, date_from, date_to)
    out = {}
    for a in accounts(db):
        if a.subtype in INCOME_SIGN:
            out[a.id] = bal.get(a.id, ZERO) * INCOME_SIGN[a.subtype]
    return out


def net_income(db: Session, date_from: Optional[date], date_to: date) -> Decimal:
    bal = balances(db, date_from, date_to)
    total = ZERO
    for a in accounts(db):
        if a.type in ("income", "expense"):
            total -= bal.get(a.id, ZERO)  # income credits raise profit, expense debits lower it
    return total


@report("profit_and_loss", "Profit and Loss", "Financial",
        "Income, costs and expenses for a period, and the profit or loss.", ["date_range", "compare"])
def profit_and_loss(db: Session, date_from: date, date_to: date, compare: str = "none") -> Report:
    cols = [Col("name", "Account"), Col("amount", period_label(date_from, date_to), "money")]
    other = None
    if compare in ("previous_period", "previous_year"):
        cf, ct = (previous_period(date_from, date_to) if compare == "previous_period"
                  else (previous_year(date_from), previous_year(date_to)))
        other = _pl_amounts(db, cf, ct)
        cols += [Col("compare", period_label(cf, ct), "money"), Col("change", "Change %", "percent")]
    now = _pl_amounts(db, date_from, date_to)
    rep = Report("profit_and_loss", "Profit and Loss", period_label(date_from, date_to), cols,
                 params={"date_from": date_from, "date_to": date_to, "compare": compare}, company=company_name(db))
    by_sub: dict[str, list[Account]] = {}
    for a in accounts(db):
        if a.subtype in INCOME_SIGN:
            by_sub.setdefault(a.subtype, []).append(a)
    totals: dict[str, tuple[Decimal, Decimal]] = {}

    def line(style, name, amt, cmp=None, level=0, link=None):
        cells = {"name": name, "amount": amt}
        if other is not None:
            cells["compare"] = cmp
            cells["change"] = change_pct(amt, cmp) if cmp is not None else None
        rep.add(style, level, link, **cells)

    for title, subs in PL_SECTIONS:
        accs = [a for s in subs for a in by_sub.get(s, [])
                if now.get(a.id, ZERO) != 0 or (other and other.get(a.id, ZERO) != 0)]
        t_now = sum((now.get(a.id, ZERO) for a in accs), ZERO)
        t_cmp = sum((other.get(a.id, ZERO) for a in accs), ZERO) if other is not None else None
        totals[title] = (t_now, t_cmp or ZERO)
        if accs:
            rep.add("section", 0, None, name=title)
            for a in accs:
                line("normal", f"{a.code}  {a.name}", now.get(a.id, ZERO),
                     other.get(a.id, ZERO) if other is not None else None, 1, {"type": "account", "id": a.id})
            line("subtotal", f"Total {title.lower()}", t_now, t_cmp)
        if title == "Cost of sales":
            g = totals["Income"][0] - totals["Cost of sales"][0]
            gc = totals["Income"][1] - totals["Cost of sales"][1]
            line("total", "Gross profit", g, gc if other is not None else None)
        if title == "Expenses":
            o = totals["Income"][0] - totals["Cost of sales"][0] - t_now
            oc = totals["Income"][1] - totals["Cost of sales"][1] - totals["Expenses"][1]
            line("total", "Operating profit", o, oc if other is not None else None)
    n = (totals["Income"][0] - totals["Cost of sales"][0] - totals["Expenses"][0] + totals["Other income"][0]
         - totals["Other expenses"][0])
    nc = (totals["Income"][1] - totals["Cost of sales"][1] - totals["Expenses"][1] + totals["Other income"][1]
          - totals["Other expenses"][1])
    line("total", "Net profit" if n >= 0 else "Net loss", n, nc if other is not None else None)
    return rep


BS_GROUPS = [
    ("Assets", [("Current assets", ("bank", "cash", "accounts_receivable", "inventory", "current_asset")),
                ("Fixed assets", ("fixed_asset",)), ("Other assets", ("other_asset",))], 1),
    ("Liabilities", [("Current liabilities", ("accounts_payable", "tax_payable", "current_liability")),
                     ("Long-term liabilities", ("long_term_liability",))], -1),
]


@report("balance_sheet", "Balance Sheet", "Financial",
        "What the business owns and owes, and the owner's equity, on a date.", ["as_of"])
def balance_sheet(db: Session, as_of: date) -> Report:
    bal = balances(db, None, as_of)
    fy = fiscal_year_start(db, as_of)
    rep = Report("balance_sheet", "Balance Sheet", f"As of {as_of:%d %B %Y}",
                 [Col("name", "Account"), Col("amount", "Amount", "money")], params={"as_of": as_of},
                 company=company_name(db))
    accs = accounts(db)
    grand = {}
    for title, groups, sign in BS_GROUPS:
        rep.add("section", 0, None, name=title)
        total = ZERO
        for gtitle, subs in groups:
            rows = [a for a in accs if a.subtype in subs and bal.get(a.id, ZERO) != 0]
            if not rows:
                continue
            rep.add("section", 1, None, name=gtitle)
            sub = ZERO
            for a in rows:
                amt = bal.get(a.id, ZERO) * sign
                sub += amt
                rep.add("normal", 2, {"type": "account", "id": a.id}, name=f"{a.code}  {a.name}", amount=amt)
            rep.add("subtotal", 1, None, name=f"Total {gtitle.lower()}", amount=sub)
            total += sub
        rep.add("total", 0, None, name=f"Total {title.lower()}", amount=total)
        grand[title] = total
    # Equity: equity accounts, retained earnings (plus profit of earlier years not yet closed), this year's profit.
    rep.add("section", 0, None, name="Equity")
    equity = ZERO
    for a in accs:
        if a.subtype == "equity" and bal.get(a.id, ZERO) != 0:
            amt = -bal.get(a.id, ZERO)
            equity += amt
            rep.add("normal", 1, {"type": "account", "id": a.id}, name=f"{a.code}  {a.name}", amount=amt)
    retained = -sum((bal.get(a.id, ZERO) for a in accs if a.subtype == "retained_earnings"), ZERO)
    retained += net_income(db, None, fy - timedelta(days=1))
    this_year = net_income(db, fy, as_of)
    rep.add("normal", 1, None, name="Retained earnings", amount=retained)
    rep.add("normal", 1, None, name=f"Net income since {fy:%d %b %Y}", amount=this_year)
    equity += retained + this_year
    rep.add("total", 0, None, name="Total equity", amount=equity)
    rep.add("total", 0, None, name="Total liabilities and equity", amount=grand["Liabilities"] + equity)
    if grand["Assets"] != grand["Liabilities"] + equity:
        rep.notes.append("Assets don't equal liabilities plus equity; please report this.")
    return rep


@report("cash_flow", "Cash Flow", "Financial",
        "Where cash came from and went: operations, investing and financing (indirect method).", ["date_range"])
def cash_flow(db: Session, date_from: date, date_to: date) -> Report:
    moves = balances(db, date_from, date_to)
    accs = accounts(db)
    rep = Report("cash_flow", "Statement of Cash Flows", period_label(date_from, date_to),
                 [Col("name", "Item"), Col("amount", "Amount", "money")],
                 params={"date_from": date_from, "date_to": date_to}, company=company_name(db))
    n = net_income(db, date_from, date_to)
    sections = [
        ("Operating activities", ("accounts_receivable", "inventory", "current_asset", "other_asset",
                                  "accounts_payable", "tax_payable", "current_liability")),
        ("Investing activities", ("fixed_asset",)),
        ("Financing activities", ("long_term_liability", "equity", "retained_earnings")),
    ]
    total = ZERO
    for title, subs in sections:
        rep.add("section", 0, None, name=title)
        sub = ZERO
        if title == "Operating activities":
            rep.add("normal", 1, None, name="Net income", amount=n)
            sub += n
        for a in accs:
            m = moves.get(a.id, ZERO)
            if a.subtype in subs and m != 0:
                amt = -m  # more assets use cash; more liabilities or equity bring it in
                label = f"{'Increase' if (m > 0) == (a.type == 'asset') else 'Decrease'} in {a.name}"
                rep.add("normal", 1, {"type": "account", "id": a.id}, name=label, amount=amt)
                sub += amt
        rep.add("subtotal", 0, None, name=f"Net cash from {title.lower()}", amount=sub)
        total += sub
    cash_ids = [a.id for a in accs if a.subtype in ("bank", "cash")]
    opening = sum((v for k, v in balances(db, None, date_from - timedelta(days=1)).items() if k in cash_ids), ZERO)
    rep.add("total", 0, None, name="Net change in cash", amount=total)
    rep.add("normal", 0, None, name="Cash at the start", amount=opening)
    rep.add("total", 0, None, name="Cash at the end", amount=opening + total)
    actual = opening + sum((moves.get(i, ZERO) for i in cash_ids), ZERO)
    if actual != opening + total:
        rep.notes.append(f"Cash accounts show {actual:,.2f}; the difference is from entries between cash accounts "
                         "and accounts not classified above.")
    return rep


@report("trial_balance", "Trial Balance", "Financial", "Every account's debit or credit balance on a date.",
        ["as_of"])
def trial_balance(db: Session, as_of: date) -> Report:
    bal = balances(db, None, as_of)
    rep = Report("trial_balance", "Trial Balance", f"As of {as_of:%d %B %Y}",
                 [Col("code", "Code"), Col("name", "Account"), Col("debit", "Debit", "money"),
                  Col("credit", "Credit", "money")], params={"as_of": as_of}, company=company_name(db))
    td = tc = ZERO
    for a in accounts(db):
        v = bal.get(a.id, ZERO)
        if v == 0:
            continue
        d, c = (v, None) if v > 0 else (None, -v)
        td += d or ZERO
        tc += c or ZERO
        rep.add("normal", 0, {"type": "account", "id": a.id}, code=a.code, name=a.name, debit=d, credit=c)
    rep.add("total", 0, None, code="", name="Total", debit=td, credit=tc)
    return rep


@report("general_ledger", "General Ledger", "Financial",
        "Every entry in each account for a period, with running balances.", ["date_range", "account"])
def general_ledger(db: Session, date_from: date, date_to: date, account_id: Optional[int] = None) -> Report:
    from server.services.banking import describe

    rep = Report("general_ledger", "General Ledger", period_label(date_from, date_to),
                 [Col("date", "Date", "date"), Col("document", "Document"), Col("name", "Name / memo"),
                  Col("debit", "Debit", "money"), Col("credit", "Credit", "money"), Col("balance", "Balance", "money")],
                 params={"date_from": date_from, "date_to": date_to, "account_id": account_id},
                 company=company_name(db))
    opening = balances(db, None, date_from - timedelta(days=1))
    q = (select(JournalLine, JournalEntry).join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
         .where(JournalEntry.status == "posted", JournalEntry.entry_date.between(date_from, date_to))
         .order_by(JournalEntry.entry_date, JournalEntry.id, JournalLine.line_no))
    if account_id:
        q = q.where(JournalLine.account_id == account_id)
    by_acc: dict[int, list] = {}
    for line, entry in db.execute(q):
        by_acc.setdefault(line.account_id, []).append((line, entry))
    cache: dict = {}
    from server.services.banking import prefetch

    prefetch(db, [e for rows in by_acc.values() for _, e in rows], cache)
    for a in accounts(db):
        if account_id and a.id != account_id:
            continue
        rows = by_acc.get(a.id, [])
        start = opening.get(a.id, ZERO)
        if not rows and start == 0:
            continue
        rep.add("section", 0, {"type": "account", "id": a.id}, document=f"{a.code}  {a.name}")
        rep.add("normal", 1, None, date=date_from, document="Opening balance", balance=start)
        run, td, tc = start, ZERO, ZERO
        for line, entry in rows:
            info = describe(db, entry, cache)
            run += line.debit - line.credit
            td += line.debit
            tc += line.credit
            doc = f"{info['type']} {info['cheque_number'] or info['number']}"
            rep.add("normal", 1, {"type": "entry", "id": entry.id, "source_type": entry.source_type,
                                  "source_id": entry.source_id}, date=entry.entry_date, document=doc,
                    name=" - ".join(x for x in (info.get("payee"), line.description) if x),
                    debit=line.debit or None, credit=line.credit or None, balance=run)
        rep.add("subtotal", 0, None, document=f"Total {a.name}", debit=td, credit=tc, balance=run)
    return rep
