"""Setting a company up for its country: the home currency, the sales-tax
accounts and codes, and the payroll accounts. Used when a company is made, and
allowed later only while the books have no transactions."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from server.countries import get_pack
from server.countries.profile import COUNTRIES, get
from server.models import Account, Company, Currency, JournalEntry, TaxCode, TaxRate
from server.services import BusinessError

TAX_ACCOUNTS = {"1300": "{w} Recoverable (Input Tax)", "2100": "{w} Payable (Output Tax)"}
PAYROLL_RANGE = ("2200", "2210", "2220", "2230", "2240")  # the statutory payable accounts in the default chart
PAYROLL_NAMES = {"JM": {"2200": "PAYE Income Tax Payable", "2210": "NIS Payable", "2220": "NHT Payable",
                        "2230": "Education Tax Payable", "2240": "HEART/NSTA Trust Payable"},
                 "TT": {"2200": "PAYE Income Tax Payable", "2210": "NIS Payable", "2220": "Health Surcharge Payable"},
                 "BB": {"2200": "PAYE Income Tax Payable", "2210": "NIS Payable",
                        "2220": "Resilience and Regeneration Fund Payable"},
                 "GY": {"2200": "PAYE Income Tax Payable", "2210": "NIS Payable"}}


def has_transactions(db: Session) -> bool:
    return bool(db.scalar(select(func.count(JournalEntry.id))))


def apply_country(db: Session, code: str, force: bool = False) -> Company:
    code = (code or "JM").upper()
    if code not in COUNTRIES:
        raise BusinessError("Choose Jamaica, Trinidad and Tobago, Barbados or Guyana")
    company = db.scalar(select(Company).order_by(Company.id).limit(1))
    if company is None:
        raise BusinessError("Set up the company first")
    if (company.country or "JM") == code and not force:
        return company
    if has_transactions(db):
        raise BusinessError("The country can't be changed once the company has transactions")
    country = get(code)
    company.country = code
    company.currency = country.currency
    # currencies: the new home currency on, the old one off
    for cur in db.scalars(select(Currency)):
        if cur.code == country.currency:
            cur.is_active = True
        elif cur.code in {c.currency for c in COUNTRIES.values()} and cur.code != country.currency:
            cur.is_active = False
    if db.get(Currency, country.currency) is None:
        db.add(Currency(code=country.currency, name=country.name, symbol=country.currency, is_active=True))
    accounts = {a.code: a for a in db.scalars(select(Account))}
    # sales tax accounts
    for acode, pattern in TAX_ACCOUNTS.items():
        if acode in accounts:
            accounts[acode].name = pattern.format(w=country.tax_word)
    # payroll payable accounts: the pack's keys keep (or get) a name, the rest are put away
    names = PAYROLL_NAMES[code]
    for acode in PAYROLL_RANGE:
        acc = accounts.get(acode)
        if acc is None:
            continue
        if acode in names:
            acc.name, acc.is_active = names[acode], True
        else:
            acc.is_active = False
    # tax codes: same letter -> renamed with the country's rates; others removed (or put away if used)
    wanted = {t["code"]: t for t in country.tax_codes}
    existing = {t.code: t for t in db.scalars(select(TaxCode))}
    for tcode, tc in existing.items():
        if tcode in wanted:
            continue
        try:
            with db.begin_nested():
                db.delete(tc)
                db.flush()
        except IntegrityError:
            tc.is_active = False
    for tcode, spec in wanted.items():
        tc = existing.get(tcode)
        if tc is None:
            tc = TaxCode(code=tcode, name=spec["name"], kind=spec["kind"], is_active=True)
            db.add(tc)
            db.flush()
        else:
            tc.name, tc.kind, tc.is_active = spec["name"], spec["kind"], True
            for r in db.scalars(select(TaxRate).where(TaxRate.tax_code_id == tc.id)):
                db.delete(r)
            db.flush()
        for d, rate in spec["rates"]:
            db.add(TaxRate(tax_code_id=tc.id, effective_from=date.fromisoformat(d), rate=Decimal(rate)))
    db.flush()
    # payroll settings: forget account choices from another country
    from server.models import AppSetting

    row = db.get(AppSetting, "payroll")
    if row is not None:
        row.value = {**row.value, "accounts": {}, "country": code}
    get_pack(code)  # check the pack loads
    return company
