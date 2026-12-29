"""Stage 14c reports: intercompany balances, and mileage by vehicle and by customer."""

from __future__ import annotations

from collections import defaultdict
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from server.models import Customer, IntercompanyEntry, MileageTrip
from server.reports.engine import Col, Report, ZERO, company_name, period_label, report
from server.services import intercompany as ic
from server.services import mileage as ml


@report("intercompany_balances", "Intercompany Balances", "Financial",
        "What other companies in this install owe this one, and what it owes them.", ["as_of"])
def intercompany_balances(db: Session, as_of: date) -> Report:
    rep = Report("intercompany_balances", "Intercompany Balances", f"As of {as_of:%d %B %Y}",
                 [Col("name", "Company"), Col("entries", "Entries", "qty"), Col("owed_to_us", "They owe us", "money"),
                  Col("we_owe", "We owe them", "money")], params={"as_of": as_of}, company=company_name(db))
    owed = owe = ZERO
    for row in sorted(ic.balances(db, as_of).values(), key=lambda r: r["name"].lower()):
        b = row["balance"]
        rep.add("normal", 0, None, name=row["name"], entries=row["entries"], owed_to_us=b if b > 0 else None,
                we_owe=-b if b < 0 else None)
        owed += max(b, ZERO)
        owe += max(-b, ZERO)
    rep.add("total", 0, None, name="Total", owed_to_us=owed, we_owe=owe)
    rep.notes.append("Accounting > Intercompany shows whether each balance matches the other company's books.")
    return rep


def _trips(db: Session, date_from: date, date_to: date):
    return list(db.scalars(select(MileageTrip).where(MileageTrip.trip_date.between(date_from, date_to))
                           .order_by(MileageTrip.trip_date, MileageTrip.id)))


@report("mileage_by_vehicle", "Mileage by Vehicle", "Mileage",
        "Every trip in a period by vehicle: distance and its cost at the mileage rate.", ["date_range"])
def mileage_by_vehicle(db: Session, date_from: date, date_to: date) -> Report:
    rep = Report("mileage_by_vehicle", "Mileage by Vehicle", period_label(date_from, date_to),
                 [Col("name", "Vehicle / trip"), Col("date", "Date", "date"), Col("driver", "Driver"),
                  Col("customer", "Customer"), Col("distance", "Km", "qty"), Col("cost", "Cost at rate", "money")],
                 params={"date_from": date_from, "date_to": date_to}, company=company_name(db))
    by: dict[str, list] = defaultdict(list)
    for t in _trips(db, date_from, date_to):
        by[t.vehicle.name].append(t)
    km_all = cost_all = ZERO
    for name in sorted(by, key=str.lower):
        rep.add("section", 0, None, name=name)
        km = cost = ZERO
        for t in by[name]:
            c, _ = ml.value(db, t)
            cust = db.get(Customer, t.customer_id) if t.customer_id else None
            rep.add("normal", 1, None, name=t.purpose, date=t.trip_date, driver=t.driver or "",
                    customer=cust.name if cust else "", distance=t.distance, cost=c)
            km += t.distance
            cost += c or ZERO
        rep.add("subtotal", 0, None, name=f"Total {name}", distance=km, cost=cost)
        km_all += km
        cost_all += cost
    rep.add("total", 0, None, name="Total", distance=km_all, cost=cost_all)
    rep.notes.append("Cost uses the mileage cost rate in force on each trip's date (Accounting > Mileage > Rates).")
    return rep


@report("mileage_by_customer", "Mileage by Customer", "Mileage",
        "Trips for each customer and job in a period, with what's billable and what's been invoiced.", ["date_range"])
def mileage_by_customer(db: Session, date_from: date, date_to: date) -> Report:
    rep = Report("mileage_by_customer", "Mileage by Customer", period_label(date_from, date_to),
                 [Col("name", "Customer / trip"), Col("date", "Date", "date"), Col("vehicle", "Vehicle"),
                  Col("distance", "Km", "qty"), Col("billable", "Billable", "money"), Col("invoiced", "Invoiced")],
                 params={"date_from": date_from, "date_to": date_to}, company=company_name(db))
    by: dict = defaultdict(list)
    for t in _trips(db, date_from, date_to):
        by[t.customer_id].append(t)
    names = {c.id: c.name for c in db.scalars(select(Customer).where(Customer.id.in_([k for k in by if k])))}
    km_all = bill_all = ZERO
    for cid in sorted(by, key=lambda k: (k is None, names.get(k, "").lower())):
        rep.add("section", 0, {"type": "customer", "id": cid} if cid else None, name=names.get(cid, "No customer"))
        km = bill = ZERO
        for t in by[cid]:
            _, b = ml.value(db, t)
            b = b if t.billable else None
            inv = None
            if t.invoice_id:
                from server.models import Invoice

                inv = db.get(Invoice, t.invoice_id)
            rep.add("normal", 1, {"type": "invoice", "id": inv.id} if inv else None, name=t.purpose, date=t.trip_date,
                    vehicle=t.vehicle.name, distance=t.distance, billable=b,
                    invoiced=inv.number if inv else ("not yet" if t.billable else ""))
            km += t.distance
            bill += b or ZERO
        rep.add("subtotal", 0, None, name=f"Total {names.get(cid, 'no customer').lower()}", distance=km, billable=bill)
        km_all += km
        bill_all += bill
    rep.add("total", 0, None, name="Total", distance=km_all, billable=bill_all)
    return rep
