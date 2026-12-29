"""Stage 14c routes: intercompany transactions, mileage, and the accountant's copy."""

from __future__ import annotations

import base64
import binascii
import json
from datetime import date
from decimal import Decimal
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session as DbSession

from server.auth import current_user, get_company, get_db
from server.models import (Account, Customer, IntercompanyEntry, Job, MileageRate, MileageTrip, User, Vehicle)
from server.routes.sales2 import plain
from server.security.roles import has, require
from server.services import BusinessError, audit, get_or_404
from server.services import accountant_copy as acopy
from server.services import intercompany as ic
from server.services import mileage as ml

router = APIRouter(prefix="/api", dependencies=[Depends(current_user)])
MAX_UPLOAD = 512 * 1024 * 1024


def _decode(content: str) -> bytes:
    try:
        return base64.b64decode(content, validate=True)
    except (binascii.Error, ValueError):
        raise BusinessError("The file could not be read") from None


# -- intercompany ----------------------------------------------------------------------------------

class IntercompanyIn(BaseModel):
    company_id: str
    kind: Literal["charge", "send", "charged", "receive"]
    entry_date: date
    amount: Decimal = Field(gt=0)
    my_account_id: int
    their_account_id: int
    memo: Optional[str] = Field(default=None, max_length=500)


class ReasonIn(BaseModel):
    reason: str = ""


def _ic(db: DbSession, e: IntercompanyEntry) -> dict:
    acc = db.get(Account, e.account_id)
    return plain({"id": e.id, "number": e.number, "link_id": e.link_id, "company_id": e.counterpart_id,
                  "company_name": e.counterpart_name, "their_number": e.counterpart_number, "kind": e.kind,
                  "kind_label": ic.KINDS[e.kind][0], "entry_date": e.entry_date, "amount": abs(e.amount),
                  "effect": e.amount, "account_id": e.account_id, "account": f"{acc.code} {acc.name}" if acc else "",
                  "memo": e.memo, "status": e.status, "started_here": e.started_here,
                  "journal_entry_id": e.journal_entry_id})


@router.get("/intercompany/companies")
def ic_companies(request: Request, company=Depends(get_company), user: User = Depends(current_user)):
    registry = request.app.state.companies
    out = []
    for n in registry.names():
        if n["id"] == company.id:
            continue
        cf = registry.get(n["id"])
        try:
            with cf.db.session_factory() as db:
                u = db.scalar(select(User).where(func.lower(User.username) == user.username.lower()))
                ok = u is not None and has(u, "journal.post")
        except Exception:  # noqa: BLE001
            ok = False
        out.append({"id": n["id"], "name": n["name"], "can_post": ok})
    return out


@router.get("/intercompany/companies/{cid}/accounts")
def ic_accounts(cid: str, request: Request, user: User = Depends(require("journal.post"))):
    cf = request.app.state.companies.get(cid)
    with cf.db.session_factory() as db:
        ic.other_user(db, user.username)
        return [{"id": a.id, "code": a.code, "name": a.name, "type": a.type, "subtype": a.subtype,
                 "system_key": a.system_key, "currency": a.currency}
                for a in db.scalars(select(Account).where(Account.is_active.is_(True)).order_by(Account.code))]


@router.get("/intercompany")
def ic_list(company_id: Optional[str] = None, db: DbSession = Depends(get_db),
            user: User = Depends(require("journal.view"))):
    q = select(IntercompanyEntry).order_by(IntercompanyEntry.entry_date.desc(), IntercompanyEntry.id.desc())
    if company_id:
        q = q.where(IntercompanyEntry.counterpart_id == company_id)
    return [_ic(db, e) for e in db.scalars(q.limit(5000))]


@router.get("/intercompany/balances")
def ic_balances(request: Request, as_of: Optional[date] = None, db: DbSession = Depends(get_db),
                company=Depends(get_company), user: User = Depends(require("journal.view"))):
    return plain(ic.check_with(request.app.state.companies, company, db, as_of))


@router.post("/intercompany", status_code=201)
def ic_create(payload: IntercompanyIn, request: Request, db: DbSession = Depends(get_db), company=Depends(get_company),
              user: User = Depends(require("journal.post"))):
    there = request.app.state.companies.get(payload.company_id)
    with there.db.session_factory() as db_there:
        e = ic.create(company, there, db, db_there, user, payload.kind, payload.entry_date, payload.amount,
                      payload.my_account_id, payload.their_account_id, payload.memo)
        summary = f"Intercompany {e.number} with {e.counterpart_name}: {ic.KINDS[e.kind][0].lower()} {abs(e.amount):,.2f}"
        mirror = db_there.scalar(select(IntercompanyEntry).where(IntercompanyEntry.link_id == e.link_id))
        audit.record(db_there, None, "post", "intercompany", mirror.id,
                     f"Intercompany {mirror.number} from {mirror.counterpart_name}: "
                     f"{ic.KINDS[mirror.kind][0].lower()} {abs(mirror.amount):,.2f}", username=user.username)
        db_there.commit()
        try:
            audit.record(db, user, "post", "intercompany", e.id, summary)
            db.commit()
        except Exception:
            db.rollback()
            ic.void(there, db_there, None, user, mirror, "Could not be saved in the other company")
            db_there.commit()
            raise
    return _ic(db, e)


@router.post("/intercompany/{eid}/void")
def ic_void(eid: int, payload: ReasonIn, request: Request, db: DbSession = Depends(get_db),
            company=Depends(get_company), user: User = Depends(require("journal.post"))):
    e = get_or_404(db, IntercompanyEntry, eid, "Intercompany entry")
    try:
        there = request.app.state.companies.get(e.counterpart_id)
    except Exception:  # noqa: BLE001  (the other company was deleted)
        there = None
    if there is None:
        ic.void(company, db, None, user, e, payload.reason)
    else:
        with there.db.session_factory() as db_there:
            ic.void(company, db, db_there, user, e, payload.reason)
            audit.record(db_there, None, "void", "intercompany", None,
                         f"Intercompany entry with {company.id} voided from the other company", username=user.username)
            db_there.commit()
    audit.record(db, user, "void", "intercompany", e.id, f"Voided intercompany {e.number}", {"reason": payload.reason})
    db.commit()
    return _ic(db, e)


# -- mileage --------------------------------------------------------------------------------------

class VehicleIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    plate: Optional[str] = Field(default=None, max_length=20)
    notes: Optional[str] = None
    is_active: bool = True


class RateIn(BaseModel):
    effective_from: date
    cost_rate: Decimal = Field(ge=0)
    billing_rate: Decimal = Field(ge=0)


class TripIn(BaseModel):
    trip_date: date
    vehicle_id: int
    driver: Optional[str] = Field(default=None, max_length=120)
    start_odometer: Optional[Decimal] = Field(default=None, ge=0)
    end_odometer: Optional[Decimal] = Field(default=None, ge=0)
    distance: Optional[Decimal] = Field(default=None, ge=0)
    purpose: str = Field(min_length=1, max_length=300)
    customer_id: Optional[int] = None
    job_id: Optional[int] = None
    billable: bool = False
    notes: Optional[str] = None


class MileageInvoiceIn(BaseModel):
    customer_id: int
    trip_ids: List[int] = Field(min_length=1)
    invoice_date: date


def _vehicle(db: DbSession, v: Vehicle) -> dict:
    n, km = db.execute(select(func.count(MileageTrip.id), func.coalesce(func.sum(MileageTrip.distance), 0))
                       .where(MileageTrip.vehicle_id == v.id)).one()
    last = db.scalar(select(func.max(MileageTrip.end_odometer)).where(MileageTrip.vehicle_id == v.id))
    return plain({"id": v.id, "name": v.name, "plate": v.plate, "notes": v.notes, "is_active": v.is_active,
                  "trips": n, "distance": Decimal(km), "last_odometer": last})


@router.get("/vehicles")
def list_vehicles(include_inactive: bool = False, db: DbSession = Depends(get_db)):
    q = select(Vehicle).order_by(func.lower(Vehicle.name))
    if not include_inactive:
        q = q.where(Vehicle.is_active.is_(True))
    return [_vehicle(db, v) for v in db.scalars(q)]


def _apply_vehicle(db: DbSession, v: Vehicle, p: VehicleIn) -> None:
    clash = db.scalar(select(Vehicle).where(func.lower(Vehicle.name) == p.name.strip().lower()))
    if clash is not None and clash is not v:
        raise BusinessError(f"There is already a vehicle called {clash.name}")
    v.name, v.plate = p.name.strip(), (p.plate or "").strip().upper() or None
    v.notes, v.is_active = (p.notes or "").strip() or None, p.is_active


@router.post("/vehicles", status_code=201)
def create_vehicle(payload: VehicleIn, db: DbSession = Depends(get_db), user: User = Depends(require("lists.edit"))):
    v = Vehicle()
    _apply_vehicle(db, v, payload)
    db.add(v)
    db.flush()
    audit.record(db, user, "create", "vehicle", v.id, f"Added vehicle {v.name}")
    db.commit()
    return _vehicle(db, v)


@router.put("/vehicles/{vid}")
def update_vehicle(vid: int, payload: VehicleIn, db: DbSession = Depends(get_db),
                   user: User = Depends(require("lists.edit"))):
    v = get_or_404(db, Vehicle, vid, "Vehicle")
    _apply_vehicle(db, v, payload)
    audit.record(db, user, "update", "vehicle", v.id, f"Changed vehicle {v.name}")
    db.commit()
    return _vehicle(db, v)


@router.get("/mileage/rates")
def list_rates(db: DbSession = Depends(get_db)):
    return [plain({"id": r.id, "effective_from": r.effective_from, "cost_rate": r.cost_rate,
                   "billing_rate": r.billing_rate})
            for r in db.scalars(select(MileageRate).order_by(MileageRate.effective_from.desc()))]


@router.post("/mileage/rates", status_code=201)
def add_rate(payload: RateIn, db: DbSession = Depends(get_db), user: User = Depends(require("lists.edit"))):
    r = ml.set_rate(db, payload.effective_from, payload.cost_rate, payload.billing_rate)
    audit.record(db, user, "update", "mileage_rate", r.id,
                 f"Mileage rates from {r.effective_from:%d %b %Y}: cost {r.cost_rate.normalize():f}/km, "
                 f"billing {r.billing_rate.normalize():f}/km")
    db.commit()
    return plain({"id": r.id, "effective_from": r.effective_from, "cost_rate": r.cost_rate,
                  "billing_rate": r.billing_rate})


def _trip(db: DbSession, t: MileageTrip, names: Optional[dict] = None) -> dict:
    cost, bill = ml.value(db, t)
    cust = db.get(Customer, t.customer_id) if t.customer_id else None
    job = db.get(Job, t.job_id) if t.job_id else None
    inv = None
    if t.invoice_id:
        from server.models import Invoice

        inv = db.get(Invoice, t.invoice_id)
    return plain({"id": t.id, "trip_date": t.trip_date, "vehicle_id": t.vehicle_id, "vehicle": t.vehicle.name,
                  "driver": t.driver, "start_odometer": t.start_odometer, "end_odometer": t.end_odometer,
                  "distance": t.distance, "purpose": t.purpose, "customer_id": t.customer_id,
                  "customer_name": cust.name if cust else None, "job_id": t.job_id, "job_name": job.name if job else None,
                  "billable": t.billable, "invoice_id": t.invoice_id, "invoice_number": inv.number if inv else None,
                  "notes": t.notes, "cost": cost, "billing": bill if t.billable else None})


@router.get("/mileage/trips")
def list_trips(vehicle_id: Optional[int] = None, customer_id: Optional[int] = None, date_from: Optional[date] = None,
               date_to: Optional[date] = None, unbilled: bool = False, db: DbSession = Depends(get_db)):
    q = select(MileageTrip).order_by(MileageTrip.trip_date.desc(), MileageTrip.id.desc())
    if vehicle_id:
        q = q.where(MileageTrip.vehicle_id == vehicle_id)
    if customer_id:
        q = q.where(MileageTrip.customer_id == customer_id)
    if date_from:
        q = q.where(MileageTrip.trip_date >= date_from)
    if date_to:
        q = q.where(MileageTrip.trip_date <= date_to)
    if unbilled:
        q = q.where(MileageTrip.billable.is_(True), MileageTrip.invoice_id.is_(None))
    return [_trip(db, t) for t in db.scalars(q.limit(10000))]


@router.post("/mileage/trips", status_code=201)
def create_trip(payload: TripIn, db: DbSession = Depends(get_db), user: User = Depends(require("lists.edit"))):
    t = ml.apply(db, MileageTrip(created_by=user.id), payload)
    db.add(t)
    db.flush()
    audit.record(db, user, "create", "mileage_trip", t.id,
                 f"Trip {t.trip_date:%d %b %Y} in {t.vehicle.name}: {t.distance.normalize():f} km, {t.purpose}")
    db.commit()
    return _trip(db, t)


@router.put("/mileage/trips/{tid}")
def update_trip(tid: int, payload: TripIn, db: DbSession = Depends(get_db),
                user: User = Depends(require("lists.edit"))):
    t = ml.apply(db, get_or_404(db, MileageTrip, tid, "Trip"), payload)
    audit.record(db, user, "update", "mileage_trip", t.id, f"Changed the trip on {t.trip_date:%d %b %Y}")
    db.commit()
    return _trip(db, t)


@router.delete("/mileage/trips/{tid}")
def delete_trip(tid: int, db: DbSession = Depends(get_db), user: User = Depends(require("lists.edit"))):
    t = get_or_404(db, MileageTrip, tid, "Trip")
    if t.invoice_id:
        raise BusinessError("This trip has been invoiced; void the invoice first")
    audit.record(db, user, "delete", "mileage_trip", t.id, f"Deleted the trip on {t.trip_date:%d %b %Y}")
    db.delete(t)
    db.commit()
    return {"ok": True}


@router.post("/mileage/invoice", status_code=201)
def invoice_mileage(payload: MileageInvoiceIn, db: DbSession = Depends(get_db),
                    user: User = Depends(require("invoices.post"))):
    inv = ml.invoice_trips(db, payload.customer_id, payload.trip_ids, payload.invoice_date, user.id)
    audit.record(db, user, "post", "invoice", inv.id,
                 f"Invoiced {len(payload.trip_ids)} mileage trip(s) to {inv.customer.name}: {inv.number} "
                 f"for {inv.total:,.2f}")
    db.commit()
    return {"id": inv.id, "number": inv.number, "total": str(inv.total)}


# -- the accountant's copy --------------------------------------------------------------------------

class CopyIn(BaseModel):
    dividing_date: date


class FileIn(BaseModel):
    filename: str = Field(default="", max_length=255)
    content_base64: str


def _status(db: DbSession) -> Optional[dict]:
    st = acopy.status(db)
    if st:
        st.pop("accounts", None)
    return st


@router.get("/accountant-copy")
def copy_status(db: DbSession = Depends(get_db)):
    return {"status": _status(db)}


@router.post("/accountant-copy", status_code=201)
def make_copy(payload: CopyIn, db: DbSession = Depends(get_db), company=Depends(get_company),
              user: User = Depends(require("settings.manage"))):
    path = acopy.create(company, db, payload.dividing_date, user)
    audit.record(db, user, "export", "accountant_copy", None,
                 f"Made an accountant's copy with dividing date {payload.dividing_date:%d %b %Y} ({path.name})")
    db.commit()
    return {"status": _status(db), "file": path.name}


@router.get("/accountant-copy/file")
def copy_file(db: DbSession = Depends(get_db), company=Depends(get_company),
              user: User = Depends(require("settings.manage"))):
    st = acopy.status(db)
    if not st or st["mode"] != "client":
        raise BusinessError("No accountant's copy is out for this company")
    from pathlib import Path

    path = Path(company.backup_dir) / st["file"]
    if not path.is_file():
        raise BusinessError("The copy file is no longer in the backup folder", status_code=404)
    return FileResponse(path, media_type="application/octet-stream", filename=path.name)


@router.delete("/accountant-copy")
def remove_copy(db: DbSession = Depends(get_db), user: User = Depends(require("settings.manage"))):
    st = acopy.remove(db)
    audit.record(db, user, "update", "accountant_copy", None,
                 f"Removed the accountant's copy restriction (dividing date {st['dividing_date']}); "
                 "its changes can no longer be imported")
    db.commit()
    return {"status": None}


@router.post("/accountant-copy/changes/preview")
def preview_changes(payload: FileIn, db: DbSession = Depends(get_db), user: User = Depends(require("settings.manage"))):
    return plain(acopy.preview(db, acopy.read_changes(_decode(payload.content_base64))))


@router.post("/accountant-copy/changes/import")
def import_changes(payload: FileIn, db: DbSession = Depends(get_db),
                   user: User = Depends(require("settings.manage"))):
    result = acopy.apply(db, acopy.read_changes(_decode(payload.content_base64)), user)
    a = result["applied"]
    audit.record(db, user, "import", "accountant_copy", None,
                 f"Imported the accountant's changes: {a['entries']} journal entries, {a['voids']} voided, "
                 f"{a['accounts_new']} new and {a['accounts_changed']} changed accounts; restriction removed",
                 {"notes": result["notes"]})
    db.commit()
    return result


@router.get("/accountant-copy/changes")
def list_changes(db: DbSession = Depends(get_db), user: User = Depends(require("journal.view"))):
    return acopy.changes(db)


@router.get("/accountant-copy/changes/file")
def export_changes(db: DbSession = Depends(get_db), user: User = Depends(require("journal.view"))):
    data = acopy.changes(db)
    audit.record(db, user, "export", "accountant_copy", None,
                 f"Exported the accountant's changes for {data['client_name']}: {len(data['entries'])} journal "
                 f"entries, {len(data['voids'])} voids, {len(data['accounts_new']) + len(data['accounts_changed'])} "
                 "account changes")
    db.commit()
    name = f"Accountant changes - {data['client_name']} - {data['dividing_date']}.achanges".replace("/", "-")
    return Response(json.dumps(data, indent=2), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})
