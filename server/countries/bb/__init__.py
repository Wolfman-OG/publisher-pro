"""Barbados: PAYE income tax, National Insurance (NIS) and the Resilience and Regeneration Fund.

Each period, at the rates in force on the pay date:
1. NIS: employee 11% and employer 12.75% of pay up to the insurable earnings ceiling (the monthly
   ceiling for monthly pay, the weekly ceiling for weekly pay, twice it for fortnightly pay).
2. Resilience and Regeneration Fund: 0.25% each on all pay (no ceiling).
3. PAYE: pay less approved pension, less the period's share of the BBD 25,000 basic allowance;
   the basic rate on the period's share of the first BBD 50,000 of taxable income, the higher rate above.
NIS isn't deductible for income tax in Barbados.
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


def ceiling(r: dict, frequency: str) -> Decimal:
    if frequency == "monthly":
        return Decimal(r["ceiling_monthly"])
    return Decimal(r["ceiling_weekly"]) * (2 if frequency == "fortnightly" else 1)


class BarbadosPack(CountryPack):
    code = "BB"
    name = "Barbados"
    KEYS = ("paye", "nis", "rrf")
    LABELS = {"paye": "PAYE income tax", "nis": "National Insurance (NIS)", "rrf": "Resilience and Regeneration Fund"}
    SHORT = {"paye": "PAYE", "nis": "NIS", "rrf": "R&R Fund"}
    EMPLOYEE_KEYS = ("nis", "rrf", "paye")
    EMPLOYER_KEYS = ("nis", "rrf")
    ACCOUNTS = {"paye": ("2200", "PAYE payable"), "nis": ("2210", "NIS payable"),
                "rrf": ("2220", "Resilience and Regeneration Fund payable")}
    EXEMPT = [("nis", "No NIS (not insurable, e.g. aged 67 or over)"), ("rrf", "No Resilience and Regeneration Fund"),
              ("threshold", "No basic allowance (non-resident)")]
    RATE_FIELDS = {"paye_allowance": [["annual", "Basic allowance a year"]],
                   "paye_rates": [["basic", "Basic rate %"], ["higher", "Higher rate %"],
                                  ["higher_from_annual", "Higher rate above taxable income of (a year)"]],
                   "nis": [["employee", "Employee %"], ["employer", "Employer %"],
                           ["ceiling_monthly", "Ceiling a month"], ["ceiling_weekly", "Ceiling a week"]],
                   "rrf": [["employee", "Employee %"], ["employer", "Employer %"]]}
    RATE_NAMES = {"paye_allowance": "Basic allowance", "paye_rates": "Income tax rates", "nis": "NIS",
                  "rrf": "Resilience and Regeneration Fund"}
    THRESHOLD_NOTE = "PAYE is on pay less approved pension, above the basic allowance."

    def table(self, overrides: Optional[list] = None) -> dict:
        return _rates.table(PATH, overrides)

    def rates_on(self, on: date, overrides: Optional[list] = None) -> dict:
        return _rates.rates_on(PATH, on, overrides)

    def calculate(self, inputs: PayInputs, overrides: Optional[list] = None) -> PayResult:
        r = self.rates_on(inputs.pay_date, overrides)
        periods = PERIODS_PER_YEAR[inputs.frequency]
        gross, ex = money(inputs.gross), inputs.exempt or {}
        emp, er = [], []
        n = r["nis"]
        base = min(gross, ceiling(n, inputs.frequency))
        ee, emp_er = money(base * Decimal(n["employee"]) / 100), money(base * Decimal(n["employer"]) / 100)
        if ex.get("nis"):
            ee = emp_er = Z
        note = "exempt" if ex.get("nis") else ("up to the ceiling" if base < gross else "")
        emp.append(Line("nis", "NIS", ee, base, Decimal(n["employee"]), note))
        er.append(Line("nis", "NIS", emp_er, base, Decimal(n["employer"]), note))
        rr = r.get("rrf")
        if rr and not ex.get("rrf"):
            emp.append(Line("rrf", "Resilience and Regeneration Fund", money(gross * Decimal(rr["employee"]) / 100),
                            gross, Decimal(rr["employee"])))
            er.append(Line("rrf", "Resilience and Regeneration Fund", money(gross * Decimal(rr["employer"]) / 100),
                           gross, Decimal(rr["employer"])))
        else:
            emp.append(Line("rrf", "Resilience and Regeneration Fund", Z, gross, Decimal("0"), "exempt" if rr else ""))
            er.append(Line("rrf", "Resilience and Regeneration Fund", Z, gross, Decimal("0"), "exempt" if rr else ""))
        pr = r["paye_rates"]
        statutory = max(Z, gross - money(inputs.pension_employee))
        threshold = Z if ex.get("threshold") else money(Decimal(r["paye_allowance"]["annual"]) / periods)
        chargeable = max(Z, statutory - threshold)
        band = money(Decimal(pr["higher_from_annual"]) / periods)
        tax = money(min(chargeable, band) * Decimal(pr["basic"]) / 100
                    + max(Z, chargeable - band) * Decimal(pr["higher"]) / 100)
        emp.append(Line("paye", "Income tax (PAYE)", tax, chargeable, Decimal(pr["basic"]),
                        "no basic allowance" if ex.get("threshold") else ""))
        return PayResult(statutory, threshold, chargeable, emp, er, [])
