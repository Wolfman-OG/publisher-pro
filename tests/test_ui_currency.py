"""Stage 14b-2 screens: currencies and rates, foreign invoices, payments, bills,
transfers and revaluation, with screenshots for the guide and the delivery."""

from __future__ import annotations

import os
from datetime import date, timedelta

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")

from tests.test_ui import free_port, live_server, qapp  # noqa: E402,F401
from tests.test_ui_migration import snap  # noqa: E402
from tests.test_ui_workflow import quiet_messages, ui_api  # noqa: E402,F401


def test_currency_screens(qapp, ui_api, monkeypatch):  # noqa: F811
    from client.ui.accounts import AccountDialog
    from client.ui.banking import TransferDialog
    from client.ui.currency import CurrenciesDialog, RevaluationDialog
    from client.ui.customers import CustomerDialog
    from client.ui.invoice_form import InvoiceDialog
    from client.ui.main_window import MainWindow
    from client.ui.payment_form import ReceivePaymentDialog
    from client.ui.purchasing import BillDialog

    api = ui_api
    today = date.today()
    first = today.replace(day=1)
    last_month_end = first - timedelta(days=1)
    start = last_month_end.replace(day=1)
    # Turn on US$ and Canadian dollars, with a few rates.
    cd = CurrenciesDialog(api)
    for code in ("USD", "CAD"):
        r = next(i for i, c in enumerate(cd.rows) if c["code"] == code)
        from PySide6.QtCore import Qt
        cd.cur.item(r, 0).setCheckState(Qt.Checked)
    for d, rate in ((start, 155.20), (start + timedelta(days=14), 156.10), (last_month_end, 157.45),
                    (today, 157.80)):
        cd.refresh(keep="USD")
        cd.on.setDate(d)
        cd.value.setValue(rate)
        cd.save_rate()
    cd.refresh(keep="CAD")
    cd.on.setDate(start)
    cd.value.setValue(113.40)
    cd.save_rate()
    cd.refresh(keep="USD")
    snap(qapp, cd, "currencies", (1000, 540))

    # A US$ bank account and a US$ customer.
    acc = AccountDialog(api)
    acc.code.setText("1015")
    acc.name.setText("NCB US$ Account")
    acc.subtype.setCurrentIndex(acc.subtype.findData("bank"))
    acc.currency.setCurrentIndex(acc.currency.findData("USD"))
    acc.save()
    cust = CustomerDialog(api)
    cust.name.setText("Sandals Miami Purchasing LLC")
    cust.contact.setText("Maria Lopez")
    cust.email.setText("ap@sandalsmiami.example")
    cust.currency.setCurrentIndex(cust.currency.findData("USD"))
    cust.tax.setCurrentIndex(cust.tax.findData(next(t["id"] for t in api.get("/api/tax-codes") if t["code"] == "Z")))
    snap(qapp, cust, "customer_currency")
    cust.save()
    customer = cust.saved
    assert customer["currency"] == "USD"

    inv = InvoiceDialog(api)
    inv.customer.setCurrentIndex(inv.customer.findData(customer["id"]))
    inv.date.setDate(start + timedelta(days=2))
    inv.lines.table.setRowCount(0)
    zero = next(t["id"] for t in api.get("/api/tax-codes") if t["code"] == "Z")
    inv.lines.add_line(None, "Tile installation, Montego Bay villa", "1", "4800", zero)
    inv.lines.add_line(None, "Site supervision (days)", "4", "350", zero)
    inv.lines.update_totals()
    snap(qapp, inv, "invoice_foreign")
    inv.save()
    invoice = inv.saved
    assert invoice["currency"] == "USD" and invoice["exchange_rate"] == "155.200000"

    pay = ReceivePaymentDialog(api, customer_id=customer["id"], invoice_id=invoice["id"])
    pay.date.setDate(start + timedelta(days=16))
    pay.amount.setValue(3000)
    pay.auto_apply()
    snap(qapp, pay, "payment_foreign")
    pay.save()
    assert pay.saved["currency"] == "USD"

    vend = api.post("/api/vendors", {"name": "Daltile Export (Florida)", "currency": "USD"})
    bill = BillDialog(api)
    bill.vendor.setCurrentIndex(bill.vendor.findData(vend["id"]))
    bill.date.setDate(start + timedelta(days=5))
    cogs = next(a["id"] for a in api.get("/api/accounts") if a["code"] == "5000")
    bill.lines.table.setRowCount(0)
    bill.lines.add_line(None, cogs, "Porcelain tile, 40 boxes", "40", "28.50",
                        next(t["id"] for t in api.get("/api/tax-codes") if t["code"] == "E"))
    bill.lines.update_totals()
    snap(qapp, bill, "bill_foreign")
    bill.save()
    assert bill.saved["currency"] == "USD"

    usd_bank = next(a["id"] for a in api.get("/api/accounts") if a["code"] == "1015")
    t = TransferDialog(api, usd_bank)
    t.dst.setCurrentIndex(t.dst.findData(next(a["id"] for a in api.get("/api/accounts") if a["code"] == "1010")))
    t.date.setDate(start + timedelta(days=20))
    t.amount.setValue(1000)
    t.to_amount.setValue(156800)
    snap(qapp, t, "transfer_foreign")
    t.save()
    assert t.saved["to_amount"] == "156800.00"

    rv = RevaluationDialog(api)
    rv.on.setDate(last_month_end)
    rv.preview(reset=True)
    snap(qapp, rv, "revaluation", (1000, 540))
    rv.run()
    assert rv.result_info["status"] == "posted"

    monkeypatch.setattr("PySide6.QtWidgets.QDialog.exec", lambda self: 0)
    win = MainWindow(api)
    win.resize(1240, 700)
    win.show()
    win.show_panel("customers")
    qapp.processEvents()
    snap(qapp, win, "customers_currency")
    win.open_report("foreign_balances")
    qapp.processEvents()
    snap(qapp, win, "report_foreign_balances")
    win.open_report("exchange_gains", {"date_from": start.isoformat(), "date_to": today.isoformat()})
    qapp.processEvents()
    snap(qapp, win, "report_exchange_gains")
    win.close()
