"""Stage 14b-2 reports: foreign currency balances and exchange gains and losses."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy.orm import Session

from server.reports.engine import Col, Report, ZERO, company_name, period_label, report
from server.services import currency

KINDS = {"bank": "Bank and cash accounts", "receivable": "Customers (owed to us)", "payable": "Suppliers (we owe)"}


@report("foreign_balances", "Foreign Currency Balances", "Financial",
        "Open balances in other currencies: their value in the books and at the latest rates.", ["as_of"])
def foreign_balances(db: Session, as_of: date) -> Report:
    p = currency.revaluation_preview(db, as_of)
    rep = Report("foreign_balances", "Foreign Currency Balances", f"As of {as_of:%d %B %Y}",
                 [Col("name", "Name"), Col("currency", "Currency"), Col("foreign", "Foreign amount", "money"),
                  Col("booked", "In the books", "money"), Col("rate", "Rate"), Col("value", "At this rate", "money"),
                  Col("gain", "Unrealised gain (loss)", "money")],
                 params={"as_of": as_of}, company=company_name(db))
    total = ZERO
    for kind, label in KINDS.items():
        rows = [r for r in p["rows"] if r["kind"] == kind]
        if not rows:
            continue
        rep.add("section", 0, None, name=label)
        sub = ZERO
        for r in rows:
            link = ({"type": "customer", "id": r["customer_id"]} if r["customer_id"] else
                    {"type": "account", "id": r["account_id"]} if r["account_id"] else None)
            rep.add("normal", 1, link, name=r["name"], currency=r["currency"], foreign=r["foreign"], booked=r["booked"],
                    rate=f"{Decimal(r['rate']).normalize():f}" if r["rate"] else "no rate", value=r["value"],
                    gain=r["gain"])
            sub += r["gain"] or ZERO
        rep.add("subtotal", 0, None, name=f"Total {label.split(' (')[0].lower()}", gain=sub)
        total += sub
    rep.add("total", 0, None, name="Total unrealised gain (loss)", gain=total)
    rep.notes.append("Rates are the latest saved on or before the date (Lists > Currencies). "
                     "Accounting > Revalue Foreign Currency posts these differences.")
    if p["missing"]:
        rep.notes.append("No rate saved for " + ", ".join(p["missing"]) + ".")
    return rep


@report("exchange_gains", "Exchange Gains and Losses", "Financial",
        "Realised gains and losses on foreign payments, and revaluations, in a period.", ["date_range"])
def exchange_gains(db: Session, date_from: date, date_to: date) -> Report:
    rep = Report("exchange_gains", "Exchange Gains and Losses", period_label(date_from, date_to),
                 [Col("date", "Date", "date"), Col("kind", "Kind"), Col("number", "Entry"),
                  Col("description", "Description"), Col("gain", "Gain (loss)", "money")],
                 params={"date_from": date_from, "date_to": date_to}, company=company_name(db))
    rows = currency.gains_and_losses(db, date_from, date_to)
    sums = {"Realised": ZERO, "Unrealised": ZERO}
    for r in rows:
        rep.add("normal", 0, {"type": "entry", "id": r["entry_id"]}, date=r["date"], kind=r["kind"],
                number=r["number"], description=r["description"], gain=r["gain"])
        sums[r["kind"]] += r["gain"]
    for k, v in sums.items():
        rep.add("subtotal", 0, None, description=f"Total {k.lower()}", gain=v)
    rep.add("total", 0, None, description="Total", gain=sums["Realised"] + sums["Unrealised"])
    rep.notes.append("Unrealised revaluations are reversed the next day, so a revaluation and its reversal "
                     "in the same period cancel out.")
    return rep
