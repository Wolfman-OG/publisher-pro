"""Gap-free document numbers (JE-00001, EST-00001, INV-00001, PMT-00001)."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from server.models import Sequence

PREFIXES = {"journal": "JE", "estimate": "EST", "invoice": "INV", "payment": "PMT", "sales_order": "SO",
            "sales_receipt": "SR", "credit_note": "CN", "refund": "RF",
            "purchase_order": "PO", "bill": "BILL", "bill_payment": "BP", "expense": "EXP",
            "transfer": "TR", "deposit": "DEP", "adjustment": "ADJ",
            "employee": "EMP", "pay_run": "PR", "statutory_payment": "SD",
            "fixed_asset": "FA", "loan": "LN", "offset": "OFS", "intercompany": "IC", "build": "BLD", "stock_transfer": "ST"}


def next_number(db: Session, name: str) -> str:
    """Reserve the next number. The row lock makes concurrent saves wait their turn,
    and because it is part of the caller's transaction a failed save frees the number."""
    prefix = PREFIXES[name]
    db.execute(
        insert(Sequence).values(name=name, prefix=prefix, next_value=1).on_conflict_do_nothing()
    )
    seq = db.scalar(select(Sequence).where(Sequence.name == name).with_for_update())
    value = seq.next_value
    seq.next_value = value + 1
    db.flush()
    return f"{seq.prefix}-{value:05d}"
