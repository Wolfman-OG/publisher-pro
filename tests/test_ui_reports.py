"""Stage 10 through the real screens, on a realistic demo company: Report
Centre, reports with drill-down, PDF, form settings with a logo, search,
attachments, custom fields and list import. Saves app screenshots when
PUBLISHER_PRO_SCREENSHOT_DIR is set."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtWidgets import QDialog, QMessageBox  # noqa: E402

from tests.test_ui import SHOTS, free_port, live_server, qapp, shot  # noqa: E402,F401
from tests.test_ui_workflow import quiet_messages, ui_api  # noqa: E402,F401


def pdf_shot(data: bytes, name: str, scale: float = 1.4) -> None:
    if SHOTS:
        import pypdfium2 as pdfium

        Path(SHOTS).mkdir(parents=True, exist_ok=True)
        pdfium.PdfDocument(data)[0].render(scale=scale).to_pil().save(str(Path(SHOTS) / f"{name}.png"))


def test_reports_and_tools_screens(qapp, ui_api, monkeypatch, tmp_path):  # noqa: F811
    from client.ui.attachments import AttachmentsDialog
    from client.ui.customers import CustomerDialog
    from client.ui.form_settings import FormSettingsDialog
    from client.ui.list_import import ImportDialog
    from client.ui.main_window import MainWindow
    from client.ui.reports import ReportView
    from client.ui.search import SearchDialog
    from tests.samples import demo_company

    api = ui_api
    demo = demo_company.fill(api)
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)

    win = MainWindow(api)
    win.resize(1280, 820)
    win.show()
    qapp.processEvents()
    reports_menu = next(a.menu() for a in win.menuBar().actions() if a.text() == "&Reports")
    labels = [a.text().replace("&", "") for a in reports_menu.actions() if a.text()]
    assert labels[:3] == ["Report Centre", "Profit and Loss", "Balance Sheet"] and "GCT Summary" in labels

    centre = win.show_panel("report_centre")
    assert centre.tree.topLevelItemCount() == 9
    qapp.processEvents()
    shot(win, "100_report_centre")

    # Profit and loss for last month against the month before.
    win.open_report("profit_and_loss")
    pl: ReportView = win.tabs.currentWidget()
    pl.period.setCurrentText("Last month")    # a full month of demo figures, whatever today is
    pl.compare.setCurrentIndex(pl.compare.findData("previous_period"))
    pl.run()
    names = [r["cells"].get("name") for r in pl.report["rows"]]
    assert "Gross profit" in names and ("Net profit" in names or "Net loss" in names)
    assert pl.table.columnCount() == 4
    qapp.processEvents()
    shot(win, "101_profit_and_loss")

    # Drill into Sales: the general ledger for that account opens in its own tab.
    sales_row = names.index("4000  Sales")
    pl.table.setCurrentCell(sales_row, 0)
    pl.drill()
    gl: ReportView = win.tabs.currentWidget()
    assert gl.definition["key"] == "general_ledger" and win.tabs.tabText(win.tabs.currentIndex()).startswith("Ledger: 4000")
    assert gl.table.rowCount() > 3
    qapp.processEvents()
    shot(win, "102_general_ledger_drilldown")

    win.open_report("balance_sheet")
    bs = win.tabs.currentWidget()
    cells = {r["cells"].get("name"): r["cells"].get("amount") for r in bs.report["rows"]}
    assert cells["Total assets"] == cells["Total liabilities and equity"]
    qapp.processEvents()
    shot(win, "103_balance_sheet")

    win.open_report("gct_summary")
    gct = win.tabs.currentWidget()
    gct.period.setCurrentText("This quarter")
    gct.run()
    qapp.processEvents()
    shot(win, "104_gct_summary")

    win.open_report("sales_by_item")
    sbi = win.tabs.currentWidget()
    sbi.period.setCurrentText("Last month")    # "This quarter" is nearly empty in early January
    sbi.run()
    assert any(r["cells"].get("code") == "CEM-42" for r in sbi.report["rows"])
    qapp.processEvents()
    shot(win, "105_sales_by_item")

    # Print: the PDF opens in the viewer.
    from client.ui import pdf_viewer
    shown = []
    monkeypatch.setattr(pdf_viewer.PdfViewerDialog, "exec", lambda self: shown.append(self.windowTitle()) or 0)
    pl_pdf = api.get_bytes("/api/reports/export/profit_and_loss.pdf", **pl.params())
    pdf_shot(pl_pdf, "106_profit_and_loss_pdf")
    win.tabs.setCurrentWidget(pl)
    pl.print_pdf()
    assert shown and shown[-1].startswith("Profit and Loss")
    # Excel export writes a real workbook.
    xlsx = tmp_path / "pl.xlsx"
    monkeypatch.setattr("client.ui.reports.QFileDialog.getSaveFileName", lambda *a, **k: (str(xlsx), ""))
    pl.save("xlsx")
    from openpyxl import load_workbook
    assert load_workbook(xlsx).active["A2"].value == "Profit and Loss"

    # Form settings with the demo logo.
    logo = tmp_path / "logo.png"
    logo.write_bytes(demo_company.logo_png())
    fs = FormSettingsDialog(api)
    fs.choose_logo(str(logo))
    fs.payment.setPlainText("NCB Montego Bay, account 404-123-456 (JMD)\nCheques payable to Montego Bay Supplies Ltd")
    fs.invoice_footer.setText("Thank you for your business!")
    fs.show()
    qapp.processEvents()
    shot(fs, "107_form_settings")
    fs.save()
    inv = demo["invoices"][-1]
    pdf_shot(api.get_bytes(f"/api/invoices/{inv['id']}/pdf"), "108_invoice_with_logo")

    # Search.
    sd = SearchDialog(api, "negril")
    assert [r["label"] for r in sd.results][0] == "Customer"
    sd2 = SearchDialog(api, "CC-4101")
    assert any(r["type"] == "bill" for r in sd2.results)
    sd.resize(900, 420)
    shot(sd, "109_search")

    # Attachments on a bill.
    bill = next(b for b in api.get("/api/bills") if b["vendor_ref"] == "CC-4101")
    receipt = tmp_path / "CC-4101 scanned.pdf"
    receipt.write_bytes(pl_pdf)
    ad = AttachmentsDialog(api, "bill", bill["id"], f"Bill {bill['number']}")
    ad.add(str(receipt), "Supplier's invoice, scanned")
    assert ad.table.rowCount() == 1 and ad.table.item(0, 0).text() == "CC-4101 scanned.pdf"
    shot(ad, "110_attachments")

    # Customer form shows the custom field.
    cust = demo["customers"]["Rose Hall Villas"]
    cd = CustomerDialog(api, api.get(f"/api/customers/{cust['id']}"))
    combo = cd.custom.widgets[str(demo["parish"]["id"])]
    assert combo.currentText() == "St. James"
    cd.show()
    qapp.processEvents()
    shot(cd, "111_customer_custom_fields")

    # Import a customer list.
    csv_file = tmp_path / "customers from old system.csv"
    csv_file.write_text("Customer Name,Contact,Phone,E-mail,Terms,Parish\n"
                        "Falmouth Hardware,June Ellis,876-954-1111,june@falhw.jm,Net 30,St. James\n"
                        "Negril Builders Ltd,Paul Grant,876-957-2000,,30,Westmoreland\n"
                        "Port Antonio Marina,Leroy Hall,876-993-2222,,15,Portland\n")
    imp = ImportDialog(api)
    imp.choose(str(csv_file))
    statuses = [imp.table.item(r, 1).text() for r in range(imp.table.rowCount())]
    assert statuses[1] == "Already in the app" and statuses[2].startswith("Problem")   # Portland isn't a choice
    assert not imp.go.isEnabled()
    imp.resize(980, 560)
    shot(imp, "112_import_preview")

    win.close()
