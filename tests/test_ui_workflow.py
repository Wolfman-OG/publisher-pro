"""Stages 2-4 through the real screens: lists, journal, PDF import, estimate,
invoice, payment, reports and backup. Runs without a display.

Set PUBLISHER_PRO_SCREENSHOT_DIR to save a picture of each screen.
"""

from __future__ import annotations

import os
import shutil

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtWidgets import QApplication, QDialogButtonBox, QMessageBox  # noqa: E402

from client.api_client import ApiClient  # noqa: E402
from tests.samples.make_quotes import code_first_quote  # noqa: E402
from tests.test_ui import free_port, live_server, qapp, shot  # noqa: E402,F401


@pytest.fixture()
def ui_api(live_server, tmp_path, settings):  # noqa: F811
    settings.backup_dir = tmp_path / "backups"
    api = ApiClient(live_server)
    api.setup({"name": "Montego Bay Supplies Ltd", "trn": "987654321"},
              {"username": "admin", "full_name": "O'niel Cole", "password": "Dominique8488"})
    api.login("admin", "Dominique8488")
    yield api
    api.close()


@pytest.fixture(autouse=True)
def quiet_messages(monkeypatch):
    """Answer Yes to questions and record message boxes instead of blocking."""
    shown = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)
    for name in ("information", "warning", "critical"):
        monkeypatch.setattr(QMessageBox, name, lambda *a, _n=name, **k: shown.append((_n, a[2])))
    return shown


def test_full_workflow_through_screens(qapp, ui_api, tmp_path, quiet_messages):  # noqa: F811
    from client.ui.customers import CustomerDialog
    from client.ui.estimate_form import EstimateDialog
    from client.ui.invoice_form import InvoiceDialog
    from client.ui.items import ItemDialog
    from client.ui.journal import JournalEntryDialog
    from client.ui.main_window import MainWindow
    from client.ui.match_review import MatchReviewDialog
    from client.ui.payment_form import ReceivePaymentDialog
    from client.ui.pdf_import import read_pdf

    win = MainWindow(ui_api)
    win.show()
    menus = [a.text().replace("&", "") for a in win.menuBar().actions()]
    assert menus == ["File", "Lists", "Sales", "Purchases", "Banking", "Inventory", "Payroll", "Accounting", "Reports",
                     "Company", "Help"]
    shot(win, "10_home")

    # Every screen opens.
    for key in ("customers", "items", "accounts", "tax_codes", "estimates", "invoices", "payments",
                "open_invoices", "journal", "trial_balance", "backup"):
        panel = win.show_panel(key)
        qapp.processEvents()
        assert win.tabs.currentWidget() is panel
    accounts = win.show_panel("accounts")
    assert accounts.table.rowCount() >= 40
    shot(win, "11_chart_of_accounts")
    shot(win.show_panel("tax_codes"), "12_gct_codes")

    # --- Lists: a customer and an item through their forms ---
    dlg = CustomerDialog(ui_api)
    dlg.name.setText("Blue Mountain Hardware Ltd")
    dlg.trn.setText("123456789")
    dlg.terms.setValue(30)
    shot(dlg, "13_customer_form")
    dlg.save()
    assert dlg.saved["trn"] == "123-456-789"
    for code, name, price in (("CEM-42", "Cement 42.5kg bag", 1850), ("RB-12", "Rebar 12mm x 6m", 1420),
                              ("BLK-6", "Concrete block 6 inch", 185)):
        item = ItemDialog(ui_api)
        item.code.setText(code)
        item.name.setText(name)
        item.price.setValue(price)
        item.save()
        assert item.saved and item.saved["code"] == code
    win.show_panel("items").refresh()

    # --- Journal: Save stays disabled until balanced ---
    je = JournalEntryDialog(ui_api)
    save = je.buttons.button(QDialogButtonBox.Save)
    je.memo.setText("Owner's opening capital")
    je.set_line(0, "1010", debit="500000")
    assert not save.isEnabled()
    je.set_line(1, "3000", credit="499999")
    assert not save.isEnabled() and "Out of balance by 1.00" in je.totals.text()
    je.set_line(1, "3000", credit="500000")
    assert save.isEnabled() and "Balanced" in je.totals.text()
    shot(je, "14_journal_entry")
    save.click()
    assert je.saved["number"] == "JE-00001"

    # --- Stage 3: import the quote PDF, review, save as estimate ---
    pdf = tmp_path / "quote.pdf"
    pdf.write_bytes(code_first_quote())
    data = read_pdf(ui_api, pdf)
    review = MatchReviewDialog(ui_api, data)
    assert review.customer.currentText() == "Blue Mountain Hardware Ltd"
    assert "agree with the PDF subtotal" in review.totals.text()
    shot(review, "15_pdf_review")
    # SAND-T has no item: create it from the line, as a user would.
    review.table.setCurrentCell(3, 0)
    from client.ui import items as items_module

    original_exec = items_module.ItemDialog.exec
    items_module.ItemDialog.exec = lambda self: (self.save(), 1)[1]
    try:
        review.new_item()
    finally:
        items_module.ItemDialog.exec = original_exec
    assert review.table.cellWidget(3, 5).currentText().startswith("SAND-T")
    review.save()
    estimate = review.saved
    assert estimate["number"] == "EST-00001" and estimate["total"] == "278300.00"
    assert ui_api.get("/api/journal", source_type="invoice") == []  # estimates never post

    # --- Stage 4: estimate -> invoice -> payment ---
    est_dlg = EstimateDialog(ui_api, ui_api.get(f"/api/estimates/{estimate['id']}"))
    shot(est_dlg, "16_estimate")
    from client.ui import sales2

    original = sales2.PartInvoiceDialog.exec
    sales2.PartInvoiceDialog.exec = lambda self: (self.create(), 1)[1]  # "Create" with everything left
    try:
        est_dlg.make_invoice()
    finally:
        sales2.PartInvoiceDialog.exec = original
    invoice = est_dlg.invoice
    assert invoice["number"] == "INV-00001" and invoice["balance"] == "278300.00"

    inv_dlg = InvoiceDialog(ui_api, ui_api.get(f"/api/invoices/{invoice['id']}"))
    assert "OPEN" in inv_dlg.status.text()
    shot(inv_dlg, "17_invoice")

    # Clicking an invoice shows it as a PDF inside the app.
    from PySide6.QtPrintSupport import QPrinter

    from client.ui.pdf_viewer import InvoiceViewer

    viewer = InvoiceViewer(ui_api, ui_api.get(f"/api/invoices/{invoice['id']}"))
    viewer.resize(900, 1000)
    viewer.show()
    qapp.processEvents()
    assert viewer.windowTitle() == "Invoice INV-00001 — Blue Mountain Hardware Ltd"
    assert len(viewer.page_labels) == 1 and not viewer.page_labels[0].pixmap().isNull()
    assert "OPEN" in viewer.info.text() and viewer.pay_button.text() == "Receive payment…"
    width_fit = viewer.page_labels[0].pixmap().width()
    viewer.step_zoom(1)
    assert viewer.page_labels[0].pixmap().width() != width_fit and not viewer.fit_width
    viewer.set_fit_width()
    shot(viewer, "17b_invoice_viewer")
    printer = QPrinter(QPrinter.HighResolution)
    printer.setOutputFormat(QPrinter.PdfFormat)
    printer.setOutputFileName(str(tmp_path / "printed.pdf"))
    viewer.print_to(printer)
    assert (tmp_path / "printed.pdf").read_bytes().startswith(b"%PDF")
    viewer.close()

    pay = ReceivePaymentDialog(ui_api, customer_id=invoice["customer_id"], invoice_id=invoice["id"])
    assert pay.amount.value() == 278300.00  # pre-filled with the balance
    assert "Applying 278,300.00" in pay.status.text()
    pay.method.setCurrentIndex(pay.method.findData("cheque"))
    pay.reference.setText("CHQ 004512")
    shot(pay, "18_receive_payment")
    pay.save()
    assert pay.saved["number"] == "PMT-00001"
    assert ui_api.get(f"/api/invoices/{invoice['id']}")["status"] == "paid"

    # Open invoices is empty; trial balance is in balance.
    open_panel = win.show_panel("open_invoices")
    open_panel.refresh()
    assert open_panel.table.rowCount() == 0
    tb = win.show_panel("trial_balance")
    tb.refresh()
    assert "In balance" in tb.status.text()
    shot(win, "19_trial_balance")

    # A new invoice typed by hand.
    new_inv = InvoiceDialog(ui_api)
    new_inv.customer.setCurrentIndex(new_inv.customer.findText("Blue Mountain Hardware Ltd"))
    new_inv.lines.table.cellWidget(0, 0).setCurrentIndex(new_inv.lines.table.cellWidget(0, 0).findText("CEM-42"))
    new_inv.lines.table.item(0, 2).setText("10")
    assert "Total <b>21,275.00</b>" in new_inv.lines.totals.text()
    new_inv.save()
    assert new_inv.saved["total"] == "21275.00"

    # Backups (needs pg_dump).
    if shutil.which("pg_dump"):
        backup = win.show_panel("backup")
        backup.on_new()
        assert backup.table.rowCount() == 1
        shot(win, "20_backup")

    assert not [m for m in quiet_messages if m[0] in ("warning", "critical")], quiet_messages
    win.close()
