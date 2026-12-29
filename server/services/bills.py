"""Bills (what we owe suppliers) and bill payments.

Entering a bill:            Paying bills:
    Dr expense / asset          Dr Accounts Payable (supplier)
    Dr GCT Recoverable              Cr Bank or Cash
        Cr Accounts Payable (supplier)
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from server.models import (Bill, BillLine, BillPayment, BillPaymentAllocation, JournalEntry, PurchaseOrder,
                           PurchaseOrderLine, Vendor)
from server.services import ZERO, BusinessError, get_or_404, money
from server.services.numbering import next_number
from server.services.posting import LineIn, account_by_key, post_entry, void_entry
from server.services.purchase_orders import remaining, update_status
from server.services.purchasing import (calculate_purchase, cheque_number_for, cost_postings, line_fields,
                                        pay_from_account)


def _check_duplicate(db: Session, vendor: Vendor, vendor_ref: Optional[str]) -> None:
    if not vendor_ref:
        return
    clash = db.scalar(select(Bill).where(Bill.vendor_id == vendor.id, Bill.status != "void",
                                         Bill.vendor_ref.ilike(vendor_ref)))
    if clash is not None:
        raise BusinessError(f"{vendor.name}'s invoice {vendor_ref} was already entered as {clash.number}")


class _Home:
    """A bill line with its amount in the home currency."""

    def __init__(self, line, amount):
        self.id, self.item_id, self.account_id, self.quantity = line.id, line.item_id, line.account_id, line.quantity
        self.job_id, self.amount = getattr(line, "job_id", None), amount
        self.unit_factor, self._lots = getattr(line, "unit_factor", None), getattr(line, "_lots", None)


def home_lines(doc, rate) -> tuple[Decimal, list, Decimal]:
    """A purchase document's lines and GCT converted at its rate, adding up to the total."""
    from server.services import currency

    total, parts = currency.split(doc.total, [l.amount for l in doc.lines] + [doc.tax_total], rate)
    tax = parts.pop()
    return total, [_Home(l, a) for l, a in zip(doc.lines, parts)], tax


def _post(db: Session, bill: Bill, user_id: Optional[int]) -> None:
    label = f"Bill {bill.number}" + (f" ({bill.vendor_ref})" if bill.vendor_ref else "")
    bill.home_total, lines_h, tax_h = home_lines(bill, bill.exchange_rate)
    bill._home_lines = lines_h
    lines = cost_postings(db, lines_h, tax_h, label)
    ap = LineIn(account_by_key(db, "accounts_payable").id, credit=bill.home_total, description=label,
                vendor_id=bill.vendor_id)
    if bill.currency:
        ap.currency, ap.foreign_amount = bill.currency, -bill.total
    lines.append(ap)
    bill.journal_entry_id = post_entry(db, bill.bill_date, lines, memo=f"{label} - {bill.vendor.name}",
                                       source_type="bill", source_id=bill.id, user_id=user_id).id


def create_bill(db: Session, payload, user_id: Optional[int], order: Optional[PurchaseOrder] = None,
                order_lines: Optional[list] = None) -> Bill:
    vendor = get_or_404(db, Vendor, payload.vendor_id, "Supplier")
    ref = (payload.vendor_ref or "").strip() or None
    _check_duplicate(db, vendor, ref)
    calc = calculate_purchase(db, vendor, payload.bill_date, payload.lines)
    if calc.total <= 0:
        raise BusinessError("The bill total must be more than zero")
    due = payload.due_date or payload.bill_date + timedelta(days=vendor.terms_days)
    if due < payload.bill_date:
        raise BusinessError("The due date is before the bill date")
    from server.services import currency

    cur = currency.foreign(db, vendor.currency)
    rate = currency.resolve_rate(db, cur, payload.bill_date, getattr(payload, "exchange_rate", None))
    bill = Bill(number=next_number(db, "bill"), vendor_id=vendor.id, vendor_ref=ref, bill_date=payload.bill_date,
                due_date=due, memo=(payload.memo or "").strip() or None, subtotal=calc.subtotal,
                tax_total=calc.tax_total, total=calc.total, purchase_order_id=order.id if order else None,
                currency=cur, exchange_rate=rate, created_by=user_id)
    for i, l in enumerate(calc.lines):
        bill.lines.append(BillLine(**line_fields(l),
                                   purchase_order_line_id=order_lines[i].id if order_lines else None))
    from server.services.documents import attach_lots
    from server.services.warehouses import resolve

    bill.warehouse_id = resolve(db, getattr(payload, "warehouse_id", None)).id
    db.add(bill)
    db.flush()
    attach_lots(bill.lines, calc.lines)
    bill.vendor = vendor
    _post(db, bill, user_id)
    from server.services import stock_moves

    stock_moves.purchase(db, "bill", bill.id, bill.bill_date, bill._home_lines, f"Bill {bill.number}",
                         bill.warehouse_id)
    stock_moves.link(db, "bill", bill.id, bill.journal_entry_id)
    return bill


class _Line:
    def __init__(self, **kw):
        self.__dict__.update(kw)


def bill_from_order(db: Session, order: PurchaseOrder, bill_date: date, quantities: Optional[dict],
                    vendor_ref: Optional[str], due_date: Optional[date], user_id: Optional[int],
                    lots: Optional[dict] = None, warehouse_id: Optional[int] = None) -> Bill:
    """Bill all that's left on a purchase order, or the quantities given (line id -> quantity)."""
    if order.status in ("cancelled", "closed"):
        raise BusinessError(f"Purchase order {order.number} is {order.status}")
    lines, src = [], []
    for pl in order.lines:
        left = remaining(pl)
        qty = left if quantities is None else Decimal(str(quantities.get(pl.id, 0)))
        if qty < 0:
            raise BusinessError("Quantities can't be negative")
        if qty > left:
            raise BusinessError(f"{pl.description}: only {left.normalize():f} left to bill")
        if qty == 0:
            continue
        lines.append(_Line(item_id=pl.item_id, account_id=pl.account_id, description=pl.description,
                           quantity=qty, unit_price=pl.unit_price, tax_code_id=pl.tax_code_id,
                           unit_id=pl.unit_id, lots=(lots or {}).get(pl.id)))
        src.append(pl)
    if not lines:
        raise BusinessError("Nothing to bill: enter a quantity on at least one line")
    payload = _Line(vendor_id=order.vendor_id, vendor_ref=vendor_ref, bill_date=bill_date, due_date=due_date,
                    memo=f"From purchase order {order.number}", lines=lines, warehouse_id=warehouse_id)
    bill = create_bill(db, payload, user_id, order=order, order_lines=src)
    for line, pl in zip(lines, src):
        pl.quantity_billed += line.quantity
    update_status(order)
    db.flush()
    return bill


def void_bill(db: Session, bill: Bill, reason: str) -> None:
    if bill.status == "void":
        raise BusinessError(f"Bill {bill.number} is already void")
    if bill.amount_paid > 0:
        raise BusinessError(f"Bill {bill.number} has payments; void the payments first")
    void_entry(db, db.get(JournalEntry, bill.journal_entry_id), reason or f"{bill.number} voided", allow_source=True)
    from server.services import stock_moves

    stock_moves.void(db, "bill", bill.id)
    bill.status = "void"
    for bl in bill.lines:  # give the quantities back to the purchase order
        if bl.purchase_order_line_id:
            pl = db.get(PurchaseOrderLine, bl.purchase_order_line_id)
            pl.quantity_billed = max(Decimal("0"), pl.quantity_billed - bl.quantity)
            update_status(pl.order)
    db.flush()


def pay_bills(db: Session, payload, user_id: Optional[int]) -> BillPayment:
    vendor = get_or_404(db, Vendor, payload.vendor_id, "Supplier")
    if not payload.allocations:
        raise BusinessError("Choose the bills to pay")
    account = pay_from_account(db, payload.method, payload.account_id)
    from server.services import currency

    cur = currency.foreign(db, vendor.currency)
    acc_cur = currency.check_bank(db, account, cur)
    rate = currency.resolve_rate(db, cur, payload.payment_date, getattr(payload, "exchange_rate", None))
    total = ZERO
    seen = set()
    for a in payload.allocations:
        bill = get_or_404(db, Bill, a.bill_id, "Bill")
        amt = money(a.amount)
        if bill.id in seen:
            raise BusinessError(f"Bill {bill.number} is listed twice")
        seen.add(bill.id)
        if bill.vendor_id != vendor.id:
            raise BusinessError(f"Bill {bill.number} is from another supplier")
        if bill.status != "open":
            raise BusinessError(f"Bill {bill.number} is {bill.status}")
        if amt <= 0:
            raise BusinessError("Amounts must be more than zero")
        if amt > bill.balance:
            raise BusinessError(f"Bill {bill.number} only has {bill.balance:,.2f} left to pay")
        total += amt
    cheque = cheque_number_for(db, payload.method, account.id, payload.cheque_number)
    p = BillPayment(number=next_number(db, "bill_payment"), vendor_id=vendor.id, payment_date=payload.payment_date,
                    amount=total, method=payload.method, account_id=account.id, cheque_number=cheque,
                    reference=(payload.reference or "").strip() or None, memo=(payload.memo or "").strip() or None,
                    currency=cur, exchange_rate=rate, created_by=user_id)
    home_cleared = ZERO
    for a in payload.allocations:
        bill = db.get(Bill, a.bill_id)
        home = currency.cleared(bill, money(a.amount))
        home_cleared += home
        p.allocations.append(BillPaymentAllocation(bill_id=bill.id, amount=money(a.amount), home_amount=home))
        bill.home_paid = (bill.home_paid or ZERO) + home
        bill.amount_paid += money(a.amount)
        if bill.balance == 0:
            bill.status = "paid"
    db.add(p)
    db.flush()
    label = f"Bill payment {p.number}" + (f" (cheque {cheque})" if cheque and p.method == "cheque" else "")
    paid = currency.to_home(total, rate)
    ap = LineIn(account_by_key(db, "accounts_payable").id, debit=home_cleared, description=label, vendor_id=vendor.id)
    if cur:
        ap.currency, ap.foreign_amount = cur, total
    lines = [ap, currency.bank_line(account.id, acc_cur, -total, credit=paid, description=f"{label} - {vendor.name}")]
    gl = currency.gain_loss_line(db, home_cleared - paid, f"Exchange difference on {label.lower()}")
    if gl:
        lines.append(gl)
    p.journal_entry_id = post_entry(db, p.payment_date, lines, memo=f"{label} - {vendor.name}",
                                    source_type="bill_payment", source_id=p.id, user_id=user_id).id
    db.flush()
    return p


def void_payment(db: Session, p: BillPayment, reason: str) -> None:
    if p.status == "void":
        raise BusinessError(f"Payment {p.number} is already void")
    void_entry(db, db.get(JournalEntry, p.journal_entry_id), reason or f"{p.number} voided", allow_source=True)
    for a in p.allocations:
        a.bill.amount_paid -= a.amount
        a.bill.home_paid = (a.bill.home_paid or ZERO) - (a.home_amount if a.home_amount is not None else a.amount)
        if a.bill.status == "paid":
            a.bill.status = "open"
    p.status = "void"
    db.flush()
