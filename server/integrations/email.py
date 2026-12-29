"""Emailing documents (Stage 15a): invoices, estimates, statements, receipts,
credit notes, purchase orders, payslips and overdue reminders, sent through the
business's own email account (SMTP), with the PDF attached.

The SMTP password is kept encrypted with a key stored only on the server
(in its data folder), and is never sent back to the app.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import smtplib
import ssl
from datetime import date, timedelta
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from pathlib import Path
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from server.models import AppSetting, Company, EmailLog
from server.services import BusinessError

KEY = "email_settings"
TEMPLATES_KEY = "email_templates"
DEFAULTS = {"host": "", "port": 587, "security": "starttls", "username": "", "password": "", "from_name": "",
            "from_address": "", "reply_to": "", "bcc_me": False, "signature": ""}
DOC_TYPES = ("invoice", "estimate", "statement", "sales_receipt", "credit_note", "purchase_order", "payslip",
             "reminder")
TEMPLATES = {
    "invoice": ("Invoice {number} from {company}",
                "Dear {name},\n\nPlease find attached invoice {number} for {total}, due on {due_date}.\n\n"
                "Thank you for your business.\n\n{signature}"),
    "estimate": ("Estimate {number} from {company}",
                 "Dear {name},\n\nPlease find attached our estimate {number} for {total}.\n\n"
                 "Let us know if you have any questions.\n\n{signature}"),
    "statement": ("Statement of account from {company}",
                  "Dear {name},\n\nPlease find attached your statement for {period}. The balance due is {total}.\n\n"
                  "{signature}"),
    "sales_receipt": ("Receipt {number} from {company}",
                      "Dear {name},\n\nThank you for your payment. Your receipt {number} for {total} is attached.\n\n"
                      "{signature}"),
    "credit_note": ("Credit note {number} from {company}",
                    "Dear {name},\n\nPlease find attached credit note {number} for {total}.\n\n{signature}"),
    "purchase_order": ("Purchase order {number} from {company}",
                       "Dear {name},\n\nPlease find attached our purchase order {number}. Kindly confirm the "
                       "delivery date.\n\n{signature}"),
    "payslip": ("Your payslip for {period}",
                "Dear {name},\n\nYour payslip for {period} is attached. Net pay: {total}.\n\n{signature}"),
    "reminder": ("Payment reminder from {company}",
                 "Dear {name},\n\nOur records show the following invoices are overdue:\n\n{invoices}\n\n"
                 "Total overdue: {total}. If you have already paid, thank you, and please ignore this reminder.\n\n"
                 "{signature}"),
}
_smtp_factory = None  # tests replace this with a fake SMTP class


# -- settings and the password -----------------------------------------------------------------------

def _key(data_dir: Path) -> bytes:
    path = Path(data_dir) / "email.key"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(secrets.token_bytes(32))
        os.chmod(path, 0o600)
    return path.read_bytes()


def _stream(key: bytes, nonce: bytes, n: int) -> bytes:
    out, counter = b"", 0
    while len(out) < n:
        out += hashlib.sha256(key + nonce + counter.to_bytes(4, "big")).digest()
        counter += 1
    return out[:n]


def encrypt(data_dir: Path, text: str) -> str:
    if not text:
        return ""
    key, nonce = _key(data_dir), secrets.token_bytes(16)
    raw = text.encode()
    body = bytes(a ^ b for a, b in zip(raw, _stream(key, nonce, len(raw))))
    mac = hmac.new(key, nonce + body, hashlib.sha256).digest()[:16]
    return base64.b64encode(nonce + mac + body).decode()


def decrypt(data_dir: Path, token: str) -> str:
    if not token:
        return ""
    key = _key(data_dir)
    blob = base64.b64decode(token)
    nonce, mac, body = blob[:16], blob[16:32], blob[32:]
    if not hmac.compare_digest(mac, hmac.new(key, nonce + body, hashlib.sha256).digest()[:16]):
        raise BusinessError("The saved email password can't be read on this server; enter it again")
    return bytes(a ^ b for a, b in zip(body, _stream(key, nonce, len(body)))).decode()


def settings(db: Session) -> dict:
    row = db.get(AppSetting, KEY)
    return {**DEFAULTS, **(row.value if row else {})}


def public_settings(db: Session) -> dict:
    s = settings(db)
    return {**{k: v for k, v in s.items() if k != "password"}, "password_saved": bool(s.get("password")),
            "configured": bool(s["host"] and s["from_address"])}


def save_settings(db: Session, data_dir: Path, values: dict) -> dict:
    cur = settings(db)
    new = {**cur, **{k: v for k, v in values.items() if k in DEFAULTS and k != "password"}}
    if values.get("password") is not None:  # None: keep the saved one; "": remove it
        new["password"] = encrypt(data_dir, values["password"])
    if new["security"] not in ("starttls", "ssl", "none"):
        raise BusinessError("Choose STARTTLS, SSL or no encryption")
    if new["from_address"] and "@" not in new["from_address"]:
        raise BusinessError("Enter the email address messages come from")
    row = db.get(AppSetting, KEY)
    if row is None:
        db.add(AppSetting(key=KEY, value=new))
    else:
        row.value = new
    db.flush()
    return public_settings(db)


def templates(db: Session) -> dict:
    row = db.get(AppSetting, TEMPLATES_KEY)
    saved = row.value if row else {}
    return {k: {"subject": saved.get(k, {}).get("subject") or s, "body": saved.get(k, {}).get("body") or b}
            for k, (s, b) in TEMPLATES.items()}


def save_templates(db: Session, values: dict) -> dict:
    clean = {k: {"subject": (v.get("subject") or "").strip(), "body": v.get("body") or ""}
             for k, v in values.items() if k in TEMPLATES}
    row = db.get(AppSetting, TEMPLATES_KEY)
    if row is None:
        db.add(AppSetting(key=TEMPLATES_KEY, value=clean))
    else:
        row.value = {**(row.value or {}), **clean}
    db.flush()
    return templates(db)


# -- composing ---------------------------------------------------------------------------------------

class _Safe(dict):
    def __missing__(self, key):
        return "{" + key + "}"


def fill(text: str, values: dict) -> str:
    return text.format_map(_Safe(values))


def _company(db: Session) -> Company:
    return db.scalar(select(Company).order_by(Company.id).limit(1))


def compose(db: Session, doc_type: str, doc_id: int, **opts) -> dict:
    """The email for a document: who it's to, the subject and message, and the PDF."""
    from server.services import ZERO

    if doc_type not in DOC_TYPES:
        raise BusinessError("Unknown document")
    company = _company(db)
    cur = (company.currency if company else "JMD")
    s = settings(db)
    t = templates(db)[doc_type]
    v = {"company": company.name if company else "", "signature": s.get("signature") or (company.name if company
                                                                                          else "")}
    to, pdf, filename, number = "", b"", "", ""

    def money_text(amount, currency=None):
        return f"{currency or cur} {amount:,.2f}"

    if doc_type == "invoice":
        from server.forms.invoice_pdf import invoice_pdf
        from server.models import Invoice

        d = db.get(Invoice, doc_id)
        if d is None:
            raise BusinessError("Invoice not found", status_code=404)
        to, number = d.customer.email, d.number
        v.update(name=d.customer.contact_name or d.customer.name, number=d.number,
                 total=money_text(d.balance if d.status == "open" else d.total, d.currency),
                 due_date=f"{d.due_date:%d %B %Y}")
        pdf, filename = invoice_pdf(db, d), f"Invoice {d.number}.pdf"
    elif doc_type == "estimate":
        from server.forms.estimate_pdf import estimate_pdf
        from server.models import Estimate

        d = db.get(Estimate, doc_id)
        if d is None:
            raise BusinessError("Estimate not found", status_code=404)
        to, number = d.customer.email, d.number
        v.update(name=d.customer.contact_name or d.customer.name, number=d.number, total=money_text(d.total))
        pdf, filename = estimate_pdf(db, d), f"Estimate {d.number}.pdf"
    elif doc_type in ("statement", "reminder"):
        from server.forms.statement_pdf import statement_pdf
        from server.models import Customer, Invoice
        from server.services.statements import statement

        c = db.get(Customer, doc_id)
        if c is None:
            raise BusinessError("Customer not found", status_code=404)
        end = opts.get("date_to") or date.today()
        start = opts.get("date_from") or end.replace(day=1) - timedelta(days=90)
        data = statement(db, c, start, end)
        to = c.email
        v.update(name=c.contact_name or c.name, period=f"{start:%d %b %Y} to {end:%d %b %Y}",
                 total=money_text(data["closing_balance"], c.currency))
        if doc_type == "reminder":
            overdue = [i for i in db.scalars(select(Invoice).where(Invoice.customer_id == c.id, Invoice.status == "open",
                                                                   Invoice.due_date < date.today())
                                             .order_by(Invoice.due_date))]
            if not overdue:
                raise BusinessError(f"{c.name} has no overdue invoices")
            v["invoices"] = "\n".join(f"  {i.number}  dated {i.invoice_date:%d %b %Y}, due {i.due_date:%d %b %Y}: "
                                      f"{money_text(i.balance, i.currency)} "
                                      f"({(date.today() - i.due_date).days} days overdue)" for i in overdue)
            v["total"] = money_text(sum((i.balance for i in overdue), ZERO), c.currency)
        pdf, filename = statement_pdf(db, c, data), f"Statement {c.name}.pdf".replace("/", "-")
        number = f"{end:%Y-%m-%d}"
    elif doc_type in ("sales_receipt", "credit_note"):
        from server.forms import sales_docs_pdf as forms
        from server.models import CreditNote, SalesReceipt

        model = SalesReceipt if doc_type == "sales_receipt" else CreditNote
        d = db.get(model, doc_id)
        if d is None:
            raise BusinessError("Document not found", status_code=404)
        to, number = d.customer.email, d.number
        v.update(name=d.customer.contact_name or d.customer.name, number=d.number, total=money_text(d.total))
        if doc_type == "sales_receipt":
            pdf, filename = forms.sales_receipt_pdf(db, d), f"Receipt {d.number}.pdf"
        else:
            from server.services.credits import credit_note_unused

            pdf, filename = forms.credit_note_pdf(db, d, credit_note_unused(db, d)), f"Credit note {d.number}.pdf"
    elif doc_type == "purchase_order":
        from server.forms.purchase_order_pdf import purchase_order_pdf
        from server.models import PurchaseOrder

        d = db.get(PurchaseOrder, doc_id)
        if d is None:
            raise BusinessError("Purchase order not found", status_code=404)
        to, number = d.vendor.email, d.number
        v.update(name=d.vendor.contact_name or d.vendor.name, number=d.number, total=money_text(d.total))
        pdf, filename = purchase_order_pdf(db, d), f"Purchase order {d.number}.pdf"
    elif doc_type == "payslip":
        from server.countries.jm.returns import employee_year
        from server.forms.payslip_pdf import payslips_pdf
        from server.models import PayRunLine

        line = db.get(PayRunLine, doc_id)
        if line is None:
            raise BusinessError("Payslip not found", status_code=404)
        run = line.run
        ytd = {t["employee_id"]: t for t in employee_year(db, run.pay_date.year)}
        to, number = line.employee.email, run.number
        v.update(name=line.employee.name, period=f"{run.period_start:%d %b} to {run.period_end:%d %b %Y}",
                 total=money_text(line.net))
        pdf, filename = payslips_pdf(db, run, [line], ytd), f"Payslip {run.number} {line.employee.name}.pdf"
    return {"doc_type": doc_type, "doc_id": doc_id, "doc_number": number, "to": to or "",
            "subject": fill(t["subject"], v), "body": fill(t["body"], v), "attachment": filename, "_pdf": pdf}


# -- sending -----------------------------------------------------------------------------------------

def _addresses(text: str) -> list[str]:
    out = [a.strip() for a in (text or "").replace(";", ",").split(",") if a.strip()]
    for a in out:
        if "@" not in a or " " in a:
            raise BusinessError(f"'{a}' isn't an email address")
    return out


def deliver(db: Session, data_dir: Path, to: str, subject: str, body: str, cc: str = "",
            attachment: Optional[tuple[str, bytes]] = None) -> None:
    s = settings(db)
    if not (s["host"] and s["from_address"]):
        raise BusinessError("Set up email first: Company > Email Settings")
    rcpt = _addresses(to)
    if not rcpt:
        raise BusinessError("Enter who to send it to")
    copies = _addresses(cc)
    msg = EmailMessage()
    msg["From"] = formataddr((s["from_name"] or "", s["from_address"]))
    msg["To"] = ", ".join(rcpt)
    if copies:
        msg["Cc"] = ", ".join(copies)
    if s.get("reply_to"):
        msg["Reply-To"] = s["reply_to"]
    msg["Subject"] = subject
    msg["Message-ID"] = make_msgid(domain=s["from_address"].split("@")[-1])
    msg.set_content(body)
    if attachment:
        msg.add_attachment(attachment[1], maintype="application", subtype="pdf", filename=attachment[0])
    everyone = rcpt + copies + ([s["from_address"]] if s.get("bcc_me") else [])
    factory = _smtp_factory or (smtplib.SMTP_SSL if s["security"] == "ssl" else smtplib.SMTP)
    password = decrypt(data_dir, s.get("password") or "")
    try:
        kwargs = {"timeout": 30}
        if s["security"] == "ssl" and _smtp_factory is None:
            kwargs["context"] = ssl.create_default_context()
        with factory(s["host"], int(s["port"]), **kwargs) as smtp:
            if s["security"] == "starttls":
                smtp.starttls(context=ssl.create_default_context())
            if s.get("username"):
                smtp.login(s["username"], password)
            smtp.send_message(msg, from_addr=s["from_address"], to_addrs=everyone)
    except smtplib.SMTPAuthenticationError:
        raise BusinessError("The email server refused the username or password") from None
    except (smtplib.SMTPException, OSError) as exc:
        raise BusinessError(f"The email couldn't be sent: {exc}") from None


def send(db: Session, data_dir: Path, username: str, doc_type: Optional[str], doc_id: Optional[int], to: str,
         subject: str, body: str, cc: str = "", attachment: Optional[tuple[str, bytes]] = None,
         doc_number: Optional[str] = None) -> EmailLog:
    entry = EmailLog(to_address=to, cc=cc or None, subject=subject[:300], doc_type=doc_type, doc_id=doc_id,
                     doc_number=doc_number, attachment=attachment[0] if attachment else None, username=username)
    try:
        deliver(db, data_dir, to, subject, body, cc, attachment)
        entry.status = "sent"
    except BusinessError as exc:
        entry.status, entry.error = "failed", exc.message
        db.add(entry)
        db.flush()
        raise
    db.add(entry)
    db.flush()
    return entry


def last_sent(db: Session, doc_type: str, doc_id: int) -> Optional[EmailLog]:
    return db.scalar(select(EmailLog).where(EmailLog.doc_type == doc_type, EmailLog.doc_id == doc_id,
                                            EmailLog.status == "sent").order_by(EmailLog.sent_at.desc()).limit(1))
