"""Jamaica: PAYE income tax, NIS, NHT, Education Tax and the HEART/NSTA levy.

Order of the calculation (each period, at the rates in force on the pay date):
1. NIS: employee 3% and employer 3% of gross, up to the insurable wage
   ceiling for the period (annual ceiling / periods in the year).
2. Statutory income = gross - employee NIS - employee approved pension.
3. Education Tax: employee 2.25% and employer 3.5% of statutory income.
4. NHT: employee 2% and employer 3% of gross.
5. PAYE: nothing on statutory income up to the period's tax-free threshold
   (annual threshold / periods), 25% from there up to the period's share of
   $6 million a year, 30% above that.
6. HEART/NSTA: employer 3% of gross (if the company pays the levy).
Every amount is rounded to the cent.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Optional

from server.countries.base import PERIODS_PER_YEAR, CountryPack, Line, PayInputs, PayResult, money
from server.countries.jm.contributions import education_tax, heart, nht, nis
from server.countries.jm.paye import paye
from server.countries.jm.rates import rates_on


class JamaicaPack(CountryPack):
    code = "JM"
    name = "Jamaica"
    KEYS = ("paye", "nis", "nht", "education_tax", "heart")
    LABELS = {"paye": "PAYE income tax", "nis": "NIS", "nht": "NHT", "education_tax": "Education Tax",
              "heart": "HEART/NSTA"}
    SHORT = {"paye": "PAYE", "nis": "NIS", "nht": "NHT", "education_tax": "Ed. Tax", "heart": "HEART"}
    EMPLOYEE_KEYS = ("nis", "nht", "education_tax", "paye")
    EMPLOYER_KEYS = ("nis", "nht", "education_tax", "heart")
    ACCOUNTS = {"paye": ("2200", "PAYE payable"), "nis": ("2210", "NIS payable"), "nht": ("2220", "NHT payable"),
                "education_tax": ("2230", "Education Tax payable"), "heart": ("2240", "HEART/NSTA payable")}
    EXEMPT = [("nis", "No NIS (aged 70 or over, or otherwise exempt)"), ("nht", "No NHT (aged 65 or over)"),
              ("education_tax", "No Education Tax"), ("threshold", "No tax-free threshold (non-resident)"),
              ("heart", "No HEART levy for this employee")]
    RATE_FIELDS = {"paye_threshold": [["annual", "Threshold a year"]],
                   "paye_rates": [["basic", "Basic rate %"], ["higher", "Higher rate %"],
                                  ["higher_from_annual", "Higher rate from (a year)"]],
                   "nis": [["employee", "Employee %"], ["employer", "Employer %"],
                           ["ceiling_annual", "Wage ceiling a year"]],
                   "nht": [["employee", "Employee %"], ["employer", "Employer %"]],
                   "education_tax": [["employee", "Employee %"], ["employer", "Employer %"]],
                   "heart": [["employer", "Employer %"]], "minimum_wage": [["weekly", "Minimum wage a week"]]}
    RATE_NAMES = {"paye_threshold": "Income tax threshold", "paye_rates": "Income tax rates", "nis": "NIS",
                  "nht": "NHT", "education_tax": "Education Tax", "heart": "HEART/NSTA",
                  "minimum_wage": "Minimum wage"}
    LEVY = "The company pays the HEART/NSTA levy (3% employer)"
    THRESHOLD_NOTE = "PAYE is on statutory income (pay less NIS and approved pension) above the tax-free threshold."

    def table(self, overrides: Optional[list] = None) -> dict:
        from server.countries.jm.rates import table

        return table(overrides)

    def rates_on(self, on: date, overrides: Optional[list] = None) -> dict:
        return rates_on(on, overrides)

    def calculate(self, inputs: PayInputs, overrides: Optional[list] = None) -> PayResult:
        r = rates_on(inputs.pay_date, overrides)
        periods = PERIODS_PER_YEAR[inputs.frequency]
        gross = money(inputs.gross)
        ex = inputs.exempt or {}
        emp, er, warnings = [], [], []
        nis_ee, nis_er, nis_base = nis(gross, r["nis"], periods)
        if ex.get("nis"):
            nis_ee = nis_er = Decimal("0.00")
        emp.append(Line("nis", "NIS", nis_ee, nis_base, Decimal(r["nis"]["employee"]),
                        "exempt" if ex.get("nis") else ""))
        er.append(Line("nis", "NIS", nis_er, nis_base, Decimal(r["nis"]["employer"]), "exempt" if ex.get("nis") else ""))
        pension = money(inputs.pension_employee)
        if pension > gross * Decimal("0.2"):
            warnings.append("The pension contribution is more than 20% of pay; check how much is tax-deductible.")
        statutory = max(Decimal("0.00"), gross - nis_ee - pension)
        ed_ee, ed_er = education_tax(statutory, r["education_tax"])
        if ex.get("education_tax"):
            ed_ee = ed_er = Decimal("0.00")
        emp.append(Line("education_tax", "Education Tax", ed_ee, statutory, Decimal(r["education_tax"]["employee"]),
                        "exempt" if ex.get("education_tax") else ""))
        er.append(Line("education_tax", "Education Tax", ed_er, statutory, Decimal(r["education_tax"]["employer"]),
                       "exempt" if ex.get("education_tax") else ""))
        nht_ee, nht_er = nht(gross, r["nht"])
        if ex.get("nht"):
            nht_ee = nht_er = Decimal("0.00")
        emp.append(Line("nht", "NHT", nht_ee, gross, Decimal(r["nht"]["employee"]), "exempt" if ex.get("nht") else ""))
        er.append(Line("nht", "NHT", nht_er, gross, Decimal(r["nht"]["employer"]), "exempt" if ex.get("nht") else ""))
        threshold = Decimal("0.00") if ex.get("threshold") else money(Decimal(r["paye_threshold"]["annual"]) / periods)
        tax, chargeable = paye(statutory, threshold, r["paye_rates"], periods)
        emp.append(Line("paye", "Income tax (PAYE)", tax, chargeable, Decimal(r["paye_rates"]["basic"]),
                        "no tax-free threshold" if ex.get("threshold") else ""))
        if inputs.company_pays_heart and not ex.get("heart"):
            er.append(Line("heart", "HEART/NSTA", heart(gross, r["heart"]), gross, Decimal(r["heart"]["employer"])))
        else:
            er.append(Line("heart", "HEART/NSTA", Decimal("0.00"), gross, Decimal("0"), "not paid"))
        return PayResult(statutory, threshold, chargeable, emp, er, warnings)

    def minimum_wage_weekly(self, on: date, overrides: Optional[list] = None) -> Optional[Decimal]:
        mw = rates_on(on, overrides).get("minimum_wage")
        return Decimal(mw["weekly"]) if mw else None
