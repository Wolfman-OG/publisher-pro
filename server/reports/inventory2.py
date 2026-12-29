"""Stage 14d reports: stock by warehouse, and lots and serial numbers."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from server.models import Item, Warehouse
from server.reports.engine import Col, Report, ZERO, company_name, report
from server.services import warehouses as whs


@report("stock_by_warehouse", "Stock by Warehouse", "Inventory",
        "What's on hand in each warehouse now, with its value at the item's cost.", [])
def stock_by_warehouse(db: Session) -> Report:
    rep = Report("stock_by_warehouse", "Stock by Warehouse", f"As of {date.today():%d %B %Y}",
                 [Col("name", "Warehouse / item"), Col("unit", "Unit"), Col("quantity", "On hand", "qty"),
                  Col("cost", "Unit cost", "money"), Col("value", "Value", "money")], params={},
                 company=company_name(db))
    items = {i.id: i for i in db.scalars(select(Item).where(Item.track_stock.is_(True)))}
    by: dict = {}
    for (iid, wid), q in whs.on_hand(db).items():
        if q and iid in items:
            by.setdefault(wid, []).append((items[iid], q))
    grand = ZERO
    for w in db.scalars(select(Warehouse).order_by(Warehouse.is_default.desc(), Warehouse.name)):
        rows = sorted(by.get(w.id, []), key=lambda r: r[0].code)
        if not rows:
            continue
        rep.add("section", 0, None, name=w.name)
        total = ZERO
        for item, q in rows:
            cost = item.average_cost or item.cost or ZERO
            v = (q * cost).quantize(Decimal("0.01"))
            rep.add("normal", 1, {"type": "item", "id": item.id}, name=f"{item.code} {item.name}", unit=item.unit,
                    quantity=q, cost=cost, value=v)
            total += v
        rep.add("subtotal", 0, None, name=f"Total {w.name}", value=total)
        grand += total
    rep.add("total", 0, None, name="Total", value=grand)
    rep.notes.append("Values use each item's current cost (average or FIFO), the same in every warehouse.")
    return rep


@report("lots_and_serials", "Lots and Serial Numbers", "Inventory",
        "Lots and serial numbers in stock, by item, with expiry dates.", [])
def lots_and_serials(db: Session) -> Report:
    from server.routes.inventory2 import list_lots

    rep = Report("lots_and_serials", "Lots and Serial Numbers", f"As of {date.today():%d %B %Y}",
                 [Col("name", "Item / lot"), Col("warehouse", "Warehouse"), Col("expiry", "Expires", "date"),
                  Col("quantity", "On hand", "qty"), Col("note", "")], params={}, company=company_name(db))
    rows = list_lots(None, None, True, "", db)
    last = None
    for r in rows:
        if r["item_id"] != last:
            rep.add("section", 0, {"type": "item", "id": r["item_id"]},
                    name=f"{r['code']} {r['name']} ({'serial numbers' if r['tracking'] == 'serial' else 'lots'})")
            last = r["item_id"]
        exp = date.fromisoformat(r["expiry_date"]) if r["expiry_date"] else None
        note = "Expired" if r["expired"] else ("Expires within 30 days" if exp and (exp - date.today()).days <= 30
                                               else "")
        rep.add("normal", 1, None, name=r["lot_number"], warehouse=r["warehouse"], expiry=exp,
                quantity=Decimal(r["quantity"]), note=note)
    return rep
