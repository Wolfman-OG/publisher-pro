"""Guyana: PAYE income tax and National Insurance (NIS).

Each period, at the rates in force on the pay date:
1. NIS: employee 5.6% and employer 8.4% of pay up to the ceiling (GYD 280,000 a month,
   64,615 a week, twice that a fortnight).
2. PAYE: the personal allowance (free pay) is the greater of the period's share of GYD 140,000 a
   month and one-third of pay. Chargeable income is pay less free pay, employee NIS and approved
   pension; 25% on the period's share of GYD 280,000 a month, 35% above.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Optional

from server.countries import rates as _rates
from server.countries.base import PERIODS_PER_YEAR, CountryPack, Line, PayInputs, PayResult, money

PATH = str(Path(__file__).with_name("rates.json"))
Z = Decimal("0.00")


def per_period(monthly: Decimal, frequency: str) -> Decimal:
    return money(monthly * 12 / PERIODS_PER_YEAR[frequency])


class GuyanaPack(CountryPack):
    code = "GY"
    name = "Guyana"
    KEYS = ("paye", "nis")
    LABELS = {"paye": "PAYE income tax", "nis": "National Insurance (NIS)"}
    SHORT = {"paye": "PAYE", "nis": "NIS"}
    EMPLOYEE_KEYS = ("nis", "paye")
    EMPLOYER_KEYS = ("nis",)
    ACCOUNTS = {"paye": ("2200", "PAYE payable"), "nis": ("2210", "NIS payable")}
    EXEMPT = [("nis", "No NIS (aged 60 or over, or otherwise exempt)"),
              ("threshold", "No personal allowance (non-resident)")]
    RATE_FIELDS = {"paye_allowance": [["monthly", "Personal allowance a month"]],
                   "paye_rates": [["basic", "Basic rate %"], ["higher", "Higher rate %"],
                                  ["higher_from_monthly", "Higher rate from (chargeable a month)"]],
                   "nis": [["employee", "Employee %"], ["employer", "Employer %"],
                           ["ceiling_monthly", "Ceiling a month"], ["ceiling_weekly", "Ceiling a week"]]}
    RATE_NAMES = {"paye_allowance": "Personal allowance", "paye_rates": "Income tax rates", "nis": "NIS"}
    THRESHOLD_NOTE = ("PAYE is on pay less the personal allowance (the greater of the set amount and one-third of "
                      "pay), employee NIS and approved pension.")

    def table(self, overrides: Optional[list] = None) -> dict:
        return _rates.table(PATH, overrides)

    def rates_on(self, on: date, overrides: Optional[list] = None) -> dict:
        return _rates.rates_on(PATH, on, overrides)

    def calculate(self, inputs: PayInputs, overrides: Optional[list] = None) -> PayResult:
        r = self.rates_on(inputs.pay_date, overrides)
        f = inputs.frequency
        gross, ex = money(inputs.gross), inputs.exempt or {}
        emp, er = [], []
        n = r["nis"]
        cap = Decimal(n["ceiling_monthly"]) if f == "monthly" else \
            Decimal(n["ceiling_weekly"]) * (2 if f == "fortnightly" else 1)
        base = min(gross, cap)
        ee, emp_er = money(base * Decimal(n["employee"]) / 100), money(base * Decimal(n["employer"]) / 100)
        if ex.get("nis"):
            ee = emp_er = Z
        note = "exempt" if ex.get("nis") else ("up to the ceiling" if base < gross else "")
        emp.append(Line("nis", "NIS", ee, base, Decimal(n["employee"]), note))
        er.append(Line("nis", "NIS", emp_er, base, Decimal(n["employer"]), note))
        pr = r["paye_rates"]
        if ex.get("threshold"):
            threshold = Z
        else:
            threshold = max(per_period(Decimal(r["paye_allowance"]["monthly"]), f), money(gross / 3))
        statutory = max(Z, gross - ee - money(inputs.pension_employee))
        chargeable = max(Z, statutory - threshold)
        band = per_period(Decimal(pr["higher_from_monthly"]), f)
        tax = money(min(chargeable, band) * Decimal(pr["basic"]) / 100
                    + max(Z, chargeable - band) * Decimal(pr["higher"]) / 100)
        emp.append(Line("paye", "Income tax (PAYE)", tax, chargeable, Decimal(pr["basic"]),
                        "no personal allowance" if ex.get("threshold") else ""))
        return PayResult(statutory, threshold, chargeable, emp, er, [])
