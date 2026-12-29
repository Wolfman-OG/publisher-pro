"""FIFO costing (Stage 14d).

The company chooses average cost (the default) or FIFO under Inventory >
Costing Method. With FIFO, each purchase is a cost layer, and stock going out
is costed from the oldest layers first. The item's total value is always the
value of the layers left, so the Inventory account still equals stock value.

Selling more than is on hand is costed at the item's last cost, and the next
purchase tops the layers back up to what is really on hand.
"""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from server.models import AppSetting, CostLayer, CostLayerUse, Item, StockMove
from server.services import ZERO, BusinessError, money

KEY = "inventory_costing"
Q4 = Decimal("0.0001")


def method(db: Session) -> str:
    row = db.get(AppSetting, KEY)
    return (row.value or {}).get("method", "average") if row else "average"


def is_fifo(db: Session) -> bool:
    return method(db) == "fifo"


def _layers(db: Session, item_id: int) -> list[CostLayer]:
    return list(db.scalars(select(CostLayer).where(CostLayer.item_id == item_id, CostLayer.qty_remaining > 0)
                           .order_by(CostLayer.layer_date, CostLayer.id)))


def add_layer(db: Session, item: Item, move: StockMove) -> None:
    if move.quantity <= 0:
        return
    db.add(CostLayer(item_id=item.id, move_id=move.id, layer_date=move.move_date, qty_in=move.quantity,
                     qty_remaining=move.quantity, unit_cost=(move.value / move.quantity).quantize(Q4, ROUND_HALF_UP),
                     value_remaining=move.value))
    db.flush()


def plan_out(db: Session, item: Item, qty: Decimal, fallback_cost: Decimal) -> tuple[Decimal, list]:
    """The value of qty leaving, oldest layers first, and which layers it comes from."""
    left, value, takes = qty, ZERO, []
    for layer in _layers(db, item.id):
        if left <= 0:
            break
        take = min(left, layer.qty_remaining)
        v = layer.value_remaining if take == layer.qty_remaining else money(take * layer.unit_cost)
        takes.append((layer, take, v))
        value += v
        left -= take
    if left > 0:  # more than is on hand: at the last cost
        value += money(left * fallback_cost)
    return value, takes


def commit_out(db: Session, move: StockMove, takes: list) -> None:
    for layer, take, v in takes:
        layer.qty_remaining -= take
        layer.value_remaining -= v
        db.add(CostLayerUse(move_id=move.id, layer_id=layer.id, quantity=take, value=v))
    db.flush()


def undo(db: Session, move: StockMove) -> None:
    """A voided move: give back the layers it used, or take away the layer it made."""
    for use in db.scalars(select(CostLayerUse).where(CostLayerUse.move_id == move.id)):
        layer = db.get(CostLayer, use.layer_id)
        layer.qty_remaining += use.quantity
        layer.value_remaining += use.value
        db.delete(use)
    for layer in db.scalars(select(CostLayer).where(CostLayer.move_id == move.id)):
        layer.qty_remaining = ZERO
        layer.value_remaining = ZERO
    db.flush()


def reconcile(db: Session, item: Item, on: Optional[date] = None) -> None:
    """Make the layers add up to exactly what's on hand and its value."""
    layers = _layers(db, item.id)
    qty = item.quantity_on_hand
    if qty <= 0:
        for l in layers:
            l.qty_remaining, l.value_remaining = ZERO, ZERO
        db.flush()
        return
    total = sum((l.qty_remaining for l in layers), ZERO)
    if total > qty:  # trim the oldest
        extra = total - qty
        for l in layers:
            if extra <= 0:
                break
            take = min(extra, l.qty_remaining)
            l.value_remaining -= l.value_remaining if take == l.qty_remaining else money(take * l.unit_cost)
            l.qty_remaining -= take
            extra -= take
    elif total < qty:
        missing = qty - total
        layer = CostLayer(item_id=item.id, move_id=None, layer_date=on or date.today(), qty_in=missing,
                          qty_remaining=missing, unit_cost=item.average_cost or item.cost or ZERO,
                          value_remaining=money(missing * (item.average_cost or item.cost or ZERO)))
        db.add(layer)
        db.flush()
    layers = _layers(db, item.id)
    diff = money(item.stock_value) - sum((l.value_remaining for l in layers), ZERO)
    if diff and layers:
        last = layers[-1]
        last.value_remaining += diff
        last.unit_cost = (last.value_remaining / last.qty_remaining).quantize(Q4, ROUND_HALF_UP)
    db.flush()


def set_method(db: Session, new: str) -> dict:
    if new not in ("average", "fifo"):
        raise BusinessError("Choose average cost or FIFO")
    old = method(db)
    if old == new:
        return {"method": new, "items": 0}
    n = 0
    for c in db.scalars(select(CostLayer)):
        db.delete(c)
    db.flush()
    if new == "fifo":  # what's on hand now becomes the first layer, at its current value
        from sqlalchemy import func

        for item in db.scalars(select(Item).where(Item.track_stock.is_(True), Item.quantity_on_hand > 0)):
            last = db.scalar(select(func.max(StockMove.move_date)).where(StockMove.item_id == item.id,
                                                                        StockMove.status == "posted"))
            db.add(CostLayer(item_id=item.id, move_id=None, layer_date=last or date.today(), qty_in=item.quantity_on_hand,
                             qty_remaining=item.quantity_on_hand, unit_cost=item.average_cost or ZERO,
                             value_remaining=money(item.stock_value)))
            n += 1
    row = db.get(AppSetting, KEY)
    if row is None:
        db.add(AppSetting(key=KEY, value={"method": new}))
    else:
        row.value = {"method": new}
    db.flush()
    return {"method": new, "items": n}


def layers_for(db: Session, item_id: int) -> list[dict]:
    return [{"date": l.layer_date, "qty_in": l.qty_in, "qty_remaining": l.qty_remaining, "unit_cost": l.unit_cost,
             "value": l.value_remaining} for l in _layers(db, item_id)]
