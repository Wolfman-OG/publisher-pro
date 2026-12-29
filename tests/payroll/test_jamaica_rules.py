"""Worked examples of the Jamaican payroll rules.

The guide asks for accountant-approved examples. These are worked by hand from
the published rates (see server/countries/jm/rates.json) and ONE PUBLISHED
EXAMPLE; they should be checked and signed off by the company's accountant
before the payroll is used for real pay. Each example states its working.
"""

from datetime import date
from decimal import Decimal as D

import pytest

from server.countries import get_pack
from server.countries.base import PayInputs

DEC_2026 = date(2026, 12, 31)


def calc(gross, frequency="monthly", on=DEC_2026, pension="0", exempt=None, heart=True, overrides=None):
    r = get_pack().calculate(PayInputs(frequency, on, D(str(gross)), D(pension), exempt or {}, heart), overrides)
    ee = {l.key: l.amount for l in r.employee}
    er = {l.key: l.amount for l in r.employer}
    return r, ee, er


def test_published_example_120000_monthly():
    """A published 2026 example (HelloPebl, 'payroll tax in Jamaica'): gross J$120,000 a month, no pension.
    Employee NIS 3,600, NHT 2,400, Education Tax 2,619 on statutory income 116,400, no PAYE;
    employer NIS 3,600, NHT 3,600, Education Tax 4,074, HEART 3,600."""
    r, ee, er = calc(120000)
    assert r.statutory_income == D("116400.00")
    assert ee == {"nis": D("3600.00"), "education_tax": D("2619.00"), "nht": D("2400.00"), "paye": D("0.00")}
    assert er == {"nis": D("3600.00"), "education_tax": D("4074.00"), "nht": D("3600.00"), "heart": D("3600.00")}


def test_500000_monthly_with_income_tax_and_nis_ceiling():
    """Gross 500,000, December 2026 (threshold 1,902,360 / 12 = 158,530).
    NIS ceiling 5,000,000 / 12 = 416,666.67 -> NIS 3% = 12,500.00.
    Statutory income 500,000 - 12,500 = 487,500. Education Tax 2.25% = 10,968.75. NHT 2% = 10,000.
    PAYE 25% x (487,500 - 158,530) = 82,242.50."""
    r, ee, er = calc(500000)
    assert r.threshold == D("158530.00")
    assert ee["nis"] == D("12500.00") and er["nis"] == D("12500.00")
    assert ee["education_tax"] == D("10968.75") and ee["nht"] == D("10000.00")
    assert ee["paye"] == D("82242.50")
    assert er["education_tax"] == D("17062.50") and er["heart"] == D("15000.00")


def test_higher_rate_above_6_million():
    """Gross 800,000 a month: statutory income 787,500; the 30% band starts at 6,000,000 / 12 = 500,000.
    PAYE = 25% x (500,000 - 158,530) + 30% x (787,500 - 500,000) = 85,367.50 + 86,250.00 = 171,617.50."""
    _, ee, _ = calc(800000)
    assert ee["paye"] == D("171617.50")


def test_threshold_changes_on_1_april_2026():
    """The pay date decides the threshold: 1,799,376 / 12 = 149,948 in March, 1,902,360 / 12 = 158,530 in April.
    Gross 200,000: statutory 194,000. March PAYE 25% x 44,052 = 11,013.00; April 25% x 35,470 = 8,867.50."""
    r1, ee1, _ = calc(200000, on=date(2026, 3, 31))
    r2, ee2, _ = calc(200000, on=date(2026, 4, 30))
    assert (r1.threshold, ee1["paye"]) == (D("149948.00"), D("11013.00"))
    assert (r2.threshold, ee2["paye"]) == (D("158530.00"), D("8867.50"))


def test_weekly_pay():
    """Weekly 40,000: threshold 1,902,360 / 52 = 36,583.85; NIS 1,200; statutory 38,800;
    PAYE 25% x 2,216.15 = 554.04; Education Tax 873.00; NHT 800."""
    r, ee, _ = calc(40000, "weekly")
    assert r.threshold == D("36583.85")
    assert ee == {"nis": D("1200.00"), "education_tax": D("873.00"), "nht": D("800.00"), "paye": D("554.04")}


def test_approved_pension_reduces_statutory_income():
    """Gross 300,000 with a 5% pension (15,000): statutory = 300,000 - 9,000 NIS - 15,000 = 276,000.
    Education Tax 6,210.00; PAYE 25% x (276,000 - 158,530) = 29,367.50. NHT stays on gross: 6,000."""
    r, ee, _ = calc(300000, pension="15000")
    assert r.statutory_income == D("276000.00")
    assert ee["education_tax"] == D("6210.00") and ee["paye"] == D("29367.50") and ee["nht"] == D("6000.00")


def test_exemptions_and_heart():
    """An employee over 70 doesn't pay NIS; a non-resident gets no tax-free threshold; a company
    below the HEART threshold doesn't pay the levy."""
    r, ee, er = calc(150000, exempt={"nis": True, "threshold": True}, heart=False)
    assert ee["nis"] == D("0.00") and er["nis"] == D("0.00")
    assert r.statutory_income == D("150000.00")
    assert ee["paye"] == D("37500.00")       # 25% from the first dollar
    assert er["heart"] == D("0.00")


def test_a_rate_added_in_the_app_takes_effect():
    """A new threshold row from 1 Jan 2027 (as if announced later) is used from that date."""
    rows = [{"kind": "paye_threshold", "from": "2027-01-01", "values": {"annual": "2400000"}, "source": "test"}]
    r, _, _ = calc(100000, on=date(2027, 1, 31), overrides=rows)
    assert r.threshold == D("200000.00")
    r, _, _ = calc(100000, on=date(2026, 12, 31), overrides=rows)
    assert r.threshold == D("158530.00")


def test_minimum_wage():
    pack = get_pack()
    assert pack.minimum_wage_weekly(date(2026, 6, 30)) == D("16000")
    assert pack.minimum_wage_weekly(date(2026, 7, 1)) == D("17000")


def test_no_rate_before_the_table_starts():
    with pytest.raises(ValueError):
        calc(100000, on=date(2010, 1, 31))
