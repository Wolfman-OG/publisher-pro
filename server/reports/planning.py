"""Stage 14a reports: job profitability, one job's profit and loss, budget
against actual (with a year-end forecast), and the cash-flow forecast."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from server.models import Account, Budget, Job
from server.reports.engine import Col, Report, ZERO, company_name, period_label, report
from server.services import BusinessError
from server.services import budgets as bsvc
from server.services import forecasts
from server.services.job_costing import figures


def _hours(v: Decimal) -> str:
    return f"{Decimal(v).normalize():f}"


def _pct(part: Decimal, whole: Decimal) -> Optional[Decimal]:
    return (part / whole * 100).quantize(Decimal("0.1")) if whole else None


@report("job_profitability", "Job Profitability", "Planning",
        "What each job has earned and cost so far, against its estimate.", ["as_of"])
def job_profitability(db: Session, as_of: date) -> Report:
    rep = Report("job_profitability", "Job Profitability", f"To {as_of:%d %B %Y}",
                 [Col("job", "Job"), Col("customer", "Customer"), Col("income", "Income", "money"),
                  Col("costs", "Costs", "money"), Col("labour", "Labour", "money"), Col("profit", "Profit", "money"),
                  Col("margin", "Margin", "percent"), Col("est_income", "Estimated income", "money"),
                  Col("est_profit", "Estimated profit", "money")],
                 params={"as_of": as_of}, company=company_name(db))
    tot = dict(income=ZERO, costs=ZERO, labour=ZERO, profit=ZERO, est_income=ZERO, est_profit=ZERO)
    figs = figures(db, as_of)
    for status, label in (("active", "Active jobs"), ("closed", "Closed jobs")):
        group = [f for f in figs.values() if f.job.status == status]
        if not group:
            continue
        rep.add("section", 0, None, job=label)
        for f in group:
            est_profit = Decimal(f.job.estimated_income) - Decimal(f.job.estimated_cost)
            rep.add("normal", 1, {"type": "job", "id": f.job.id}, job=f.job.name, customer=f.job.customer.name,
                    income=f.income, costs=f.costs, labour=f.labour, profit=f.profit, margin=f.margin,
                    est_income=f.job.estimated_income or None, est_profit=est_profit if f.job.estimated_income else None)
            for k, v in (("income", f.income), ("costs", f.costs), ("labour", f.labour), ("profit", f.profit),
                         ("est_income", Decimal(f.job.estimated_income)), ("est_profit", est_profit)):
                tot[k] += v
    rep.add("total", 0, None, job="Total", **tot, margin=_pct(tot["profit"], tot["income"]))
    rep.notes.append("Income and costs are from the books: invoices, sales receipts and credit notes for the job, and "
                     "bills, cheques and journal lines charged to it. Labour is timesheet hours at each person's pay "
                     "rate (employer contributions not included). Double-click a job for its details.")
    return rep


@report("job_detail", "Job Profit and Loss", "Planning", "Everything earned and spent on one job.",
        ["as_of", "job"])
def job_detail(db: Session, as_of: date, job_id: Optional[int] = None) -> Report:
    from server.services.banking import describe, prefetch

    job = db.get(Job, job_id) if job_id else db.scalar(select(Job).order_by(Job.status, Job.name).limit(1))
    if job is None:
        raise BusinessError("Choose a job (Lists > Jobs)")
    f = figures(db, as_of, [job.id], detail=True)[job.id]
    rep = Report("job_detail", "Job Profit and Loss", f"{job.name} ({job.customer.name}) to {as_of:%d %B %Y}",
                 [Col("date", "Date", "date"), Col("document", "Document"), Col("detail", "Account / person"),
                  Col("amount", "Amount", "money")], params={"as_of": as_of, "job_id": job.id}, company=company_name(db))
    cache: dict = {}
    prefetch(db, [e for e, *_ in f.income_lines + f.cost_lines], cache)

    def lines(title, rows, total):
        rep.add("section", 0, None, document=title)
        for entry, acc, line, amt in rows:
            info = describe(db, entry, cache)
            rep.add("normal", 1, {"type": "entry", "id": entry.id, "source_type": entry.source_type,
                                  "source_id": entry.source_id}, date=entry.entry_date,
                    document=f"{info['type']} {info['cheque_number'] or info['number']}",
                    detail=f"{acc.code} {acc.name}" + (f" - {info['payee']}" if info.get("payee") else ""), amount=amt)
        rep.add("subtotal", 0, None, document=f"Total {title.lower()}", amount=total)

    lines("Income", f.income_lines, f.income)
    lines("Costs", f.cost_lines, f.costs)
    rep.add("section", 0, None, document="Labour")
    for t, emp, cost in f.labour_lines:
        hrs = Decimal(t.hours) + Decimal(t.overtime_hours)
        rep.add("normal", 1, None, date=t.work_date, document=f"{_hours(hrs)} hours" + (" (incl. overtime)" if t.overtime_hours else ""),
                detail=emp.name, amount=cost)
    rep.add("subtotal", 0, None, document="Total labour", detail=f"{_hours(f.hours)} hours", amount=f.labour)
    rep.add("total", 0, None, document="Profit", detail=f"margin {f.margin}%" if f.margin is not None else "", amount=f.profit)
    if job.estimated_income or job.estimated_cost:
        est = Decimal(job.estimated_income) - Decimal(job.estimated_cost)
        rep.add("section", 0, None, document="Against the estimate")
        rep.add("normal", 1, None, document="Estimated income", amount=job.estimated_income)
        rep.add("normal", 1, None, document="Estimated cost", amount=job.estimated_cost)
        rep.add("normal", 1, None, document="Estimated profit", amount=est)
        rep.add("normal", 1, None, document="Cost so far, as a share of the estimate",
                detail=f"{_pct(f.total_cost, Decimal(job.estimated_cost))}%" if job.estimated_cost else "")
    return rep


@report("budget_vs_actual", "Budget vs Actual", "Planning",
        "Income and expenses against the budget, with a forecast for the year.", ["date_range", "budget"])
def budget_vs_actual(db: Session, date_from: date, date_to: date, budget_id: Optional[int] = None) -> Report:
    from server.reports.engine import balances

    budget = db.get(Budget, budget_id) if budget_id else bsvc.default_budget(db, date_from)
    if budget is None:
        raise BusinessError("There's no budget yet. Make one in Accounting > Budgets.")
    fy_start, fy_end = bsvc.year_bounds(db, budget.fiscal_year)
    rep = Report("budget_vs_actual", "Budget vs Actual", f"{budget.name}: {period_label(date_from, date_to)}",
                 [Col("account", "Account"), Col("actual", "Actual", "money"), Col("budget", "Budget", "money"),
                  Col("difference", "Over / under budget", "money"), Col("pct", "% of budget", "percent"),
                  Col("year_budget", "Budget for the year", "money"), Col("forecast", "Year-end forecast", "money")],
                 params={"date_from": date_from, "date_to": date_to, "budget_id": budget.id}, company=company_name(db))
    actual = balances(db, date_from, date_to)
    ytd = balances(db, fy_start, min(date_to, fy_end))
    in_period = bsvc.amount_in(db, budget, date_from, date_to)
    year = bsvc.amount_in(db, budget, fy_start, fy_end)
    rest = (bsvc.amount_in(db, budget, max(date_to + timedelta(days=1), fy_start), fy_end)
            if date_to < fy_end else {})
    accounts = list(db.scalars(select(Account).where(Account.type.in_(("income", "expense"))).order_by(Account.code)))
    net = {k: ZERO for k in ("actual", "budget", "year_budget", "forecast")}
    for typ, title in (("income", "Income"), ("expense", "Expenses")):
        sign = -1 if typ == "income" else 1
        tot = {k: ZERO for k in net}
        rows = []
        for a in accounts:
            if a.type != typ:
                continue
            act = sign * actual.get(a.id, ZERO) + ZERO   # + ZERO turns -0.00 into 0.00
            bud = in_period.get(a.id, ZERO)
            yb = year.get(a.id, ZERO)
            fc = sign * ytd.get(a.id, ZERO) + rest.get(a.id, ZERO) + ZERO
            if not (act or bud or yb or fc):
                continue
            rows.append((a, act, bud, yb, fc))
            for k, v in (("actual", act), ("budget", bud), ("year_budget", yb), ("forecast", fc)):
                tot[k] += v
        if not rows:
            continue
        rep.add("section", 0, None, account=title)
        for a, act, bud, yb, fc in rows:
            rep.add("normal", 1, {"type": "account", "id": a.id}, account=f"{a.code} {a.name}", actual=act, budget=bud,
                    difference=act - bud, pct=_pct(act, bud), year_budget=yb, forecast=fc)
        rep.add("subtotal", 0, None, account=f"Total {title.lower()}", actual=tot["actual"], budget=tot["budget"],
                difference=tot["actual"] - tot["budget"], pct=_pct(tot["actual"], tot["budget"]),
                year_budget=tot["year_budget"], forecast=tot["forecast"])
        for k in net:
            net[k] += tot[k] if typ == "income" else -tot[k]
    rep.add("total", 0, None, account="Net profit", actual=net["actual"], budget=net["budget"],
            difference=net["actual"] - net["budget"], pct=_pct(net["actual"], net["budget"]),
            year_budget=net["year_budget"], forecast=net["forecast"])
    rep.notes.append(f"Year-end forecast: actual from {fy_start:%d %b %Y} to {min(date_to, fy_end):%d %b %Y}, plus the "
                     "budget for the rest of the financial year. For expenses, over budget is a positive difference.")
    return rep


@report("cash_flow_forecast", "Cash Flow Forecast", "Planning",
        "Money expected in and out each week for the next 13 weeks.", ["as_of"])
def cash_flow_forecast(db: Session, as_of: date) -> Report:
    f = forecasts.forecast(db, as_of)
    weeks = f["weeks"]
    cols = [Col("line", "")] + [Col(f"w{i}", f"To {e:%d %b}", "money") for i, e in enumerate(weeks)] + \
        [Col("total", "13 weeks", "money")]
    rep = Report("cash_flow_forecast", "Cash Flow Forecast", f"13 weeks from {f['start']:%d %B %Y}", cols,
                 params={"as_of": as_of}, company=company_name(db))
    n = len(weeks)

    def row(style, label, values, total=True):
        cells = {f"w{i}": v for i, v in enumerate(values)}
        if total:
            cells["total"] = sum(values, ZERO)
        rep.add(style, 0 if style != "normal" else 1, None, line=label, **cells)

    opening = f["opening"]
    order_in = ["Customers' invoices", "Recurring invoices"]
    order_out = ["Suppliers' bills", "Payroll (net pay)", "Statutory deductions (S01)", "Loan payments"]
    net = [ZERO] * n
    rep.add("section", 0, None, line="Money in")
    for k in order_in:
        vals = f["rows"].get(k, [ZERO] * n)
        row("normal", k, vals)
        net = [a + b for a, b in zip(net, vals)]
    rep.add("section", 0, None, line="Money out")
    for k in order_out:
        vals = f["rows"].get(k, [ZERO] * n)
        row("normal", k, vals)
        net = [a + b for a, b in zip(net, vals)]
    row("subtotal", "Net cash flow", net)
    balance, closing, starts = opening, [], []
    for v in net:
        starts.append(balance)
        balance += v
        closing.append(balance)
    row("normal", "Cash at the start of the week", starts, total=False)
    row("total", "Cash at the end of the week", closing, total=False)
    low = min(closing) if closing else opening
    rep.notes.append(f"Starts with {opening:,.2f} in the bank and cash accounts on {as_of:%d %b %Y}. Overdue invoices "
                     "and bills are counted in the first week. Payroll repeats each frequency's last pay run; "
                     "statutory deductions repeat last month's, due on the 14th. GCT and other payments aren't included.")
    if low < 0:
        rep.notes.append(f"Cash is forecast to go below zero (lowest {low:,.2f}).")
    return rep
