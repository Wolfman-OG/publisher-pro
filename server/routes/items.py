"""Items: the products and services you sell."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session as DbSession

from server.security.roles import require
from server.services import audit
from server.auth import current_user, get_db
from server.models import Account, Item, TaxCode, User
from server.services import BusinessError, get_or_404
from server.services.posting import account_by_key
from shared.schemas import ItemIn, ItemOut

router = APIRouter(prefix="/api/items", dependencies=[Depends(current_user)])


def _apply(db: DbSession, item: Item, payload: ItemIn) -> None:
    clash = db.scalar(select(Item).where(func.lower(Item.code) == payload.code.lower()))
    if clash is not None and clash.id != item.id:
        raise BusinessError(f"Item code {payload.code} is already used by {clash.name}")
    data = payload.model_dump(exclude={"units", "components"})
    data["barcode"] = (data.get("barcode") or "").strip() or None
    if data["barcode"]:
        _check_barcode(db, data["barcode"], item_id=item.id)
    if data["kind"] == "assembly":
        data["track_stock"] = True
    if data["tracking"] != "none" and not data["track_stock"]:
        raise BusinessError("Only items that track stock can have lot or serial numbers")
    if item.id is not None and data["tracking"] != (item.tracking or "none") and item.quantity_on_hand != 0:
        raise BusinessError(f"{item.code} has stock on hand; adjust it to zero before changing lot or serial tracking")
    if data["income_account_id"] is None:
        data["income_account_id"] = account_by_key(db, "sales").id
    account = db.get(Account, data["income_account_id"])
    if account is None or account.type != "income":
        raise BusinessError("The income account must be an income account")
    if data["tax_code_id"] is None:
        standard = db.scalar(select(TaxCode).where(TaxCode.code == "S"))
        if standard is None:
            raise BusinessError("Choose a tax code")
        data["tax_code_id"] = standard.id
    elif db.get(TaxCode, data["tax_code_id"]) is None:
        raise BusinessError("Tax code does not exist")
    if data["track_stock"]:
        if data["kind"] not in ("product", "assembly"):
            raise BusinessError("Only products and assemblies can track stock")
        if data["asset_account_id"] is not None:
            asset = db.get(Account, data["asset_account_id"])
            if asset is None or asset.subtype != "inventory":
                raise BusinessError("The stock account must be an inventory asset account")
        if not item.track_stock and item.id is not None:
            from server.models import StockMove

            if db.scalar(select(StockMove.id).where(StockMove.item_id == item.id, StockMove.status == "posted")):
                raise BusinessError(f"{item.code} already has stock movements")
    elif item.track_stock and (item.quantity_on_hand != 0 or item.stock_value != 0):
        raise BusinessError(f"{item.code} still has {item.quantity_on_hand.normalize():f} in stock worth "
                            f"{item.stock_value:,.2f}. Adjust the stock to zero before turning off tracking.")
    else:
        data["asset_account_id"] = None
    if data["preferred_vendor_id"] is not None:
        from server.models import Vendor

        if db.get(Vendor, data["preferred_vendor_id"]) is None:
            raise BusinessError("Supplier does not exist")
    if data["expense_account_id"] is not None:
        exp = db.get(Account, data["expense_account_id"])
        if exp is None or exp.subtype in ("accounts_receivable", "accounts_payable", "bank", "cash"):
            raise BusinessError("Choose an expense, cost of sales or asset account for purchases")
        if data["track_stock"] and exp.type != "expense":
            raise BusinessError("For an item that tracks stock, choose the cost of sales account it goes to "
                                "when sold (an expense account)")
    from server.services.custom_fields import clean_values

    data["custom"] = clean_values(db, "item", data["custom"], item.custom)
    for key, value in data.items():
        setattr(item, key, value)


def _check_barcode(db: DbSession, code: str, item_id=None, unit_id=None) -> None:
    from server.models import ItemUnit

    other = db.scalar(select(Item).where(Item.barcode == code))
    if other is not None and other.id != item_id:
        raise BusinessError(f"Barcode {code} is already used by {other.code} {other.name}")
    u = db.scalar(select(ItemUnit).where(ItemUnit.barcode == code))
    if u is not None and u.id != unit_id:
        owner = db.get(Item, u.item_id)
        raise BusinessError(f"Barcode {code} is already used by the {u.name} of {owner.code}")


def _sync_extras(db: DbSession, item: Item, payload: ItemIn) -> None:
    from server.models import ItemComponent, ItemUnit

    if payload.units is not None:
        existing = {u.id: u for u in db.scalars(select(ItemUnit).where(ItemUnit.item_id == item.id))}
        keep, names = set(), set()
        for u in payload.units:
            if u.name.strip().lower() in names or u.name.strip().lower() == item.unit.lower():
                raise BusinessError(f"The unit {u.name} is listed twice")
            names.add(u.name.strip().lower())
            row = existing.get(u.id) if u.id else None
            if row is None:
                row = ItemUnit(item_id=item.id)
                db.add(row)
            elif row.factor != u.factor and _used(db, row.id):
                raise BusinessError(f"The {row.name} is on documents already, so how many it holds can't change; "
                                    "add a new unit instead")
            code = (u.barcode or "").strip() or None
            row.name, row.factor, row.price, row.cost = u.name.strip(), u.factor, u.price, u.cost
            if code:
                db.flush()
                _check_barcode(db, code, item_id=None, unit_id=row.id)
                if code == item.barcode:
                    raise BusinessError(f"Barcode {code} is already the item's own barcode")
            row.barcode = code
            row.is_active = True
            db.flush()
            keep.add(row.id)
        for uid, row in existing.items():
            if uid not in keep:
                if _used(db, uid):
                    row.is_active = False
                else:
                    db.delete(row)
    if payload.components is not None:
        if item.kind != "assembly" and payload.components:
            raise BusinessError("Only assemblies have components")
        for c in db.scalars(select(ItemComponent).where(ItemComponent.assembly_id == item.id)):
            db.delete(c)
        db.flush()
        seen = set()
        for c in payload.components:
            comp = get_or_404(db, Item, c.component_id, "Component")
            if comp.id == item.id:
                raise BusinessError("An assembly can't be one of its own components")
            if comp.id in seen:
                raise BusinessError(f"{comp.code} is listed twice")
            seen.add(comp.id)
            if not comp.track_stock:
                raise BusinessError(f"{comp.code} doesn't track stock; components must be stock items")
            if db.scalar(select(ItemComponent.id).where(ItemComponent.assembly_id == comp.id,
                                                        ItemComponent.component_id == item.id)):
                raise BusinessError(f"{comp.code} is itself made with {item.code}")
            db.add(ItemComponent(assembly_id=item.id, component_id=comp.id, quantity=c.quantity))
    db.flush()


def _used(db: DbSession, unit_id: int) -> bool:
    from server.models import BillLine, InvoiceLine

    return bool(db.scalar(select(InvoiceLine.id).where(InvoiceLine.unit_id == unit_id).limit(1))
                or db.scalar(select(BillLine.id).where(BillLine.unit_id == unit_id).limit(1)))


def item_out(db: DbSession, items: list[Item]) -> list[ItemOut]:
    from server.models import ItemComponent, ItemUnit

    ids = [i.id for i in items]
    units, comps = {}, {}
    if ids:
        for u in db.scalars(select(ItemUnit).where(ItemUnit.item_id.in_(ids), ItemUnit.is_active.is_(True))
                            .order_by(ItemUnit.factor)):
            units.setdefault(u.item_id, []).append({"id": u.id, "name": u.name, "factor": str(u.factor),
                                                    "barcode": u.barcode, "price": str(u.price) if u.price is not None
                                                    else None, "cost": str(u.cost) if u.cost is not None else None})
        for c in db.scalars(select(ItemComponent).where(ItemComponent.assembly_id.in_(ids))):
            comps.setdefault(c.assembly_id, []).append({"component_id": c.component_id, "code": c.component.code,
                                                        "name": c.component.name, "quantity": str(c.quantity),
                                                        "unit": c.component.unit,
                                                        "average_cost": str(c.component.average_cost
                                                                            or c.component.cost)})
    out = []
    for i in items:
        o = ItemOut.model_validate(i)
        o.units, o.components = units.get(i.id, []), comps.get(i.id, [])
        out.append(o)
    return out


@router.get("", response_model=list[ItemOut])
def list_items(search: str = "", include_inactive: bool = False, db: DbSession = Depends(get_db)):
    q = select(Item).order_by(Item.code)
    if not include_inactive:
        q = q.where(Item.is_active.is_(True))
    if search.strip():
        like = f"%{search.strip()}%"
        q = q.where(or_(Item.code.ilike(like), Item.name.ilike(like), Item.barcode == search.strip()))
    return item_out(db, list(db.scalars(q)))


@router.get("/barcode/{code}")
def find_barcode(code: str, db: DbSession = Depends(get_db)):
    """The item (and unit) a scanned barcode belongs to."""
    from server.models import ItemUnit

    item = db.scalar(select(Item).where(Item.barcode == code.strip()))
    unit = None
    if item is None:
        unit = db.scalar(select(ItemUnit).where(ItemUnit.barcode == code.strip(), ItemUnit.is_active.is_(True)))
        item = db.get(Item, unit.item_id) if unit else None
    if item is None:
        raise BusinessError(f"No item has barcode {code}", status_code=404)
    return {"item": item_out(db, [item])[0].model_dump(mode="json"), "unit_id": unit.id if unit else None}


@router.post("", response_model=ItemOut, status_code=201)
def create_item(payload: ItemIn, db: DbSession = Depends(get_db),
                user: User = Depends(require("lists.edit"))):
    item = Item()
    _apply(db, item, payload)
    db.add(item)
    db.flush()
    _sync_extras(db, item, payload)
    audit.record(db, user, "create", "item", item.id, f"Added item {item.code} {item.name} at {item.price}")
    db.commit()
    return item_out(db, [item])[0]


@router.put("/{item_id}", response_model=ItemOut)
def update_item(item_id: int, payload: ItemIn, db: DbSession = Depends(get_db),
                user: User = Depends(require("lists.edit"))):
    item = get_or_404(db, Item, item_id, "Item")
    fields = ("code", "name", "kind", "unit", "price", "income_account_id", "tax_code_id", "cost",
              "expense_account_id", "track_stock", "asset_account_id", "reorder_point", "reorder_qty",
              "preferred_vendor_id", "is_active", "barcode", "tracking")
    before = audit.snapshot(item, fields)
    _apply(db, item, payload)
    _sync_extras(db, item, payload)
    audit.record(db, user, "update", "item", item.id, f"Changed item {item.code} {item.name}",
                 audit.changes(before, audit.snapshot(item, fields)))
    db.commit()
    return item_out(db, [item])[0]
