"""Stage 7 through the real screens: sales order invoiced in parts, sales receipt,
credit note, overpayment credit and refund, statement, price level, recurring."""

from __future__ import annotations

import os
from decimal import Decimal

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtWidgets import QDialog, QMessageBox  # noqa: E402

from tests.test_ui import free_port, live_server, qapp, shot  # noqa: E402,F401
from tests.test_ui_workflow import quiet_messages, ui_api  # noqa: E402,F401


def test_sales_completion_screens(qapp, ui_api, monkeypatch):  # noqa: F811
    from client.ui import pdf_viewer
    from client.ui.customers import CustomerDialog
    from client.ui.main_window import MainWindow
    from client.ui.payment_form import ReceivePaymentDialog
    from client.ui.sales2 import (CreditNoteDialog, CustomerCreditsDialog, JobDialog, PartInvoiceDialog,
                                  PriceLevelDialog, RecurringDialog, SalesOrderDialog, SalesReceiptDialog,
                                  StatementDialog)

    shown_pdfs = []
    monkeypatch.setattr(pdf_viewer.PdfViewerDialog, "exec",
                        lambda self: shown_pdfs.append(self.windowTitle()) or 0)
    api = ui_api
    item = api.post("/api/items", {"code": "BLK", "name": "6in block", "price": "250"})
    api.post("/api/items", {"code": "LAB", "name": "Labour per day", "price": "8000", "kind": "service"})

    # Price level, then a customer on it.
    pl = PriceLevelDialog(api)
    pl.name.setText("Contractor")
    pl.percent.setValue(-10)
    shot(pl, "70_price_level")
    pl.save()
    assert pl.result() == QDialog.Accepted
    cd = CustomerDialog(api)
    cd.name.setText("Negril Builders")
    cd.price_level.setCurrentIndex(cd.price_level.findText("Contractor"))
    cd.save()
    cust = cd.saved
    assert cust["price_level_id"] is not None

    jd = JobDialog(api)
    jd.customer.setCurrentIndex(jd.customer.findData(cust["id"]))
    jd.name.setText("Beach house")
    jd.save()
    job = api.get("/api/jobs")[0]

    # Sales order: picking the item uses the customer's price (250 less 10%).
    so = SalesOrderDialog(api)
    so.customer.setCurrentIndex(so.customer.findData(cust["id"]))
    so.job.setCurrentIndex(so.job.findData(job["id"]))
    from client.ui.lines_editor import ITEM, PRICE, QTY
    box = so.lines.table.cellWidget(0, ITEM)
    box.setCurrentIndex(box.findData(item["id"]))
    assert so.lines.table.item(0, PRICE).text() == "225.00"
    so.lines.table.item(0, QTY).setText("400")
    shot(so, "71_sales_order")
    so.save()
    order = so.saved
    assert order["total"] == "103500.00" and order["job_id"] == job["id"]

    # Invoice 100 blocks now.
    part = PartInvoiceDialog(api, "sales_order", order)
    part.table.item(0, part.NOW).setText("100")
    shot(part, "72_part_invoice")
    part.create()
    assert part.invoice["subtotal"] == "22500.00"
    assert api.get(f"/api/sales-orders/{order['id']}")["status"] == "partial"

    # Overpay that invoice: the extra becomes a credit.
    pay = ReceivePaymentDialog(api, customer_id=cust["id"])
    pay.amount.setValue(30000)
    pay.table.item(0, 5).setText("25875.00")
    pay.update_status()
    assert "stays on the customer's account" in pay.status.text()
    pay.save()
    assert pay.saved is not None

    # Refund part of the credit, through the screen.
    monkeypatch.setattr(QDialog, "exec", lambda self: 1)
    credits = CustomerCreditsDialog(api, cust["id"])
    assert credits.table.rowCount() == 1 and credits.table.item(0, 2).text() == "4,125.00"
    shot(credits, "73_customer_credits")
    credits.refund()  # refunds the whole credit (default amount)
    assert credits.table.rowCount() == 0
    monkeypatch.undo()
    monkeypatch.setattr(pdf_viewer.PdfViewerDialog, "exec",
                        lambda self: shown_pdfs.append(self.windowTitle()) or 0)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)

    # Sales receipt for a walk-in.
    walk = api.post("/api/customers", {"name": "Cash Sales"})
    sr = SalesReceiptDialog(api)
    sr.customer.setCurrentIndex(sr.customer.findData(walk["id"]))
    sr.method.setCurrentIndex(sr.method.findData("cash"))
    sr.lines.table.item(0, 1).setText("Blocks")
    sr.lines.table.item(0, PRICE).setText("2000")
    shot(sr, "74_sales_receipt")
    sr.save()
    assert sr.saved["number"] == "SR-00001" and sr.saved["total"] == "2300.00"

    # Credit note from the remaining order invoice.
    rest = api.post("/api/invoices/from-source", {"source_type": "sales_order", "source_id": order["id"]})
    cn = CreditNoteDialog(api, None, invoice=rest)
    assert cn.invoice_box.currentData() == rest["id"]
    cn.lines.table.item(0, 1).setText("10 broken blocks")
    cn.lines.table.item(0, PRICE).setText("2250")
    shot(cn, "75_credit_note")
    cn.save()
    assert api.get(f"/api/invoices/{rest['id']}")["balance"] == str(Decimal("77625.00") - Decimal("2587.50"))
    view = CreditNoteDialog(api, api.get(f"/api/credit-notes/{cn.saved['id']}"))
    view.view()
    assert shown_pdfs[-1].startswith("Credit note CN-00001")

    # Statement.
    st = StatementDialog(api, cust["id"])
    st.show_statement()
    assert shown_pdfs[-1] == "Statement - Negril Builders"

    # Recurring invoice.
    rd = RecurringDialog(api)
    rd.name.setText("Site security")
    rd.customer.setCurrentIndex(rd.customer.findData(cust["id"]))
    rd.lines.table.item(0, 1).setText("Night watchman")
    rd.lines.table.item(0, PRICE).setText("20000")
    shot(rd, "76_recurring")
    rd.save()
    assert rd.saved["frequency"] == "monthly"

    # Every new screen opens from the main window.
    win = MainWindow(api)
    win.show()
    sales = next(a.menu() for a in win.menuBar().actions() if a.text() == "&Sales")
    labels = [a.text().replace("&", "") for a in sales.actions() if a.text()]
    for wanted in ("Sales Orders", "Recurring Invoices", "Sales Receipts", "Credit Notes",
                   "Customer Credits and Refunds…"):
        assert wanted in labels
    for key in ("sales_orders", "sales_receipts", "credit_notes", "recurring", "jobs", "price_levels"):
        panel = win.show_panel(key)
        qapp.processEvents()
        assert panel.table.rowCount() >= 1, key
    shot(win.show_panel("sales_orders"), "77_sales_orders_list")
    win.close()
