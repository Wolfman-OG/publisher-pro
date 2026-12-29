"""Importing bank statements (CSV or OFX/QFX files from online banking) and
matching each line to what is already in the books.

Each imported line is matched automatically when the books have a line on
that account for the same amount within a week of the statement date (closest
date wins, a cheque number in the description wins over dates). Lines that
don't match can be matched by hand, turned into an expense or deposit, or
ignored. Importing the same file twice adds nothing.
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from server.models import Account, JournalEntry, JournalLine, StatementImport, StatementLine, TaxCode
from server.services import ZERO, BusinessError, money
from server.services.banking import money_account

MATCH_DAYS = 7


@dataclass
class Parsed:
    txn_date: date
    description: str
    amount: Decimal
    reference: Optional[str] = None
    bank_id: Optional[str] = None


# -- parsing -----------------------------------------------------------------------------------

DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d %b %Y", "%d-%b-%Y", "%d-%b-%y", "%d %B %Y",
                "%d/%m/%y", "%Y/%m/%d", "%m/%d/%Y", "%m/%d/%y", "%b %d, %Y")
HEADINGS = {
    "date": ("date", "transaction date", "txn date", "posting date", "posted date", "value date", "trans date"),
    "description": ("description", "details", "narrative", "transaction details", "particulars", "payee",
                    "memo", "transaction description", "name"),
    "amount": ("amount", "transaction amount", "amount (jmd)", "amount jmd"),
    "debit": ("debit", "debits", "withdrawal", "withdrawals", "money out", "paid out", "dr", "debit amount"),
    "credit": ("credit", "credits", "deposit", "deposits", "money in", "paid in", "cr", "credit amount"),
    "reference": ("reference", "ref", "ref no", "reference number", "cheque", "cheque no", "cheque number",
                  "check number", "chq no", "chq"),
}


def parse_amount(text: str) -> Optional[Decimal]:
    t = (text or "").strip()
    if not t:
        return None
    negative = t.startswith("(") and t.endswith(")") or t.startswith("-") or t.upper().endswith("DR")
    t = re.sub(r"(?i)(jmd|j\$|usd|dr|cr|\$|,|\(|\)|\s)", "", t).lstrip("+-")
    if not t:
        return None
    try:
        value = Decimal(t)
    except InvalidOperation:
        raise BusinessError(f"'{text}' is not an amount")
    return -value if negative else value


def _pick_format(values: list[str]) -> str:
    for fmt in DATE_FORMATS:
        try:
            for v in values:
                datetime.strptime(v.strip(), fmt)
            return fmt
        except ValueError:
            continue
    raise BusinessError(f"Couldn't read the dates (for example '{values[0]}')")


def parse_csv(text: str) -> list[Parsed]:
    text = text.lstrip("\ufeff")
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows = [r for r in csv.reader(io.StringIO(text), dialect) if any(c.strip() for c in r)]
    # The heading row is the first one naming a date column (banks often put account details above it).
    head_at, cols = None, {}
    for i, row in enumerate(rows[:15]):
        names = [c.strip().lower() for c in row]
        found = {}
        for key, options in HEADINGS.items():
            for j, n in enumerate(names):
                if n in options and key not in found and j not in found.values():
                    found[key] = j
        if "date" in found and ("amount" in found or "debit" in found or "credit" in found):
            head_at, cols = i, found
            break
    if head_at is None:
        raise BusinessError("Couldn't find the column headings. The file needs a Date column and either an "
                            "Amount column or Debit and Credit columns.")
    data = [r for r in rows[head_at + 1:] if len(r) > cols["date"] and r[cols["date"]].strip()]
    if not data:
        raise BusinessError("The file has no transactions")
    fmt = _pick_format([r[cols["date"]] for r in data])

    def cell(r, key):
        j = cols.get(key)
        return r[j].strip() if j is not None and j < len(r) else ""

    out = []
    for r in data:
        if "amount" in cols:
            amount = parse_amount(cell(r, "amount"))
        else:
            out_amt, in_amt = parse_amount(cell(r, "debit")) or ZERO, parse_amount(cell(r, "credit")) or ZERO
            amount = abs(in_amt) - abs(out_amt)
        if amount is None or amount == 0:
            continue
        desc = cell(r, "description") or "(no description)"
        out.append(Parsed(datetime.strptime(cell(r, "date"), fmt).date(), desc, money(amount),
                          cell(r, "reference") or None))
    return out


def _ofx_field(block: str, tag: str) -> Optional[str]:
    m = re.search(rf"<{tag}>([^<\r\n]*)", block, re.IGNORECASE)
    return m.group(1).strip() if m and m.group(1).strip() else None


def parse_ofx(text: str) -> list[Parsed]:
    blocks = re.findall(r"<STMTTRN>(.*?)(?=</STMTTRN>|<STMTTRN>|</BANKTRANLIST>)", text, re.IGNORECASE | re.DOTALL)
    out = []
    for b in blocks:
        posted, amount = _ofx_field(b, "DTPOSTED"), _ofx_field(b, "TRNAMT")
        if not posted or not amount:
            continue
        name, memo = _ofx_field(b, "NAME"), _ofx_field(b, "MEMO")
        desc = name if name and (not memo or memo == name) else (f"{name} - {memo}" if name else memo or "")
        out.append(Parsed(datetime.strptime(posted[:8], "%Y%m%d").date(), desc or "(no description)",
                          money(parse_amount(amount)), _ofx_field(b, "CHECKNUM") or _ofx_field(b, "REFNUM"),
                          _ofx_field(b, "FITID")))
    if not out:
        raise BusinessError("No transactions found in the OFX file")
    return out


def parse(filename: str, content: bytes) -> tuple[str, list[Parsed]]:
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = content.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if "<OFX>" in text.upper() or filename.lower().endswith((".ofx", ".qfx")):
        return "ofx", parse_ofx(text)
    return "csv", parse_csv(text)


# -- importing and matching ------------------------------------------------------------------------

def _fingerprints(lines: list[Parsed]) -> list[str]:
    seen: dict[str, int] = {}
    out = []
    for p in lines:
        if p.bank_id:
            out.append(f"id:{p.bank_id}"[:80])
            continue
        key = f"{p.txn_date}|{p.amount}|{p.description.lower()}|{p.reference or ''}"
        seen[key] = seen.get(key, 0) + 1  # two identical lines in one file are both kept
        out.append("h:" + hashlib.sha1(f"{key}|{seen[key]}".encode()).hexdigest())
    return out


def import_statement(db: Session, account_id: int, filename: str, content: bytes, user_id: Optional[int]) -> dict:
    account = money_account(db, account_id, allow_card=True)
    fmt, parsed = parse(filename, content)
    imp = StatementImport(account_id=account.id, filename=filename[:255], file_format=fmt, created_by=user_id)
    db.add(imp)
    db.flush()
    existing = set(db.scalars(select(StatementLine.fingerprint).where(StatementLine.account_id == account.id)))
    added = []
    for p, fp in zip(parsed, _fingerprints(parsed)):
        if fp in existing:
            continue
        existing.add(fp)
        sl = StatementLine(account_id=account.id, import_id=imp.id, txn_date=p.txn_date,
                           description=p.description[:2000], reference=(p.reference or None) and p.reference[:60],
                           amount=p.amount, fingerprint=fp)
        db.add(sl)
        added.append(sl)
    imp.line_count = len(added)
    db.flush()
    matched = sum(1 for sl in sorted(added, key=lambda s: s.txn_date) if auto_match(db, sl))
    return {"import_id": imp.id, "format": fmt, "read": len(parsed), "added": len(added),
            "skipped": len(parsed) - len(added), "matched": matched}


def _taken(db: Session, account_id: int) -> set[int]:
    return set(db.scalars(select(StatementLine.journal_line_id).where(
        StatementLine.account_id == account_id, StatementLine.journal_line_id.is_not(None))))


def candidates(db: Session, sl: StatementLine, days: int = MATCH_DAYS) -> list[tuple[JournalLine, JournalEntry]]:
    q = (select(JournalLine, JournalEntry).join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
         .where(JournalLine.account_id == sl.account_id, JournalEntry.status == "posted",
                (JournalLine.debit - JournalLine.credit) == sl.amount,
                JournalEntry.entry_date.between(sl.txn_date - timedelta(days=days),
                                                sl.txn_date + timedelta(days=days))))
    taken = _taken(db, sl.account_id)
    rows = [(l, e) for l, e in db.execute(q) if l.id not in taken]
    return sorted(rows, key=lambda r: abs((r[1].entry_date - sl.txn_date).days))


def auto_match(db: Session, sl: StatementLine) -> bool:
    rows = candidates(db, sl)
    if not rows:
        return False
    from server.services.banking import describe

    text = f"{sl.description} {sl.reference or ''}"
    cache: dict = {}
    for line, entry in rows:  # a cheque number in the description is the surest match
        cheque = describe(db, entry, cache).get("cheque_number")
        if cheque and re.search(rf"\b0*{re.escape(cheque)}\b", text):
            return _set_match(sl, line)
    return _set_match(sl, rows[0][0])


def _set_match(sl: StatementLine, line: JournalLine) -> bool:
    sl.journal_line_id = line.id
    sl.status = "matched"
    return True


def match(db: Session, sl: StatementLine, journal_line_id: int) -> None:
    line = db.get(JournalLine, journal_line_id)
    if line is None or line.account_id != sl.account_id:
        raise BusinessError("That entry is not on this account")
    entry = db.get(JournalEntry, line.entry_id)
    if entry.status != "posted":
        raise BusinessError("That entry is void")
    if line.debit - line.credit != sl.amount:
        raise BusinessError("The amounts are different")
    if line.id in _taken(db, sl.account_id) and sl.journal_line_id != line.id:
        raise BusinessError("That entry is already matched to another statement line")
    _set_match(sl, line)
    db.flush()


def unmatch(db: Session, sl: StatementLine, ignore: bool = False) -> None:
    sl.journal_line_id = None
    sl.status = "ignored" if ignore else "new"
    db.flush()


def _split_tax(db: Session, total: Decimal, tax_code_id: Optional[int], on: date) -> tuple[Decimal, Optional[int]]:
    """The amount before GCT that, with GCT added, makes the bank's total."""
    from server.services.tax import rate_on, tax_for

    if not tax_code_id:
        exempt = db.scalar(select(TaxCode).where(TaxCode.kind == "exempt"))
        return total, exempt.id if exempt else None
    rate = rate_on(db, tax_code_id, on)
    guess = money(total * 100 / (100 + rate))
    for net in (guess, guess - Decimal("0.01"), guess + Decimal("0.01")):
        if net + tax_for(net, rate) == total:
            return net, tax_code_id
    raise BusinessError("That amount can't be split into an amount and GCT exactly; record it by hand")


def create_from_line(db: Session, sl: StatementLine, account_id: int, tax_code_id: Optional[int],
                     vendor_id: Optional[int], memo: Optional[str], user_id: Optional[int]):
    """Record a statement line the books don't have yet: money out as an expense,
    money in as a deposit. Returns the new document."""
    from types import SimpleNamespace as NS

    from server.services.banking import create_deposit
    from server.services.expenses import create_expense

    if sl.status == "matched":
        raise BusinessError("This line is already matched")
    target = db.get(Account, account_id)
    if target is None:
        raise BusinessError("Choose an account")
    desc = (memo or sl.description)[:500]
    if sl.amount < 0:
        net, code = _split_tax(db, -sl.amount, tax_code_id, sl.txn_date)
        doc = create_expense(db, NS(vendor_id=vendor_id, payee_name=None if vendor_id else sl.description[:200],
                                    expense_date=sl.txn_date, method="bank_transfer", account_id=sl.account_id,
                                    cheque_number=None, reference=sl.reference, memo="From bank statement",
                                    lines=[NS(item_id=None, account_id=account_id, description=desc, quantity=1,
                                              unit_price=net, tax_code_id=code)]), user_id)
    else:
        doc = create_deposit(db, NS(account_id=sl.account_id, deposit_date=sl.txn_date,
                                    received_from=sl.description[:200], memo="From bank statement",
                                    lines=[NS(account_id=account_id, description=desc, amount=sl.amount)]), user_id)
    line = db.scalar(select(JournalLine).where(JournalLine.entry_id == doc.journal_entry_id,
                                               JournalLine.account_id == sl.account_id))
    _set_match(sl, line)
    db.flush()
    return doc
