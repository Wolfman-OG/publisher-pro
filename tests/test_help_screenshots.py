"""Every screen of the app on the demo company: a screen test for the payroll
screens and, when PUBLISHER_PRO_HELP_SHOTS is set to a folder, the screenshots
used in the user guide (client/help/images) and each stage's delivery.

Run:  PUBLISHER_PRO_HELP_SHOTS=client/help/images pytest tests/test_help_screenshots.py
"""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtWidgets import QDialog, QMessageBox  # noqa: E402

from tests.test_ui import free_port, live_server, qapp  # noqa: E402,F401
from tests.test_ui_workflow import quiet_messages, ui_api  # noqa: E402,F401

OUT = os.environ.get("PUBLISHER_PRO_HELP_SHOTS")


def save(image, name: str) -> None:
    if not OUT:
        return
    Path(OUT).mkdir(parents=True, exist_ok=True)
    path = Path(OUT) / f"{name}.png"
    image.save(str(path))
    try:  # smaller files for the package: 256 colours look the same for screens
        from PIL import Image

        im = Image.open(path).convert("RGB")
        im.quantize(colors=256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE).save(path, optimize=True)
    except Exception:  # noqa: BLE001
        pass


def snap(qapp, widget, name: str, size=None) -> None:  # noqa: F811
    if size:
        widget.resize(*size)
    widget.show()
    qapp.processEvents()
    save(widget.grab(), name)


def pdf_snap(data: bytes, name: str, scale: float = 1.25) -> None:
    if OUT:
        import pypdfium2 as pdfium

        Path(OUT).mkdir(parents=True, exist_ok=True)
        from PIL import ImageChops, ImageOps

        page = pdfium.PdfDocument(data)[0].render(scale=scale).to_pil().convert("RGB")
        box = ImageChops.invert(ImageOps.grayscale(page)).point(lambda v: 255 if v > 12 else 0).getbbox()
        if box:  # trim the blank part of the page, keeping a margin
            m = 24
            page = page.crop((max(box[0] - m, 0), max(box[1] - m, 0),
                              min(box[2] + m, page.width), min(box[3] + m, page.height)))
        page.save(str(Path(OUT) / f"{name}.png"))


def test_all_screens(qapp, ui_api, monkeypatch, tmp_path):  # noqa: F811
    from client.ui import banking, inventory, payroll, purchasing, sales2
    from client.ui.accounts import AccountsPanel
    from client.ui.customers import CustomerDialog
    from client.ui.estimate_form import EstimateDialog
    from client.ui.form_settings import FormSettingsDialog
    from client.ui.invoice_form import InvoiceDialog
    from client.ui.items import ItemDialog
    from client.ui.journal import JournalEntryDialog
    from client.ui.login import ForgotPasswordDialog, LoginDialog
    from client.ui.main_window import MainWindow
    from client.ui.payment_form import ReceivePaymentDialog
    from client.ui.search import SearchDialog
    from client.ui.setup_wizard import SetupWizard
    from client.ui.users import UserDialog
    from tests.samples import demo_company

    api = ui_api
    demo = demo_company.fill(api)
    pay = demo_company.fill_payroll(api)
    logo = tmp_path / "logo.png"
    logo.write_bytes(demo_company.logo_png())
    fs = FormSettingsDialog(api)
    fs.choose_logo(str(logo))
    fs.payment.setPlainText("NCB Montego Bay, account 404-123-456 (JMD)")
    fs.save()
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    W = (1180, 720)

    # -- getting started -------------------------------------------------------------------------
    from client.api_client import ApiClient
    sw = SetupWizard(ApiClient(api.base_url))
    sw.welcome_page.accept_box.setChecked(True)
    snap(qapp, sw, "setup_wizard", (640, 520))
    snap(qapp, LoginDialog(api, "Montego Bay Supplies Ltd", "admin"), "login")
    snap(qapp, ForgotPasswordDialog(api, "admin"), "forgot_password")

    win = MainWindow(api)
    win.resize(*W)
    win.show()
    qapp.processEvents()
    save(win.grab(), "main_window")

    def panel(key, name):
        win.show_panel(key)
        qapp.processEvents()
        save(win.grab(), name)

    # -- lists --------------------------------------------------------------------------------------
    panel("customers", "customers_list")
    snap(qapp, CustomerDialog(api, api.get(f"/api/customers/{demo['customers']['Negril Builders Ltd']['id']}")),
         "customer_form")
    panel("items", "items_list")
    item = next(i for i in api.get("/api/items") if i["code"] == "CEM-42")
    snap(qapp, ItemDialog(api, item), "item_form")
    panel("vendors", "suppliers_list")
    panel("accounts", "chart_of_accounts")

    # -- sales ----------------------------------------------------------------------------------------
    est = api.post("/api/estimates", {"customer_id": demo["customers"]["Rose Hall Villas"]["id"],
                                      "estimate_date": date.today().isoformat(), "reference": "Villa 7 tiling",
                                      "lines": [{"item_id": demo["items"]["TIL-12"]["id"], "description": "Floor tile 12x12 (box)",
                                                 "quantity": "40", "unit_price": "4200"},
                                                {"item_id": demo["items"]["LAB"]["id"], "description": "Labour per day",
                                                 "quantity": "6", "unit_price": "9000"}]})
    snap(qapp, EstimateDialog(api, api.get(f"/api/estimates/{est['id']}")), "estimate_form")
    panel("invoices", "invoices_list")
    inv = demo["invoices"][-1]
    new_inv = InvoiceDialog(api)
    new_inv.customer.setCurrentIndex(new_inv.customer.findData(demo["customers"]["Ocho Rios Resort"]["id"]))
    from client.ui.lines_editor import ITEM, QTY
    box = new_inv.lines.table.cellWidget(0, ITEM)
    box.setCurrentIndex(box.findData(demo["items"]["PNT-5G"]["id"]))
    new_inv.lines.table.item(0, QTY).setText("4")
    snap(qapp, new_inv, "invoice_form")
    from client.ui.pdf_viewer import InvoiceViewer
    snap(qapp, InvoiceViewer(api, api.get(f"/api/invoices/{inv['id']}")), "invoice_viewer", (900, 760))
    rp = ReceivePaymentDialog(api, customer_id=inv["customer_id"])
    rp.amount.setValue(float(inv["total"]))
    snap(qapp, rp, "receive_payment")
    so = sales2.SalesOrderDialog(api)
    so.customer.setCurrentIndex(so.customer.findData(demo["customers"]["Kingston Contractors"]["id"]))
    box = so.lines.table.cellWidget(0, ITEM)
    box.setCurrentIndex(box.findData(demo["items"]["BLK-6"]["id"]))
    so.lines.table.item(0, QTY).setText("2000")
    snap(qapp, so, "sales_order")
    snap(qapp, sales2.PartInvoiceDialog(api, "estimate", api.get(f"/api/estimates/{est['id']}")), "part_invoice")
    snap(qapp, sales2.CustomerCreditsDialog(api, inv["customer_id"]), "customer_credits")
    snap(qapp, sales2.StatementDialog(api, inv["customer_id"]), "statement_dialog")
    pdf_snap(api.get_bytes(f"/api/customers/{inv['customer_id']}/statement/pdf",
                           date_from=demo["months"][0].isoformat(), date_to=date.today().isoformat()), "statement_pdf")
    panel("recurring", "recurring_invoices")

    # -- purchases --------------------------------------------------------------------------------------
    panel("bills", "bills_list")
    bill = next(b for b in api.get("/api/bills") if b["status"] == "open")
    snap(qapp, purchasing.BillDialog(api, api.get(f"/api/bills/{bill['id']}")), "bill_form")
    po = purchasing.PurchaseOrderDialog(api)
    po.vendor.setCurrentIndex(po.vendor.findData(demo["vendors"]["Tile Importers Ltd"]["id"]))
    b = po.lines.table.cellWidget(0, po.lines.ITEM)
    b.setCurrentIndex(b.findData(demo["items"]["TIL-12"]["id"]))
    po.lines.table.item(0, po.lines.QTY).setText("50")
    snap(qapp, po, "purchase_order")
    pb = purchasing.PayBillsDialog(api, bill["vendor_id"])
    pb.pay_all()
    snap(qapp, pb, "pay_bills")
    ex = purchasing.ExpenseDialog(api, None, cheque=True)
    ex.payee.setText("Jamaica Observer")
    ex.lines.table.cellWidget(0, ex.lines.ACCOUNT).setCurrentIndex(
        ex.lines.table.cellWidget(0, ex.lines.ACCOUNT).findData(next(a["id"] for a in api.get("/api/accounts")
                                                                     if a["code"] == "6200")))
    ex.lines.table.item(0, ex.lines.DESC).setText("Newspaper advert")
    ex.lines.table.item(0, ex.lines.PRICE).setText("18000")
    snap(qapp, ex, "write_cheque")
    cheque = next(p for p in api.get("/api/bill-payments") if p["method"] == "cheque")
    pdf_snap(api.get_bytes(f"/api/cheques/bill-payment/{cheque['id']}/pdf"), "cheque_pdf")
    panel("unpaid_bills", "unpaid_bills")

    # -- banking -----------------------------------------------------------------------------------------
    bank_id = next(a["id"] for a in api.get("/api/accounts") if a["code"] == "1010")
    reg = win.show_panel("register")
    reg.account.setCurrentIndex(reg.account.findData(bank_id))
    reg.date_from.setDate(reg.date_from.date().addMonths(-1))
    qapp.processEvents()
    save(win.grab(), "bank_register")
    snap(qapp, banking.TransferDialog(api, bank_id), "transfer")
    csv_file = tmp_path / "ncb statement.csv"
    rows = api.get(f"/api/banking/register/{bank_id}")["rows"][-6:]
    lines = ["Date,Description,Debit,Credit"]
    for r in rows:
        d = date.fromisoformat(r["date"]).strftime("%d/%m/%Y")
        desc = (r.get("payee") or r["type"]).upper()
        if r.get("cheque_number"):
            desc = f"CHQ {r['cheque_number']}"
        lines.append(f'{d},{desc},{r["money_out"] if r["money_out"] != "0.00" else ""},'
                     f'{r["money_in"] if r["money_in"] != "0.00" else ""}')
    lines.append(f"{date.today():%d/%m/%Y},SERVICE CHARGE,350.00,")
    csv_file.write_text("\n".join(lines) + "\n")
    banking.import_statement_file(None, api, bank_id, str(csv_file))
    sl = banking.StatementLinesDialog(api, bank_id)
    sl.show_all.setChecked(True)
    snap(qapp, sl, "statement_matching", (1000, 520))
    bal = api.get(f"/api/banking/register/{bank_id}")["closing_balance"]
    rec = api.post("/api/banking/reconciliations", {"account_id": bank_id, "statement_date": date.today().isoformat(),
                                                    "statement_balance": bal})
    snap(qapp, banking.ReconcileDialog(api, rec), "reconcile", (1000, 600))
    api.post(f"/api/banking/reconciliations/{rec['id']}/cancel")

    # -- inventory ---------------------------------------------------------------------------------------
    panel("stock", "stock_on_hand")
    snap(qapp, inventory.AdjustmentDialog(api, item_id=item["id"]), "adjust_stock", (900, 420))
    snap(qapp, inventory.ItemHistoryDialog(api, item["id"]), "stock_history")
    snap(qapp, inventory.ReorderDialog(api), "reorder_list")

    # -- payroll -----------------------------------------------------------------------------------------
    emp_panel = win.show_panel("employees")
    assert emp_panel.table.rowCount() == 5
    qapp.processEvents()
    save(win.grab(), "employees_list")
    snap(qapp, payroll.EmployeeDialog(api, pay["employees"]["Marcia Reid"]), "employee_form")
    ts = win.show_panel("timesheets")
    assert ts.table.rowCount() > 0
    qapp.processEvents()
    save(win.grab(), "timesheets")
    runs = win.show_panel("pay_runs")
    assert runs.table.rowCount() == 2
    qapp.processEvents()
    save(win.grab(), "pay_runs_list")
    draft = api.get(f"/api/payroll/runs/{pay['draft_run']['id']}")
    prd = payroll.PayRunDialog(api, draft)
    assert prd.buttons["approve"].isEnabled() and not prd.buttons["pay"].isEnabled()
    snap(qapp, prd, "pay_run")
    marcia = next(l for l in draft["lines"] if l["employee_name"] == "Marcia Reid")
    snap(qapp, payroll.PayslipDialog(marcia, True), "payslip_edit")
    posted = api.get(f"/api/payroll/runs/{pay['posted_run']['id']}")
    pdf_snap(api.get_bytes(f"/api/payroll/runs/{posted['id']}/payslips.pdf", employee_id=marcia["employee_id"]),
             "payslip_pdf")
    # Approve the draft through the screen (as the accountant would).
    prd.approve("J. Brown, CPA")
    assert prd.run["status"] == "posted" and prd.buttons["pay"].isEnabled()
    prd.pay(bank_id)
    assert prd.run["status"] == "paid"
    snap(qapp, payroll.StatutoryPaymentDialog(api), "statutory_payment")
    psd = payroll.PayrollSettingsDialog(api)
    psd.tabs.setCurrentIndex(1)
    snap(qapp, psd, "payroll_rates", (900, 560))
    snap(qapp, payroll.PayCalculatorDialog(api), "pay_calculator")
    nr = payroll.NewPayRunDialog(api)
    snap(qapp, nr, "new_pay_run")

    # -- reports and tools ----------------------------------------------------------------------------------
    win.show_panel("report_centre")
    qapp.processEvents()
    save(win.grab(), "report_centre")
    for key, name in (("profit_and_loss", "report_profit_and_loss"), ("balance_sheet", "report_balance_sheet"),
                      ("gct_summary", "report_gct_summary"), ("payroll_register", "report_payroll_register"),
                      ("s01_figures", "report_s01")):
        win.open_report(key)
        view = win.tabs.currentWidget()
        if key == "gct_summary":
            view.period.setCurrentText("This quarter")
            view.run()
        if key == "payroll_register":
            view.period.setCurrentText("This quarter")
            view.run()
        qapp.processEvents()
        save(win.grab(), name)
    snap(qapp, FormSettingsDialog(api), "form_settings")
    snap(qapp, SearchDialog(api, "negril"), "search", (900, 420))
    pdf_snap(api.get_bytes(f"/api/invoices/{inv['id']}/pdf"), "invoice_pdf")

    # -- company -------------------------------------------------------------------------------------------
    panel("users", "users")
    snap(qapp, UserDialog(api, None), "user_form")
    panel("audit", "audit_log")
    panel("backup", "backup")
    snap(qapp, JournalEntryDialog(api), "journal_entry")
    from client.ui.network import NetworkSharingDialog
    snap(qapp, NetworkSharingDialog(api, runner=lambda *a, **k: (0, "")), "network_sharing")
    win.close()
