"""Trinidad and Tobago: PAYE income tax, National Insurance (NIS) and the Health Surcharge.

Each period, at the rates in force on the pay date:
1. Contribution weeks: the Mondays in the pay period.
2. NIS: weekly earnings (weekly pay; half of fortnightly pay; monthly pay x 12/52, which is how the
   monthly bands are set) fall in one of 16 earnings classes. Each class has an assumed
   average weekly earnings; times the rate, one-third is the employee's weekly contribution
   (rounded to 10 cents) and twice that the employer's. Both are multiplied by the weeks.
   Earnings below class I pay nothing.
3. Health Surcharge: TT$8.25 a week, or TT$4.80 where weekly earnings are TT$109 or less.
4. PAYE: (pay - 70% of employee NIS - approved pension) less the period's share of the
   TT$90,000 personal allowance, at 25% up to the period's share of TT$1 million, 30% above.
"""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Optional

from server.countries import rates as _rates
from server.countries.base import PERIODS_PER_YEAR, CountryPack, Line, PayInputs, PayResult, money, weeks_in

PATH = str(Path(__file__).with_name("rates.json"))
TENTH = Decimal("0.1")
Z = Decimal("0.00")


def nis_class(weekly: Decimal, classes: list) -> Optional[list]:
    found = None
    for c in classes:
        if weekly >= Decimal(c[1]):
            found = c
    return found


def nis_weekly(weekly: Decimal, classes: list, rate: Decimal) -> tuple[Optional[str], Decimal, Decimal]:
    """(class, employee weekly contribution, employer weekly contribution)."""
    c = nis_class(weekly, classes)
    if c is None:
        return None, Z, Z
    ee = (Decimal(c[2]) * rate / 100 / 3).quantize(TENTH, rounding=ROUND_HALF_UP)
    return c[0], money(ee), money(ee * 2)


class TrinidadPack(CountryPack):
    code = "TT"
    name = "Trinidad and Tobago"
    KEYS = ("paye", "health_surcharge", "nis")
    LABELS = {"paye": "PAYE income tax", "health_surcharge": "Health Surcharge", "nis": "National Insurance (NIS)"}
    SHORT = {"paye": "PAYE", "health_surcharge": "Health Sur.", "nis": "NIS"}
    EMPLOYEE_KEYS = ("nis", "health_surcharge", "paye")
    EMPLOYER_KEYS = ("nis",)
    ACCOUNTS = {"paye": ("2200", "PAYE payable"), "health_surcharge": ("2220", "Health Surcharge payable"),
                "nis": ("2210", "NIS payable")}
    EXEMPT = [("nis", "No NIS (not insurable, e.g. aged 65 or over)"),
              ("health_surcharge", "No Health Surcharge (under 16, 60 or over, or otherwise exempt)"),
              ("threshold", "No personal allowance (non-resident)")]
    RATE_FIELDS = {"paye_allowance": [["annual", "Personal allowance a year"]],
                   "paye_rates": [["basic", "Basic rate %"], ["higher", "Higher rate %"],
                                  ["higher_from_annual", "Higher rate from (a year)"],
                                  ["nis_deductible", "% of employee NIS deductible"]],
                   "nis": [["rate", "Total contribution rate %"]],
                   "health_surcharge": [["full_weekly", "Full rate a week"], ["reduced_weekly", "Reduced rate a week"],
                                        ["full_from_weekly", "Full rate above (weekly earnings)"]],
                   "minimum_wage": [["hourly", "Minimum wage an hour"]]}
    RATE_NAMES = {"paye_allowance": "Personal allowance", "paye_rates": "Income tax rates", "nis": "NIS rate",
                  "nis_classes": "NIS earnings classes", "health_surcharge": "Health Surcharge",
                  "minimum_wage": "Minimum wage"}
    THRESHOLD_NOTE = ("PAYE is on pay less 70% of NIS and approved pension, above the personal allowance. "
                      "NIS and Health Surcharge are per contribution week (Monday) in the period.")

    def table(self, overrides: Optional[list] = None) -> dict:
        return _rates.table(PATH, overrides)

    def rates_on(self, on: date, overrides: Optional[list] = None) -> dict:
        return _rates.rates_on(PATH, on, overrides)

    def calculate(self, inputs: PayInputs, overrides: Optional[list] = None) -> PayResult:
        r = self.rates_on(inputs.pay_date, overrides)
        periods = PERIODS_PER_YEAR[inputs.frequency]
        gross, ex = money(inputs.gross), inputs.exempt or {}
        weeks = weeks_in(inputs)
        # The earnings class comes from weekly earnings: monthly pay is classed by its monthly band
        # (the weekly bands times 52/12), fortnightly pay by half.
        weekly = money(gross * 12 / 52) if inputs.frequency == "monthly" else \
            money(gross / 2) if inputs.frequency == "fortnightly" else gross
        emp, er, warnings = [], [], []
        rate = Decimal(r["nis"]["rate"])
        cls, ee_w, er_w = nis_weekly(weekly, r["nis_classes"]["classes"], rate)
        ee, emp_er = money(ee_w * weeks), money(er_w * weeks)
        note = f"class {cls}, {weeks} week(s)" if cls else "below class I"
        if ex.get("nis"):
            ee = emp_er = Z
            note = "exempt"
        elif cls is None and gross > 0:
            warnings.append("Weekly earnings are below NIS class I, so no NIS is worked out; check with the NIB.")
        emp.append(Line("nis", "NIS", ee, weekly, rate / 3, note))
        er.append(Line("nis", "NIS", emp_er, weekly, rate * 2 / 3, note))
        hs = r["health_surcharge"]
        per_week = Decimal(hs["full_weekly"]) if weekly > Decimal(hs["full_from_weekly"]) else Decimal(hs["reduced_weekly"])
        surcharge = Z if ex.get("health_surcharge") or gross <= 0 else money(per_week * weeks)
        emp.append(Line("health_surcharge", "Health Surcharge", surcharge, weekly, Decimal("0"),
                        "exempt" if ex.get("health_surcharge") else f"{per_week} x {weeks} week(s)"))
        pr = r["paye_rates"]
        pension = money(inputs.pension_employee)
        nis_relief = money(ee * Decimal(pr.get("nis_deductible", "70")) / 100)
        statutory = max(Z, gross - nis_relief - pension)
        threshold = Z if ex.get("threshold") else money(Decimal(r["paye_allowance"]["annual"]) / periods)
        higher_from = money(Decimal(pr["higher_from_annual"]) / periods)
        chargeable = max(Z, statutory - threshold)
        in_basic = min(chargeable, higher_from)
        in_higher = max(Z, chargeable - higher_from)
        tax = money(in_basic * Decimal(pr["basic"]) / 100 + in_higher * Decimal(pr["higher"]) / 100)
        emp.append(Line("paye", "Income tax (PAYE)", tax, chargeable, Decimal(pr["basic"]),
                        "no personal allowance" if ex.get("threshold") else ""))
        return PayResult(statutory, threshold, chargeable, emp, er, warnings)

    def minimum_wage_weekly(self, on: date, overrides: Optional[list] = None) -> Optional[Decimal]:
        mw = self.rates_on(on, overrides).get("minimum_wage")
        return Decimal(mw["hourly"]) * 40 if mw else None
