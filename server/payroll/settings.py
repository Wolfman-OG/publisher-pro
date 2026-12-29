"""Payroll settings: which accounts payroll posts to, whether the company pays
the HEART levy (Jamaica), and the employer's numbers for the returns. The
statutory payable accounts come from the company's country pack."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from server.models import Account, AppSetting, PayrollRate
from server.services import BusinessError

KEY = "payroll"
COMMON_DEFAULTS = {"wages": "6000", "employer_contributions": "6010", "employer_pension": "6020",
                   "net_pay": "2250", "pension": "2260", "other_deductions": "2270"}
COMMON_LABELS = {"wages": "Salaries and wages (expense)", "employer_contributions": "Employer contributions (expense)",
                 "employer_pension": "Employer pension (expense)", "net_pay": "Net wages payable",
                 "pension": "Pension payable", "other_deductions": "Other deductions payable"}
EXPENSE_ROLES = ("wages", "employer_contributions", "employer_pension")


def _pack(db: Session):
    from server.countries import pack_for

    return pack_for(db)


def account_defaults(db: Session) -> dict:
    pack = _pack(db)
    return {**{k: v[0] for k, v in pack.ACCOUNTS.items()}, **COMMON_DEFAULTS}


def account_labels(db: Session) -> dict:
    pack = _pack(db)
    out = {"wages": COMMON_LABELS["wages"], "employer_contributions": COMMON_LABELS["employer_contributions"],
           "employer_pension": COMMON_LABELS["employer_pension"]}
    out.update({k: v[1] for k, v in pack.ACCOUNTS.items()})
    out.update({k: COMMON_LABELS[k] for k in ("net_pay", "pension", "other_deductions")})
    return out


# kept for older imports (Jamaica)
ACCOUNT_DEFAULTS = {"wages": "6000", "employer_contributions": "6010", "employer_pension": "6020",
                    "paye": "2200", "nis": "2210", "nht": "2220", "education_tax": "2230", "heart": "2240",
                    "net_pay": "2250", "pension": "2260", "other_deductions": "2270"}
ACCOUNT_LABELS = {"wages": "Salaries and wages (expense)", "employer_contributions": "Employer contributions (expense)",
                  "employer_pension": "Employer pension (expense)", "paye": "PAYE payable", "nis": "NIS payable",
                  "nht": "NHT payable", "education_tax": "Education Tax payable", "heart": "HEART/NSTA payable",
                  "net_pay": "Net wages payable", "pension": "Pension payable",
                  "other_deductions": "Other deductions payable"}


def get_settings(db: Session) -> dict:
    from server.countries.profile import code_of

    row = db.get(AppSetting, KEY)
    s = {"company_pays_heart": True, "employer_trn": "", "nis_employer_number": "", "accounts": {},
         **(row.value if row else {})}
    s["country"] = code_of(db)
    by_code = {a.code: a.id for a in db.scalars(select(Account).where(Account.is_active.is_(True)))}
    accounts = {}
    for role, code in account_defaults(db).items():
        accounts[role] = (s["accounts"] or {}).get(role) or by_code.get(code)
    s["accounts"] = accounts
    return s


def account(db: Session, settings: dict, role: str) -> int:
    aid = settings["accounts"].get(role)
    if not aid or db.get(Account, aid) is None:
        raise BusinessError(f"Choose the {account_labels(db).get(role, role).lower()} account in Payroll Settings")
    return aid


def save_settings(db: Session, values: dict) -> dict:
    current = get_settings(db)
    labels = account_labels(db)
    accounts = {**current["accounts"],
                **{k: v for k, v in (values.get("accounts") or {}).items() if k in labels}}
    for role, aid in accounts.items():
        acc = db.get(Account, aid) if aid else None
        if acc is None:
            raise BusinessError(f"Choose the {labels[role].lower()} account")
        want = "expense" if role in EXPENSE_ROLES else "liability"
        if acc.type != want:
            raise BusinessError(f"{labels[role]} must be an {want} account")
    new = {"company_pays_heart": bool(values.get("company_pays_heart", current["company_pays_heart"])),
           "employer_trn": (values.get("employer_trn") or "").strip(),
           "nis_employer_number": (values.get("nis_employer_number") or "").strip(),
           "accounts": accounts, "country": current["country"]}
    row = db.get(AppSetting, KEY)
    if row is None:
        db.add(AppSetting(key=KEY, value=new))
    else:
        row.value = new
    db.flush()
    return new


def overrides(db: Session) -> list[dict]:
    from server.countries.profile import code_of

    return [{"kind": r.kind, "from": r.effective_from.isoformat(), "values": r.values, "source": r.source}
            for r in db.scalars(select(PayrollRate).where(PayrollRate.country == code_of(db))
                                .order_by(PayrollRate.effective_from))]
