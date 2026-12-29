"""Warehouses (stock locations) and transfers between them (Stage 14d).

Every stock move belongs to a warehouse; an item's quantity in a warehouse is
the sum of its posted moves there. Costs are kept per item across all
warehouses, so a transfer moves quantity (and the lots) without touching the
ledger or the item's value.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from server.models import Item, StockMove, StockTransfer, StockTransferLine, Warehouse
from server.services import ZERO, BusinessError, get_or_404, money
from server.services.numbering import next_number


def default(db: Session) -> Warehouse:
    wh = db.scalar(select(Warehouse).where(Warehouse.is_default.is_(True)).limit(1)) or \
        db.scalar(select(Warehouse).order_by(Warehouse.id).limit(1))
    if wh is None:
        wh = Warehouse(name="Main warehouse", code="MAIN", is_default=True, is_active=True)
        db.add(wh)
        db.flush()
    return wh


def resolve(db: Session, warehouse_id: Optional[int]) -> Warehouse:
    if not warehouse_id:
        return default(db)
    wh = get_or_404(db, Warehouse, warehouse_id, "Warehouse")
    if not wh.is_active:
        raise BusinessError(f"{wh.name} is inactive")
    return wh


def on_hand(db: Session, item_id: Optional[int] = None, warehouse_id: Optional[int] = None) -> dict:
    """{(item_id, warehouse_id): quantity} from posted moves."""
    q = select(StockMove.item_id, StockMove.warehouse_id, func.sum(StockMove.quantity)) \
        .where(StockMove.status == "posted").group_by(StockMove.item_id, StockMove.warehouse_id)
    if item_id:
        q = q.where(StockMove.item_id == item_id)
    if warehouse_id:
        q = q.where(StockMove.warehouse_id == warehouse_id)
    out: dict = defaultdict(lambda: ZERO)
    dflt = None
    for iid, wid, qty in db.execute(q):
        if wid is None:
            dflt = dflt or default(db).id
            wid = dflt
        out[(iid, wid)] += Decimal(qty)
    return out


def qty_in(db: Session, item_id: int, warehouse_id: int) -> Decimal:
    return on_hand(db, item_id, warehouse_id).get((item_id, warehouse_id), ZERO)


def set_default(db: Session, wh: Warehouse) -> None:
    for w in db.scalars(select(Warehouse).where(Warehouse.is_default.is_(True))):
        w.is_default = False
    wh.is_default = True
    wh.is_active = True
    db.flush()


def transfer(db: Session, on: date, from_id: int, to_id: int, lines: list, memo: Optional[str],
             user_id: Optional[int]) -> StockTransfer:
    from server.services import lots as lot_service
    from server.services.stock_moves import average

    src, dst = resolve(db, from_id), resolve(db, to_id)
    if src.id == dst.id:
        raise BusinessError("Choose two different warehouses")
    if not lines:
        raise BusinessError("Add at least one item")
    t = StockTransfer(number=next_number(db, "stock_transfer"), transfer_date=on, from_warehouse_id=src.id,
                      to_warehouse_id=dst.id, memo=(memo or "").strip() or None, created_by=user_id)
    db.add(t)
    db.flush()
    label = f"Transfer {t.number}: {src.name} to {dst.name}"
    for n, l in enumerate(lines, start=1):
        item = get_or_404(db, Item, l["item_id"], "Item")
        qty = Decimal(str(l["quantity"]))
        if not item.track_stock:
            raise BusinessError(f"{item.code} doesn't track stock")
        if qty <= 0:
            raise BusinessError(f"{item.code}: the quantity must be more than zero")
        have = qty_in(db, item.id, src.id)
        if qty > have:
            raise BusinessError(f"{item.code}: only {have.normalize():f} in {src.name}")
        line = StockTransferLine(line_no=n, item_id=item.id, quantity=qty, lots=(l.get("lots") or "").strip() or None)
        t.lines.append(line)
        db.flush()
        value = money(qty * average(item))
        common = dict(item_id=item.id, move_date=on, unit_cost=average(item), qty_after=item.quantity_on_hand,
                      value_after=item.stock_value, source_type="stock_transfer", source_id=t.id,
                      source_line_id=line.id, memo=label)
        out = StockMove(warehouse_id=src.id, quantity=-qty, value=-value, **common)
        inn = StockMove(warehouse_id=dst.id, quantity=qty, value=value, **common)
        db.add_all([out, inn])
        db.flush()
        if item.tracking != "none":
            taken = lot_service.issue(db, item, out, line.lots, qty, src.id)
            lot_service.put_back(db, inn, taken)
    db.flush()
    return t


def void_transfer(db: Session, t: StockTransfer) -> None:
    if t.status == "void":
        raise BusinessError(f"{t.number} is already void")
    for l in t.lines:
        if qty_in(db, l.item_id, t.to_warehouse_id) < l.quantity:
            raise BusinessError(f"{l.item.code}: some of it has already left {db.get(Warehouse, t.to_warehouse_id).name}")
    for m in db.scalars(select(StockMove).where(StockMove.source_type == "stock_transfer",
                                                StockMove.source_id == t.id)):
        m.status = "void"
    t.status = "void"
    db.flush()
