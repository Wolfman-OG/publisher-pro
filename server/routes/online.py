"""Stage 15a routes: emailing documents, bank feeds, and tax filing."""

from __future__ import annotations

import base64
import binascii
from datetime import date
from typing import List, Optional

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from server.auth import current_user, get_db
from server.integrations import bank_feeds as feeds
from server.integrations import efiling
from server.integrations import email as mail
from server.models import Account, BankFeed, BankFeedFile, Customer, EmailLog, Invoice, PayRun, User
from server.routes.sales2 import plain
from server.security.roles import has, require
from server.services import BusinessError, audit, get_or_404

router = APIRouter(prefix="/api", dependencies=[Depends(current_user)])

# who may email each kind of document
EMAIL_PERMISSION = {"invoice": "invoices.post", "estimate": "estimates.edit", "statement": "invoices.post",
                    "reminder": "invoices.post", "sales_receipt": "invoices.post", "credit_note": "invoices.post",
                    "purchase_order": "purchases.post", "payslip": "payroll.run"}


def _data_dir(request: Request):
    return request.app.state.settings.data_dir


# -- email settings and templates ---------------------------------------------------------------------

class EmailSettingsIn(BaseModel):
    host: str = ""
    port: int = 587
    security: str = "starttls"
    username: str = ""
    password: Optional[str] = None  # leave out to keep the saved password
    from_name: str = ""
    from_address: str = ""
    reply_to: str = ""
    bcc_me: bool = False
    signature: str = ""


@router.get("/email/settings")
def get_email_settings(db: DbSession = Depends(get_db)):
    return mail.public_settings(db)


@router.put("/email/settings")
def put_email_settings(payload: EmailSettingsIn, request: Request, db: DbSession = Depends(get_db),
                       user: User = Depends(require("settings.manage"))):
    out = mail.save_settings(db, _data_dir(request), payload.model_dump())
    audit.record(db, user, "update", "email_settings", None, f"Changed email settings ({out['from_address']})")
    db.commit()
    return out


class TestEmailIn(BaseModel):
    to: str


@router.post("/email/test")
def test_email(payload: TestEmailIn, request: Request, db: DbSession = Depends(get_db),
               user: User = Depends(require("settings.manage"))):
    entry = None
    try:
        entry = mail.send(db, _data_dir(request), user.username, "test", None, payload.to,
                          "Test message from Publisher Pro",
                          "This is a test message. Email is set up correctly.\n\nPublisher Pro")
    finally:
        db.commit()
    return {"ok": True, "id": entry.id}


@router.get("/email/templates")
def get_templates(db: DbSession = Depends(get_db)):
    return mail.templates(db)


class TemplateIn(BaseModel):
    subject: str
    body: str


@router.put("/email/templates")
def put_templates(payload: dict[str, TemplateIn], db: DbSession = Depends(get_db),
                  user: User = Depends(require("settings.manage"))):
    out = mail.save_templates(db, {k: v.model_dump() for k, v in payload.items()})
    audit.record(db, user, "update", "email_templates", None, f"Changed email templates: {', '.join(payload)}")
    db.commit()
    return out


# -- sending documents --------------------------------------------------------------------------------------

def _may(user: User, doc_type: str) -> None:
    if doc_type not in EMAIL_PERMISSION:
        raise BusinessError("Unknown document")
    if not has(user, EMAIL_PERMISSION[doc_type]):
        raise BusinessError("You don't have permission to email this", status_code=403)


@router.get("/email/compose/{doc_type}/{doc_id}")
def compose(doc_type: str, doc_id: int, date_from: Optional[date] = None, date_to: Optional[date] = None,
            db: DbSession = Depends(get_db), user: User = Depends(current_user)):
    _may(user, doc_type)
    out = mail.compose(db, doc_type, doc_id, date_from=date_from, date_to=date_to)
    out.pop("_pdf")
    last = mail.last_sent(db, doc_type, doc_id)
    out["last_sent"] = None if last is None else {"sent_at": last.sent_at, "to": last.to_address}
    out["configured"] = mail.public_settings(db)["configured"]
    return plain(out)


@router.get("/email/attachment/{doc_type}/{doc_id}")
def attachment(doc_type: str, doc_id: int, date_from: Optional[date] = None, date_to: Optional[date] = None,
               db: DbSession = Depends(get_db), user: User = Depends(current_user)):
    """The PDF that would be attached, to look at before sending."""
    _may(user, doc_type)
    c = mail.compose(db, doc_type, doc_id, date_from=date_from, date_to=date_to)
    return Response(c["_pdf"], media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{c["attachment"]}"'})


class SendIn(BaseModel):
    to: str
    cc: str = ""
    subject: str
    body: str
    attach: bool = True
    date_from: Optional[date] = None
    date_to: Optional[date] = None


@router.post("/email/send/{doc_type}/{doc_id}")
def send_document(doc_type: str, doc_id: int, payload: SendIn, request: Request, db: DbSession = Depends(get_db),
                  user: User = Depends(current_user)):
    _may(user, doc_type)
    c = mail.compose(db, doc_type, doc_id, date_from=payload.date_from, date_to=payload.date_to)
    try:
        entry = mail.send(db, _data_dir(request), user.username, doc_type, doc_id, payload.to, payload.subject,
                          payload.body, payload.cc, (c["attachment"], c["_pdf"]) if payload.attach else None,
                          doc_number=c["doc_number"])
    finally:
        db.commit()
    audit.record(db, user, "create", "email", entry.id, f"Emailed {doc_type.replace('_', ' ')} {c['doc_number']} "
                                                       f"to {payload.to}")
    db.commit()
    return plain({"id": entry.id, "status": entry.status, "sent_at": entry.sent_at})


def _batch(request, db, user, items: list[tuple[str, int]]) -> dict:
    sent, failed, skipped = [], [], []
    for doc_type, doc_id in items:
        try:
            c = mail.compose(db, doc_type, doc_id)
        except BusinessError as exc:
            skipped.append({"id": doc_id, "reason": exc.message})
            continue
        if not c["to"]:
            skipped.append({"id": doc_id, "name": c["body"].split(",")[0].replace("Dear ", ""),
                            "reason": "no email address"})
            continue
        try:
            mail.send(db, _data_dir(request), user.username, doc_type, doc_id, c["to"], c["subject"], c["body"],
                      attachment=(c["attachment"], c["_pdf"]), doc_number=c["doc_number"])
            sent.append({"id": doc_id, "to": c["to"]})
        except BusinessError as exc:
            failed.append({"id": doc_id, "to": c["to"], "reason": exc.message})
            if "Set up email" in exc.message or "refused the username" in exc.message:
                db.commit()
                raise
        db.commit()
    return {"sent": sent, "failed": failed, "skipped": skipped}


@router.get("/email/overdue")
def overdue_customers(db: DbSession = Depends(get_db)):
    """Customers with overdue invoices, for Send Overdue Reminders."""
    from server.services import ZERO

    out: dict[int, dict] = {}
    for inv in db.scalars(select(Invoice).where(Invoice.status == "open", Invoice.due_date < date.today())
                          .order_by(Invoice.due_date)):
        c = out.setdefault(inv.customer_id, {"id": inv.customer_id, "name": inv.customer.name,
                                             "email": inv.customer.email or "", "invoices": 0, "overdue": ZERO,
                                             "oldest_days": 0, "currency": inv.currency})
        c["invoices"] += 1
        c["overdue"] += inv.balance
        c["oldest_days"] = max(c["oldest_days"], (date.today() - inv.due_date).days)
    for c in out.values():
        last = mail.last_sent(db, "reminder", c["id"])
        c["last_reminder"] = last.sent_at if last else None
    return plain(sorted(out.values(), key=lambda c: -c["oldest_days"]))


class IdsIn(BaseModel):
    ids: List[int]


@router.post("/email/reminders")
def send_reminders(payload: IdsIn, request: Request, db: DbSession = Depends(get_db),
                   user: User = Depends(require("invoices.post"))):
    out = _batch(request, db, user, [("reminder", i) for i in payload.ids])
    audit.record(db, user, "create", "email", None, f"Sent {len(out['sent'])} overdue reminders")
    db.commit()
    return out


@router.post("/email/payslips/{run_id}")
def send_payslips(run_id: int, request: Request, db: DbSession = Depends(get_db),
                  user: User = Depends(require("payroll.run"))):
    run = get_or_404(db, PayRun, run_id, "Pay run")
    if run.status not in ("posted", "paid"):
        raise BusinessError("Post the pay run before emailing payslips")
    out = _batch(request, db, user, [("payslip", l.id) for l in run.lines])
    audit.record(db, user, "create", "email", None, f"Emailed {len(out['sent'])} payslips for {run.number}")
    db.commit()
    return out


@router.get("/email/log")
def email_log(doc_type: Optional[str] = None, doc_id: Optional[int] = None, limit: int = 500,
              db: DbSession = Depends(get_db)):
    q = select(EmailLog).order_by(EmailLog.sent_at.desc(), EmailLog.id.desc()).limit(min(limit, 2000))
    if doc_type:
        q = q.where(EmailLog.doc_type == doc_type)
    if doc_id:
        q = q.where(EmailLog.doc_id == doc_id)
    return plain([{"id": e.id, "sent_at": e.sent_at, "to": e.to_address, "cc": e.cc, "subject": e.subject,
                   "doc_type": e.doc_type, "doc_id": e.doc_id, "doc_number": e.doc_number,
                   "attachment": e.attachment, "status": e.status, "error": e.error, "username": e.username}
                  for e in db.scalars(q)])


# -- bank feeds ---------------------------------------------------------------------------------------------

class FeedIn(BaseModel):
    account_id: int
    name: str = ""
    computer: str = ""
    folder: str
    pattern: str = "*.csv;*.ofx;*.qfx"
    enabled: bool = True


def _feed_out(db, f: BankFeed) -> dict:
    acc = db.get(Account, f.account_id)
    files = db.scalars(select(BankFeedFile).where(BankFeedFile.feed_id == f.id)).all()
    return {"id": f.id, "account_id": f.account_id, "account": f"{acc.code} {acc.name}", "name": f.name,
            "computer": f.computer, "folder": f.folder, "pattern": f.pattern, "enabled": f.enabled,
            "last_checked": f.last_checked, "last_result": f.last_result, "files": len(files),
            "added": sum(x.added for x in files), "matched": sum(x.matched for x in files)}


@router.get("/bank-feeds")
def list_feeds(computer: Optional[str] = None, db: DbSession = Depends(get_db)):
    q = select(BankFeed).order_by(BankFeed.name)
    if computer:
        q = q.where(BankFeed.computer == computer)
    return plain([_feed_out(db, f) for f in db.scalars(q)])


@router.post("/bank-feeds", status_code=201)
def create_feed(payload: FeedIn, db: DbSession = Depends(get_db), user: User = Depends(require("banking.post"))):
    f = BankFeed(created_by=user.id, computer="")
    feeds.check(db, f, payload.model_dump())
    db.add(f)
    db.flush()
    audit.record(db, user, "create", "bank_feed", f.id, f"Set up bank feed {f.name} from {f.folder} on {f.computer}")
    db.commit()
    return plain(_feed_out(db, f))


@router.put("/bank-feeds/{fid}")
def update_feed(fid: int, payload: FeedIn, db: DbSession = Depends(get_db),
                user: User = Depends(require("banking.post"))):
    f = get_or_404(db, BankFeed, fid, "Bank feed")
    feeds.check(db, f, payload.model_dump())
    audit.record(db, user, "update", "bank_feed", f.id, f"Changed bank feed {f.name}")
    db.commit()
    return plain(_feed_out(db, f))


@router.delete("/bank-feeds/{fid}", status_code=204)
def delete_feed(fid: int, db: DbSession = Depends(get_db), user: User = Depends(require("banking.post"))):
    f = get_or_404(db, BankFeed, fid, "Bank feed")
    audit.record(db, user, "delete", "bank_feed", f.id, f"Removed bank feed {f.name} (imported lines are kept)")
    db.delete(f)
    db.commit()
    return Response(status_code=204)


@router.get("/bank-feeds/{fid}/seen")
def feed_seen(fid: int, db: DbSession = Depends(get_db)):
    """Fingerprints of the files already imported, so the app only sends new ones."""
    f = get_or_404(db, BankFeed, fid, "Bank feed")
    return sorted(feeds.seen(db, f))


@router.get("/bank-feeds/{fid}/files")
def feed_files(fid: int, db: DbSession = Depends(get_db)):
    get_or_404(db, BankFeed, fid, "Bank feed")
    return plain([{"id": x.id, "filename": x.filename, "size": x.size, "imported_at": x.imported_at,
                   "added": x.added, "matched": x.matched, "result": x.result}
                  for x in db.scalars(select(BankFeedFile).where(BankFeedFile.feed_id == fid)
                                      .order_by(BankFeedFile.imported_at.desc()))])


class FeedFileIn(BaseModel):
    filename: str
    content_base64: str


@router.post("/bank-feeds/{fid}/files")
def feed_upload(fid: int, payload: FeedFileIn, db: DbSession = Depends(get_db),
                user: User = Depends(require("banking.post"))):
    f = get_or_404(db, BankFeed, fid, "Bank feed")
    if not f.enabled:
        raise BusinessError("This bank feed is turned off")
    try:
        content = base64.b64decode(payload.content_base64, validate=True)
    except (binascii.Error, ValueError):
        raise BusinessError("The file could not be read") from None
    out = feeds.receive(db, f, payload.filename, content, user.id)
    if out["status"] == "imported":
        audit.record(db, user, "create", "statement_import", None,
                     f"Bank feed {f.name}: imported {payload.filename} ({out['result']})")
    db.commit()
    return out


class FeedCheckedIn(BaseModel):
    result: str


@router.post("/bank-feeds/{fid}/checked")
def feed_checked(fid: int, payload: FeedCheckedIn, db: DbSession = Depends(get_db),
                 user: User = Depends(require("banking.post"))):
    from datetime import datetime, timezone

    f = get_or_404(db, BankFeed, fid, "Bank feed")
    f.last_checked, f.last_result = datetime.now(timezone.utc), payload.result[:500]
    db.commit()
    return {"ok": True}


# -- tax filing -------------------------------------------------------------------------------------------

@router.get("/tax-filing/calendar")
def filing_calendar(year: Optional[int] = None, db: DbSession = Depends(get_db),
                    user: User = Depends(require("reports.view"))):
    from server.countries.profile import of

    kinds = [r.key for r in of(db).returns if r.kind == "tax" or has(user, "payroll.view")]
    return plain(efiling.calendar_for(db, year or date.today().year, kinds))


@router.get("/tax-filing/settings")
def get_filing_settings(db: DbSession = Depends(get_db)):
    from server.countries.profile import of

    return {**efiling.filing_settings(db), "vat_categories": of(db).vat_categories}


class FilingSettingsIn(BaseModel):
    vat_category: str


@router.put("/tax-filing/settings")
def put_filing_settings(payload: FilingSettingsIn, db: DbSession = Depends(get_db),
                        user: User = Depends(require("tax.edit"))):
    out = efiling.save_filing_settings(db, payload.model_dump())
    audit.record(db, user, "update", "settings", None, f"VAT periods: category {out['vat_category']}")
    db.commit()
    return out


def _view(user, kind, db=None):
    from server.countries.profile import of

    if db is not None:
        ret = next((r for r in of(db).returns if r.key == kind), None)
        payroll = ret is not None and ret.kind != "tax"
    else:
        payroll = kind in ("s01", "s02")
    if payroll and not has(user, "payroll.view"):
        raise BusinessError("You don't have permission to see payroll returns", status_code=403)


@router.get("/tax-filing/{kind}/{period}")
def filing_figures(kind: str, period: str, db: DbSession = Depends(get_db),
                   user: User = Depends(require("reports.view"))):
    _view(user, kind, db)
    return plain(efiling.figures(db, kind, period))


@router.get("/tax-filing/{kind}/{period}/xlsx")
def filing_xlsx(kind: str, period: str, db: DbSession = Depends(get_db),
                user: User = Depends(require("reports.view"))):
    _view(user, kind, db)
    data = efiling.figures(db, kind, period)
    return Response(efiling.xlsx(db, data),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{kind.upper()} {period}.xlsx"'})


@router.get("/tax-filing/{kind}/{period}/pdf")
def filing_pdf(kind: str, period: str, db: DbSession = Depends(get_db),
               user: User = Depends(require("reports.view"))):
    _view(user, kind, db)
    data = efiling.figures(db, kind, period)
    return Response(efiling.pdf(db, data), media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{kind.upper()} {period}.pdf"'})


class FiledIn(BaseModel):
    filed_on: date
    reference: Optional[str] = None
    notes: Optional[str] = None


@router.post("/tax-filing/{kind}/{period}/filed")
def filing_mark(kind: str, period: str, payload: FiledIn, db: DbSession = Depends(get_db),
                user: User = Depends(require("tax.edit"))):
    _view(user, kind, db)
    f = efiling.mark_filed(db, kind, period, payload.filed_on, payload.reference, payload.notes, user.username)
    audit.record(db, user, "update", "tax_filing", f.id, f"Marked {efiling.figures(db, kind, period)['name']} for {period} "
                                                        f"as filed on {payload.filed_on:%d %b %Y}"
                 + (f" ({f.reference})" if f.reference else ""))
    db.commit()
    return plain(efiling.figures(db, kind, period))


@router.delete("/tax-filing/{kind}/{period}/filed")
def filing_unmark(kind: str, period: str, db: DbSession = Depends(get_db),
                  user: User = Depends(require("tax.edit"))):
    _view(user, kind, db)
    efiling.unmark(db, kind, period)
    audit.record(db, user, "update", "tax_filing", None, f"Cleared the filed mark on {kind.upper()} for {period}")
    db.commit()
    return plain(efiling.figures(db, kind, period))
