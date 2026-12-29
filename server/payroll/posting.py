"""Payroll in the ledger.

Approving a pay run:
    Dr Salaries and wages              everything earned
    Dr Employer contributions          employer NIS, NHT, Education Tax, HEART
    Dr Employer pension                employer pension
        Cr PAYE payable                income tax deducted
        Cr NIS / NHT / Education Tax payable   employee and employer shares
        Cr HEART payable               employer levy
        Cr Pension payable             employee and employer pension
        Cr Other deductions payable    loans, union dues and the like
        Cr Net wages payable           take-home pay
Paying the employees:  Dr Net wages payable / Cr Bank.
Paying TAJ (S01):      Dr each statutory payable / Cr Bank.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy.orm import Session

from server.models import JournalEntry, PayRun
from server.payroll.settings import account, get_settings
from server.services import ZERO, BusinessError
from server.services.posting import LineIn, post_entry

STATUTORY = ("paye", "nis", "nht", "education_tax", "heart")  # Jamaica; other countries: their pack's KEYS


def run_totals(run: PayRun) -> dict[str, Decimal]:
    t: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for l in run.lines:
        t["earnings"] += l.gross + l.non_taxable
        t["net"] += l.net
        for d in l.deductions:
            t[f"ee_{d['key']}"] += Decimal(d["amount"])
        for e in l.employer:
            t[f"er_{e['key']}"] += Decimal(e["amount"])
    return t


def post_run(db: Session, run: PayRun, user_id: Optional[int]) -> JournalEntry:
    from server.countries import pack_for

    pack = pack_for(db)
    s = get_settings(db)
    t = run_totals(run)
    label = f"Pay run {run.number} ({run.period_start:%d %b} - {run.period_end:%d %b %Y})"
    er_statutory = sum((t[f"er_{k}"] for k in pack.KEYS), ZERO)
    lines = [LineIn(account(db, s, "wages"), debit=t["earnings"], description=label)]
    if er_statutory:
        lines.append(LineIn(account(db, s, "employer_contributions"), debit=er_statutory, description=label))
    if t["er_pension"]:
        lines.append(LineIn(account(db, s, "employer_pension"), debit=t["er_pension"], description=label))
    for key in pack.KEYS:
        amount = t[f"ee_{key}"] + t[f"er_{key}"]
        if amount:
            lines.append(LineIn(account(db, s, key), credit=amount, description=label))
    pension = t["ee_pension"] + t["er_pension"]
    if pension:
        lines.append(LineIn(account(db, s, "pension"), credit=pension, description=label))
    if t["ee_other"]:
        lines.append(LineIn(account(db, s, "other_deductions"), credit=t["ee_other"], description=label))
    if t["net"]:
        lines.append(LineIn(account(db, s, "net_pay"), credit=t["net"], description=label))
    return post_entry(db, run.pay_date, lines, memo=label, source_type="pay_run", source_id=run.id, user_id=user_id)


def post_payment(db: Session, run: PayRun, account_id: int, on: date, user_id: Optional[int]) -> JournalEntry:
    from server.services.banking import money_account

    s = get_settings(db)
    bank = money_account(db, account_id)
    label = f"Net pay for {run.number}"
    return post_entry(db, on, [LineIn(account(db, s, "net_pay"), debit=run.total_net, description=label),
                               LineIn(bank.id, credit=run.total_net, description=label)],
                      memo=label, source_type="pay_run", source_id=run.id, user_id=user_id)


def post_statutory_payment(db: Session, amounts: dict[str, Decimal], account_id: int, on: date, label: str,
                           payment_id: int, user_id: Optional[int]) -> JournalEntry:
    from server.services.banking import money_account

    s = get_settings(db)
    bank = money_account(db, account_id)
    total = sum(amounts.values(), ZERO)
    if total <= 0:
        raise BusinessError("Nothing to pay")
    lines = [LineIn(account(db, s, k), debit=v, description=label) for k, v in amounts.items() if v > 0]
    lines.append(LineIn(bank.id, credit=total, description=label))
    return post_entry(db, on, lines, memo=label, source_type="statutory_payment", source_id=payment_id, user_id=user_id)
