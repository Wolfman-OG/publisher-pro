"""Inventory reports: stock value on a date, and stock movement for a period."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from server.models import Item, StockMove
from server.reports.engine import ZERO, Col, Report, company_name, period_label, report


def _totals(db: Session, until: date) -> dict[int, tuple[Decimal, Decimal]]:
    rows = db.execute(select(StockMove.item_id, func.sum(StockMove.quantity), func.sum(StockMove.value))
                      .where(StockMove.status == "posted", StockMove.move_date <= until).group_by(StockMove.item_id))
    return {i: (Decimal(q), Decimal(v)) for i, q, v in rows}


@report("stock_valuation", "Stock Value", "Inventory", "Quantity and value of each stock item on a date.", ["as_of"])
def stock_valuation(db: Session, as_of: date) -> Report:
    rep = Report("stock_valuation", "Stock Value", f"As of {as_of:%d %B %Y}",
                 [Col("code", "Code"), Col("name", "Item"), Col("qty", "On hand", "qty"),
                  Col("avg", "Average cost", "money"), Col("value", "Value", "money"),
                  Col("share", "% of value", "percent")], params={"as_of": as_of}, company=company_name(db))
    t = _totals(db, as_of)
    total = sum((v for _q, v in t.values()), ZERO)
    for item in db.scalars(select(Item).where(Item.track_stock.is_(True)).order_by(Item.code)):
        q, v = t.get(item.id, (ZERO, ZERO))
        if q == 0 and v == 0:
            continue
        rep.add("normal", 0, {"type": "item", "id": item.id}, code=item.code, name=item.name, qty=q,
                avg=(v / q).quantize(Decimal("0.01")) if q > 0 else None, value=v,
                share=(v / total * 100) if total else None)
    rep.add("total", 0, None, code="", name="Total", value=total)
    return rep


@report("stock_movement", "Stock Movement", "Inventory",
        "For each stock item: opening quantity, what came in and went out, and closing quantity.", ["date_range"])
def stock_movement(db: Session, date_from: date, date_to: date) -> Report:
    rep = Report("stock_movement", "Stock Movement", period_label(date_from, date_to),
                 [Col("code", "Code"), Col("name", "Item"), Col("opening", "Opening", "qty"), Col("in", "In", "qty"),
                  Col("out", "Out", "qty"), Col("closing", "Closing", "qty"), Col("value", "Closing value", "money")],
                 params={"date_from": date_from, "date_to": date_to}, company=company_name(db))
    before = _totals(db, date_from - timedelta(days=1))
    after = _totals(db, date_to)
    ins: dict = defaultdict(lambda: ZERO)
    outs: dict = defaultdict(lambda: ZERO)
    for m in db.scalars(select(StockMove).where(StockMove.status == "posted",
                                                StockMove.move_date.between(date_from, date_to))):
        if m.quantity > 0:
            ins[m.item_id] += m.quantity
        else:
            outs[m.item_id] += -m.quantity
    total = ZERO
    for item in db.scalars(select(Item).where(Item.track_stock.is_(True)).order_by(Item.code)):
        o = before.get(item.id, (ZERO, ZERO))[0]
        c, v = after.get(item.id, (ZERO, ZERO))
        if not (o or c or ins.get(item.id) or outs.get(item.id)):
            continue
        total += v
        rep.add("normal", 0, {"type": "item", "id": item.id}, code=item.code, name=item.name, opening=o,
                **{"in": ins.get(item.id, ZERO)}, out=outs.get(item.id, ZERO), closing=c, value=v)
    rep.add("total", 0, None, code="", name="Total", value=total)
    return rep
