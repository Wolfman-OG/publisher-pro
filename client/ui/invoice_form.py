"""Invoices: list and form. Saving an invoice posts it to the accounts, so
posted invoices can't be edited; they can be printed, paid or voided."""

from __future__ import annotations

from typing import Optional

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
)

from client.api_client import ApiClient, ApiError
from client.ui.common import (
    can,
    GREEN,
    GREY,
    RED,
    RIGHT,
    Column,
    ListPanel,
    confirm,
    date_edit,
    esc,
    fill_combo,
    fmt_date,
    fmt_money,
    get_date,
    set_date,
    show_error,
    BLUE,
)
from client.ui.lines_editor import LinesEditor

STATUS_COLOURS = {"open": BLUE, "paid": GREEN, "void": RED}


class InvoiceDialog(QDialog):
    def __init__(self, api: ApiClient, invoice: Optional[dict] = None, parent=None,
                 from_viewer: bool = False, customer_id: Optional[int] = None) -> None:
        super().__init__(parent)
        self.api = api
        self.invoice = invoice
        self.saved: Optional[dict] = None
        self.changed = False
        new = invoice is None
        self.setWindowTitle(f"Invoice {invoice['number']}" if invoice else "New invoice")
        self.resize(960, 600)

        self.customers = api.get("/api/customers") if new else []
        self.customer = QComboBox()
        if new:
            fill_combo(self.customer, self.customers, lambda c: c["name"], blank="Choose a customer…")
            self.customer.currentIndexChanged.connect(self._customer_changed)
        else:
            self.customer.addItem(invoice["customer_name"], invoice["customer_id"])
        self.date = date_edit()
        self.due = date_edit()
        self.due_auto = True
        self.date.dateChanged.connect(self._set_due)
        self.due.dateChanged.connect(lambda *_: setattr(self, "due_auto", False))
        self.reference = QLineEdit()
        self.memo = QLineEdit()
        self.job = QComboBox()
        if new:
            self.job.addItem("(no job)", None)
        else:
            self.job.addItem(invoice.get("job_name") or "(no job)", invoice.get("job_id"))

        form = QFormLayout()
        crow = QHBoxLayout()
        crow.addWidget(self.customer, 1)
        if new:
            sup = QPushButton("Supplier…")
            sup.setToolTip("Invoice a supplier for work you did for them (adds them as a customer if needed)")
            sup.clicked.connect(self.choose_supplier)
            crow.addWidget(sup)
        form.addRow("Customer *", crow)
        form.addRow("Job", self.job)
        top = QHBoxLayout()
        for label, w in (("Date", self.date), ("Due", self.due), ("Reference", self.reference)):
            top.addWidget(QLabel(label))
            top.addWidget(w)
        from client.ui.inventory2 import warehouse_combo

        self.warehouse = warehouse_combo(api, (invoice or {}).get("warehouse_id"))
        if self.warehouse.isVisibleTo(self) or self.warehouse.count() > 1:
            top.addWidget(QLabel("Ship from"))
            top.addWidget(self.warehouse)
        form.addRow(top)
        form.addRow("Notes", self.memo)

        self.lines = LinesEditor(api.get("/api/items"), api.get("/api/tax-codes"), read_only=not new)
        from client.ui.currency import RateRow

        self.rate_row = RateRow(api, lambda: getattr(self.lines, "total_value", 0), editable=new)
        form.addRow("", self.rate_row)
        self.lines.changed.connect(self.rate_row.refresh)
        self.date.dateChanged.connect(lambda *_: self.rate_row.set_date(get_date(self.date)))
        self.status = QLabel()
        self.status.setWordWrap(True)

        buttons = QHBoxLayout()
        buttons.addWidget(self.status, 1)
        if invoice:
            from client.ui.attachments import attachments_button

            buttons.addWidget(attachments_button(api, "invoice", invoice["id"], f"Invoice {invoice['number']}", self))
        if invoice and not from_viewer:
            pdf = QPushButton("View / Print")
            pdf.clicked.connect(self.view)
            buttons.addWidget(pdf)
            if invoice["status"] != "void" and can(api, "invoices.post"):
                from client.ui.online import email_button

                buttons.addWidget(email_button(api, "invoice", invoice["id"], self))
        if invoice and not from_viewer:
            if invoice["status"] == "open":
                pay = QPushButton("Receive payment…")
                pay.clicked.connect(self.receive_payment)
                buttons.addWidget(pay)
            if invoice["status"] != "void" and can(api, "invoices.post"):
                credit = QPushButton("Credit note…")
                credit.clicked.connect(self.credit_note)
                buttons.addWidget(credit)
            if invoice["status"] != "void":
                void = QPushButton("Void…")
                void.clicked.connect(self.void)
                buttons.addWidget(void)
        if invoice is None:
            save = QPushButton("Save and post")
            save.setDefault(True)
            save.clicked.connect(self.save)
            buttons.addWidget(save)
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        buttons.addWidget(close)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.lines, 1)
        layout.addLayout(buttons)

        if invoice:
            self._load(invoice)
            for w in (self.customer, self.job, self.date, self.due, self.reference, self.memo, self.warehouse):
                w.setEnabled(False)
        else:
            for _ in range(3):
                self.lines.add_line()
            self._set_due()
            if customer_id:
                self._select_customer(customer_id)

    def _select_customer(self, customer_id: int) -> None:
        if self.customer.findData(customer_id) < 0:  # just set up for a supplier
            self.customers = self.api.get("/api/customers")
            c = next((x for x in self.customers if x["id"] == customer_id), None)
            if c is not None:
                self.customer.addItem(c["name"], c["id"])
        self.customer.setCurrentIndex(max(0, self.customer.findData(customer_id)))

    def choose_supplier(self) -> None:
        from client.ui.suppliers import ChooseSupplierDialog, customer_for_supplier

        pick = ChooseSupplierDialog(self.api, self)
        if pick.exec():
            c = customer_for_supplier(self, self.api, pick.vendor_id)
            if c:
                self._select_customer(c["customer_id"])

    def _customer(self) -> Optional[dict]:
        return next((c for c in self.customers if c["id"] == self.customer.currentData()), None)

    def _customer_changed(self) -> None:
        c = self._customer()
        self.lines.set_customer_tax_code(c.get("tax_code_id") if c else None)
        from client.ui.sales2 import fill_jobs

        fill_jobs(self.job, self.api, c["id"] if c else None)
        try:
            self.lines.set_customer_prices(self.api.get(f"/api/customers/{c['id']}/prices") if c else {})
        except ApiError:
            self.lines.set_customer_prices({})
        self.due_auto = True
        self._set_due()
        self.rate_row.set_currency(c.get("currency") if c else None, get_date(self.date))

    def _set_due(self, *_args) -> None:
        if self.invoice or not self.due_auto:
            return
        from datetime import timedelta

        c = self._customer()
        days = c["terms_days"] if c else 30
        self.due.blockSignals(True)
        set_date(self.due, get_date(self.date) + timedelta(days=days))
        self.due.blockSignals(False)

    def _load(self, inv: dict) -> None:
        set_date(self.date, inv["invoice_date"])
        set_date(self.due, inv["due_date"])
        self.reference.setText(inv.get("reference") or "")
        self.memo.setText(inv.get("memo") or "")
        for l in inv["lines"]:
            self.lines.add_line(l["item_id"], l["description"], l["quantity"], l["unit_price"], l["tax_code_id"],
                                unit_id=l.get("unit_id"))
        self.rate_row.set_currency(inv.get("currency"), get_date(self.date), inv.get("exchange_rate"))
        colour = STATUS_COLOURS.get(inv["status"], GREY)
        cur = f"{inv['currency']} " if inv.get("currency") else ""
        parts = [f"<b style='color:{colour}'>{inv['status'].upper()}</b>",
                 f"Total {cur}{fmt_money(inv['total'])}", f"Paid {cur}{fmt_money(inv['amount_paid'])}",
                 f"<b>Balance {cur}{fmt_money(inv['balance'])}</b>"]
        if inv.get("estimate_number"):
            parts.append(f"from {esc(inv['estimate_number'])}")
        if inv.get("journal_number"):
            parts.append(f"posted as {esc(inv['journal_number'])}")
        if inv.get("payments"):
            parts.append("payments: " + ", ".join(f"{esc(p['number'])} ({fmt_money(p['amount'])})"
                                                  for p in inv["payments"]))
        self.status.setText(" &nbsp; ".join(parts))

    def view(self) -> None:
        from client.ui.pdf_viewer import show_invoice

        if show_invoice(self, self.api, self.invoice["id"]):
            self.changed = True
            self.accept()

    def save(self) -> None:
        body = {
            "customer_id": self.customer.currentData(),
            "invoice_date": get_date(self.date).isoformat(),
            "due_date": get_date(self.due).isoformat(),
            "reference": self.reference.text().strip() or None,
            "memo": self.memo.text().strip() or None,
            "job_id": self.job.currentData(),
            "lines": self.lines.lines(),
            "warehouse_id": self.warehouse.currentData(),
            **self.rate_row.body(),
        }
        if body["customer_id"] is None:
            show_error(self, ValueError("Choose a customer."))
            return
        if not body["lines"]:
            show_error(self, ValueError("Add at least one line."))
            return
        from client.ui.inventory import confirm_stock

        if not confirm_stock(self, self.api, body["lines"]):
            return
        try:
            self.saved = self.api.post("/api/invoices", body)
        except ApiError as exc:
            show_error(self, exc)
            return
        self.changed = True
        self.accept()

    def void(self) -> None:
        reason, ok = QInputDialog.getText(self, "Void invoice",
                                          f"Void invoice {self.invoice['number']}? Its posting is cancelled.\n\nReason:")
        if not ok:
            return
        try:
            self.api.post(f"/api/invoices/{self.invoice['id']}/void", {"reason": reason})
        except ApiError as exc:
            show_error(self, exc, "Could not void")
            return
        self.changed = True
        self.accept()

    def credit_note(self) -> None:
        from client.ui.sales2 import CreditNoteDialog

        dlg = CreditNoteDialog(self.api, None, self, invoice=self.invoice)
        if dlg.exec():
            self.changed = True
            self.accept()

    def receive_payment(self) -> None:
        from client.ui.payment_form import ReceivePaymentDialog

        dlg = ReceivePaymentDialog(self.api, customer_id=self.invoice["customer_id"], invoice_id=self.invoice["id"],
                                   parent=self)
        if dlg.exec():
            self.changed = True
            self.accept()


class InvoicesPanel(ListPanel):
    new_permission = "invoices.post"
    title = "Invoices"
    new_label = "New invoice"
    inactive_toggle = False

    def columns(self):
        return [
            Column("Number", lambda r: r["number"]),
            Column("Date", lambda r: fmt_date(r["invoice_date"])),
            Column("Customer", lambda r: r["customer_name"], stretch=True),
            Column("Due", lambda r: fmt_date(r["due_date"])),
            Column("Total", lambda r: fmt_money(r["total"]), RIGHT),
            Column("Balance", lambda r: fmt_money(r["balance"], blank_zero=True), RIGHT),
            Column("Status", lambda r: r["status"].capitalize() + (" (overdue)" if r.get("days_overdue") else ""),
                   color=lambda r: RED if r.get("days_overdue") else STATUS_COLOURS.get(r["status"])),
        ]

    def load(self):
        return self.api.get("/api/invoices")

    def summary(self, rows):
        owing = sum((float(r["balance"]) for r in rows if r["status"] == "open"), 0.0)
        return f"{len(rows)} shown · {fmt_money(owing)} owing"

    def on_new(self):
        dlg = InvoiceDialog(self.api, None, self)
        if dlg.exec():
            self.refresh()
            if dlg.saved and confirm(self, "Invoice posted",
                                     f"Invoice {dlg.saved['number']} was saved and posted.\n\nView it now?"):
                self.open(dlg.saved["id"])

    def open(self, invoice_id: int) -> None:
        """Clicking an invoice shows it as it prints, in a pop-up."""
        from client.ui.pdf_viewer import show_invoice

        if show_invoice(self, self.api, invoice_id):
            self.refresh()

    def on_edit(self, row):
        self.open(row["id"])
