"""Stage 8 through the real screens: supplier, purchase order to bill, paying
by cheque, writing a cheque, deposit, transfer, statement import and match,
reconciliation."""

from __future__ import annotations

import os
from decimal import Decimal

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QDialog, QMessageBox  # noqa: E402

from tests.test_ui import free_port, live_server, qapp, shot  # noqa: E402,F401
from tests.test_ui_workflow import quiet_messages, ui_api  # noqa: E402,F401


def test_purchasing_and_banking_screens(qapp, ui_api, monkeypatch, tmp_path):  # noqa: F811
    from client.ui import pdf_viewer
    from client.ui.banking import (DepositDialog, ReconcileDialog, RegisterPanel, StatementLinesDialog,
                                   TransferDialog, import_statement_file)
    from client.ui.main_window import MainWindow
    from client.ui.purchasing import (BillDialog, BillFromOrderDialog, ExpenseDialog, PayBillsDialog,
                                      PurchaseOrderDialog, VendorDialog)

    pdfs = []
    monkeypatch.setattr(pdf_viewer.PdfViewerDialog, "exec", lambda self: pdfs.append(self.windowTitle()) or 0)
    api = ui_api
    accounts = api.get("/api/accounts")
    bank = next(a["id"] for a in accounts if a["code"] == "1010")
    cash = next(a["id"] for a in accounts if a["code"] == "1000")
    equity = next(a["id"] for a in accounts if a["subtype"] == "equity")
    office = next(a for a in accounts if a["subtype"] == "expense")
    item = api.post("/api/items", {"code": "PAINT", "name": "Paint 5 gal", "price": "12000", "cost": "8000"})

    # Owner puts money in the bank.
    dep = DepositDialog(api, bank)
    dep.received_from.setText("Owner")
    dep.table.cellWidget(0, 0).setCurrentIndex(dep.table.cellWidget(0, 0).findData(equity))
    dep.table.item(0, 2).setText("200000")
    shot(dep, "80_deposit")
    dep.save()
    assert dep.saved["total"] == "200000.00"

    # Supplier, then a purchase order for 10 tins of paint at cost.
    vd = VendorDialog(api)
    vd.name.setText("Caribbean Paints Ltd")
    vd.print_name.setText("Caribbean Paints")
    vd.terms.setValue(15)
    shot(vd, "81_supplier")
    vd.save()
    vendor = vd.saved

    po = PurchaseOrderDialog(api)
    po.vendor.setCurrentIndex(po.vendor.findData(vendor["id"]))
    box = po.lines.table.cellWidget(0, po.lines.ITEM)
    box.setCurrentIndex(box.findData(item["id"]))
    assert po.lines.table.item(0, po.lines.PRICE).text() == "8,000.00"
    po.lines.table.item(0, po.lines.QTY).setText("10")
    shot(po, "82_purchase_order")
    po.save()
    order = po.saved
    assert order["total"] == "92000.00"

    # 6 tins arrive with the supplier's invoice.
    bf = BillFromOrderDialog(api, order)
    bf.vendor_ref.setText("CP-5521")
    bf.table.item(0, bf.NOW).setText("6")
    shot(bf, "83_bill_from_order")
    bf.create()
    bill = bf.bill
    assert bill["total"] == "55200.00" and bill["vendor_ref"] == "CP-5521"
    view = BillDialog(api, api.get(f"/api/bills/{bill['id']}"))
    assert "Left to pay 55,200.00" in view.status.text()
    shot(view, "84_bill")

    # Pay it by cheque; the cheque prints in the viewer.
    pay = PayBillsDialog(api, vendor["id"])
    assert pay.method.currentData() == "cheque" and pay.cheque_no.text() == "1001"
    pay.pay_all()
    assert "55,200.00" in pay.total.text()
    shot(pay, "85_pay_bills")
    pay.save()
    assert pay.saved["cheque_number"] == "1001"
    assert pdfs[-1] == "Cheque 1001"

    # Write a cheque for something with no bill.
    ex = ExpenseDialog(api, None, cheque=True)
    ex.payee.setText("Jamaica Observer")
    ex.lines.table.cellWidget(0, ex.lines.ACCOUNT).setCurrentIndex(
        ex.lines.table.cellWidget(0, ex.lines.ACCOUNT).findData(office["id"]))
    ex.lines.table.item(0, ex.lines.DESC).setText("Advert")
    ex.lines.table.item(0, ex.lines.PRICE).setText("10000")
    assert ex.cheque_no.text() == "1002"
    shot(ex, "86_write_cheque")
    ex.save()
    assert ex.saved["total"] == "11500.00" and pdfs[-1] == "Cheque 1002"

    tr = TransferDialog(api, bank)
    tr.dst.setCurrentIndex(tr.dst.findData(cash))
    tr.amount.setValue(5000)
    tr.save()
    assert tr.saved["amount"] == "5000.00"

    # Import the bank's statement: three lines match, the bank fee doesn't.
    csv_file = tmp_path / "ncb_december.csv"
    from datetime import date
    d = date.today().strftime("%d/%m/%Y")
    csv_file.write_text("Date,Description,Debit,Credit\n"
                        f"{d},LODGEMENT,,\"200,000.00\"\n{d},CHQ 1001,\"55,200.00\",\n"
                        f"{d},TRANSFER TO CASH,\"5,000.00\",\n{d},MONTHLY FEE,450.00,\n")
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    assert import_statement_file(None, api, bank, str(csv_file))
    sl = StatementLinesDialog(api, bank)
    assert sl.table.rowCount() == 1 and sl.lines[0]["description"] == "MONTHLY FEE"
    shot(sl, "87_statement_lines")
    monkeypatch.setattr(QDialog, "exec", lambda self: 1)
    sl.table.selectRow(0)
    # Record the fee as an expense: pick the account in the pop-up by patching its combo default.
    from client.ui import banking as banking_module
    original_fill = banking_module.fill_combo

    def fill_and_pick(combo, rows, label, selected=None, blank=None):
        original_fill(combo, rows, label, selected=selected, blank=blank)
        if rows and "subtype" in rows[0] and blank == "Choose…":
            combo.setCurrentIndex(combo.findData(office["id"]))

    monkeypatch.setattr(banking_module, "fill_combo", fill_and_pick)
    sl.record()
    monkeypatch.setattr(banking_module, "fill_combo", original_fill)
    assert sl.table.rowCount() == 0

    # Reconcile: matched lines are ticked; the written cheque is outstanding.
    rec = api.post("/api/banking/reconciliations", {"account_id": bank, "statement_date": date.today().isoformat(),
                                                    "statement_balance": "139350.00"})
    rd = ReconcileDialog(api, rec)
    assert "Difference 0.00" in rd.summary.text() and rd.finish_button.isEnabled()
    cheque_row = next(r for r in range(rd.table.rowCount()) if "1002" in rd.table.item(r, rd.DOC).text())
    assert rd.table.item(cheque_row, rd.TICK).checkState() == Qt.Unchecked
    shot(rd, "88_reconcile")
    rd.finish()
    monkeypatch.undo()
    monkeypatch.setattr(pdf_viewer.PdfViewerDialog, "exec", lambda self: pdfs.append(self.windowTitle()) or 0)

    reg = RegisterPanel(api)
    reg.account.setCurrentIndex(reg.account.findData(bank))
    reg.refresh()
    ticks = [reg.table.item(r, 7).text() for r in range(1, reg.table.rowCount())]
    assert ticks.count("✓") == 4 and len(ticks) == 5
    shot(reg, "89_register")

    win = MainWindow(api)
    win.show()
    for key in ("vendors", "purchase_orders", "bills", "bill_payments", "expenses", "unpaid_bills", "register"):
        win.show_panel(key)
        qapp.processEvents()
    unpaid = win.show_panel("unpaid_bills")
    assert unpaid.table.rowCount() == 1  # just the total row: nothing owed
    tb = api.get("/api/reports/trial-balance", params={"as_of": "2030-12-31"})
    assert tb["total_debit"] == tb["total_credit"]
    shot(win.show_panel("bills"), "90_bills_list")
    win.close()
