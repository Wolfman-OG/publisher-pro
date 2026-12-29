"""The country pack interface: what payroll needs from a country's rules.

A pack turns one employee's pay for one period into earnings, employee
deductions and employer contributions. Rates come from a dated table so a
change in the law is a new row, not a new version of the app.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Optional

CENT = Decimal("0.01")
PERIODS_PER_YEAR = {"weekly": 52, "fortnightly": 26, "monthly": 12}


def money(v) -> Decimal:
    return Decimal(v).quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass
class PayInputs:
    frequency: str                 # weekly | fortnightly | monthly
    pay_date: date
    gross: Decimal                 # all taxable earnings for the period
    pension_employee: Decimal = Decimal("0")   # to an approved scheme (reduces statutory income)
    exempt: dict = field(default_factory=dict)  # {"nis": True, "nht": True, "education_tax": True, "heart": True, "threshold": True}
    company_pays_heart: bool = True             # Jamaica: whether the company pays the HEART/NSTA levy
    period_start: Optional[date] = None         # the pay period, for packs that count weeks (Trinidad and Tobago)
    period_end: Optional[date] = None


@dataclass
class Line:
    key: str           # nis, nht, education_tax, paye, heart
    label: str
    amount: Decimal
    base: Decimal
    rate: Decimal      # percent
    note: str = ""


@dataclass
class PayResult:
    statutory_income: Decimal
    threshold: Decimal
    chargeable: Decimal
    employee: list[Line]
    employer: list[Line]
    warnings: list[str] = field(default_factory=list)

    def employee_total(self) -> Decimal:
        return sum((l.amount for l in self.employee), Decimal("0"))

    def employer_total(self) -> Decimal:
        return sum((l.amount for l in self.employer), Decimal("0"))

    def get(self, side: str, key: str) -> Decimal:
        for l in (self.employee if side == "employee" else self.employer):
            if l.key == key:
                return l.amount
        return Decimal("0")


def mondays(start: date, end: date) -> int:
    """How many Mondays fall in a period (contribution weeks, in Trinidad and Tobago)."""
    from datetime import timedelta

    first = start + timedelta(days=(7 - start.weekday()) % 7)
    return 0 if first > end else (end - first).days // 7 + 1


def weeks_in(inputs: "PayInputs") -> int:
    """Contribution weeks in the pay period: Mondays between the period's start and end, or for a
    period not given, 1 a week, 2 a fortnight, and the Mondays in the pay date's month."""
    import calendar as _cal

    if inputs.period_start and inputs.period_end:
        return max(1, mondays(inputs.period_start, inputs.period_end))
    if inputs.frequency == "weekly":
        return 1
    if inputs.frequency == "fortnightly":
        return 2
    d = inputs.pay_date
    return mondays(d.replace(day=1), d.replace(day=_cal.monthrange(d.year, d.month)[1]))


class CountryPack:
    """One country's payroll rules. Besides calculate(), a pack describes itself so the rest of
    the app (posting, returns, reports and screens) needs no country-specific code:

    KEYS      the statutory deductions and contributions, in the order they are shown
    LABELS    their names; SHORT: short column headings
    EMPLOYEE_KEYS / EMPLOYER_KEYS: which appear on the employee's and the employer's side
    ACCOUNTS  role -> (default account code, label): the payable account for each key
    EXEMPT    [(key, label)]: the exemptions an employee can have
    RATE_FIELDS / RATE_NAMES: the dated rate kinds and their fields, for Payroll Settings
    LEVY      for Jamaica, the label of the HEART/NSTA option; None elsewhere
    """
    code = ""
    name = ""
    frequencies = tuple(PERIODS_PER_YEAR)
    KEYS: tuple = ()
    LABELS: dict = {}
    SHORT: dict = {}
    EMPLOYEE_KEYS: tuple = ()
    EMPLOYER_KEYS: tuple = ()
    ACCOUNTS: dict = {}
    EXEMPT: list = []
    RATE_FIELDS: dict = {}
    RATE_NAMES: dict = {}
    LEVY: Optional[str] = None
    THRESHOLD_NOTE = ""

    def table(self, overrides: Optional[list] = None) -> dict:
        raise NotImplementedError

    def describe(self) -> dict:
        return {"code": self.code, "name": self.name, "keys": list(self.KEYS), "labels": self.LABELS,
                "short": self.SHORT, "employee_keys": list(self.EMPLOYEE_KEYS),
                "employer_keys": list(self.EMPLOYER_KEYS), "exempt": self.EXEMPT,
                "rate_fields": self.RATE_FIELDS, "rate_names": self.RATE_NAMES, "levy": self.LEVY,
                "threshold_note": self.THRESHOLD_NOTE}

    def rates_on(self, on: date, overrides: Optional[list] = None) -> dict:
        raise NotImplementedError

    def calculate(self, inputs: PayInputs, overrides: Optional[list] = None) -> PayResult:
        raise NotImplementedError

    def minimum_wage_weekly(self, on: date, overrides: Optional[list] = None) -> Optional[Decimal]:
        return None
