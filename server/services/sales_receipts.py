"""Sales receipts: a sale paid on the spot (no invoice to chase).

    Dr Bank or Cash          total
        Cr income account(s) amounts before GCT
        Cr GCT Payable       GCT
"""

from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from server.models import Account, Customer, SalesReceipt, SalesReceiptLine
from server.services import BusinessError, get_or_404
from server.services.documents import calculate, income_postings, line_fields
from server.services.jobs import check_job
from server.services.numbering import next_number
from server.services.posting import LineIn, account_by_key, post_entry, void_entry


def deposit_account(db: Session, method: str, account_id: Optional[int]) -> Account:
    acc = (account_by_key(db, "cash" if method == "cash" else "bank") if account_id is None
           else get_or_404(db, Account, account_id, "Account"))
    if acc.subtype not in ("bank", "cash") or not acc.is_active:
        raise BusinessError("Choose an active bank or cash account")
    return acc


def create_receipt(db: Session, payload, user_id: Optional[int]) -> SalesReceipt:
    customer = get_or_404(db, Customer, payload.customer_id, "Customer")
    check_job(db, payload.job_id, customer.id)
    deposit = deposit_account(db, payload.method, payload.deposit_account_id)
    from server.services.currency import check_bank, guard_no_foreign

    guard_no_foreign(db, customer, "Sales receipts")
    check_bank(db, deposit, None)
    calc = calculate(db, customer, payload.receipt_date, payload.lines)
    if calc.total <= 0:
        raise BusinessError("The total must be more than zero")
    sales = account_by_key(db, "sales")
    r = SalesReceipt(number=next_number(db, "sales_receipt"), customer_id=customer.id, job_id=payload.job_id,
                     receipt_date=payload.receipt_date, method=payload.method, deposit_account_id=deposit.id,
                     reference=(payload.reference or "").strip() or None, memo=(payload.memo or "").strip() or None,
                     subtotal=calc.subtotal, tax_total=calc.tax_total, total=calc.total, created_by=user_id)
    for l in calc.lines:
        data = line_fields(l, with_account=True)
        data["income_account_id"] = data["income_account_id"] or sales.id
        r.lines.append(SalesReceiptLine(**data))
    db.add(r)
    db.flush()
    lines = [LineIn(deposit.id, debit=r.total, description=f"Sales receipt {r.number}")]
    lines += income_postings(db, r.lines, r.tax_total, f"Sales receipt {r.number}", credit=True)
    from server.services import stock_moves

    from server.services.documents import attach_lots
    from server.services.warehouses import resolve

    r.warehouse_id = resolve(db, getattr(payload, "warehouse_id", None)).id
    attach_lots(r.lines, calc.lines)
    lines += stock_moves.sale(db, "sales_receipt", r.id, r.receipt_date, r.lines, f"Sales receipt {r.number}",
                              r.warehouse_id)
    r.journal_entry_id = post_entry(db, r.receipt_date, lines, memo=f"Sales receipt {r.number} - {customer.name}",
                                    source_type="sales_receipt", source_id=r.id, user_id=user_id,
                                    job_id=r.job_id).id
    stock_moves.link(db, "sales_receipt", r.id, r.journal_entry_id)
    db.flush()
    return r


def void_receipt(db: Session, r: SalesReceipt, reason: str) -> None:
    from server.models import JournalEntry

    if r.status == "void":
        raise BusinessError(f"Sales receipt {r.number} is already void")
    void_entry(db, db.get(JournalEntry, r.journal_entry_id), reason or f"{r.number} voided", allow_source=True)
    from server.services import stock_moves

    stock_moves.void(db, "sales_receipt", r.id)
    r.status = "void"
    db.flush()

