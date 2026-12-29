"""Stage 14d routes: warehouses and transfers, assemblies and builds, lots and
serial numbers, the costing method, and barcode labels."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import List, Optional

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session as DbSession

from server.auth import current_user, get_db
from server.models import (AssemblyBuild, Item, StockLot, StockMove, StockMoveLot, StockTransfer, User, Warehouse)
from server.routes.sales2 import plain
from server.security.roles import require
from server.services import BusinessError, audit, get_or_404
from server.services import assemblies as asm
from server.services import fifo
from server.services import lots as lot_service
from server.services import warehouses as whs

router = APIRouter(prefix="/api", dependencies=[Depends(current_user)])


class WarehouseIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    code: Optional[str] = Field(default=None, max_length=20)
    address: Optional[str] = None
    is_default: bool = False
    is_active: bool = True


class TransferLineIn(BaseModel):
    item_id: int
    quantity: Decimal = Field(gt=0)
    lots: Optional[str] = Field(default=None, max_length=4000)


class TransferIn(BaseModel):
    transfer_date: date
    from_warehouse_id: int
    to_warehouse_id: int
    memo: Optional[str] = None
    lines: List[TransferLineIn] = Field(min_length=1)


class BuildIn(BaseModel):
    item_id: int
    quantity: Decimal = Field(gt=0)
    build_date: date
    warehouse_id: Optional[int] = None
    memo: Optional[str] = None
    lots: Optional[str] = Field(default=None, max_length=4000)
    component_lots: dict[int, str] = {}


class ReasonIn(BaseModel):
    reason: str = ""


class CostingIn(BaseModel):
    method: str


# -- warehouses --------------------------------------------------------------------------------

def _wh(db: DbSession, w: Warehouse, totals: Optional[dict] = None) -> dict:
    return plain({"id": w.id, "name": w.name, "code": w.code, "address": w.address, "is_default": w.is_default,
                  "is_active": w.is_active, "items": (totals or {}).get(w.id, {}).get("items", 0),
                  "units": (totals or {}).get(w.id, {}).get("units", Decimal("0"))})


@router.get("/warehouses")
def list_warehouses(include_inactive: bool = False, db: DbSession = Depends(get_db)):
    whs.default(db)
    totals: dict = {}
    for (iid, wid), q in whs.on_hand(db).items():
        if q:
            t = totals.setdefault(wid, {"items": 0, "units": Decimal("0")})
            t["items"] += 1
            t["units"] += q
    q = select(Warehouse).order_by(Warehouse.is_default.desc(), func.lower(Warehouse.name))
    if not include_inactive:
        q = q.where(Warehouse.is_active.is_(True))
    rows = [_wh(db, w, totals) for w in db.scalars(q)]
    db.commit()
    return rows


def _apply_wh(db: DbSession, w: Warehouse, p: WarehouseIn) -> None:
    clash = db.scalar(select(Warehouse).where(func.lower(Warehouse.name) == p.name.strip().lower()))
    if clash is not None and clash is not w:
        raise BusinessError(f"There is already a warehouse called {clash.name}")
    if w.id and w.is_default and not p.is_active:
        raise BusinessError("The default warehouse can't be made inactive; make another the default first")
    if w.id and not p.is_active and any(q for (i, wid), q in whs.on_hand(db, warehouse_id=w.id).items()):
        raise BusinessError(f"{w.name} still has stock; transfer it out first")
    w.name, w.code = p.name.strip(), (p.code or "").strip().upper() or None
    w.address, w.is_active = (p.address or "").strip() or None, p.is_active


@router.post("/warehouses", status_code=201)
def create_warehouse(payload: WarehouseIn, db: DbSession = Depends(get_db),
                     user: User = Depends(require("inventory.adjust"))):
    w = Warehouse()
    _apply_wh(db, w, payload)
    db.add(w)
    db.flush()
    if payload.is_default:
        whs.set_default(db, w)
    audit.record(db, user, "create", "warehouse", w.id, f"Added warehouse {w.name}")
    db.commit()
    return _wh(db, w)


@router.put("/warehouses/{wid}")
def update_warehouse(wid: int, payload: WarehouseIn, db: DbSession = Depends(get_db),
                     user: User = Depends(require("inventory.adjust"))):
    w = get_or_404(db, Warehouse, wid, "Warehouse")
    _apply_wh(db, w, payload)
    if payload.is_default:
        whs.set_default(db, w)
    audit.record(db, user, "update", "warehouse", w.id, f"Changed warehouse {w.name}")
    db.commit()
    return _wh(db, w)


@router.get("/warehouses/stock")
def stock_by_warehouse(warehouse_id: Optional[int] = None, db: DbSession = Depends(get_db)):
    names = {w.id: w.name for w in db.scalars(select(Warehouse))}
    items = {i.id: i for i in db.scalars(select(Item).where(Item.track_stock.is_(True)))}
    rows = []
    for (iid, wid), q in sorted(whs.on_hand(db, warehouse_id=warehouse_id).items(),
                                key=lambda kv: (items[kv[0][0]].code if kv[0][0] in items else "", kv[0][1])):
        if q == 0 or iid not in items:
            continue
        i = items[iid]
        rows.append({"item_id": iid, "code": i.code, "name": i.name, "unit": i.unit, "warehouse_id": wid,
                     "warehouse": names.get(wid, "?"), "quantity": q})
    return plain(rows)


def _transfer(db: DbSession, t: StockTransfer) -> dict:
    return plain({"id": t.id, "number": t.number, "transfer_date": t.transfer_date,
                  "from_warehouse_id": t.from_warehouse_id, "from_warehouse": db.get(Warehouse, t.from_warehouse_id).name,
                  "to_warehouse_id": t.to_warehouse_id, "to_warehouse": db.get(Warehouse, t.to_warehouse_id).name,
                  "memo": t.memo, "status": t.status,
                  "lines": [{"item_id": l.item_id, "code": l.item.code, "name": l.item.name, "quantity": l.quantity,
                             "lots": l.lots} for l in t.lines]})


@router.get("/stock-transfers")
def list_transfers(db: DbSession = Depends(get_db)):
    return [_transfer(db, t) for t in db.scalars(select(StockTransfer).order_by(StockTransfer.transfer_date.desc(),
                                                                                StockTransfer.id.desc()).limit(5000))]


@router.post("/stock-transfers", status_code=201)
def create_transfer(payload: TransferIn, db: DbSession = Depends(get_db),
                    user: User = Depends(require("inventory.adjust"))):
    t = whs.transfer(db, payload.transfer_date, payload.from_warehouse_id, payload.to_warehouse_id,
                     [l.model_dump() for l in payload.lines], payload.memo, user.id)
    out = _transfer(db, t)
    audit.record(db, user, "post", "stock_transfer", t.id,
                 f"Transfer {t.number}: {len(t.lines)} item(s) from {out['from_warehouse']} to {out['to_warehouse']}")
    db.commit()
    return out


@router.post("/stock-transfers/{tid}/void")
def void_transfer(tid: int, payload: ReasonIn, db: DbSession = Depends(get_db),
                  user: User = Depends(require("inventory.adjust"))):
    t = get_or_404(db, StockTransfer, tid, "Transfer")
    whs.void_transfer(db, t)
    audit.record(db, user, "void", "stock_transfer", t.id, f"Voided transfer {t.number}", {"reason": payload.reason})
    db.commit()
    return _transfer(db, t)


# -- assemblies -----------------------------------------------------------------------------------

def _build(db: DbSession, b: AssemblyBuild) -> dict:
    return plain({"id": b.id, "number": b.number, "build_date": b.build_date, "item_id": b.item_id,
                  "code": b.item.code, "name": b.item.name, "quantity": b.quantity, "warehouse_id": b.warehouse_id,
                  "warehouse": db.get(Warehouse, b.warehouse_id).name, "total_cost": b.total_cost,
                  "unit_cost": (b.total_cost / b.quantity).quantize(Decimal("0.01")) if b.quantity else None,
                  "memo": b.memo, "status": b.status, "journal_entry_id": b.journal_entry_id})


@router.get("/assemblies/{item_id}/can-build")
def can_build(item_id: int, warehouse_id: Optional[int] = None, db: DbSession = Depends(get_db)):
    item = get_or_404(db, Item, item_id, "Item")
    out = asm.can_build(db, item, whs.resolve(db, warehouse_id).id)
    db.commit()
    return plain(out)


@router.get("/builds")
def list_builds(db: DbSession = Depends(get_db)):
    return [_build(db, b) for b in db.scalars(select(AssemblyBuild).order_by(AssemblyBuild.build_date.desc(),
                                                                             AssemblyBuild.id.desc()).limit(5000))]


@router.post("/builds", status_code=201)
def create_build(payload: BuildIn, db: DbSession = Depends(get_db), user: User = Depends(require("inventory.adjust"))):
    b = asm.build(db, payload.item_id, payload.quantity, payload.build_date, payload.warehouse_id, payload.memo,
                  payload.lots, payload.component_lots, user.id)
    audit.record(db, user, "post", "build", b.id,
                 f"Built {b.quantity.normalize():f} x {b.item.code} ({b.number}), cost {b.total_cost:,.2f}")
    db.commit()
    return _build(db, b)


@router.post("/builds/{bid}/void")
def void_build(bid: int, payload: ReasonIn, db: DbSession = Depends(get_db),
               user: User = Depends(require("inventory.adjust"))):
    b = get_or_404(db, AssemblyBuild, bid, "Build")
    asm.void_build(db, b, payload.reason)
    audit.record(db, user, "void", "build", b.id, f"Voided build {b.number}", {"reason": payload.reason})
    db.commit()
    return _build(db, b)


# -- lots and serial numbers ------------------------------------------------------------------------

@router.get("/lots")
def list_lots(item_id: Optional[int] = None, warehouse_id: Optional[int] = None, in_stock: bool = True,
              search: str = "", db: DbSession = Depends(get_db)):
    names = {w.id: w.name for w in db.scalars(select(Warehouse))}
    q = select(StockMoveLot.lot_id, StockMove.warehouse_id, func.sum(StockMoveLot.quantity)) \
        .join(StockMove, StockMove.id == StockMoveLot.move_id).where(StockMove.status == "posted") \
        .group_by(StockMoveLot.lot_id, StockMove.warehouse_id)
    if warehouse_id:
        q = q.where(StockMove.warehouse_id == warehouse_id)
    qty = {}
    for lid, wid, s in db.execute(q):
        qty[(lid, wid)] = Decimal(s)
    lq = select(StockLot).order_by(StockLot.item_id, StockLot.expiry_date.nulls_last(), StockLot.lot_number)
    if item_id:
        lq = lq.where(StockLot.item_id == item_id)
    if search.strip():
        lq = lq.where(StockLot.lot_number.ilike(f"%{search.strip()}%"))
    items = {i.id: i for i in db.scalars(select(Item).where(Item.tracking != "none"))}
    rows = []
    for lot in db.scalars(lq):
        per = {wid: q for (lid, wid), q in qty.items() if lid == lot.id}
        total = sum(per.values(), Decimal("0"))
        if in_stock and total <= 0:
            continue
        i = items.get(lot.item_id)
        for wid, q in (per.items() if per else [(None, Decimal("0"))]):
            if in_stock and q <= 0:
                continue
            rows.append({"lot_id": lot.id, "lot_number": lot.lot_number, "item_id": lot.item_id,
                         "code": i.code if i else "", "name": i.name if i else "",
                         "tracking": i.tracking if i else "", "expiry_date": lot.expiry_date,
                         "warehouse_id": wid, "warehouse": names.get(wid, ""), "quantity": q,
                         "expired": bool(lot.expiry_date and lot.expiry_date < date.today() and q > 0)})
    return plain(rows)


@router.get("/lots/{lot_id}/history")
def lot_history(lot_id: int, db: DbSession = Depends(get_db)):
    """Where a lot or serial number came from and went to."""
    lot = get_or_404(db, StockLot, lot_id, "Lot")
    names = {w.id: w.name for w in db.scalars(select(Warehouse))}
    rows = []
    for ml, m in db.execute(select(StockMoveLot, StockMove).join(StockMove, StockMove.id == StockMoveLot.move_id)
                            .where(StockMoveLot.lot_id == lot.id).order_by(StockMove.move_date, StockMove.id)):
        rows.append({"date": m.move_date, "quantity": ml.quantity, "warehouse": names.get(m.warehouse_id, ""),
                     "source_type": m.source_type, "source_id": m.source_id, "memo": m.memo, "status": m.status})
    item = db.get(Item, lot.item_id)
    return plain({"lot_number": lot.lot_number, "item": f"{item.code} {item.name}", "expiry_date": lot.expiry_date,
                  "moves": rows})


# -- costing method ---------------------------------------------------------------------------------

@router.get("/inventory/costing")
def get_costing(db: DbSession = Depends(get_db)):
    return {"method": fifo.method(db)}


@router.put("/inventory/costing")
def set_costing(payload: CostingIn, db: DbSession = Depends(get_db), user: User = Depends(require("settings.manage"))):
    old = fifo.method(db)
    out = fifo.set_method(db, payload.method)
    if old != out["method"]:
        audit.record(db, user, "update", "settings", None,
                     f"Inventory costing changed from {old} to {out['method']}"
                     + (f" ({out['items']} items start FIFO at their current value)" if out["method"] == "fifo" else ""))
    db.commit()
    return out


@router.get("/items/{item_id}/cost-layers")
def cost_layers(item_id: int, db: DbSession = Depends(get_db)):
    return plain(fifo.layers_for(db, item_id))


# -- barcode labels ---------------------------------------------------------------------------------

@router.get("/items/labels.pdf")
def labels(ids: str = Query(..., description="comma-separated item ids"), copies: int = Query(1, ge=1, le=200),
           price: bool = True, db: DbSession = Depends(get_db)):
    from server.forms.labels_pdf import labels_pdf

    want = [int(x) for x in ids.split(",") if x.strip().isdigit()]
    items = [i for i in (db.get(Item, x) for x in want) if i is not None]
    if not items:
        raise BusinessError("Choose the items to print labels for")
    missing = [i.code for i in items if not i.barcode]
    if missing:
        raise BusinessError("These items have no barcode yet: " + ", ".join(missing))
    return Response(labels_pdf(items, copies, price), media_type="application/pdf",
                    headers={"Content-Disposition": 'inline; filename="Barcode labels.pdf"'})
