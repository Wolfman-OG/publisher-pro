"""Foreign currency (Stage 14b-2).

Customers, suppliers and bank accounts can each have a currency. A document in
another currency keeps its amounts in that currency and has an exchange rate
(home currency per one unit). Its journal entry is posted in the home currency
at that rate, and the receivable, payable or bank line also records the foreign
amount, so foreign balances can be told apart from their home value.

When a payment clears an invoice or bill at a different rate from the one it
was booked at, the difference is a realised exchange gain or loss. At month
end, open foreign balances can be revalued at that day's rates: the change is
an unrealised gain or loss, posted on the day and reversed the next day.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from server.models import (Account, Bill, BillPayment, BillPaymentAllocation, Company, Currency, Customer,
                           ExchangeRate, Invoice, JournalEntry, JournalLine, Payment, PaymentAllocation, Revaluation,
                           Vendor)
from server.services import ZERO, BusinessError, money
from server.services.posting import LineIn, account_by_key, post_entry, void_entry

ONE = Decimal("1")
RATE_Q = Decimal("0.000001")


def home(db: Session) -> str:
    return db.scalar(select(Company.currency).order_by(Company.id).limit(1)) or "JMD"


def foreign(db: Session, code: Optional[str]) -> Optional[str]:
    """The code if it's a foreign currency, None for the home currency (or none given)."""
    if not code:
        return None
    code = code.upper()
    if code == home(db):
        return None
    cur = db.get(Currency, code)
    if cur is None:
        raise BusinessError(f"Unknown currency {code}")
    if not cur.is_active:
        raise BusinessError(f"{cur.name} ({code}) is not turned on. Turn it on under Lists > Currencies.")
    return code


def symbol(db: Session, code: Optional[str]) -> str:
    cur = db.get(Currency, code or home(db))
    return cur.symbol if cur and cur.symbol else (code or "")


def rate_on(db: Session, code: str, on: date) -> Optional[Decimal]:
    """The latest rate on or before the day."""
    return db.scalar(select(ExchangeRate.rate).where(ExchangeRate.currency == code, ExchangeRate.rate_date <= on)
                     .order_by(ExchangeRate.rate_date.desc()).limit(1))


def resolve_rate(db: Session, code: Optional[str], on: date, given=None) -> Decimal:
    if code is None:
        return ONE
    if given is not None and Decimal(str(given)) > 0:
        return Decimal(str(given)).quantize(RATE_Q, ROUND_HALF_UP)
    r = rate_on(db, code, on)
    if r is None:
        raise BusinessError(f"There is no exchange rate for {code} on or before {on:%d %b %Y}. "
                            "Enter the rate, or add it under Lists > Currencies.")
    return Decimal(r)


def to_home(amount, rate: Decimal) -> Decimal:
    return money(Decimal(str(amount)) * rate)


def split(total: Decimal, parts: list[Decimal], rate: Decimal) -> tuple[Decimal, list[Decimal]]:
    """Convert a total and the parts that add up to it, keeping them adding up:
    any rounding difference goes on the largest part."""
    home_total = to_home(total, rate)
    out = [to_home(p, rate) for p in parts]
    diff = home_total - sum(out, ZERO)
    if diff and out:
        i = max(range(len(out)), key=lambda k: abs(out[k]))
        out[i] += diff
    return home_total, out


def account_currency(db: Session, account: Account) -> Optional[str]:
    return foreign(db, account.currency) if account.currency else None


def check_bank(db: Session, account: Account, doc_currency: Optional[str]) -> Optional[str]:
    """A foreign document can use a bank account in its own currency or in the home
    currency; a home-currency document can only use a home-currency account."""
    acc = account_currency(db, account)
    if acc is not None and acc != doc_currency:
        raise BusinessError(f"{account.code} {account.name} is a {acc} account; "
                            f"use it for {acc} payments only, or transfer the money first")
    return acc


def bank_line(account_id: int, acc_currency: Optional[str], foreign_amount: Decimal, **kw) -> LineIn:
    """A bank line in the home currency; with the foreign amount when the account is foreign."""
    line = LineIn(account_id, **kw)
    if acc_currency:
        line.currency, line.foreign_amount = acc_currency, foreign_amount
    return line


def gain_loss_line(db: Session, amount: Decimal, description: str) -> Optional[LineIn]:
    """A realised gain (positive, credit) or loss (negative, debit)."""
    if amount == 0:
        return None
    acc = account_by_key(db, "exchange_gain_loss").id
    return (LineIn(acc, credit=amount, description=description) if amount > 0
            else LineIn(acc, debit=-amount, description=description))


def cleared(doc, part: Decimal) -> Decimal:
    """The home value a payment of `part` clears from an invoice or bill: at its own
    rate, and exactly what's left when it settles the balance."""
    if not doc.currency:
        return part
    if part >= doc.balance:
        return money((doc.home_total or ZERO) - (doc.home_paid or ZERO))
    return to_home(part, doc.exchange_rate)


def guard_no_foreign(db: Session, party, what: str) -> None:
    """For documents that don't handle foreign currency yet."""
    if party is not None and foreign(db, getattr(party, "currency", None)):
        raise BusinessError(f"{party.name} is billed in {party.currency}. {what} in a foreign currency "
                            "are not available yet; record it as an invoice, payment or bill instead.")


# -- lists ---------------------------------------------------------------------------------------

def set_rate(db: Session, code: str, on: date, rate) -> ExchangeRate:
    code = code.upper()
    if code == home(db):
        raise BusinessError("The home currency's rate is always 1")
    if db.get(Currency, code) is None:
        raise BusinessError(f"Unknown currency {code}")
    rate = Decimal(str(rate))
    if rate <= 0:
        raise BusinessError("The rate must be more than zero")
    row = db.scalar(select(ExchangeRate).where(ExchangeRate.currency == code, ExchangeRate.rate_date == on))
    if row is None:
        row = ExchangeRate(currency=code, rate_date=on)
        db.add(row)
    row.rate = rate.quantize(RATE_Q, ROUND_HALF_UP)
    db.flush()
    return row


def in_use(db: Session, code: str) -> bool:
    for model in (Customer, Vendor, Account):
        if db.scalar(select(model.id).where(model.currency == code).limit(1)):
            return True
    return False


def check_party_change(db: Session, party, new_currency: Optional[str], kind: str) -> None:
    """A customer's or supplier's currency can't change once it has documents."""
    old = foreign(db, party.currency) if party.currency else None
    if old == new_currency or party.id is None:
        return
    if kind == "customer":
        used = db.scalar(select(func.count(JournalLine.id)).where(JournalLine.customer_id == party.id))
    else:
        used = db.scalar(select(func.count(JournalLine.id)).where(JournalLine.vendor_id == party.id))
    if used:
        raise BusinessError(f"{party.name} already has transactions, so their currency can't be changed. "
                            "Add a new one in the other currency.")


def check_account_change(db: Session, account: Account, new_currency: Optional[str]) -> None:
    old = foreign(db, account.currency) if account.currency else None
    if old == new_currency:
        return
    if new_currency and account.subtype not in ("bank", "cash"):
        raise BusinessError("Only bank and cash accounts can be in a foreign currency")
    if account.id and db.scalar(select(func.count(JournalLine.id)).where(JournalLine.account_id == account.id)):
        raise BusinessError(f"{account.name} already has transactions, so its currency can't be changed")


# -- balances and revaluation --------------------------------------------------------------------

@dataclass
class OpenItem:
    kind: str  # receivable | payable | bank
    currency: str
    foreign: Decimal  # positive: owed to us (receivable, bank) or by us (payable)
    booked: Decimal  # home value in the books, same sign
    customer_id: Optional[int] = None
    vendor_id: Optional[int] = None
    account_id: Optional[int] = None
    name: str = ""
    documents: list = field(default_factory=list)


def _alloc_sums(db: Session, alloc, pay, doc_col, as_of: date) -> dict[int, tuple[Decimal, Decimal]]:
    rows = db.execute(select(getattr(alloc, doc_col), func.sum(alloc.amount), func.sum(alloc.home_amount))
                      .join(pay, pay.id == alloc.payment_id)
                      .where(pay.status == "posted", pay.payment_date <= as_of)
                      .group_by(getattr(alloc, doc_col))).all()
    return {r[0]: (Decimal(r[1] or 0), Decimal(r[2] or 0)) for r in rows}


def open_items(db: Session, as_of: date) -> list[OpenItem]:
    """Every foreign balance on the day, with its home value in the books."""
    items: dict[tuple, OpenItem] = {}

    def add(key, **kw):
        it = items.get(key)
        if it is None:
            it = items[key] = OpenItem(foreign=ZERO, booked=ZERO, documents=[], **kw)
        return it

    paid = _alloc_sums(db, PaymentAllocation, Payment, "invoice_id", as_of)
    for inv in db.scalars(select(Invoice).where(Invoice.currency.is_not(None), Invoice.status != "void",
                                                Invoice.invoice_date <= as_of)):
        f, h = paid.get(inv.id, (ZERO, ZERO))
        fo, ho = inv.total - f, inv.home_total - h
        if fo == 0 and ho == 0:
            continue
        it = add(("r", inv.customer_id, inv.currency), kind="receivable", currency=inv.currency,
                 customer_id=inv.customer_id, name=inv.customer.name)
        it.foreign += fo
        it.booked += ho
        it.documents.append(inv.number)
    for p in db.scalars(select(Payment).where(Payment.currency.is_not(None), Payment.status == "posted",
                                              Payment.payment_date <= as_of)):
        left = p.amount - sum((a.amount for a in p.allocations), ZERO)
        if left > 0:
            it = add(("r", p.customer_id, p.currency), kind="receivable", currency=p.currency,
                     customer_id=p.customer_id, name=p.customer.name)
            it.foreign -= left
            it.booked -= to_home(left, p.exchange_rate)
            it.documents.append(p.number)
    paid = _alloc_sums(db, BillPaymentAllocation, BillPayment, "bill_id", as_of)
    for b in db.scalars(select(Bill).where(Bill.currency.is_not(None), Bill.status != "void",
                                           Bill.bill_date <= as_of)):
        f, h = paid.get(b.id, (ZERO, ZERO))
        fo, ho = b.total - f, b.home_total - h
        if fo == 0 and ho == 0:
            continue
        it = add(("p", b.vendor_id, b.currency), kind="payable", currency=b.currency, vendor_id=b.vendor_id,
                 name=b.vendor.name)
        it.foreign += fo
        it.booked += ho
        it.documents.append(b.number)
    for acc in db.scalars(select(Account).where(Account.currency.is_not(None)).order_by(Account.code)):
        cur = account_currency(db, acc)
        if cur is None:
            continue
        f, h = db.execute(
            select(func.coalesce(func.sum(JournalLine.foreign_amount), 0),
                   func.coalesce(func.sum(JournalLine.debit - JournalLine.credit), 0))
            .join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
            .where(JournalLine.account_id == acc.id, JournalEntry.status == "posted",
                   JournalEntry.entry_date <= as_of)).one()
        if f or h:
            it = add(("b", acc.id), kind="bank", currency=cur, account_id=acc.id, name=f"{acc.code} {acc.name}")
            it.foreign, it.booked = money(f), money(h)
    order = {"bank": 0, "receivable": 1, "payable": 2}
    return sorted(items.values(), key=lambda i: (order[i.kind], i.currency, i.name.lower()))


def currencies_in_use(db: Session, as_of: date) -> list[str]:
    return sorted({i.currency for i in open_items(db, as_of)})


def revaluation_preview(db: Session, on: date, rates: Optional[dict] = None) -> dict:
    items = open_items(db, on)
    used = sorted({i.currency for i in items})
    rates = {k.upper(): Decimal(str(v)) for k, v in (rates or {}).items() if v not in (None, "")}
    rate_rows = []
    for c in used:
        r = rates.get(c) or rate_on(db, c, on)
        rate_rows.append({"currency": c, "rate": r, "saved": rate_on(db, c, on)})
        rates[c] = r
    rows, total = [], ZERO
    for i in items:
        r = rates.get(i.currency)
        value = to_home(i.foreign, Decimal(r)) if r else None
        change = None if value is None else value - i.booked
        gain = None if change is None else (change if i.kind != "payable" else -change)
        if gain is not None:
            total += gain
        rows.append({"kind": i.kind, "name": i.name, "currency": i.currency, "foreign": i.foreign,
                     "booked": i.booked, "rate": r, "value": value, "change": change, "gain": gain,
                     "customer_id": i.customer_id, "vendor_id": i.vendor_id, "account_id": i.account_id,
                     "documents": i.documents})
    return {"date": on, "rates": rate_rows, "rows": rows, "total_gain": money(total),
            "missing": [r["currency"] for r in rate_rows if not r["rate"]]}


def revalue(db: Session, on: date, rates: Optional[dict], user_id: Optional[int]) -> Revaluation:
    if db.scalar(select(Revaluation.id).where(Revaluation.revalue_date == on, Revaluation.status == "posted")):
        raise BusinessError(f"Foreign balances were already revalued on {on:%d %b %Y}. Undo that one first.")
    p = revaluation_preview(db, on, rates)
    if p["missing"]:
        raise BusinessError("Enter a rate for " + ", ".join(p["missing"]))
    ar = account_by_key(db, "accounts_receivable").id
    ap = account_by_key(db, "accounts_payable").id
    unreal = account_by_key(db, "exchange_unrealised").id
    lines, net = [], ZERO
    for r in p["rows"]:
        ch = r["change"] or ZERO
        if ch == 0:
            continue
        label = f"Revaluation {r['currency']} at {Decimal(r['rate']).normalize():f} - {r['name']}"
        if r["kind"] == "payable":  # a bigger liability is a credit
            lines.append(LineIn(ap, credit=ch, description=label, vendor_id=r["vendor_id"]) if ch > 0
                         else LineIn(ap, debit=-ch, description=label, vendor_id=r["vendor_id"]))
            net -= ch
        else:
            acc = ar if r["kind"] == "receivable" else r["account_id"]
            lines.append(LineIn(acc, debit=ch, description=label, customer_id=r["customer_id"]) if ch > 0
                         else LineIn(acc, credit=-ch, description=label, customer_id=r["customer_id"]))
            net += ch
    if not lines:
        raise BusinessError("Nothing to revalue: foreign balances are already at these rates")
    label = f"Unrealised exchange {'gain' if net > 0 else 'loss'} at {on:%d %b %Y}"
    if net:
        lines.append(LineIn(unreal, credit=net, description=label) if net > 0
                     else LineIn(unreal, debit=-net, description=label))
    rv = Revaluation(revalue_date=on, rates={r["currency"]: str(r["rate"]) for r in p["rates"]}, total=money(net),
                     created_by=user_id)
    db.add(rv)
    db.flush()
    entry = post_entry(db, on, lines, memo=f"Foreign currency revaluation at {on:%d %b %Y}",
                       source_type="revaluation", source_id=rv.id, user_id=user_id)
    back = [LineIn(l.account_id, debit=l.credit, credit=l.debit, description=l.description,
                   customer_id=l.customer_id, vendor_id=l.vendor_id) for l in lines]
    rev = post_entry(db, on + timedelta(days=1), back, memo=f"Reversal of revaluation at {on:%d %b %Y}",
                     source_type="revaluation", source_id=rv.id, user_id=user_id, reverses_id=entry.id)
    rv.journal_entry_id, rv.reversal_entry_id = entry.id, rev.id
    db.flush()
    return rv


def undo_revaluation(db: Session, rv: Revaluation) -> None:
    if rv.status != "posted":
        raise BusinessError("This revaluation was already undone")
    void_entry(db, db.get(JournalEntry, rv.reversal_entry_id), "Revaluation undone", allow_source=True)
    void_entry(db, db.get(JournalEntry, rv.journal_entry_id), "Revaluation undone", allow_source=True)
    rv.status = "void"
    db.flush()


def party_foreign_balances(db: Session, kind: str) -> dict[int, Decimal]:
    """Customer (receivable) or supplier (payable) balances in their own currency."""
    key = "accounts_receivable" if kind == "customer" else "accounts_payable"
    col = JournalLine.customer_id if kind == "customer" else JournalLine.vendor_id
    acc = account_by_key(db, key).id
    rows = db.execute(select(col, func.sum(JournalLine.foreign_amount))
                      .join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
                      .where(JournalLine.account_id == acc, JournalEntry.status == "posted",
                             JournalLine.foreign_amount.is_not(None), col.is_not(None))
                      .group_by(col)).all()
    sign = 1 if kind == "customer" else -1
    return {r[0]: money(Decimal(r[1] or 0) * sign) for r in rows}


def gains_and_losses(db: Session, start: date, end: date) -> list[dict]:
    """Realised and unrealised gain/loss postings in a period."""
    keys = {"exchange_gain_loss": "Realised", "exchange_unrealised": "Unrealised"}
    accs = {a.id: keys[a.system_key] for a in db.scalars(select(Account).where(Account.system_key.in_(keys)))}
    rows = db.execute(select(JournalLine, JournalEntry).join(JournalEntry, JournalEntry.id == JournalLine.entry_id)
                      .where(JournalLine.account_id.in_(accs), JournalEntry.status == "posted",
                             JournalEntry.entry_date.between(start, end))
                      .order_by(JournalEntry.entry_date, JournalEntry.id)).all()
    return [{"date": e.entry_date, "kind": accs[l.account_id], "entry_id": e.id, "number": e.number,
             "source_type": e.source_type, "source_id": e.source_id, "description": l.description or e.memo,
             "gain": money(l.credit - l.debit)} for l, e in rows]
