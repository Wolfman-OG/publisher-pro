"""Purchase reports: purchases by supplier and supplier balances by age."""

from __future__ import annotations

from collections import defaultdict
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from server.models import Bill, Expense, Vendor, VendorType
from server.reports.engine import ZERO, Col, Report, company_name, period_label, report
from server.services.vendors import BUCKETS, unpaid_bills


def _type_filter(db: Session, vendor_type_id) -> tuple:
    """(test for a vendor, label for the subtitle)."""
    if vendor_type_id is None:
        return (lambda v: True), ""
    if vendor_type_id == 0:
        return (lambda v: v is not None and v.vendor_type_id is None), " · suppliers with no type"
    t = db.get(VendorType, vendor_type_id)
    return (lambda v: v is not None and v.vendor_type_id == vendor_type_id), f" · {t.name if t else '?'}"


def _home(doc, amount):
    from server.services.currency import to_home

    return amount if not doc.currency else to_home(amount, doc.exchange_rate)


@report("purchases_by_vendor", "Purchases by Supplier", "Purchases",
        "Bills and expenses before GCT for each supplier or payee, grouped by supplier type.",
        ["date_range", "vendor_type"])
def purchases_by_vendor(db: Session, date_from: date, date_to: date, vendor_type_id=None) -> Report:
    keep, label = _type_filter(db, vendor_type_id)
    rep = Report("purchases_by_vendor", "Purchases by Supplier", period_label(date_from, date_to) + label,
                 [Col("name", "Supplier / payee"), Col("count", "Documents", "qty"),
                  Col("net", "Before GCT", "money"), Col("gct", "GCT", "money"), Col("total", "Total", "money")],
                 params={"date_from": date_from, "date_to": date_to, "vendor_type_id": vendor_type_id},
                 company=company_name(db))
    agg: dict[tuple, list] = defaultdict(lambda: [0, ZERO, ZERO])
    for b in db.scalars(select(Bill).where(Bill.status != "void", Bill.bill_date.between(date_from, date_to))):
        if not keep(b.vendor):
            continue
        a = agg[(b.vendor.vendor_type.name if b.vendor.vendor_type else "", "v", b.vendor_id, b.vendor.name)]
        a[0] += 1
        a[1] += _home(b, b.subtotal)
        a[2] += _home(b, b.tax_total)
    for e in db.scalars(select(Expense).where(Expense.status != "void", Expense.expense_date.between(date_from, date_to))):
        if vendor_type_id is not None and not keep(e.vendor):
            continue
        key = ((e.vendor.vendor_type.name if e.vendor.vendor_type else "", "v", e.vendor_id, e.vendor.name)
               if e.vendor_id else ("", "p", None, e.payee_name or ""))
        a = agg[key]
        a[0] += 1
        a[1] += _home(e, e.subtotal)
        a[2] += _home(e, e.tax_total)
    types = sorted({k[0] for k in agg}, key=lambda t: (t == "", t.lower()))
    grouped = len(types) > 1 or (types and types[0] != "")
    for t in types:
        items = sorted(((k, v) for k, v in agg.items() if k[0] == t), key=lambda kv: -kv[1][1])
        if grouped:
            rep.add("section", 0, None, name=t or "No type")
        for (_, kind, vid, name), (n, net, gct) in items:
            rep.add("normal", 1 if grouped else 0, {"type": "vendor", "id": vid} if vid else None, name=name, count=n,
                    net=net, gct=gct, total=net + gct)
        if grouped:
            net = sum((v[1] for _, v in items), ZERO)
            gct = sum((v[2] for _, v in items), ZERO)
            rep.add("subtotal", 0, None, name=f"Total {(t or 'no type').lower()}", count=sum(v[0] for _, v in items),
                    net=net, gct=gct, total=net + gct)
    rep.add("total", 0, None, name="Total", count=sum(a[0] for a in agg.values()),
            net=sum((a[1] for a in agg.values()), ZERO), gct=sum((a[2] for a in agg.values()), ZERO),
            total=sum((a[1] + a[2] for a in agg.values()), ZERO))
    return rep


@report("ap_ageing", "Supplier Balances by Age", "Purchases",
        "What is owed to each supplier, by how overdue it is.", ["as_of", "vendor_type"])
def ap_ageing(db: Session, as_of: date, vendor_type_id=None) -> Report:
    keep, label = _type_filter(db, vendor_type_id)
    data = unpaid_bills(db, as_of)
    if vendor_type_id is not None:
        ok = {v.id for v in db.scalars(select(Vendor)) if keep(v)}
        data["vendors"] = [v for v in data["vendors"] if v["vendor_id"] in ok]
        data["totals"] = {b: sum((v[b] for v in data["vendors"]), ZERO) for b in list(BUCKETS) + ["total"]}
    labels = {"current": "Current", "1-30": "1-30 days", "31-60": "31-60 days", "61-90": "61-90 days",
              "over 90": "Over 90 days"}
    rep = Report("ap_ageing", "Supplier Balances by Age", f"As of {as_of:%d %B %Y}" + label,
                 [Col("name", "Supplier")] + [Col(b, labels[b], "money") for b in BUCKETS]
                 + [Col("total", "Total", "money")], params={"as_of": as_of, "vendor_type_id": vendor_type_id},
                 company=company_name(db))
    for v in data["vendors"]:
        rep.add("normal", 0, {"type": "vendor", "id": v["vendor_id"]}, name=v["vendor_name"],
                **{b: v[b] or None for b in BUCKETS}, total=v["total"])
    rep.add("total", 0, None, name="Total", **{b: data["totals"][b] for b in BUCKETS}, total=data["totals"]["total"])
    return rep
