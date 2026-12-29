"""Assemblies (Stage 14d): items made from other stock items.

Building takes the components out of stock (at their cost) and puts the
finished assemblies in at the total of those costs:

    Dr Inventory (the assembly's stock account)
        Cr Inventory (each component's stock account)

When they're all the same Inventory account, the ledger doesn't change: only
the quantities do. Voiding a build puts the components back.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from server.models import AssemblyBuild, Item, ItemComponent, JournalEntry
from server.services import ZERO, BusinessError, get_or_404, money
from server.services import stock_moves
from server.services.numbering import next_number
from server.services.posting import LineIn, post_entry, void_entry


def components(db: Session, item_id: int) -> list[ItemComponent]:
    return list(db.scalars(select(ItemComponent).where(ItemComponent.assembly_id == item_id)))


def can_build(db: Session, item: Item, warehouse_id: int) -> dict:
    """How many could be built from what's in the warehouse, and what each needs."""
    from server.services.warehouses import qty_in

    rows, most = [], None
    for c in components(db, item.id):
        have = qty_in(db, c.component_id, warehouse_id)
        n = (have / c.quantity).to_integral_value(rounding="ROUND_FLOOR") if c.quantity else ZERO
        most = n if most is None else min(most, n)
        rows.append({"component_id": c.component_id, "code": c.component.code, "name": c.component.name,
                     "per_unit": c.quantity, "on_hand": have, "unit_cost": stock_moves.average(c.component)})
    return {"components": rows, "can_build": max(most or ZERO, ZERO),
            "unit_cost": money(sum((r["per_unit"] * r["unit_cost"] for r in rows), ZERO))}


def build(db: Session, item_id: int, qty, on: date, warehouse_id: Optional[int], memo: Optional[str],
          lots: Optional[str], component_lots: Optional[dict], user_id: Optional[int]) -> AssemblyBuild:
    from server.services.warehouses import qty_in, resolve

    item = get_or_404(db, Item, item_id, "Item")
    if item.kind != "assembly":
        raise BusinessError(f"{item.code} isn't an assembly")
    comps = components(db, item.id)
    if not comps:
        raise BusinessError(f"{item.code} has no components; add them on the item first")
    qty = Decimal(str(qty))
    if qty <= 0:
        raise BusinessError("Build at least one")
    wh = resolve(db, warehouse_id)
    short = []
    for c in comps:
        need = c.quantity * qty
        have = qty_in(db, c.component_id, wh.id)
        if have < need:
            short.append(f"{c.component.code} (need {need.normalize():f}, have {have.normalize():f})")
    if short:
        raise BusinessError(f"Not enough in {wh.name} to build {qty.normalize():f}: " + "; ".join(short))
    b = AssemblyBuild(number=next_number(db, "build"), build_date=on, item_id=item.id, quantity=qty,
                      warehouse_id=wh.id, memo=(memo or "").strip() or None, created_by=user_id)
    db.add(b)
    db.flush()
    label = f"Build {b.number}: {qty.normalize():f} x {item.code}"
    credits: dict[int, Decimal] = defaultdict(lambda: ZERO)
    total = ZERO
    for c in comps:
        m = stock_moves.move_out(db, c.component, c.quantity * qty, on, "build", b.id, c.id, label, wh.id,
                                 (component_lots or {}).get(c.component_id))
        credits[stock_moves.asset_account_id(db, c.component)] += -m.value
        total += -m.value
    stock_moves.move_in(db, item, qty, total, on, "build", b.id, None, label, wh.id, lots)
    b.total_cost = total
    debit_acc = stock_moves.asset_account_id(db, item)
    net = defaultdict(lambda: ZERO)
    net[debit_acc] += total
    for acc, v in credits.items():
        net[acc] -= v
    lines = [LineIn(a, debit=v, description=label) if v > 0 else LineIn(a, credit=-v, description=label)
             for a, v in net.items() if v != 0]
    if len(lines) >= 2:
        b.journal_entry_id = post_entry(db, on, lines, memo=label, source_type="build", source_id=b.id,
                                        user_id=user_id).id
        stock_moves.link(db, "build", b.id, b.journal_entry_id)
    db.flush()
    return b


def void_build(db: Session, b: AssemblyBuild, reason: str) -> None:
    from server.services.warehouses import qty_in

    if b.status == "void":
        raise BusinessError(f"{b.number} is already void")
    if qty_in(db, b.item_id, b.warehouse_id) < b.quantity:
        raise BusinessError(f"Some of the {b.item.code} built have already been sold or moved, so {b.number} can't "
                            "be voided")
    if b.journal_entry_id:
        void_entry(db, db.get(JournalEntry, b.journal_entry_id), reason or f"{b.number} voided", allow_source=True)
    stock_moves.void(db, "build", b.id)
    b.status = "void"
    db.flush()
