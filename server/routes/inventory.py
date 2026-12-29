"""Stage 9 routes: stock on hand and value, item stock history, adjustments
and counts, reorder alerts."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session as DbSession

from server.auth import current_user, get_db
from server.models import (Account, InventoryAdjustment, Item, JournalEntry, JournalLine, StockMove, User)
from server.routes.sales2 import plain
from server.security.roles import require
from server.services import ZERO, audit, get_or_404
from server.services import reorder as reorder_service
from server.services import stock_moves
from server.services.adjustments import create_adjustment, void_adjustment
from shared.schemas import AdjustmentIn, ReorderIn, VoidIn

router = APIRouter(prefix="/api/inventory", dependencies=[Depends(current_user)])

SOURCE_LABELS = {"invoice": "Invoice", "sales_receipt": "Sales receipt", "credit_note": "Credit note",
                 "bill": "Bill", "expense": "Expense", "adjustment": "Adjustment"}


def _source_number(db: DbSession, source_type: str, source_id: int, cache: dict) -> str:
    from server import models as m

    model = {"invoice": m.Invoice, "sales_receipt": m.SalesReceipt, "credit_note": m.CreditNote, "bill": m.Bill,
             "expense": m.Expense, "adjustment": m.InventoryAdjustment}.get(source_type)
    key = (source_type, source_id)
    if key not in cache:
        doc = db.get(model, source_id) if model else None
        cache[key] = doc.number if doc is not None else str(source_id)
    return cache[key]


@router.get("/stock")
def stock_on_hand(include_zero: bool = True, db: DbSession = Depends(get_db)):
    """Every item that tracks stock: quantity, average cost, value; and the Inventory ledger balance to compare."""
    ordered = reorder_service.on_order(db)
    rows, total = [], ZERO
    for item in db.scalars(select(Item).where(Item.track_stock.is_(True)).order_by(Item.code)):
        if not include_zero and item.quantity_on_hand == 0:
            continue
        low = item.reorder_point is not None and item.quantity_on_hand + ordered.get(item.id, ZERO) <= item.reorder_point
        rows.append({"item_id": item.id, "code": item.code, "name": item.name, "unit": item.unit,
                     "on_hand": item.quantity_on_hand, "on_order": ordered.get(item.id, ZERO),
                     "average_cost": stock_moves.average(item), "value": item.stock_value,
                     "price": item.price, "reorder_point": item.reorder_point, "low": low,
                     "is_active": item.is_active})
        total += item.stock_value
    asset_ids = {r for r in db.scalars(select(Account.id).where(Account.subtype == "inventory"))}
    ledger = db.scalar(select(func.coalesce(func.sum(JournalLine.debit - JournalLine.credit), 0))
                       .join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
                       .where(JournalLine.account_id.in_(asset_ids), JournalEntry.status == "posted")) if asset_ids else 0
    return plain({"rows": rows, "total_value": total, "ledger_balance": Decimal(ledger)})


@router.get("/items/{item_id}/moves")
def item_moves(item_id: int, db: DbSession = Depends(get_db)):
    item = get_or_404(db, Item, item_id, "Item")
    cache: dict = {}
    moves = db.scalars(select(StockMove).where(StockMove.item_id == item.id, StockMove.status == "posted")
                       .order_by(StockMove.move_date, StockMove.id))
    return plain({"item_id": item.id, "code": item.code, "name": item.name, "on_hand": item.quantity_on_hand,
                  "value": item.stock_value, "average_cost": stock_moves.average(item),
                  "moves": [{"id": m.id, "date": m.move_date, "type": SOURCE_LABELS.get(m.source_type, m.source_type),
                             "source_type": m.source_type, "source_id": m.source_id,
                             "number": _source_number(db, m.source_type, m.source_id, cache),
                             "quantity": m.quantity, "unit_cost": m.unit_cost, "value": m.value,
                             "qty_after": m.qty_after, "value_after": m.value_after} for m in moves]})


# -- adjustments ----------------------------------------------------------------------------------

def _adj(a: InventoryAdjustment) -> dict:
    return plain({"id": a.id, "number": a.number, "adjustment_date": a.adjustment_date, "account_id": a.account_id,
                  "account_name": f"{a.account.code} {a.account.name}", "reason": a.reason, "memo": a.memo,
                  "total_value": a.total_value, "status": a.status,
                  "lines": [{"item_id": l.item_id, "code": l.item.code, "name": l.item.name,
                             "qty_before": l.qty_before, "qty_change": l.qty_change,
                             "qty_after": l.qty_before + l.qty_change, "unit_cost": l.unit_cost, "value": l.value}
                            for l in a.lines]})


@router.get("/adjustments")
def list_adjustments(db: DbSession = Depends(get_db)):
    q = select(InventoryAdjustment).order_by(InventoryAdjustment.adjustment_date.desc(), InventoryAdjustment.id.desc())
    return [_adj(a) for a in db.scalars(q.limit(2000))]


@router.get("/adjustments/{aid}")
def get_adjustment(aid: int, db: DbSession = Depends(get_db)):
    return _adj(get_or_404(db, InventoryAdjustment, aid, "Adjustment"))


@router.post("/adjustments", status_code=201)
def new_adjustment(payload: AdjustmentIn, db: DbSession = Depends(get_db),
                   user: User = Depends(require("inventory.adjust"))):
    a = create_adjustment(db, payload, user.id)
    audit.record(db, user, "post", "adjustment", a.id,
                 f"Stock adjustment {a.number}" + (f" ({a.reason})" if a.reason else "") + ": "
                 + ", ".join(f"{l.item.code} {l.qty_change.normalize():+f}" for l in a.lines)
                 + f", value {a.total_value:,.2f}")
    db.commit()
    return _adj(a)


@router.post("/adjustments/{aid}/void")
def void_adj(aid: int, payload: VoidIn, db: DbSession = Depends(get_db),
             user: User = Depends(require("inventory.adjust"))):
    a = get_or_404(db, InventoryAdjustment, aid, "Adjustment")
    void_adjustment(db, a, payload.reason)
    audit.record(db, user, "void", "adjustment", a.id, f"Voided stock adjustment {a.number}",
                 {"reason": payload.reason})
    db.commit()
    return _adj(a)


# -- reorder ---------------------------------------------------------------------------------------------

@router.get("/reorder")
def reorder_list(db: DbSession = Depends(get_db)):
    return plain(reorder_service.needing_reorder(db))


@router.post("/reorder", status_code=201)
def reorder_create(payload: ReorderIn, db: DbSession = Depends(get_db),
                   user: User = Depends(require("purchases.post"))):
    orders = reorder_service.create_orders(db, payload.lines, payload.order_date, user.id)
    for o in orders:
        audit.record(db, user, "create", "purchase_order", o.id,
                     f"Created purchase order {o.number} to {o.vendor.name} from the reorder list")
    db.commit()
    return [{"id": o.id, "number": o.number, "vendor_name": o.vendor.name, "total": str(o.total)} for o in orders]
