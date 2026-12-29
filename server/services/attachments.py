"""Attachments: files kept with a record (a receipt with an expense, a scanned
bill, a contract with a customer). Stored in the company database, so they're
in every backup, and deleted with the company."""

from __future__ import annotations

import base64
import mimetypes
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from server import models as m
from server.models import Attachment
from server.services import BusinessError

MAX_BYTES = 10 * 1024 * 1024
OWNERS = {"customer": m.Customer, "vendor": m.Vendor, "item": m.Item, "invoice": m.Invoice, "estimate": m.Estimate,
          "bill": m.Bill, "expense": m.Expense, "bill_payment": m.BillPayment, "payment": m.Payment,
          "sales_receipt": m.SalesReceipt, "credit_note": m.CreditNote, "purchase_order": m.PurchaseOrder,
          "sales_order": m.SalesOrder, "journal": m.JournalEntry, "deposit": m.BankDeposit,
          "adjustment": m.InventoryAdjustment}


def owner(db: Session, owner_type: str, owner_id: int):
    model = OWNERS.get(owner_type)
    if model is None:
        raise BusinessError("Files can't be attached to that")
    obj = db.get(model, owner_id)
    if obj is None:
        raise BusinessError("That record doesn't exist")
    return obj


def owner_label(obj) -> str:
    return getattr(obj, "number", None) or getattr(obj, "name", None) or getattr(obj, "code", "")


def add(db: Session, owner_type: str, owner_id: int, filename: str, content_base64: str, note: Optional[str],
        user_id: Optional[int]) -> Attachment:
    owner(db, owner_type, owner_id)
    try:
        data = base64.b64decode(content_base64, validate=True)
    except ValueError:
        raise BusinessError("The file could not be uploaded") from None
    if not data:
        raise BusinessError("The file is empty")
    if len(data) > MAX_BYTES:
        raise BusinessError("The file is too big (10 MB at most)")
    name = filename.replace("\\", "/").split("/")[-1][:255] or "file"
    a = Attachment(owner_type=owner_type, owner_id=owner_id, filename=name,
                   content_type=mimetypes.guess_type(name)[0] or "application/octet-stream", size=len(data),
                   data=data, note=(note or "").strip() or None, created_by=user_id)
    db.add(a)
    db.flush()
    return a


def list_for(db: Session, owner_type: str, owner_id: int) -> list[Attachment]:
    return list(db.scalars(select(Attachment).where(Attachment.owner_type == owner_type,
                                                    Attachment.owner_id == owner_id).order_by(Attachment.id)))


def counts(db: Session, owner_type: str, ids: list[int]) -> dict[int, int]:
    from sqlalchemy import func

    if not ids:
        return {}
    rows = db.execute(select(Attachment.owner_id, func.count()).where(Attachment.owner_type == owner_type,
                                                                      Attachment.owner_id.in_(ids))
                      .group_by(Attachment.owner_id))
    return dict(rows)
