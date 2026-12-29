"""Lots and serial numbers (Stage 14d).

An item can be tracked by lot (batches, with an optional expiry date) or by
serial number (each unit has its own number). Every stock move of such an item
records which lots it moved. On documents, lots are typed in one field:

    lots:     L2026-114:40:2027-06-30, L2026-120:10      (lot:quantity:expiry)
    serials:  SN1001, SN1002, SN1003

Stock going out without lots named takes the earliest-expiring lots first
(then the oldest). Serial-numbered and lot items can't go below zero.
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from server.models import Item, StockLot, StockMove, StockMoveLot
from server.services import ZERO, BusinessError


def parse(text: Optional[str], serial: bool) -> list[tuple[str, Optional[Decimal], Optional[date]]]:
    out = []
    for raw in re.split(r"[,;\n]+", text or ""):
        raw = raw.strip()
        if not raw:
            continue
        parts = [p.strip() for p in raw.split(":")]
        number = parts[0]
        if not number:
            raise BusinessError(f"'{raw}' needs a lot or serial number")
        qty = expiry = None
        if len(parts) > 1 and parts[1]:
            try:
                qty = Decimal(parts[1])
            except InvalidOperation:
                raise BusinessError(f"'{raw}': the quantity after ':' must be a number") from None
            if qty <= 0:
                raise BusinessError(f"'{raw}': the quantity must be more than zero")
        if len(parts) > 2 and parts[2]:
            try:
                expiry = date.fromisoformat(parts[2])
            except ValueError:
                raise BusinessError(f"'{raw}': write the expiry date as YYYY-MM-DD") from None
        if serial and qty not in (None, Decimal(1)):
            raise BusinessError(f"Serial number {number} is for one unit")
        out.append((number, qty, expiry))
    return out


def lot_on_hand(db: Session, item_id: int, warehouse_id: Optional[int] = None) -> dict[int, Decimal]:
    """{lot_id: quantity} on hand (in one warehouse, or all)."""
    q = select(StockMoveLot.lot_id, func.sum(StockMoveLot.quantity)).join(StockMove, StockMove.id == StockMoveLot.move_id) \
        .join(StockLot, StockLot.id == StockMoveLot.lot_id) \
        .where(StockMove.status == "posted", StockLot.item_id == item_id).group_by(StockMoveLot.lot_id)
    if warehouse_id:
        q = q.where(StockMove.warehouse_id == warehouse_id)
    return {lid: Decimal(q) for lid, q in db.execute(q)}


def receive(db: Session, item: Item, move: StockMove, text: Optional[str], qty: Decimal) -> list:
    """Lots coming in with a move."""
    serial = item.tracking == "serial"
    entries = parse(text, serial)
    if not entries:
        raise BusinessError(f"{item.code} is tracked by {'serial number' if serial else 'lot'}: enter the "
                            f"{'serial numbers' if serial else 'lot number'} for the {qty.normalize():f} coming in")
    if len(entries) == 1 and entries[0][1] is None and not serial:
        entries = [(entries[0][0], qty, entries[0][2])]
    total = sum(((q or Decimal(1)) if serial else (q or ZERO) for _, q, _ in entries), ZERO)
    if total != qty:
        raise BusinessError(f"{item.code}: the {'serial numbers' if serial else 'lot quantities'} add up to "
                            f"{total.normalize():f}, but {qty.normalize():f} came in")
    names = [n.lower() for n, _, _ in entries]
    if len(set(names)) != len(names):
        raise BusinessError(f"{item.code}: a {'serial' if serial else 'lot'} number is listed twice")
    held = lot_on_hand(db, item.id)
    out = []
    for number, q, expiry in entries:
        lot = db.scalar(select(StockLot).where(StockLot.item_id == item.id,
                                               func.lower(StockLot.lot_number) == number.lower()))
        if lot is None:
            lot = StockLot(item_id=item.id, lot_number=number, expiry_date=expiry)
            db.add(lot)
            db.flush()
        elif expiry and not lot.expiry_date:
            lot.expiry_date = expiry
        if serial and held.get(lot.id, ZERO) > 0:
            raise BusinessError(f"Serial number {number} of {item.code} is already in stock")
        db.add(StockMoveLot(move_id=move.id, lot_id=lot.id, quantity=q or Decimal(1)))
        out.append((lot, q or Decimal(1)))
    db.flush()
    return out


def issue(db: Session, item: Item, move: StockMove, text: Optional[str], qty: Decimal, warehouse_id: int) -> list:
    """Lots going out with a move; the earliest-expiring first if none are named."""
    serial = item.tracking == "serial"
    held = lot_on_hand(db, item.id, warehouse_id)
    lots = {l.id: l for l in db.scalars(select(StockLot).where(StockLot.id.in_(list(held))))} if held else {}
    entries = parse(text, serial)
    takes: list[tuple[StockLot, Decimal]] = []
    if entries:
        if len(entries) == 1 and entries[0][1] is None and not serial:
            entries = [(entries[0][0], qty, None)]
        for number, q, _ in entries:
            lot = next((l for l in lots.values() if l.lot_number.lower() == number.lower()), None)
            want = q or Decimal(1)
            have = held.get(lot.id, ZERO) if lot else ZERO
            if lot is None or have < want:
                raise BusinessError(f"{item.code}: {'serial number' if serial else 'lot'} {number} "
                                    + ("isn't in stock here" if lot is None or have <= 0
                                       else f"only has {have.normalize():f} here"))
            takes.append((lot, want))
        total = sum((q for _, q in takes), ZERO)
        if total != qty:
            raise BusinessError(f"{item.code}: the {'serial numbers' if serial else 'lots'} add up to "
                                f"{total.normalize():f}, but {qty.normalize():f} is going out")
    else:
        left = qty
        order = sorted((l for l in lots.values() if held.get(l.id, ZERO) > 0),
                       key=lambda l: (l.expiry_date or date.max, l.created_at, l.id))
        for lot in order:
            if left <= 0:
                break
            take = min(left, held[lot.id])
            takes.append((lot, take))
            left -= take
        if left > 0:
            have = qty - left
            raise BusinessError(f"{item.code}: only {have.normalize():f} in stock "
                                f"({'serial numbers' if serial else 'lots'} are tracked, so it can't go below zero)")
    for lot, q in takes:
        db.add(StockMoveLot(move_id=move.id, lot_id=lot.id, quantity=-q))
    db.flush()
    return takes


def put_back(db: Session, move: StockMove, takes: list) -> None:
    for lot, q in takes:
        db.add(StockMoveLot(move_id=move.id, lot_id=lot.id, quantity=q))
    db.flush()


def lots_of(db: Session, moves: list[StockMove], item_id: int) -> list[tuple[StockLot, Decimal]]:
    """The lots some earlier moves took out of stock (for returns)."""
    out: dict = defaultdict(lambda: ZERO)
    lots = {}
    for m in moves:
        if m.item_id != item_id:
            continue
        for ml in db.scalars(select(StockMoveLot).where(StockMoveLot.move_id == m.id)):
            out[ml.lot_id] += -ml.quantity
            lots[ml.lot_id] = ml.lot
    return [(lots[k], v) for k, v in out.items() if v > 0]


def describe(db: Session, move_id: int) -> str:
    rows = db.scalars(select(StockMoveLot).where(StockMoveLot.move_id == move_id))
    return ", ".join(f"{r.lot.lot_number}" + (f" ({abs(r.quantity).normalize():f})" if abs(r.quantity) != 1 else "")
                     for r in rows)
