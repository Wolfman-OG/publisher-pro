"""Stage 15b: country packs for Trinidad and Tobago, Barbados and Guyana."""

from __future__ import annotations

from datetime import date
from decimal import Decimal as D

import pytest

from server.countries import get_pack
from server.countries.base import PayInputs, mondays
from server.integrations import efiling
from tests.test_companies import headers_for


def calc(code, gross, frequency="monthly", pay_date=date(2026, 11, 27), start=None, end=None, **kw):
    r = get_pack(code).calculate(PayInputs(frequency, pay_date, D(gross), period_start=start, period_end=end, **kw))
    return ({l.key: l.amount for l in r.employee}, {l.key: l.amount for l in r.employer}, r)


# -- the packs -------------------------------------------------------------------------------------

def test_trinidad_nis_table_matches_the_published_contributions():
    """Every class's weekly contribution at 16.2% (January 2026) and the ends of the 19.2% table (2027)."""
    published_2026 = ["14.60", "21.30", "28.60", "37.00", "45.60", "55.40", "65.30", "75.30", "86.40", "97.70",
                      "109.40", "122.00", "135.30", "149.90", "163.60", "169.50"]
    lows = [200, 340, 450, 610, 760, 930, 1120, 1300, 1490, 1710, 1910, 2140, 2380, 2630, 2920, 3138]
    for low, want in zip(lows, published_2026):
        ee, er, r = calc("TT", str(low + 1), "weekly", date(2026, 3, 6), date(2026, 3, 2), date(2026, 3, 8))
        assert ee["nis"] == D(want) and er["nis"] == D(want) * 2, (low, ee["nis"])
    ee, er, _ = calc("TT", "250", "weekly", date(2027, 3, 5), date(2027, 3, 1), date(2027, 3, 7))
    assert (ee["nis"], er["nis"]) == (D("17.30"), D("34.60"))
    ee, er, _ = calc("TT", "5000", "weekly", date(2027, 3, 5), date(2027, 3, 1), date(2027, 3, 7))
    assert ee["nis"] + er["nis"] == D("602.40")
    ee, er, _ = calc("TT", "5000", "weekly", date(2025, 3, 7), date(2025, 3, 3), date(2025, 3, 9))
    assert ee["nis"] == D("138.10") and er["nis"] == D("276.20")   # 13.2% before 2026, class XVI


def test_trinidad_monthly_pay():
    # November 2026 has five Mondays. TT$12,000 a month is class XIV (TT$11,397 to 12,652.99 a month).
    ee, er, r = calc("TT", "12000", start=date(2026, 11, 1), end=date(2026, 11, 30))
    assert ee["nis"] == D("749.50") and er["nis"] == D("1499.00")          # 149.90 x 5, 299.80 x 5
    assert ee["health_surcharge"] == D("41.25")                              # 8.25 x 5
    # PAYE: 12,000 - 70% of 749.50 = 11,475.35, less 7,500 allowance = 3,975.35 at 25%
    assert r.threshold == D("7500.00") and r.chargeable == D("3975.35") and ee["paye"] == D("993.84")
    assert mondays(date(2026, 12, 1), date(2026, 12, 31)) == 4 and mondays(date(2027, 2, 1), date(2027, 2, 28)) == 4
    ee, _, r = calc("TT", "400", "weekly", start=date(2026, 11, 2), end=date(2026, 11, 8))
    assert ee["health_surcharge"] == D("8.25") and ee["paye"] == D("0.00")
    ee, _, r = calc("TT", "100", "weekly", start=date(2026, 11, 2), end=date(2026, 11, 8))
    assert ee["nis"] == D("0.00") and ee["health_surcharge"] == D("4.80") and r.warnings
    ee, er, _ = calc("TT", "12000", start=date(2026, 11, 1), end=date(2026, 11, 30),
                     exempt={"nis": True, "health_surcharge": True})
    assert ee["nis"] == er["nis"] == ee["health_surcharge"] == D("0.00")
    # Higher rate above TT$1 million a year
    ee, _, r = calc("TT", "120000", start=date(2026, 11, 1), end=date(2026, 11, 30))
    higher_from = D("83333.33")
    assert ee["paye"] == ((higher_from * D("0.25")) + (r.chargeable - higher_from) * D("0.30")).quantize(D("0.01"))


def test_barbados_and_guyana():
    # Barbados 2026: NIS 11% / 12.75% up to BBD 5,360 a month; R&R 0.25% each on all pay;
    # tax 11.5% on the first 50,000 of taxable income (4,166.67 a month), 27.5% above.
    ee, er, r = calc("BB", "8000")
    assert (ee["nis"], er["nis"]) == (D("589.60"), D("683.40")) and (ee["rrf"], er["rrf"]) == (D("20.00"), D("20.00"))
    assert ee["paye"] == D("960.42")                       # 4,166.67 x 11.5% + 1,750.00 x 27.5%
    ee, _, _ = calc("BB", "8000", pay_date=date(2025, 11, 28))
    assert ee["paye"] == D("1019.58")                      # 2025 rates: 12.5% / 28.5% (520.83 + 498.75)
    ee, er, _ = calc("BB", "2000", "weekly")
    assert ee["nis"] == D("136.18")                        # weekly ceiling 1,238 x 11%
    ee, _, _ = calc("BB", "2000", pay_date=date(2026, 11, 27), exempt={"threshold": True})
    assert ee["paye"] == D("230.00")
    # Guyana 2026: free pay the greater of 140,000 and a third of pay; NIS 5.6% / 8.4% up to 280,000.
    ee, er, r = calc("GY", "400000")
    assert (ee["nis"], er["nis"]) == (D("15680.00"), D("23520.00")) and r.threshold == D("140000.00")
    assert ee["paye"] == D("61080.00")                     # (400,000 - 140,000 - 15,680) x 25%
    ee, _, r = calc("GY", "900000")
    assert r.threshold == D("300000.00")                   # a third of pay
    # 900,000 - 300,000 - 15,680 = 584,320: 280,000 x 25% + 304,320 x 35%
    assert ee["paye"] == D("176512.00")
    ee, _, r = calc("GY", "150000", pay_date=date(2025, 11, 28))
    assert r.threshold == D("130000.00")                   # 2025 allowance


# -- companies in each country ------------------------------------------------------------------------

@pytest.fixture()
def registry(api):
    reg = api.app.state.companies
    yield reg
    for cf in reg.all()[1:]:
        reg.delete(cf.id)


def new_company(api, name, country):
    r = api.post("/api/companies", json={"name": name, "country": country})
    assert r.status_code == 201, r.text
    return headers_for(api, r.json()["id"])


def test_new_companies_get_their_countrys_setup(api, registry):
    main = api.get("/api/country").json()
    assert main["code"] == "JM" and main["tax_word"] == "GCT" and main["can_change"]
    h = new_company(api, "Port of Spain Traders", "TT")
    c = api.get("/api/country", headers=h).json()
    assert (c["code"], c["currency"], c["tax_word"], c["tax_id"], c["authority"]) == (
        "TT", "TTD", "VAT", "BIR file number", "BIR")
    assert [r["key"] for r in c["returns"]] == ["vat", "paye", "nis", "td4"]
    assert c["payroll"]["keys"] == ["paye", "health_surcharge", "nis"]
    accounts = {a["code"]: a for a in api.get("/api/accounts", params={"include_inactive": True}, headers=h).json()}
    assert accounts["1300"]["name"] == "VAT Recoverable (Input Tax)" and accounts["2100"]["name"] == "VAT Payable (Output Tax)"
    assert accounts["2220"]["name"] == "Health Surcharge Payable" and not accounts["2230"]["is_active"]
    codes = {t["code"]: t for t in api.get("/api/tax-codes", headers=h).json()}
    assert set(codes) == {"S", "Z", "E"} and D(codes["S"]["current_rate"]) == D("12.5")
    assert codes["S"]["name"] == "VAT standard rate"
    curr = {x["code"]: x for x in api.get("/api/currencies", headers=h).json()}
    assert curr["TTD"]["is_active"] and not curr["JMD"]["is_active"]
    assert api.get("/api/auth/me", headers=h).json()["company"]["currency"] == "TTD"
    rep = {r["key"]: r["title"] for r in api.get("/api/reports", headers=h).json()}
    assert rep["gct_summary"] == "VAT Summary" and rep["gct_detail"] == "VAT Detail"
    # Barbados and Guyana
    hb = new_company(api, "Bridgetown Imports", "BB")
    bb = {t["code"]: D(t["current_rate"]) for t in api.get("/api/tax-codes", headers=hb).json()}
    assert bb == {"S": D("17.5"), "T": D("22"), "A": D("10"), "Z": D("0"), "E": D("0")}
    hg = new_company(api, "Georgetown Supplies", "GY")
    g = api.get("/api/country", headers=hg).json()
    assert g["currency"] == "GYD" and [r["key"] for r in g["returns"]] == ["vat", "paye", "nis", "form2"]
    gy = {t["code"]: D(t["current_rate"]) for t in api.get("/api/tax-codes", headers=hg).json()}
    assert gy["S"] == D("14")
    # The country can be changed until there are transactions.
    assert api.put("/api/country", json={"code": "GY"}, headers=hb).json()["currency"] == "GYD"
    assert api.put("/api/country", json={"code": "XX"}, headers=hb).status_code == 400


def test_trinidad_payroll_vat_and_filing(api, registry):
    h = new_company(api, "San Fernando Hardware", "TT")
    get = lambda path, **p: api.get(path, params=p, headers=h)  # noqa: E731
    post = lambda path, body: api.post(path, json=body, headers=h)  # noqa: E731
    std = next(t["id"] for t in get("/api/tax-codes").json() if t["code"] == "S")
    acc = {a["code"]: a["id"] for a in get("/api/accounts").json()}
    e = post("/api/payroll/employees", {"first_name": "Kavita", "last_name": "Ramdial", "trn": "100200300",
                                        "nis_number": "123456", "pay_frequency": "monthly", "pay_type": "salary",
                                        "annual_salary": "144000"})
    assert e.status_code == 201, e.text
    settings = get("/api/payroll/settings").json()
    assert settings["country"] == "TT" and settings["pack"]["levy"] is None
    assert set(settings["labels"]) >= {"paye", "health_surcharge", "nis"} and "nht" not in settings["labels"]
    run = post("/api/payroll/runs", {"frequency": "monthly", "period_start": "2026-11-01", "period_end": "2026-11-30",
                                     "pay_date": "2026-11-27"}).json()
    line = run["lines"][0]
    assert run["keys"] == ["nis", "health_surcharge", "paye"]
    assert {k: D(v) for k, v in line["statutory"].items()} == {"nis": D("749.50"), "health_surcharge": D("41.25"),
                                                                "paye": D("993.84")}
    assert D(line["net"]) == D("10215.41")
    assert post(f"/api/payroll/runs/{run['id']}/approve", {"reviewed_by": "R. Singh"}).status_code == 200
    tb = {r["code"]: D(r["credit"]) - D(r["debit"])
          for r in get("/api/reports/trial-balance", as_of="2026-12-31").json()["rows"]}
    assert tb["2200"] == D("993.84") and tb["2210"] == D("2248.50") and tb["2220"] == D("41.25")
    assert tb["6010"] == D("-1499.00")
    # rates: the TT kinds, and a new personal allowance added in the app
    rates = get("/api/payroll/rates").json()
    assert "health_surcharge" in rates["fields"] and len(rates["in_force"]["nis_classes"]["classes"]) == 16
    assert post("/api/payroll/rates", {"kind": "nht", "effective_from": "2027-01-01", "values": {}}).status_code == 400
    assert post("/api/payroll/rates", {"kind": "paye_allowance", "effective_from": "2027-01-01",
                                       "values": {"annual": "96000"}}).status_code == 201
    pre = get("/api/payroll/preview", gross="12000", pay_date="2027-03-26").json()
    assert D(pre["threshold"]) == D("8000.00")
    # statutory payment for the month
    due = get("/api/payroll/statutory/2026-11").json()
    assert [r["key"] for r in due["rows"]] == ["paye", "health_surcharge", "nis"] and D(due["due"]) == D("3283.59")
    # VAT: a sale in November, a purchase in December (category B: November-December is one period)
    cust = post("/api/customers", {"name": "Chaguanas Builders"}).json()
    assert post("/api/invoices", {"customer_id": cust["id"], "invoice_date": "2026-11-10", "lines": [
        {"description": "Plywood", "quantity": "10", "unit_price": "2000", "tax_code_id": std}]}).status_code == 201
    v = post("/api/vendors", {"name": "Couva Timber"}).json()
    assert post("/api/bills", {"vendor_id": v["id"], "bill_date": "2026-12-05", "lines": [
        {"description": "Stock", "quantity": "1", "unit_price": "8000", "tax_code_id": std,
         "account_id": acc["5000"]}]}).status_code == 201
    vat = get("/api/tax-filing/vat/2026-12").json()
    rows = {r["label"]: r for r in vat["summary"]}
    assert vat["start"] == "2026-11-01" and vat["end"] == "2026-12-31" and vat["due_date"] == "2027-01-25"
    assert D(rows["Output tax on taxable supplies"]["tax"]) == D("2500.00")
    assert D(rows["Input tax claimed"]["tax"]) == D("1000.00") and D(rows["VAT payable"]["tax"]) == D("1500.00")
    assert vat["authority"] == "BIR" and vat["tax_word"] == "VAT"
    paye = get("/api/tax-filing/paye/2026-11").json()
    assert D(paye["amount"]) == D("1035.09") and paye["due_date"] == "2026-12-15"
    assert [c[1] for c in paye["detail_columns"]][:3] == ["Employee", "BIR file number", "NIS no."]
    nis = get("/api/tax-filing/nis/2026-11").json()
    assert D(nis["amount"]) == D("2248.50")
    assert get("/api/tax-filing/gct/2026-11").status_code == 400
    x = get("/api/tax-filing/vat/2026-12/xlsx")
    assert x.content[:2] == b"PK"
    assert get("/api/tax-filing/nis/2026-11/pdf").content[:5] == b"%PDF-"
    cal = get("/api/tax-filing/calendar", year=2026).json()
    assert {(r["kind"], r["period"]) for r in cal} == {("vat", "2026-12"), ("paye", "2026-11"), ("paye", "2026-12"),
                                                      ("nis", "2026-11"), ("nis", "2026-12")}
    assert api.put("/api/tax-filing/settings", json={"vat_category": "A"}, headers=h).status_code == 200
    cal = get("/api/tax-filing/calendar", year=2026).json()
    assert ("vat", "2026-11") in {(r["kind"], r["period"]) for r in cal}
    assert get("/api/tax-filing/settings").json() == {"vat_category": "A", "vat_categories": True}
    assert post("/api/tax-filing/vat/2026-12/filed", {"filed_on": "2027-01-20", "reference": "ET-778"}).status_code == 200
    # reports and the year's annual return
    gs = get("/api/reports/run/gct_summary", date_from="2026-11-01", date_to="2026-12-31").json()
    assert gs["title"] == "VAT Summary" and any("BIR" in n for n in gs["notes"])
    reg = get("/api/reports/run/payroll_register", date_from="2026-11-01", date_to="2026-11-30").json()
    assert [c["label"] for c in reg["columns"]][2:5] == ["NIS", "Health Sur.", "PAYE"]
    td4 = get("/api/tax-filing/td4/2026").json()
    assert td4["detail"][0]["periods"] == 1 and td4["due_date"] == "2027-03-01"   # 28 Feb 2027 is a Sunday
    pdf = get(f"/api/payroll/runs/{run['id']}/payslips.pdf")
    assert pdf.status_code == 200
    # the country is fixed now
    r = api.put("/api/country", json={"code": "BB"}, headers=h)
    assert r.status_code == 400 and "has transactions" in r.json()["detail"]


def test_due_dates_by_country():
    assert efiling.due_date("vat", "2026-12", "TT") == date(2027, 1, 25)
    assert efiling.due_date("vat", "2026-12", "BB") == date(2027, 1, 21)
    assert efiling.due_date("vat", "2027-01", "GY") == date(2027, 2, 22)     # 21 Feb 2027 is a Sunday
    assert efiling.due_date("paye", "2026-11", "GY") == date(2026, 12, 14)
    assert efiling.due_date("nis", "2026-11", "BB") == date(2026, 12, 15)
    assert efiling.due_date("form2", "2026", "GY") == date(2027, 3, 1)
    assert efiling.period_bounds("bimonthly", "2027-01") == (date(2026, 12, 1), date(2027, 1, 31))
    assert efiling.due_date("gct", "2026-11") == date(2026, 12, 31)          # Jamaica unchanged
