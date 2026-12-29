"""What the app needs to know about each country beyond payroll: its currency,
what sales tax is called, the tax office, the numbers on documents, the tax
codes a new company starts with, and the returns in the filing calendar.

A company's country is chosen when the company is made (Company.country) and
fixed once it has transactions."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session


@dataclass
class Return:
    key: str
    name: str
    frequency: str            # monthly | bimonthly | yearly
    kind: str                 # tax | payroll | payroll_year
    due: tuple                # ("day", 15) of the next month | ("last_working_day",) | ("date", month, day)
    keys: tuple = ()          # payroll keys this return covers
    authority: str = ""
    portal: str = ""


@dataclass
class Country:
    code: str
    name: str
    currency: str
    tax_word: str             # GCT or VAT
    tax_name: str             # General Consumption Tax / Value Added Tax
    authority: str            # TAJ, BIR, BRA, GRA
    authority_name: str
    tax_id: str               # what the business and employee tax number is called
    tax_id_hint: str
    social_id: str
    portal: str
    tax_codes: list
    returns: list = field(default_factory=list)
    vat_categories: bool = False   # two-month VAT periods in category A or B


COUNTRIES = {
    "JM": Country(
        "JM", "Jamaica", "JMD", "GCT", "General Consumption Tax", "TAJ", "Tax Administration Jamaica",
        "TRN", "123-456-789", "NIS number", "RAIS eServices",
        [{"code": "S", "name": "GCT standard rate", "kind": "taxable", "rates": [["2012-06-01", "16.5"], ["2020-04-01", "15"]]},
         {"code": "T", "name": "GCT telephone services and handsets", "kind": "taxable", "rates": [["2000-01-01", "25"]]},
         {"code": "TR", "name": "GCT tourism activities", "kind": "taxable", "rates": [["2009-04-01", "10"], ["2027-04-01", "15"]]},
         {"code": "Z", "name": "Zero-rated", "kind": "zero", "rates": [["2000-01-01", "0"]]},
         {"code": "E", "name": "Exempt", "kind": "exempt", "rates": [["2000-01-01", "0"]]}],
        [Return("gct", "GCT return (Form 4A)", "monthly", "tax", ("last_working_day",)),
         Return("s01", "S01 monthly payroll return", "monthly", "payroll", ("day", 14),
                ("paye", "nis", "nht", "education_tax", "heart")),
         Return("s02", "S02 annual payroll return", "yearly", "payroll_year", ("date", 3, 31),
                ("paye", "nis", "nht", "education_tax", "heart"))]),
    "TT": Country(
        "TT", "Trinidad and Tobago", "TTD", "VAT", "Value Added Tax", "BIR", "Board of Inland Revenue",
        "BIR file number", "", "NIS number", "the BIR's e-Tax and the NIB's TTBizLink",
        [{"code": "S", "name": "VAT standard rate", "kind": "taxable", "rates": [["2009-01-01", "15"], ["2016-02-01", "12.5"]]},
         {"code": "Z", "name": "Zero-rated", "kind": "zero", "rates": [["2000-01-01", "0"]]},
         {"code": "E", "name": "Exempt", "kind": "exempt", "rates": [["2000-01-01", "0"]]}],
        [Return("vat", "VAT return", "bimonthly", "tax", ("day", 25), authority="BIR", portal="e-Tax"),
         Return("paye", "PAYE and Health Surcharge monthly return", "monthly", "payroll", ("day", 15),
                ("paye", "health_surcharge"), "BIR", "e-Tax"),
         Return("nis", "NIS monthly contributions", "monthly", "payroll", ("day", 15), ("nis",), "NIB", "TTBizLink"),
         Return("td4", "TD4 summary (employer's annual return)", "yearly", "payroll_year", ("date", 2, 28),
                ("paye", "health_surcharge", "nis"), "BIR", "e-Tax")],
        vat_categories=True),
    "BB": Country(
        "BB", "Barbados", "BBD", "VAT", "Value Added Tax", "BRA", "Barbados Revenue Authority",
        "TIN", "", "NIS number", "TAMIS and the NIS portal",
        [{"code": "S", "name": "VAT standard rate", "kind": "taxable", "rates": [["2011-07-01", "17.5"]]},
         {"code": "T", "name": "VAT mobile telecommunications", "kind": "taxable", "rates": [["2018-07-01", "22"]]},
         {"code": "A", "name": "VAT hotel accommodation", "kind": "taxable", "rates": [["2020-01-01", "10"]]},
         {"code": "Z", "name": "Zero-rated", "kind": "zero", "rates": [["2000-01-01", "0"]]},
         {"code": "E", "name": "Exempt", "kind": "exempt", "rates": [["2000-01-01", "0"]]}],
        [Return("vat", "VAT return", "bimonthly", "tax", ("day", 21), authority="BRA", portal="TAMIS"),
         Return("paye", "PAYE monthly return", "monthly", "payroll", ("day", 15), ("paye",), "BRA", "TAMIS"),
         Return("nis", "NIS monthly contributions", "monthly", "payroll", ("day", 15), ("nis", "rrf"), "NISSS",
                "the NIS portal")],
        vat_categories=True),
    "GY": Country(
        "GY", "Guyana", "GYD", "VAT", "Value Added Tax", "GRA", "Guyana Revenue Authority",
        "TIN", "", "NIS number", "GRA eServices",
        [{"code": "S", "name": "VAT standard rate", "kind": "taxable", "rates": [["2007-01-01", "16"], ["2017-01-01", "14"]]},
         {"code": "Z", "name": "Zero-rated", "kind": "zero", "rates": [["2000-01-01", "0"]]},
         {"code": "E", "name": "Exempt", "kind": "exempt", "rates": [["2000-01-01", "0"]]}],
        [Return("vat", "VAT return", "monthly", "tax", ("day", 21), authority="GRA", portal="GRA eServices"),
         Return("paye", "PAYE monthly return (Form 5)", "monthly", "payroll", ("day", 14), ("paye",), "GRA",
                "GRA eServices"),
         Return("nis", "NIS monthly contributions", "monthly", "payroll", ("day", 15), ("nis",), "NIS", ""),
         Return("form2", "Form 2 (employer's annual return)", "yearly", "payroll_year", ("date", 2, 28),
                ("paye", "nis"), "GRA", "GRA eServices")]),
}

CHOICES = [(c.code, c.name) for c in COUNTRIES.values()]


def get(code: Optional[str]) -> Country:
    return COUNTRIES.get((code or "JM").upper(), COUNTRIES["JM"])


def code_of(db: Session) -> str:
    from server.models import Company

    c = db.scalar(select(Company).order_by(Company.id).limit(1))
    return (getattr(c, "country", None) or "JM").upper() if c else "JM"


def of(db: Session) -> Country:
    return get(code_of(db))


def localize(text: str, country: Country) -> str:
    """Jamaican wording -> the company's country's, for report titles, columns and notes."""
    if country.code == "JM" or not text:
        return text
    return (text.replace("GCT", country.tax_word).replace("TAJ's", f"the {country.authority}'s")
            .replace("TAJ", country.authority).replace("TRN", country.tax_id))


def public(country: Country) -> dict:
    from server.countries import get_pack

    return {"code": country.code, "name": country.name, "currency": country.currency, "tax_word": country.tax_word,
            "tax_name": country.tax_name, "authority": country.authority, "authority_name": country.authority_name,
            "tax_id": country.tax_id, "tax_id_hint": country.tax_id_hint, "social_id": country.social_id,
            "portal": country.portal, "vat_categories": country.vat_categories,
            "returns": [{"key": r.key, "name": r.name, "frequency": r.frequency, "kind": r.kind} for r in country.returns],
            "payroll": get_pack(country.code).describe()}
