"""Stock movements: every change in a tracked item's quantity, and the ledger
lines that keep the Inventory account equal to the value of stock.

Sales (invoices, sales receipts) take stock out at average cost and add
    Dr Cost of Goods Sold / Cr Inventory
to the sale's own journal entry. Returns on credit notes put it back
(Dr Inventory / Cr Cost of Goods Sold) at the cost it went out at.
Purchases (bills, expenses) of tracked items are charged to Inventory by the
purchase itself, so they only record the move. Voiding a document removes its
moves and gives back exactly what they changed.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Iterable, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from server.models import Item, StockMove
from server.services import ZERO, BusinessError
from server.services.costing import money, unit_cost, value_out
from server.services.posting import LineIn, account_by_key


def asset_account_id(db: Session, item: Item) -> int:
    return item.asset_account_id or account_by_key(db, "inventory").id


def cogs_account_id(db: Session, item: Item) -> int:
    return item.expense_account_id or account_by_key(db, "cost_of_sales").id


def average(item: Item) -> Decimal:
    return unit_cost(item.quantity_on_hand, item.stock_value, item.average_cost, item.cost)


def base_qty(line) -> Decimal:
    """A document line's quantity in the item's base unit (a box of 12 is 12)."""
    return Decimal(line.quantity) * Decimal(getattr(line, "unit_factor", None) or 1)


def _apply(db: Session, item: Item, qty: Decimal, value: Decimal, on: date, source_type: str, source_id: int,
           line_id: Optional[int], memo: Optional[str], warehouse_id: Optional[int] = None) -> StockMove:
    item.quantity_on_hand += qty
    item.stock_value += value
    if item.quantity_on_hand > 0:
        item.average_cost = unit_cost(item.quantity_on_hand, item.stock_value, item.average_cost, item.cost)
    move = StockMove(item_id=item.id, move_date=on, quantity=qty, value=value,
                     unit_cost=(abs(value) / abs(qty)).quantize(Decimal("0.0001")) if qty else ZERO,
                     qty_after=item.quantity_on_hand, value_after=item.stock_value, source_type=source_type,
                     source_id=source_id, source_line_id=line_id, memo=memo, warehouse_id=warehouse_id)
    db.add(move)
    db.flush()
    return move


def move_in(db: Session, item: Item, qty: Decimal, value: Decimal, on: date, source_type: str, source_id: int,
            line_id: Optional[int] = None, memo: Optional[str] = None, warehouse_id: Optional[int] = None,
            lots=None, lot_takes: Optional[list] = None) -> StockMove:
    """lots: the lot or serial numbers typed for it; lot_takes: exact lots to put back (returns)."""
    from server.services import fifo
    from server.services import lots as lot_service
    from server.services.warehouses import resolve

    if qty <= 0:
        raise BusinessError("Quantity in must be more than zero")
    wh = resolve(db, warehouse_id).id
    move = _apply(db, item, Decimal(qty), money(value), on, source_type, source_id, line_id, memo, wh)
    if item.tracking != "none":
        if lot_takes is not None and not lots:
            lot_service.put_back(db, move, lot_takes)
        else:
            lot_service.receive(db, item, move, lots, Decimal(qty))
    if fifo.is_fifo(db):
        fifo.add_layer(db, item, move)
        fifo.reconcile(db, item, on)
    return move


def move_out(db: Session, item: Item, qty: Decimal, on: date, source_type: str, source_id: int,
             line_id: Optional[int] = None, memo: Optional[str] = None, warehouse_id: Optional[int] = None,
             lots=None) -> StockMove:
    from server.services import fifo
    from server.services import lots as lot_service
    from server.services.warehouses import resolve

    qty = Decimal(qty)
    wh = resolve(db, warehouse_id).id
    takes = None
    if fifo.is_fifo(db):
        value, takes = fifo.plan_out(db, item, qty, average(item))
    else:
        value = value_out(item.quantity_on_hand, item.stock_value, qty, average(item))
    move = _apply(db, item, -qty, -value, on, source_type, source_id, line_id, memo, wh)
    if item.tracking != "none":
        lot_service.issue(db, item, move, lots, qty, wh)
    if takes is not None:
        fifo.commit_out(db, move, takes)
        fifo.reconcile(db, item, on)
    return move


def tracked(db: Session, item_id: Optional[int]) -> Optional[Item]:
    if item_id is None:
        return None
    item = db.get(Item, item_id)
    return item if item is not None and item.track_stock else None


def sale(db: Session, source_type: str, source_id: int, on: date, lines: Iterable, label: str,
         warehouse_id: Optional[int] = None) -> list[LineIn]:
    """Take sold items out of stock; returns the cost-of-sales ledger lines for the sale's entry."""
    cogs: dict[int, Decimal] = defaultdict(lambda: ZERO)
    asset: dict[int, Decimal] = defaultdict(lambda: ZERO)
    for l in lines:
        item = tracked(db, l.item_id)
        if item is None:
            continue
        move = move_out(db, item, base_qty(l), on, source_type, source_id, l.id, label, warehouse_id,
                        getattr(l, "_lots", None))
        cogs[cogs_account_id(db, item)] += -move.value
        asset[asset_account_id(db, item)] += -move.value
    return _pair(cogs, asset, f"Cost of goods - {label}")


def returned(db: Session, source_type: str, source_id: int, on: date, lines: Iterable, label: str,
             original: Optional[tuple[str, int]] = None, warehouse_id: Optional[int] = None) -> list[LineIn]:
    """Put returned items back into stock at the cost they left at (the original sale's
    cost when known, otherwise the current average)."""
    from server.services import lots as lot_service

    original_cost: dict[int, Decimal] = {}
    original_moves = []
    if original is not None:
        original_moves = list(db.scalars(select(StockMove).where(StockMove.source_type == original[0],
                                                                 StockMove.source_id == original[1],
                                                                 StockMove.status == "posted")))
        for m in original_moves:
            original_cost.setdefault(m.item_id, m.unit_cost)
    cogs: dict[int, Decimal] = defaultdict(lambda: ZERO)
    asset: dict[int, Decimal] = defaultdict(lambda: ZERO)
    for l in lines:
        item = tracked(db, l.item_id)
        if item is None:
            continue
        cost = original_cost.get(item.id) or average(item)
        qty = base_qty(l)
        takes = None
        if item.tracking != "none" and not getattr(l, "_lots", None):
            sold, takes, left = lot_service.lots_of(db, original_moves, item.id), [], qty
            for lot, q in sold:  # back into the lots they came from
                if left <= 0:
                    break
                takes.append((lot, min(q, left)))
                left -= min(q, left)
            if left > 0:
                raise BusinessError(f"{item.code}: enter the {'serial' if item.tracking == 'serial' else 'lot'} "
                                    "numbers being returned")
        move = move_in(db, item, qty, money(qty * cost), on, source_type, source_id, l.id, label, warehouse_id,
                       getattr(l, "_lots", None), takes)
        asset[asset_account_id(db, item)] += move.value
        cogs[cogs_account_id(db, item)] += move.value
    return _pair(asset, cogs, f"Returned to stock - {label}")


def _pair(debits: dict, credits: dict, description: str) -> list[LineIn]:
    out = [LineIn(acc, debit=amt, description=description) for acc, amt in debits.items() if amt > 0]
    out += [LineIn(acc, credit=amt, description=description) for acc, amt in credits.items() if amt > 0]
    out += [LineIn(acc, credit=-amt, description=description) for acc, amt in debits.items() if amt < 0]
    out += [LineIn(acc, debit=-amt, description=description) for acc, amt in credits.items() if amt < 0]
    return out


def purchase(db: Session, source_type: str, source_id: int, on: date, lines: Iterable, label: str,
             warehouse_id: Optional[int] = None) -> None:
    """Bought items come into stock at their cost before GCT (the purchase itself debits Inventory)."""
    for l in lines:
        item = tracked(db, l.item_id)
        if item is not None:
            move_in(db, item, base_qty(l), l.amount, on, source_type, source_id, l.id, label, warehouse_id,
                    getattr(l, "_lots", None))


def link(db: Session, source_type: str, source_id: int, entry_id: int) -> None:
    for m in db.scalars(select(StockMove).where(StockMove.source_type == source_type,
                                                StockMove.source_id == source_id, StockMove.journal_entry_id.is_(None))):
        m.journal_entry_id = entry_id
    db.flush()


def void(db: Session, source_type: str, source_id: int) -> None:
    """Undo a voided document's moves: give back exactly the quantity and value they changed."""
    from server.services import fifo
    from server.services.lots import lot_on_hand

    moves = list(db.scalars(select(StockMove).where(StockMove.source_type == source_type,
                                                    StockMove.source_id == source_id, StockMove.status == "posted")))
    for m in moves:  # serial numbers or lots that came in and have since gone out can't be un-received
        if m.quantity > 0 and m.item.tracking != "none":
            from server.models import StockMoveLot

            held = lot_on_hand(db, m.item_id, m.warehouse_id)
            for ml in db.scalars(select(StockMoveLot).where(StockMoveLot.move_id == m.id)):
                if held.get(ml.lot_id, ZERO) < ml.quantity:
                    raise BusinessError(f"{m.item.code}: {ml.lot.lot_number} has already gone out of stock, so "
                                        "this can't be voided")
    use_fifo = fifo.is_fifo(db)
    for m in moves:
        item = m.item
        item.quantity_on_hand -= m.quantity
        item.stock_value -= m.value
        if item.quantity_on_hand > 0:
            item.average_cost = unit_cost(item.quantity_on_hand, item.stock_value, item.average_cost, item.cost)
        m.status = "void"
        if use_fifo:
            fifo.undo(db, m)
            fifo.reconcile(db, item)
    db.flush()
