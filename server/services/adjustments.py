"""Inventory adjustments: stock counts, damage and theft, and opening stock.

Each line either gives the counted quantity (the difference is adjusted) or
the change. Stock coming in is valued at the cost given (default: the current
average); stock going out at the average. The other side of the entry is the
account chosen (default Inventory Adjustments; Owner's Capital or an opening
balance account for opening stock).
    more stock:  Dr Inventory / Cr adjustment account
    less stock:  Dr adjustment account / Cr Inventory
"""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from typing import Optional

from sqlalchemy.orm import Session

from server.models import Account, InventoryAdjustment, InventoryAdjustmentLine, Item, JournalEntry
from server.services import ZERO, BusinessError, get_or_404
from server.services import stock_moves
from server.services.costing import money
from server.services.numbering import next_number
from server.services.posting import LineIn, account_by_key, post_entry, void_entry


def create_adjustment(db: Session, payload, user_id: Optional[int]) -> InventoryAdjustment:
    other = (get_or_404(db, Account, payload.account_id, "Account") if payload.account_id
             else account_by_key(db, "inventory_adjustment"))
    if other.subtype in ("inventory", "accounts_receivable", "accounts_payable", "bank", "cash"):
        raise BusinessError(f"{other.name} can't be the other side of a stock adjustment")
    if not payload.lines:
        raise BusinessError("Add at least one item")
    from server.services.warehouses import qty_in, resolve

    wh = resolve(db, getattr(payload, "warehouse_id", None))
    adj = InventoryAdjustment(number=next_number(db, "adjustment"), adjustment_date=payload.adjustment_date,
                              warehouse_id=wh.id,
                              account_id=other.id, reason=(payload.reason or "").strip() or None,
                              memo=(payload.memo or "").strip() or None, created_by=user_id)
    db.add(adj)
    db.flush()
    seen = set()
    debit_inv: dict[int, Decimal] = defaultdict(lambda: ZERO)
    label = f"Adjustment {adj.number}" + (f" ({adj.reason})" if adj.reason else "")
    n = 0
    for l in payload.lines:
        item = get_or_404(db, Item, l.item_id, "Item")
        if not item.track_stock:
            raise BusinessError(f"{item.code} doesn't track stock; turn on 'Track stock' for it first")
        if item.id in seen:
            raise BusinessError(f"{item.code} is listed twice")
        seen.add(item.id)
        if (l.counted is None) == (l.change is None):
            raise BusinessError(f"{item.code}: enter either the counted quantity or the change")
        if l.counted is not None and l.counted < 0:
            raise BusinessError(f"{item.code}: the count can't be negative")
        before = qty_in(db, item.id, wh.id)
        change = Decimal(l.change) if l.change is not None else Decimal(l.counted) - before
        if change == 0:
            continue
        n += 1
        line = InventoryAdjustmentLine(line_no=n, item_id=item.id, qty_before=before, qty_change=change,
                                       unit_cost=ZERO, value=ZERO)
        adj.lines.append(line)
        db.flush()
        if change > 0:
            cost = Decimal(l.unit_cost) if l.unit_cost is not None else stock_moves.average(item)
            if cost < 0:
                raise BusinessError(f"{item.code}: the cost can't be negative")
            move = stock_moves.move_in(db, item, change, money(change * cost), adj.adjustment_date, "adjustment",
                                       adj.id, line.id, label, wh.id, getattr(l, "lots", None))
        else:
            move = stock_moves.move_out(db, item, -change, adj.adjustment_date, "adjustment", adj.id, line.id, label,
                                        wh.id, getattr(l, "lots", None))
        line.unit_cost = move.unit_cost
        line.value = move.value
        debit_inv[stock_moves.asset_account_id(db, item)] += move.value
    if not adj.lines:
        raise BusinessError("Nothing to adjust: every count matches what's on hand")
    adj.total_value = sum((l.value for l in adj.lines), ZERO)
    lines = []
    for acc, v in debit_inv.items():
        if v > 0:
            lines += [LineIn(acc, debit=v, description=label), LineIn(other.id, credit=v, description=label)]
        elif v < 0:
            lines += [LineIn(other.id, debit=-v, description=label), LineIn(acc, credit=-v, description=label)]
    if lines:
        adj.journal_entry_id = post_entry(db, adj.adjustment_date, lines, memo=label, source_type="adjustment",
                                          source_id=adj.id, user_id=user_id).id
        stock_moves.link(db, "adjustment", adj.id, adj.journal_entry_id)
    db.flush()
    return adj


def void_adjustment(db: Session, adj: InventoryAdjustment, reason: str) -> None:
    if adj.status == "void":
        raise BusinessError(f"{adj.number} is already void")
    if adj.journal_entry_id:
        void_entry(db, db.get(JournalEntry, adj.journal_entry_id), reason or f"{adj.number} voided", allow_source=True)
    stock_moves.void(db, "adjustment", adj.id)
    adj.status = "void"
    db.flush()
