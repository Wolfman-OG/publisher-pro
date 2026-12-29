"""Sales reports: by customer, by item (with cost and margin), and customer
balances by age."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from server.models import (CreditNote, CreditNoteLine, Customer, Invoice, InvoiceLine, Item, SalesReceipt,
                           SalesReceiptLine, StockMove)
from server.reports.engine import ZERO, Col, Report, company_name, period_label, report
from server.services.vendors import BUCKETS, bucket


def _documents(db: Session, date_from: date, date_to: date):
    """(customer_id, sign, document) for every sale and credit in the period."""
    for inv in db.scalars(select(Invoice).where(Invoice.status != "void",
                                                Invoice.invoice_date.between(date_from, date_to))):
        yield inv.customer_id, 1, inv, "invoice"
    for r in db.scalars(select(SalesReceipt).where(SalesReceipt.status != "void",
                                                   SalesReceipt.receipt_date.between(date_from, date_to))):
        yield r.customer_id, 1, r, "sales_receipt"
    for cn in db.scalars(select(CreditNote).where(CreditNote.status != "void",
                                                  CreditNote.credit_date.between(date_from, date_to))):
        yield cn.customer_id, -1, cn, "credit_note"


@report("sales_by_customer", "Sales by Customer", "Sales",
        "Sales before GCT for each customer: invoices and sales receipts less credit notes.", ["date_range"])
def sales_by_customer(db: Session, date_from: date, date_to: date) -> Report:
    rep = Report("sales_by_customer", "Sales by Customer", period_label(date_from, date_to),
                 [Col("name", "Customer"), Col("count", "Documents", "qty"), Col("net", "Sales before GCT", "money"),
                  Col("gct", "GCT", "money"), Col("total", "Total", "money"), Col("share", "% of sales", "percent")],
                 params={"date_from": date_from, "date_to": date_to}, company=company_name(db))
    agg: dict[int, list] = defaultdict(lambda: [0, ZERO, ZERO])
    for cid, sign, doc, _t in _documents(db, date_from, date_to):
        a = agg[cid]
        a[0] += 1
        a[1] += sign * doc.subtotal
        a[2] += sign * doc.tax_total
    total_net = sum((a[1] for a in agg.values()), ZERO)
    names = {c.id: c.name for c in db.scalars(select(Customer).where(Customer.id.in_(list(agg))))} if agg else {}
    for cid, (count, net, gct) in sorted(agg.items(), key=lambda kv: -kv[1][1]):
        rep.add("normal", 0, {"type": "customer", "id": cid}, name=names.get(cid, "?"), count=count, net=net,
                gct=gct, total=net + gct, share=(net / total_net * 100) if total_net else None)
    rep.add("total", 0, None, name="Total", count=sum(a[0] for a in agg.values()), net=total_net,
            gct=sum((a[2] for a in agg.values()), ZERO),
            total=total_net + sum((a[2] for a in agg.values()), ZERO), share=Decimal(100) if total_net else None)
    return rep


@report("sales_by_item", "Sales by Item", "Sales",
        "Quantity and sales for each item, with the cost of what was sold and the margin.", ["date_range"])
def sales_by_item(db: Session, date_from: date, date_to: date) -> Report:
    rep = Report("sales_by_item", "Sales by Item", period_label(date_from, date_to),
                 [Col("code", "Code"), Col("name", "Item"), Col("qty", "Quantity", "qty"),
                  Col("sales", "Sales before GCT", "money"), Col("cost", "Cost of sales", "money"),
                  Col("margin", "Gross margin", "money"), Col("margin_pct", "Margin %", "percent")],
                 params={"date_from": date_from, "date_to": date_to}, company=company_name(db))
    qty: dict = defaultdict(lambda: ZERO)
    sales: dict = defaultdict(lambda: ZERO)
    cost: dict = defaultdict(lambda: ZERO)
    docs = defaultdict(set)
    line_models = {"invoice": (InvoiceLine, "invoice_id"), "sales_receipt": (SalesReceiptLine, "receipt_id"),
                   "credit_note": (CreditNoteLine, "credit_note_id")}
    for _cid, sign, doc, t in _documents(db, date_from, date_to):
        docs[t].add(doc.id)
        for l in doc.lines:
            qty[l.item_id] += sign * l.quantity
            sales[l.item_id] += sign * l.amount
    for t, ids in docs.items():
        if not ids:
            continue
        for m in db.scalars(select(StockMove).where(StockMove.source_type == t, StockMove.source_id.in_(ids),
                                                    StockMove.status == "posted")):
            cost[m.item_id] += -m.value  # out of stock is negative value: a cost
    items = {i.id: i for i in db.scalars(select(Item).where(Item.id.in_([k for k in sales if k])))} if sales else {}
    tot_s = tot_c = ZERO
    for item_id in sorted(sales, key=lambda k: (k is None, items[k].code if k in items else "")):
        it = items.get(item_id)
        s, c = sales[item_id], cost.get(item_id, ZERO)
        tot_s += s
        tot_c += c
        tracked = it is not None and it.track_stock
        rep.add("normal", 0, {"type": "item", "id": item_id} if it else None, code=it.code if it else "",
                name=it.name if it else "(lines with no item)", qty=qty[item_id] if it else None, sales=s,
                cost=c if tracked else None, margin=(s - c) if tracked else None,
                margin_pct=((s - c) / s * 100) if tracked and s else None)
    rep.add("total", 0, None, code="", name="Total", sales=tot_s, cost=tot_c, margin=None)
    rep.notes.append("Cost and margin are shown for items that track stock.")
    return rep


@report("ar_ageing", "Customer Balances by Age", "Sales",
        "What each customer owes, by how overdue it is.", ["as_of"])
def ar_ageing(db: Session, as_of: date) -> Report:
    rep = Report("ar_ageing", "Customer Balances by Age", f"As of {as_of:%d %B %Y}",
                 [Col("name", "Customer")] + [Col(b, {"current": "Current"}.get(b, f"{b} days".replace("over 90 days",
                                                                                                         "Over 90 days")),
                                                  "money") for b in BUCKETS] + [Col("total", "Total", "money")],
                 params={"as_of": as_of}, company=company_name(db))
    agg: dict[int, dict] = {}
    for inv in db.scalars(select(Invoice).where(Invoice.status == "open", Invoice.invoice_date <= as_of)):
        row = agg.setdefault(inv.customer_id, {b: ZERO for b in BUCKETS})
        row[bucket(inv.due_date, as_of)] += inv.home_balance
    names = {c.id: c.name for c in db.scalars(select(Customer).where(Customer.id.in_(list(agg))))} if agg else {}
    totals = {b: ZERO for b in BUCKETS}
    for cid in sorted(agg, key=lambda k: names.get(k, "").lower()):
        row = agg[cid]
        for b in BUCKETS:
            totals[b] += row[b]
        rep.add("normal", 0, {"type": "customer", "id": cid}, name=names.get(cid, "?"),
                **{b: row[b] or None for b in BUCKETS}, total=sum(row.values(), ZERO))
    rep.add("total", 0, None, name="Total", **totals, total=sum(totals.values(), ZERO))
    rep.notes.append("Unpaid invoices dated on or before the date, at what is still owed on them today.")
    if any(True for _ in db.scalars(select(Invoice.id).where(Invoice.status == "open", Invoice.currency.is_not(None))
                                    .limit(1))):
        rep.notes.append("Invoices in other currencies are shown in the home currency at their own exchange rate.")
    return rep
