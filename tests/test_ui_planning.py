"""Stage 14a screens: a job's estimate, a job on bill lines and timesheets, the
budget grid, and the planning reports. Saves screenshots for the user guide
(PUBLISHER_PRO_HELP_SHOTS) and the stage delivery (PUBLISHER_PRO_SCREENSHOT_DIR)."""

from __future__ import annotations

import os
from datetime import date, timedelta

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")

from tests.test_ui import free_port, live_server, qapp  # noqa: E402,F401
from tests.test_ui_migration import snap  # noqa: E402
from tests.test_ui_workflow import quiet_messages, ui_api  # noqa: E402,F401


def test_planning_screens(qapp, ui_api, monkeypatch):  # noqa: F811
    from client.ui import payroll, purchasing
    from client.ui.main_window import MainWindow
    from client.ui.planning import BudgetDialog, NewBudgetDialog
    from client.ui.sales2 import JobDialog
    from tests.samples import demo_company

    api = ui_api
    demo = demo_company.fill(api)
    pay = demo_company.fill_payroll(api)
    today = date.today()
    cust = demo["customers"]["Rose Hall Villas"]
    # A job with an estimate, made through its screen.
    dlg = JobDialog(api)
    dlg.customer.setCurrentIndex(dlg.customer.findData(cust["id"]))
    dlg.name.setText("Villa 7 renovation")
    dlg.description.setPlainText("Tiling, painting and fixtures for villa 7")
    dlg.est_income.setValue(1_200_000)
    dlg.est_cost.setValue(780_000)
    snap(qapp, dlg, "job_estimate")
    dlg.save()
    job = next(j for j in api.get("/api/jobs") if j["name"] == "Villa 7 renovation")
    assert job["estimated_income"] == "1200000.00"
    # Income for the job.
    for n, (qty, days) in enumerate(((60, 40), (45, 20))):
        api.post("/api/invoices", {"customer_id": cust["id"], "job_id": job["id"],
                                   "invoice_date": (today - timedelta(days=days)).isoformat(),
                                   "lines": [{"item_id": demo["items"]["TIL-12"]["id"], "description": "Floor tile 12x12 (box)",
                                              "quantity": str(qty), "unit_price": "4200"},
                                             {"item_id": demo["items"]["LAB"]["id"], "description": "Labour per day",
                                              "quantity": "6", "unit_price": "9000"}]})
    # A bill with a line for the job, entered through its screen.
    bill = purchasing.BillDialog(api)
    bill.vendor.setCurrentIndex(bill.vendor.findData(demo["vendors"]["Island Paints Ltd"]["id"]))
    acc = next(a["id"] for a in api.get("/api/accounts") if a["code"] == "6500")
    bill.lines.table.setRowCount(0)
    bill.lines.add_line(None, acc, "Exterior paint for villa 7", "12", "9800", None, job["id"])
    bill.lines.add_line(None, acc, "Shop paint (not for a job)", "2", "9800")
    bill.vendor_ref.setText("IP-510")
    snap(qapp, bill, "job_on_bill", (1180, 560))
    assert [l["job_id"] for l in bill.lines.lines()][-2:] == [job["id"], None]
    api.post("/api/bills", {"vendor_id": demo["vendors"]["Island Paints Ltd"]["id"], "vendor_ref": "IP-510",
                            "bill_date": (today - timedelta(days=15)).isoformat(),
                            "lines": [l for l in bill.lines.lines() if l["description"]]})
    # Hours on the job.
    emp = pay["employees"]["Kevin Brown"]
    for d in range(5):
        api.post("/api/payroll/timesheets", {"employee_id": emp["id"], "job_id": job["id"], "hours": "8",
                                              "work_date": (today - timedelta(days=10 + d)).isoformat()})
    monkeypatch.setattr("PySide6.QtWidgets.QDialog.exec", lambda self: 0)

    # A budget for this year from last year's figures plus 10%, then adjusted in its grid.
    nb = NewBudgetDialog(api)
    nb.fy.setValue(today.year)
    nb.start.setCurrentIndex(nb.start.findData("last_year"))
    nb.increase.setValue(10)
    snap(qapp, nb, "budget_new")
    nb.save()
    budget = nb.created
    grid = BudgetDialog(api, budget)
    sales_row = next(r for r, aid in enumerate(grid.rows) if aid and grid.table.item(r, 0).text().startswith("4000"))
    grid.table.setCurrentCell(sales_row, 1)
    grid.spread(10_800_000)
    for code, yearly in (("5000", 6_000_000), ("6000", 2_760_000), ("6010", 480_000), ("6100", 1_440_000),
                         ("6110", 456_000), ("6130", 120_000), ("6500", 600_000), ("6200", 120_000)):
        r = next((r for r, aid in enumerate(grid.rows) if aid and grid.table.item(r, 0).text().startswith(code)), None)
        if r is not None:
            grid.table.setCurrentCell(r, 1)
            grid.spread(yearly)
    snap(qapp, grid, "budget_grid", (1300, 720))
    grid.save()

    win = MainWindow(api)
    win.resize(1240, 720)
    win.show()
    win.show_panel("budgets")
    qapp.processEvents()
    snap(qapp, win, "budgets_list")
    win.open_report("job_profitability")
    qapp.processEvents()
    view = win.tabs.currentWidget()
    assert any(view.table.item(r, 0) and view.table.item(r, 0).text().strip() == "Villa 7 renovation"
               for r in range(view.table.rowCount()))
    snap(qapp, win, "report_job_profitability")
    win.open_report("job_detail", {"job_id": job["id"]})
    qapp.processEvents()
    assert win.tabs.tabText(win.tabs.currentIndex()) == "Job: Villa 7 renovation"
    snap(qapp, win, "report_job_detail")
    win.open_report("budget_vs_actual", {"budget_id": budget["id"],
                                         "date_from": demo["months"][0].isoformat(), "date_to": today.isoformat()})
    qapp.processEvents()
    snap(qapp, win, "report_budget_vs_actual")
    win.open_report("cash_flow_forecast")
    qapp.processEvents()
    view = win.tabs.currentWidget()
    assert view.table.columnCount() == 15
    snap(qapp, win, "report_cash_flow_forecast")
    ts = win.show_panel("timesheets")
    ts.date_from.setDate(ts.date_from.date().addDays(-20))
    ts.employee.setCurrentIndex(ts.employee.findData(emp["id"]))
    qapp.processEvents()
    snap(qapp, win, "timesheets_with_jobs")
    win.close()
