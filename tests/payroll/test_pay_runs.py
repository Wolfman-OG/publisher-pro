"""Stage 11: employees, timesheets, pay runs, approval and posting, paying
employees, statutory payments, payslips, reports and permissions."""

from decimal import Decimal as D

import pytest

from tests.conftest import login


def tb(api, as_of="2027-12-31"):
    data = api.get("/api/reports/trial-balance", params={"as_of": as_of}).json()
    assert data["total_debit"] == data["total_credit"], "ledger out of balance"
    return {r["code"]: D(r["debit"]) - D(r["credit"]) for r in data["rows"]}


def acct(api, code):
    return next(a["id"] for a in api.get("/api/accounts").json() if a["code"] == code)


@pytest.fixture()
def staff(api):
    office = api.post("/api/payroll/employees", json={
        "first_name": "Marcia", "last_name": "Reid", "trn": "123456789", "nis_number": "A123456",
        "job_title": "Accounts clerk", "pay_frequency": "monthly", "pay_type": "salary", "annual_salary": "1800000",
        "pension_percent": "5", "employer_pension_percent": "5",
        "recurring": [{"name": "Travel allowance", "kind": "earning", "amount": "10000", "taxable": True},
                      {"name": "Lunch subsidy", "kind": "earning", "amount": "5000", "taxable": False},
                      {"name": "Staff loan", "kind": "deduction", "amount": "8000"}]})
    assert office.status_code == 201, office.text
    yard = api.post("/api/payroll/employees", json={
        "first_name": "Devon", "last_name": "Clarke", "pay_frequency": "monthly", "pay_type": "hourly",
        "hourly_rate": "600", "standard_hours": "40"}).json()
    weekly = api.post("/api/payroll/employees", json={
        "first_name": "Weekly", "last_name": "Worker", "pay_frequency": "weekly", "pay_type": "hourly",
        "hourly_rate": "500"}).json()
    return {"office": office.json(), "yard": yard, "weekly": weekly}


def test_employees(api, staff):
    e = staff["office"]
    assert e["number"] == "EMP-00001" and e["trn"] == "123-456-789" and e["name"] == "Marcia Reid"
    bad = api.post("/api/payroll/employees", json={"first_name": "A", "last_name": "B", "pay_type": "salary"})
    assert bad.status_code == 400 and "yearly salary" in bad.json()["detail"]
    bad = api.post("/api/payroll/employees", json={"first_name": "A", "last_name": "B", "annual_salary": "1",
                                                   "recurring": [{"name": "", "kind": "earning", "amount": "1"}]})
    assert bad.status_code == 400
    assert len(api.get("/api/payroll/employees").json()) == 3


def test_pay_run_approve_post_and_pay(api, staff):
    # Devon worked 150 hours plus 6 overtime in December (from timesheets).
    for day, h, ot in ((1, 80, 0), (15, 70, 6)):
        api.post("/api/payroll/timesheets", json={"employee_id": staff["yard"]["id"], "work_date": f"2026-12-{day:02d}",
                                                  "hours": "8", "overtime_hours": "0"})
    sheets = api.get("/api/payroll/timesheets", params={"date_from": "2026-12-01", "date_to": "2026-12-31"}).json()
    assert len(sheets) == 2
    run = api.post("/api/payroll/runs", json={"frequency": "monthly", "period_start": "2026-12-01",
                                              "period_end": "2026-12-31", "pay_date": "2026-12-28"})
    assert run.status_code == 201, run.text
    run = run.json()
    assert run["number"] == "PR-00001" and run["employees"] == 2      # the weekly worker isn't in a monthly run
    lines = {l["employee_name"]: l for l in run["lines"]}
    m = lines["Marcia Reid"]
    # 1,800,000 / 12 = 150,000 basic + 10,000 taxable allowance = 160,000 taxable; 5,000 lunch not taxed.
    assert D(m["gross"]) == D("160000.00") and D(m["non_taxable"]) == D("5000.00")
    # NIS 4,800; pension 8,000; statutory 147,200; Ed tax 3,312; NHT 3,200; PAYE 0 (below 158,530).
    assert (D(m["nis"]), D(m["education_tax"]), D(m["nht"]), D(m["paye"])) == (
        D("4800.00"), D("3312.00"), D("3200.00"), D("0.00"))
    # Net = 165,000 - 4,800 - 3,312 - 3,200 - 8,000 pension - 8,000 loan = 137,688.
    assert D(m["net"]) == D("137688.00")
    d = lines["Devon Clarke"]
    assert D(d["hours"]) == D("16.00")           # from the two timesheet days
    # Add a Christmas bonus for Devon and correct his hours.
    upd = api.put(f"/api/payroll/runs/{run['id']}/lines/{d['id']}", json={
        "hours": "160", "overtime_hours": "6", "extras": [{"name": "Christmas bonus", "kind": "earning",
                                                           "amount": "20000", "taxable": True}]}).json()
    d = next(l for l in upd["lines"] if l["employee_name"] == "Devon Clarke")
    # 160 x 600 = 96,000; overtime 6 x 600 x 1.5 = 5,400; bonus 20,000 -> 121,400.
    assert D(d["gross"]) == D("121400.00")
    assert tb(api) == {}                            # nothing posted yet

    refused = api.post(f"/api/payroll/runs/{run['id']}/approve", json={"reviewed_by": " "})
    assert refused.status_code in (400, 422)
    ok = api.post(f"/api/payroll/runs/{run['id']}/approve", json={"reviewed_by": "J. Brown, CPA"})
    assert ok.status_code == 200, ok.text
    run = ok.json()
    assert run["status"] == "posted" and run["reviewed_by_accountant"] == "J. Brown, CPA"
    books = tb(api)
    lines = {l["employee_name"]: l for l in run["lines"]}
    total_earn = sum(D(l["gross"]) + D(l["non_taxable"]) for l in run["lines"])
    assert books["6000"] == total_earn
    assert books["2250"] == -sum(D(l["net"]) for l in run["lines"])
    nis_total = sum(D(l["nis"]) for l in run["lines"]) * 2
    assert books["2210"] == -nis_total
    assert books["2260"] == D("-16000.00")          # 8,000 employee + 8,000 employer pension
    assert books["2270"] == D("-8000.00")           # staff loan
    assert books["6020"] == D("8000.00")
    # Changes are refused once posted; the hours are marked paid.
    assert api.post(f"/api/payroll/runs/{run['id']}/recalculate").status_code == 400
    assert all(s["pay_run"] == "PR-00001"
               for s in api.get("/api/payroll/timesheets", params={"date_from": "2026-12-01",
                                                                    "date_to": "2026-12-31"}).json())
    # A second run for the same period is refused.
    again = api.post("/api/payroll/runs", json={"frequency": "monthly", "period_start": "2026-12-15",
                                                "period_end": "2027-01-14", "pay_date": "2027-01-14"})
    assert again.status_code == 400 and "already covers" in again.json()["detail"]

    # Pay everyone's net pay from the bank.
    paid = api.post(f"/api/payroll/runs/{run['id']}/pay", json={"account_id": acct(api, "1010"),
                                                                "payment_date": "2026-12-28"}).json()
    assert paid["status"] == "paid"
    books = tb(api)
    assert "2250" not in books and books["1010"] == -D(run["total_net"])

    # Payslips.
    pdf = api.get(f"/api/payroll/runs/{run['id']}/payslips.pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    one = api.get(f"/api/payroll/runs/{run['id']}/payslips.pdf", params={"employee_id": staff["office"]["id"]})
    assert len(one.content) < len(pdf.content)

    # S01 figures for December match the payables, then paying them clears the statutory accounts.
    s01 = api.get("/api/payroll/statutory/2026-12").json()
    rows = {r["key"]: r for r in s01["rows"]}
    assert D(rows["nis"]["total"]) == nis_total and D(rows["heart"]["employee"]) == 0
    assert -books.get("2200", D(0)) == D(rows["paye"]["total"])
    assert -books["2230"] == D(rows["education_tax"]["total"])
    sp = api.post("/api/payroll/statutory-payments", json={"period": "2026-12", "payment_date": "2027-01-12",
                                                           "account_id": acct(api, "1010"), "reference": "TAJ 4455"})
    assert sp.status_code == 201, sp.text
    books = tb(api)
    for code in ("2200", "2210", "2220", "2230", "2240"):
        assert code not in books, code
    assert D(api.get("/api/payroll/statutory/2026-12").json()["due"]) == 0

    # Reports.
    reg = api.get("/api/reports/run/payroll_register", params={"date_from": "2026-12-01", "date_to": "2026-12-31"}).json()
    assert reg["rows"][-1]["cells"]["net"] == run["total_net"]
    s = api.get("/api/reports/run/s01_figures", params={"as_of": "2026-12-15"}).json()
    assert s["rows"][-1]["cells"]["due"] == "0.00"
    p24 = api.get("/api/reports/run/employee_year_totals", params={"as_of": "2026-06-01"}).json()
    assert p24["rows"][-1]["cells"]["gross"] == str(sum(D(l["gross"]) for l in run["lines"]))

    # Voiding a paid run reverses both entries and frees the hours.
    api.post(f"/api/payroll/runs/{run['id']}/void", json={"reason": "test"})
    books = tb(api)
    assert "6000" not in books and books["1010"] == -D(sp.json()["total"])
    assert all(s["pay_run"] is None for s in api.get("/api/payroll/timesheets", params={
        "date_from": "2026-12-01", "date_to": "2026-12-31"}).json())


def test_draft_editing_and_minimum_wage(api, staff):
    low = api.post("/api/payroll/employees", json={"first_name": "Low", "last_name": "Pay", "pay_frequency": "weekly",
                                                   "pay_type": "hourly", "hourly_rate": "300"}).json()
    run = api.post("/api/payroll/runs", json={"frequency": "weekly", "period_start": "2026-12-21",
                                              "period_end": "2026-12-27", "pay_date": "2026-12-28"}).json()
    lines = {l["employee_name"]: l for l in run["lines"]}
    assert D(lines["Weekly Worker"]["hours"]) == D("40.00")       # no timesheets: the standard week
    assert any("minimum wage" in w for w in lines["Low Pay"]["warnings"])
    run = api.delete(f"/api/payroll/runs/{run['id']}/lines/{lines['Low Pay']['id']}").json()
    assert run["employees"] == 1
    run = api.post(f"/api/payroll/runs/{run['id']}/employees/{low['id']}").json()
    assert run["employees"] == 2
    wrong = api.post(f"/api/payroll/runs/{run['id']}/employees/{staff['office']['id']}")
    assert wrong.status_code == 400 and "paid monthly" in wrong.json()["detail"]
    neg = api.put(f"/api/payroll/runs/{run['id']}/lines/{run['lines'][0]['id']}", json={
        "extras": [{"name": "Damage", "kind": "deduction", "amount": "999999"}]}).json()
    assert any("below zero" in w for l in neg["lines"] for w in l["warnings"])
    assert api.post(f"/api/payroll/runs/{run['id']}/approve", json={"reviewed_by": "CPA"}).status_code == 400
    gone = api.post(f"/api/payroll/runs/{run['id']}/void", json={"reason": "redo"}).json()
    assert gone["status"] == "deleted"


def test_settings_rates_and_permissions(api, staff):
    s = api.get("/api/payroll/settings").json()
    assert s["company_pays_heart"] is True and s["accounts"]["wages"] == acct(api, "6000")
    bad = api.put("/api/payroll/settings", json={**s, "accounts": {**s["accounts"], "wages": acct(api, "2200")}})
    assert bad.status_code == 400
    api.put("/api/payroll/settings", json={**s, "company_pays_heart": False})
    preview = api.get("/api/payroll/preview", params={"gross": "120000", "pay_date": "2026-12-31"}).json()
    assert next(l for l in preview["employer"] if l["key"] == "heart")["amount"] == "0.00"
    rates = api.get("/api/payroll/rates", params={"on": "2026-12-31"}).json()
    assert rates["in_force"]["paye_threshold"]["annual"] == "1902360"
    api.post("/api/payroll/rates", json={"kind": "paye_threshold", "effective_from": "2027-01-01",
                                         "values": {"annual": "2400000"}, "source": "Budget"})
    rates = api.get("/api/payroll/rates", params={"on": "2027-02-01"}).json()
    assert rates["in_force"]["paye_threshold"]["annual"] == "2400000"
    assert rates["in_force"]["paye_threshold"]["origin"] == "added in the app"
    assert api.post("/api/payroll/rates", json={"kind": "nis", "effective_from": "2027-01-01",
                                                "values": {"employee": "300"}}).status_code == 400
    for name, role in (("sam", "sales"), ("vic", "viewer")):
        api.post("/api/users", json={"username": name, "full_name": name, "role": role, "password": "Temp1234x"})
        h = {"Authorization": f"Bearer {login(api, name, 'Temp1234x').json()['token']}"}
        assert api.get("/api/payroll/employees", headers=h).status_code == 403
        assert api.get("/api/reports/run/payroll_register", headers=h).status_code == 403
        keys = [r["key"] for r in api.get("/api/reports", headers=h).json()]
        assert "payroll_register" not in keys


def test_payslips_show_the_period_hours_and_no_yearly_pay(api, staff):
    import io

    import pdfplumber

    run = api.post("/api/payroll/runs", json={"frequency": "monthly", "period_start": "2026-09-01",
                                              "period_end": "2026-09-30", "pay_date": "2026-09-25"}).json()
    line = run["lines"][0]
    assert float(line["worked_hours"]) > 0 and line["standard_hours_shown"]   # salaried, no timesheets
    pdf = api.get(f"/api/payroll/runs/{run['id']}/payslips.pdf").content
    with pdfplumber.open(io.BytesIO(pdf)) as doc:
        text = "\n".join(page.extract_text() or "" for page in doc.pages)
    assert "Hours this pay period" in text and "Standard hours" in text and "Year to date" not in text
