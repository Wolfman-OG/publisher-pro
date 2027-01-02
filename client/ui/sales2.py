"""Stage 7 screens: jobs, sales orders and part-invoicing, sales receipts,
credit notes, customer credits and refunds, statements, price levels and
recurring invoices."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from client.ui.country import w as _w
from client.api_client import ApiClient, ApiError
from client.ui.common import (
    rich,
    GREEN,
    GREY,
    RED,
    RIGHT,
    Column,
    ListPanel,
    account_label,
    can,
    confirm,
    date_edit,
    esc,
    fill_combo,
    fmt_date,
    fmt_money,
    fmt_qty,
    get_date,
    money,
    set_date,
    show_error,
    to_decimal,
    AMBER,
    BLUE,
)
from client.ui.lines_editor import LinesEditor

METHODS = [("cash", "Cash"), ("cheque", "Cheque"), ("bank_transfer", "Bank transfer"), ("card", "Card"),
           ("other", "Other")]
STATUS_COLOURS = {"open": BLUE, "partial": AMBER, "closed": GREEN, "cancelled": GREY,
                  "posted": GREEN, "void": RED, "active": GREEN}
FREQUENCIES = [("weekly", "Every week"), ("monthly", "Every month"), ("quarterly", "Every 3 months"),
               ("yearly", "Every year")]


def fill_jobs(combo: QComboBox, api: ApiClient, customer_id: Optional[int], selected=None) -> None:
    jobs = api.get("/api/jobs", customer_id=customer_id) if customer_id else []
    jobs = [j for j in jobs if j["status"] == "active" or j["id"] == selected]
    fill_combo(combo, jobs, lambda j: j["name"], selected=selected, blank="(no job)")


def open_invoices_for(api: ApiClient, customer_id: int) -> list[dict]:
    return [i for i in api.get("/api/invoices") if i["customer_id"] == customer_id and i["status"] == "open"]


def money_spin(maximum: float = 999_999_999) -> QDoubleSpinBox:
    w = QDoubleSpinBox()
    w.setRange(0, maximum)
    w.setDecimals(2)
    w.setGroupSeparatorShown(True)
    return w


# -- part-invoicing ---------------------------------------------------------------------

class PartInvoiceDialog(QDialog):
    """Invoice all or part of an estimate or sales order (progress billing)."""

    DESC, ORDERED, DONE, LEFT, NOW = range(5)

    def __init__(self, api: ApiClient, source_type: str, source: dict, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.source_type = source_type
        self.source = source
        self.invoice: Optional[dict] = None
        word = "estimate" if source_type == "estimate" else "sales order"
        self.setWindowTitle(f"Invoice {word} {source['number']}")
        self.resize(780, 440)
        self.rows = api.get(f"/api/sources/{source_type}/{source['id']}/lines")

        self.date = date_edit()
        self.by_qty = QRadioButton("Choose how much of each line to invoice")
        self.by_qty.setChecked(True)
        self.by_pct = QRadioButton("Invoice a percentage of the whole job (for example a 30% deposit)")
        self.percent = QDoubleSpinBox()
        self.percent.setRange(0.01, 100)
        self.percent.setValue(30)
        self.percent.setSuffix(" %")
        self.percent.setEnabled(False)
        self.by_pct.toggled.connect(self._mode)

        self.table = QTableWidget(len(self.rows), 5)
        self.table.setHorizontalHeaderLabels(["Description", "Quantity", "Already invoiced", "Left",
                                              "Invoice now"])
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(self.DESC, QHeaderView.Stretch)
        for r, row in enumerate(self.rows):
            values = [row["description"], fmt_qty(row["quantity"]), fmt_qty(row["invoiced"]),
                      fmt_qty(row["remaining"]), fmt_qty(row["remaining"])]
            for c, text in enumerate(values):
                cell = QTableWidgetItem(text)
                if c:
                    cell.setTextAlignment(RIGHT)
                if c != self.NOW:
                    cell.setFlags(cell.flags() & ~Qt.ItemIsEditable)
                self.table.setItem(r, c, cell)
        self.table.itemChanged.connect(self._update)
        self.total = QLabel()

        top = QHBoxLayout()
        top.addWidget(QLabel("Invoice date"))
        top.addWidget(self.date)
        top.addStretch(1)
        pct = QHBoxLayout()
        pct.addWidget(self.by_pct)
        pct.addWidget(self.percent)
        pct.addStretch(1)
        create = QPushButton("Create and post invoice")
        create.setDefault(True)
        create.clicked.connect(self.create)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        bottom = QHBoxLayout()
        bottom.addWidget(self.total, 1)
        bottom.addWidget(create)
        bottom.addWidget(cancel)
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self.by_qty)
        layout.addWidget(self.table, 1)
        layout.addLayout(pct)
        layout.addLayout(bottom)
        self._update()

    def _mode(self, *_args) -> None:
        self.percent.setEnabled(self.by_pct.isChecked())
        self.table.setEnabled(self.by_qty.isChecked())
        self._update()

    def quantities(self) -> list[dict]:
        return [{"line_id": row["line_id"], "quantity": str(to_decimal(self.table.item(r, self.NOW).text()))}
                for r, row in enumerate(self.rows)]

    def _update(self, *_args) -> None:
        if self.by_pct.isChecked():
            self.total.setText(_w("The invoice will be that share of every line, before GCT."))
            return
        sub = sum((money(to_decimal(q["quantity"]) * to_decimal(row["unit_price"]))
                   for q, row in zip(self.quantities(), self.rows)), Decimal("0"))
        self.total.setText(_w("Invoice amount before GCT") + f": <b>{fmt_money(sub)}</b>")

    def create(self) -> None:
        body = {"source_type": self.source_type, "source_id": self.source["id"],
                "invoice_date": get_date(self.date).isoformat()}
        if self.by_pct.isChecked():
            body["percent"] = str(self.percent.value())
        else:
            body["lines"] = self.quantities()
        try:
            self.invoice = self.api.post("/api/invoices/from-source", body)
        except ApiError as exc:
            show_error(self, exc, "Could not create the invoice")
            return
        self.accept()


# -- shared document dialog ---------------------------------------------------------------

class SalesDocDialog(QDialog):
    word = ""
    endpoint = ""
    date_key = ""
    has_job = True
    has_reference = True
    printable = True
    checks_stock = False
    attach_type = ""

    def __init__(self, api: ApiClient, doc: Optional[dict] = None, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.doc = doc
        self.saved: Optional[dict] = None
        self.invoice: Optional[dict] = None
        self.changed = False
        self.editable = self.can_edit(doc)
        self.setWindowTitle(f"{self.word} {doc['number']}" if doc else f"New {self.word.lower()}")
        self.resize(960, 600)

        self.customers = api.get("/api/customers")
        self.customer = QComboBox()
        fill_combo(self.customer, self.customers, lambda c: c["name"],
                   selected=doc["customer_id"] if doc else None, blank="Choose a customer…")
        self.customer.currentIndexChanged.connect(self._customer_changed)
        self.job = QComboBox()
        self.date = date_edit()
        self.reference = QLineEdit()
        self.memo = QLineEdit()

        form = QFormLayout()
        form.addRow("Customer *", self.customer)
        if self.has_job:
            form.addRow("Job", self.job)
        row = QHBoxLayout()
        row.addWidget(QLabel("Date"))
        row.addWidget(self.date)
        if self.has_reference:
            row.addWidget(QLabel("Reference"))
            row.addWidget(self.reference)
        row.addStretch(1)
        form.addRow(row)
        self.extra_fields(form)
        form.addRow("Notes", self.memo)

        self.lines = LinesEditor(api.get("/api/items"), api.get("/api/tax-codes"), read_only=not self.editable)
        self.status = QLabel()
        self.status.setWordWrap(True)
        buttons = QHBoxLayout()
        buttons.addWidget(self.status, 1)
        if doc:
            if self.attach_type:
                from client.ui.attachments import attachments_button

                buttons.addWidget(attachments_button(api, self.attach_type, doc["id"], f"{self.word} {doc['number']}",
                                                     self))
            if self.printable:
                view = QPushButton("View / Print")
                view.clicked.connect(self.view)
                buttons.addWidget(view)
                email_type = {"sales_receipt": "sales_receipt", "credit_note": "credit_note",
                              "purchase_order": "purchase_order"}.get(self.attach_type)
                if email_type and doc.get("status") != "void":
                    from client.ui.online import email_button

                    buttons.addWidget(email_button(api, email_type, doc["id"], self))
            self.add_buttons(buttons)
        if self.editable:
            save = QPushButton(self.save_label())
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

        if doc:
            fill_jobs(self.job, api, doc["customer_id"], doc.get("job_id"))
            set_date(self.date, doc[self.date_key])
            self.reference.setText(doc.get("reference") or "")
            self.memo.setText(doc.get("memo") or "")
            for l in doc["lines"]:
                self.lines.add_line(l["item_id"], l["description"], l["quantity"], l["unit_price"],
                                    l["tax_code_id"])
            self.load_extra(doc)
            self.show_status(doc)
            if not self.editable:
                for w in (self.customer, self.job, self.date, self.reference, self.memo):
                    w.setEnabled(False)
            else:
                self._prices()
        else:
            fill_jobs(self.job, api, None)
            for _ in range(3):
                self.lines.add_line()

    # hooks -------------------------------------------------------------------------------
    def can_edit(self, doc: Optional[dict]) -> bool:
        return doc is None

    def save_label(self) -> str:
        return "Save and post"

    def extra_fields(self, form: QFormLayout) -> None:
        pass

    def extra_body(self) -> dict:
        return {}

    def load_extra(self, doc: dict) -> None:
        pass

    def add_buttons(self, layout: QHBoxLayout) -> None:
        pass

    def customer_changed(self, customer_id: Optional[int]) -> None:
        pass

    def show_status(self, doc: dict) -> None:
        colour = STATUS_COLOURS.get(doc["status"], GREY)
        self.status.setText(f"<b style='color:{colour}'>{doc['status'].upper()}</b> &nbsp; "
                            f"Total {fmt_money(doc['total'])}")

    # -------------------------------------------------------------------------------------
    def _customer(self) -> Optional[dict]:
        return next((c for c in self.customers if c["id"] == self.customer.currentData()), None)

    def _prices(self) -> None:
        cid = self.customer.currentData()
        try:
            self.lines.set_customer_prices(self.api.get(f"/api/customers/{cid}/prices") if cid else {})
        except ApiError:
            self.lines.set_customer_prices({})

    def _customer_changed(self, *_args) -> None:
        c = self._customer()
        self.lines.set_customer_tax_code(c.get("tax_code_id") if c else None)
        self._prices()
        if self.has_job:
            fill_jobs(self.job, self.api, c["id"] if c else None)
        self.customer_changed(c["id"] if c else None)

    def body(self) -> dict:
        body = {"customer_id": self.customer.currentData(), self.date_key: get_date(self.date).isoformat(),
                "memo": self.memo.text().strip() or None, "lines": self.lines.lines()}
        if self.has_job:
            body["job_id"] = self.job.currentData()
        if self.has_reference:
            body["reference"] = self.reference.text().strip() or None
        body.update(self.extra_body())
        return body

    def save(self) -> None:
        body = self.body()
        if body["customer_id"] is None:
            show_error(self, ValueError("Choose a customer."))
            return
        if not body["lines"]:
            show_error(self, ValueError("Add at least one line."))
            return
        if self.checks_stock:
            from client.ui.inventory import confirm_stock

            if not confirm_stock(self, self.api, body["lines"]):
                return
        try:
            if self.doc:
                self.saved = self.api.put(f"{self.endpoint}/{self.doc['id']}", body)
            else:
                self.saved = self.api.post(self.endpoint, body)
        except ApiError as exc:
            show_error(self, exc)
            return
        self.changed = True
        self.accept()

    def view(self) -> None:
        from client.ui.pdf_viewer import show_pdf

        show_pdf(self, self.api, f"{self.endpoint}/{self.doc['id']}/pdf", f"{self.word} {self.doc['number']}",
                 f"{self.doc['number']}.pdf")

    def void(self) -> None:
        reason, ok = QInputDialog.getText(self, f"Void {self.word.lower()}",
                                          f"Void {self.word.lower()} {self.doc['number']}? Its posting is "
                                          "cancelled.\n\nReason:")
        if not ok:
            return
        try:
            self.api.post(f"{self.endpoint}/{self.doc['id']}/void", {"reason": reason})
        except ApiError as exc:
            show_error(self, exc, "Could not void")
            return
        self.changed = True
        self.accept()


# -- sales orders -------------------------------------------------------------------------------

class SalesOrderDialog(SalesDocDialog):
    attach_type = "sales_order"
    word = "Sales order"
    endpoint = "/api/sales-orders"
    date_key = "order_date"

    def can_edit(self, doc):
        return doc is None or (doc["status"] == "open" and can(self.api, "estimates.edit")
                               and not any(to_decimal(l.get("quantity_invoiced")) for l in doc["lines"]))

    def save_label(self):
        return "Save"

    def show_status(self, doc):
        super().show_status(doc)
        self.status.setText(self.status.text() + " &nbsp; Orders don't post to the accounts until invoiced.")

    def add_buttons(self, layout):
        if self.doc["status"] in ("open", "partial"):
            inv = QPushButton("Create invoice…")
            inv.setEnabled(can(self.api, "invoices.post"))
            inv.clicked.connect(self.make_invoice)
            layout.addWidget(inv)
            cancel = QPushButton("Cancel order")
            cancel.setEnabled(can(self.api, "estimates.edit"))
            cancel.clicked.connect(self.cancel_order)
            layout.addWidget(cancel)

    def make_invoice(self) -> None:
        dlg = PartInvoiceDialog(self.api, "sales_order", self.doc, self)
        if dlg.exec():
            self.invoice = dlg.invoice
            self.changed = True
            self.accept()

    def cancel_order(self) -> None:
        if not confirm(self, "Cancel order", f"Cancel sales order {self.doc['number']}? "
                                             "Anything already invoiced stays invoiced."):
            return
        try:
            self.api.post(f"{self.endpoint}/{self.doc['id']}/cancel")
        except ApiError as exc:
            show_error(self, exc, "Could not cancel")
            return
        self.changed = True
        self.accept()


class DocPanel(ListPanel):
    """List of one kind of document, opened in its dialog."""
    dialog = SalesDocDialog
    inactive_toggle = False

    def __init__(self, api: ApiClient, parent=None, open_invoice=None) -> None:
        self.open_invoice = open_invoice
        super().__init__(api, parent)

    def load(self):
        return self.api.get(self.dialog.endpoint)

    def _run(self, doc: Optional[dict]) -> None:
        dlg = self.dialog(self.api, doc, self)
        dlg.exec()
        if dlg.changed:
            self.refresh()
        if dlg.invoice and self.open_invoice:
            self.open_invoice(dlg.invoice)

    def on_new(self):
        self._run(None)

    def on_edit(self, row):
        try:
            doc = self.api.get(f"{self.dialog.endpoint}/{row['id']}")
        except ApiError as exc:
            show_error(self, exc, "Could not open")
            return
        self._run(doc)


def status_column() -> Column:
    return Column("Status", lambda r: r["status"].capitalize(), color=lambda r: STATUS_COLOURS.get(r["status"]))


class SalesOrdersPanel(DocPanel):
    dialog = SalesOrderDialog
    title = "Sales Orders"
    new_label = "New sales order"
    new_permission = "estimates.edit"

    def columns(self):
        return [Column("Number", lambda r: r["number"]), Column("Date", lambda r: fmt_date(r["order_date"])),
                Column("Customer", lambda r: r["customer_name"], stretch=True),
                Column("Reference", lambda r: r.get("reference") or ""),
                Column("Total", lambda r: fmt_money(r["total"]), RIGHT), status_column()]


# -- sales receipts -------------------------------------------------------------------------------

class SalesReceiptDialog(SalesDocDialog):
    checks_stock = True
    attach_type = "sales_receipt"
    word = "Sales receipt"
    endpoint = "/api/sales-receipts"
    date_key = "receipt_date"

    def extra_fields(self, form):
        self.method = QComboBox()
        for key, label in METHODS:
            self.method.addItem(label, key)
        self.accounts = [a for a in self.api.get("/api/accounts") if a["subtype"] in ("bank", "cash")]
        self.deposit = QComboBox()
        fill_combo(self.deposit, self.accounts, account_label)
        self.method.currentIndexChanged.connect(self._default_account)
        row = QHBoxLayout()
        row.addWidget(self.method)
        row.addWidget(QLabel("Deposit to"))
        row.addWidget(self.deposit, 1)
        form.addRow("Paid by", row)
        self._default_account()

    def _default_account(self, *_args) -> None:
        want = "cash" if self.method.currentData() == "cash" else "bank"
        acc = next((a for a in self.accounts if a.get("system_key") == want), None)
        if acc:
            self.deposit.setCurrentIndex(self.deposit.findData(acc["id"]))

    def extra_body(self):
        return {"method": self.method.currentData(), "deposit_account_id": self.deposit.currentData()}

    def load_extra(self, doc):
        self.method.setCurrentIndex(self.method.findData(doc["method"]))
        self.deposit.setCurrentIndex(self.deposit.findData(doc["deposit_account_id"]))
        self.method.setEnabled(False)
        self.deposit.setEnabled(False)

    def add_buttons(self, layout):
        if self.doc["status"] != "void" and can(self.api, "invoices.post"):
            void = QPushButton("Void…")
            void.clicked.connect(self.void)
            layout.addWidget(void)


class SalesReceiptsPanel(DocPanel):
    dialog = SalesReceiptDialog
    title = "Sales Receipts"
    new_label = "New sales receipt"
    new_permission = "invoices.post"

    def columns(self):
        methods = dict(METHODS)
        return [Column("Number", lambda r: r["number"]), Column("Date", lambda r: fmt_date(r["receipt_date"])),
                Column("Customer", lambda r: r["customer_name"], stretch=True),
                Column("Paid by", lambda r: methods.get(r["method"], r["method"])),
                Column("Total", lambda r: fmt_money(r["total"]), RIGHT), status_column()]


# -- credit notes ------------------------------------------------------------------------------------

class CreditNoteDialog(SalesDocDialog):
    attach_type = "credit_note"
    word = "Credit note"
    endpoint = "/api/credit-notes"
    date_key = "credit_date"
    has_job = False
    has_reference = False

    def __init__(self, api, doc=None, parent=None, invoice: Optional[dict] = None) -> None:
        self.preset_invoice = invoice
        super().__init__(api, doc, parent)
        if doc is None and invoice:
            self.customer.setCurrentIndex(self.customer.findData(invoice["customer_id"]))
            self.invoice_box.setCurrentIndex(max(0, self.invoice_box.findData(invoice["id"])))

    def extra_fields(self, form):
        self.invoice_box = QComboBox()
        self.invoice_box.addItem("(not for a particular invoice)", None)
        self.apply_now = QCheckBox("Take it off that invoice's balance now")
        self.apply_now.setChecked(True)
        row = QHBoxLayout()
        row.addWidget(self.invoice_box, 1)
        row.addWidget(self.apply_now)
        form.addRow("For invoice", row)
        self.restock = QCheckBox("Items were returned: put them back in stock")
        self.restock.setChecked(True)
        form.addRow("", self.restock)
        form.addRow("", QLabel(f"<span style='color:{GREY}'>Use a credit note for returns, discounts or "
                               "corrections. Any credit not used stays on the customer's account.</span>"))

    def customer_changed(self, customer_id):
        rows = open_invoices_for(self.api, customer_id) if customer_id else []
        fill_combo(self.invoice_box, rows, lambda i: f"{i['number']} - balance {fmt_money(i['balance'])}",
                   blank="(not for a particular invoice)")

    def extra_body(self):
        return {"invoice_id": self.invoice_box.currentData(), "apply_to_invoice": self.apply_now.isChecked(),
                "restock": self.restock.isChecked()}

    def load_extra(self, doc):
        self.invoice_box.clear()
        self.invoice_box.addItem(doc.get("invoice_number") or "(not for a particular invoice)", doc["invoice_id"])
        self.invoice_box.setEnabled(False)
        self.apply_now.hide()
        self.restock.hide()

    def show_status(self, doc):
        super().show_status(doc)
        if doc["status"] != "void":
            self.status.setText(self.status.text() + f" &nbsp; Not yet used <b>{fmt_money(doc['unused'])}</b>")

    def add_buttons(self, layout):
        if self.doc["status"] != "void" and can(self.api, "invoices.post"):
            void = QPushButton("Void…")
            void.clicked.connect(self.void)
            layout.addWidget(void)


class CreditNotesPanel(DocPanel):
    dialog = CreditNoteDialog
    title = "Credit Notes"
    new_label = "New credit note"
    new_permission = "invoices.post"

    def columns(self):
        return [Column("Number", lambda r: r["number"]), Column("Date", lambda r: fmt_date(r["credit_date"])),
                Column("Customer", lambda r: r["customer_name"], stretch=True),
                Column("Total", lambda r: fmt_money(r["total"]), RIGHT),
                Column("Not yet used", lambda r: fmt_money(r["unused"], blank_zero=True), RIGHT), status_column()]


# -- customer credits and refunds ------------------------------------------------------------------------

class CustomerCreditsDialog(QDialog):
    """Unused payments and credit notes: use them on an invoice, or pay them back."""

    def __init__(self, api: ApiClient, customer_id: Optional[int] = None, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.changed = False
        self.setWindowTitle("Customer credits and refunds")
        self.resize(700, 400)
        self.customer = QComboBox()
        fill_combo(self.customer, api.get("/api/customers"), lambda c: c["name"], selected=customer_id,
                   blank="Choose a customer…")
        self.customer.currentIndexChanged.connect(self.load)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Credit", "Date", "Available"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.note = QLabel()
        self.apply_button = QPushButton("Use on an invoice…")
        self.apply_button.clicked.connect(self.apply)
        self.refund_button = QPushButton("Refund…")
        self.refund_button.clicked.connect(self.refund)
        for b in (self.apply_button, self.refund_button):
            b.setEnabled(can(api, "payments.post"))
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        form = QFormLayout()
        form.addRow("Customer", self.customer)
        buttons = QHBoxLayout()
        buttons.addWidget(self.note, 1)
        buttons.addWidget(self.apply_button)
        buttons.addWidget(self.refund_button)
        buttons.addWidget(close)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.table, 1)
        layout.addLayout(buttons)
        self.credits: list[dict] = []
        self.load()

    def load(self, *_args) -> None:
        cid = self.customer.currentData()
        try:
            self.credits = self.api.get(f"/api/customers/{cid}/credits") if cid else []
        except ApiError as exc:
            show_error(self, exc, "Could not load")
            self.credits = []
        self.table.setRowCount(len(self.credits))
        for r, c in enumerate(self.credits):
            for col, text in enumerate((c["label"], fmt_date(c["date"]), fmt_money(c["amount"]))):
                item = QTableWidgetItem(text)
                if col == 2:
                    item.setTextAlignment(RIGHT)
                self.table.setItem(r, col, item)
        if self.credits:
            self.table.selectRow(0)
        total = sum((money(c["amount"]) for c in self.credits), Decimal("0"))
        self.note.setText(f"Total credit {fmt_money(total)}" if cid and self.credits
                          else ("This customer has no unused credit." if cid else ""))

    def selected(self) -> Optional[dict]:
        r = self.table.currentRow()
        return self.credits[r] if 0 <= r < len(self.credits) else None

    def apply(self) -> None:
        credit = self.selected()
        if credit is None:
            return
        cid = self.customer.currentData()
        invoices = open_invoices_for(self.api, cid)
        if not invoices:
            show_error(self, ValueError("This customer has no unpaid invoices."), "Nothing to apply to")
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Use credit on an invoice")
        inv = QComboBox()
        fill_combo(inv, invoices, lambda i: f"{i['number']} - balance {fmt_money(i['balance'])}")
        amount = money_spin(float(money(credit["amount"])))

        def suggest(*_a):
            i = next((x for x in invoices if x["id"] == inv.currentData()), None)
            if i:
                amount.setValue(float(min(money(i["balance"]), money(credit["amount"]))))

        inv.currentIndexChanged.connect(suggest)
        suggest()
        form = QFormLayout(dlg)
        form.addRow("Credit", rich(esc(credit["label"])))
        form.addRow("Invoice", inv)
        form.addRow("Amount", amount)
        box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        box.accepted.connect(dlg.accept)
        box.rejected.connect(dlg.reject)
        form.addRow(box)
        if not dlg.exec():
            return
        try:
            self.api.post(f"/api/customers/{cid}/apply-credit", {
                "source_type": credit["source_type"], "source_id": credit["source_id"],
                "invoice_id": inv.currentData(), "amount": str(money(amount.value())),
                "applied_date": date.today().isoformat()})
        except ApiError as exc:
            show_error(self, exc, "Could not apply the credit")
            return
        self.changed = True
        self.load()

    def refund(self) -> None:
        credit = self.selected()
        if credit is None:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Refund credit")
        amount = money_spin(float(money(credit["amount"])))
        amount.setValue(float(money(credit["amount"])))
        when = date_edit()
        method = QComboBox()
        for key, label in METHODS:
            method.addItem(label, key)
        accounts = [a for a in self.api.get("/api/accounts") if a["subtype"] in ("bank", "cash")]
        account = QComboBox()
        fill_combo(account, accounts, account_label)

        def default_account(*_a):
            want = "cash" if method.currentData() == "cash" else "bank"
            acc = next((a for a in accounts if a.get("system_key") == want), None)
            if acc:
                account.setCurrentIndex(account.findData(acc["id"]))

        method.currentIndexChanged.connect(default_account)
        default_account()
        reference = QLineEdit()
        reference.setPlaceholderText("Cheque or transfer number")
        form = QFormLayout(dlg)
        form.addRow("Credit", rich(esc(credit["label"])))
        form.addRow("Amount", amount)
        form.addRow("Date", when)
        form.addRow("Paid by", method)
        form.addRow("Paid from", account)
        form.addRow("Reference", reference)
        box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        box.accepted.connect(dlg.accept)
        box.rejected.connect(dlg.reject)
        form.addRow(box)
        if not dlg.exec():
            return
        try:
            r = self.api.post("/api/refunds", {
                "customer_id": self.customer.currentData(), "source_type": credit["source_type"],
                "source_id": credit["source_id"], "amount": str(money(amount.value())),
                "refund_date": get_date(when).isoformat(), "method": method.currentData(),
                "account_id": account.currentData(), "reference": reference.text().strip() or None})
        except ApiError as exc:
            show_error(self, exc, "Could not refund")
            return
        self.changed = True
        self.load()
        self.note.setText(f"Refund {r['number']} of {fmt_money(r['amount'])} recorded.")


# -- statements -----------------------------------------------------------------------------------------

class StatementDialog(QDialog):
    def __init__(self, api: ApiClient, customer_id: Optional[int] = None, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.setWindowTitle("Customer statement")
        self.customer = QComboBox()
        fill_combo(self.customer, api.get("/api/customers"), lambda c: c["name"], selected=customer_id,
                   blank="Choose a customer…")
        today = date.today()
        self.date_from = date_edit(today.replace(day=1))
        self.date_to = date_edit(today)
        form = QFormLayout(self)
        form.addRow("Customer", self.customer)
        form.addRow("From", self.date_from)
        form.addRow("To", self.date_to)
        box = QDialogButtonBox(QDialogButtonBox.Cancel)
        show = box.addButton("Show statement", QDialogButtonBox.AcceptRole)
        show.setDefault(True)
        email = box.addButton("Email…", QDialogButtonBox.ActionRole)
        email.clicked.connect(self.email_statement)
        box.accepted.connect(self.show_statement)
        box.rejected.connect(self.reject)
        form.addRow(box)

    def show_statement(self) -> None:
        from client.ui.pdf_viewer import show_pdf

        cid = self.customer.currentData()
        if cid is None:
            show_error(self, ValueError("Choose a customer."), "Statement")
            return
        name = self.customer.currentText()
        d1, d2 = get_date(self.date_from).isoformat(), get_date(self.date_to).isoformat()
        show_pdf(self, self.api, f"/api/customers/{cid}/statement/pdf", f"Statement - {name}",
                 f"Statement {name} {d2}.pdf", date_from=d1, date_to=d2)


    def email_statement(self) -> None:
        from client.ui.online import EmailDialog

        cid = self.customer.currentData()
        if cid is None:
            show_error(self, ValueError("Choose a customer."), "Statement")
            return
        try:
            dlg = EmailDialog(self.api, "statement", cid, self, date_from=get_date(self.date_from).isoformat(),
                              date_to=get_date(self.date_to).isoformat())
        except ApiError as exc:
            show_error(self, exc, "Email")
            return
        if dlg.exec():
            QMessageBox.information(self, "Email", f"The statement was sent to {dlg.to.text().strip()}.")


# -- jobs ----------------------------------------------------------------------------------------------------

def money_spin(value=0):
    from PySide6.QtWidgets import QDoubleSpinBox

    w = QDoubleSpinBox()
    w.setRange(0, 999_999_999)
    w.setDecimals(2)
    w.setGroupSeparatorShown(True)
    w.setValue(float(value or 0))
    return w


class JobDialog(QDialog):
    def __init__(self, api: ApiClient, job: Optional[dict] = None, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.job = job
        self.setWindowTitle("Edit job" if job else "New job")
        self.setMinimumWidth(440)
        self.customer = QComboBox()
        fill_combo(self.customer, api.get("/api/customers"), lambda c: c["name"],
                   selected=job["customer_id"] if job else None, blank="Choose a customer…")
        self.customer.setEnabled(job is None)
        self.name = QLineEdit(job["name"] if job else "")
        self.name.setPlaceholderText("For example: Villa 3 roof")
        self.description = QPlainTextEdit(job.get("description") or "" if job else "")
        self.description.setFixedHeight(60)
        self.status = QComboBox()
        self.status.addItem("Active", "active")
        self.status.addItem("Closed", "closed")
        if job:
            self.status.setCurrentIndex(self.status.findData(job["status"]))
        self.est_income = money_spin(job.get("estimated_income") if job else 0)
        self.est_cost = money_spin(job.get("estimated_cost") if job else 0)
        form = QFormLayout(self)
        form.addRow("Customer *", self.customer)
        form.addRow("Job name *", self.name)
        form.addRow("Description", self.description)
        form.addRow("Status", self.status)
        form.addRow("Estimated income", self.est_income)
        form.addRow("Estimated cost", self.est_cost)
        box = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        box.accepted.connect(self.save)
        box.rejected.connect(self.reject)
        form.addRow(box)

    def save(self) -> None:
        body = {"customer_id": self.customer.currentData(), "name": self.name.text().strip(),
                "description": self.description.toPlainText().strip() or None, "status": self.status.currentData(),
                "estimated_income": f"{self.est_income.value():.2f}", "estimated_cost": f"{self.est_cost.value():.2f}"}
        if body["customer_id"] is None or not body["name"]:
            show_error(self, ValueError("Choose a customer and give the job a name."))
            return
        try:
            if self.job:
                self.api.put(f"/api/jobs/{self.job['id']}", body)
            else:
                self.api.post("/api/jobs", body)
        except ApiError as exc:
            show_error(self, exc)
            return
        self.accept()


class JobsPanel(ListPanel):
    title = "Jobs"
    new_label = "New job"
    new_permission = "lists.edit"
    inactive_toggle = False

    def columns(self):
        return [Column("Customer", lambda r: r["customer_name"]), Column("Job", lambda r: r["name"], stretch=True),
                Column("Estimated income", lambda r: fmt_money(r.get("estimated_income"), blank_zero=True), RIGHT),
                Column("Invoiced so far", lambda r: fmt_money(r["invoiced"]), RIGHT), status_column()]

    def add_buttons(self, layout):
        pl = QPushButton("Profit and loss…")
        pl.clicked.connect(self.profit_and_loss)
        everything = QPushButton("All jobs' profitability…")
        everything.clicked.connect(lambda: self._open("job_profitability", None))
        layout.addWidget(pl)
        layout.addWidget(everything)

    def _open(self, key, params):
        win = self.window()
        if hasattr(win, "open_report"):
            win.open_report(key, params)

    def profit_and_loss(self):
        item = self.table.item(self.table.currentRow(), 0) if self.table.currentRow() >= 0 else None
        row = item.data(Qt.UserRole) if item else None
        if row:
            self._open("job_detail", {"job_id": row["id"]})

    def load(self):
        return self.api.get("/api/jobs")

    def on_new(self):
        if JobDialog(self.api, None, self).exec():
            self.refresh()

    def on_edit(self, row):
        if can(self.api, "lists.edit") and JobDialog(self.api, row, self).exec():
            self.refresh()


# -- price levels ---------------------------------------------------------------------------------------------

class PriceLevelDialog(QDialog):
    def __init__(self, api: ApiClient, level: Optional[dict] = None, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.level = level
        self.setWindowTitle("Edit price level" if level else "New price level")
        self.resize(620, 520)
        self.items = [i for i in api.get("/api/items") if i.get("is_active", True)]
        fixed = {p["item_id"]: p["price"] for p in (level or {}).get("items", [])}
        self.name = QLineEdit(level["name"] if level else "")
        self.name.setPlaceholderText("For example: Wholesale")
        self.percent = QDoubleSpinBox()
        self.percent.setRange(-99.99, 999.99)
        self.percent.setSuffix(" %")
        self.percent.setValue(float(level["percent"]) if level else 0)
        self.active = QCheckBox("Active")
        self.active.setChecked(level["is_active"] if level else True)
        self.table = QTableWidget(len(self.items), 3)
        self.table.setHorizontalHeaderLabels(["Item", "Normal price", "Special price"])
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        for r, item in enumerate(self.items):
            for c, text in enumerate((f"{item['code']}  {item['name']}", fmt_money(item["price"]),
                                      fmt_money(fixed[item["id"]]) if item["id"] in fixed else "")):
                cell = QTableWidgetItem(text)
                if c:
                    cell.setTextAlignment(RIGHT)
                if c < 2:
                    cell.setFlags(cell.flags() & ~Qt.ItemIsEditable)
                self.table.setItem(r, c, cell)
        form = QFormLayout()
        form.addRow("Name *", self.name)
        form.addRow("Change every price by", self.percent)
        form.addRow("", QLabel(f"<span style='color:{GREY}'>Use a minus for a discount, for example -10 for "
                               "10% off. A special price below replaces the percentage for that item.</span>"))
        form.addRow("", self.active)
        box = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        box.accepted.connect(self.save)
        box.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.table, 1)
        layout.addWidget(box)

    def save(self) -> None:
        items = []
        for r, item in enumerate(self.items):
            text = self.table.item(r, 2).text().strip()
            if text:
                items.append({"item_id": item["id"], "price": str(money(text))})
        body = {"name": self.name.text().strip(), "percent": str(round(self.percent.value(), 2)),
                "is_active": self.active.isChecked(), "items": items}
        if not body["name"]:
            show_error(self, ValueError("Give the price level a name."))
            return
        try:
            if self.level:
                self.api.put(f"/api/price-levels/{self.level['id']}", body)
            else:
                self.api.post("/api/price-levels", body)
        except ApiError as exc:
            show_error(self, exc)
            return
        self.accept()


class PriceLevelsPanel(ListPanel):
    title = "Price Levels"
    new_label = "New price level"
    new_permission = "lists.edit"
    inactive_toggle = False

    def columns(self):
        def pct(r):
            p = to_decimal(r["percent"])
            return "No change" if p == 0 else (f"{-p:f}% off" if p < 0 else f"{p:f}% more")

        return [Column("Name", lambda r: r["name"], stretch=True), Column("Prices", pct),
                Column("Special prices", lambda r: len(r["items"]) or "", RIGHT),
                Column("Status", lambda r: "Active" if r["is_active"] else "Inactive")]

    def load(self):
        return self.api.get("/api/price-levels")

    def on_new(self):
        if PriceLevelDialog(self.api, None, self).exec():
            self.refresh()

    def on_edit(self, row):
        if can(self.api, "lists.edit") and PriceLevelDialog(self.api, row, self).exec():
            self.refresh()


# -- recurring invoices -----------------------------------------------------------------------------------------

class RecurringDialog(SalesDocDialog):
    word = "Recurring invoice"
    endpoint = "/api/recurring"
    date_key = "next_date"
    has_reference = False
    printable = False

    def can_edit(self, doc):
        return can(self.api, "invoices.post")

    def save_label(self):
        return "Save"

    def extra_fields(self, form):
        self.name = QLineEdit()
        self.name.setPlaceholderText("For example: Monthly pool maintenance")
        self.frequency = QComboBox()
        for key, label in FREQUENCIES:
            self.frequency.addItem(label, key)
        self.frequency.setCurrentIndex(1)
        self.has_end = QCheckBox("Stop after")
        self.end = date_edit()
        self.end.setEnabled(False)
        self.has_end.toggled.connect(self.end.setEnabled)
        self.active = QCheckBox("Active")
        self.active.setChecked(True)
        row = QHBoxLayout()
        row.addWidget(self.frequency)
        row.addWidget(self.has_end)
        row.addWidget(self.end)
        row.addWidget(self.active)
        row.addStretch(1)
        form.insertRow(0, "Name *", self.name)
        form.addRow("How often", row)
        form.addRow("", QLabel(f"<span style='color:{GREY}'>The date above is when the next invoice is posted. "
                               "The service posts each invoice by itself on its date, even if nobody is "
                               "logged in.</span>"))

    def load_extra(self, doc):
        self.name.setText(doc["name"])
        self.frequency.setCurrentIndex(self.frequency.findData(doc["frequency"]))
        if doc.get("end_date"):
            self.has_end.setChecked(True)
            set_date(self.end, doc["end_date"])
        self.active.setChecked(doc["is_active"])

    def show_status(self, doc):
        self.status.setText(f"Next invoice {fmt_date(doc['next_date'])}" if doc["is_active"]
                            else "<b>Stopped</b>")

    def extra_body(self):
        return {"name": self.name.text().strip(), "frequency": self.frequency.currentData(),
                "end_date": get_date(self.end).isoformat() if self.has_end.isChecked() else None,
                "is_active": self.active.isChecked()}

    def save(self):
        if not self.name.text().strip():
            show_error(self, ValueError("Give it a name."))
            return
        super().save()


class RecurringPanel(DocPanel):
    dialog = RecurringDialog
    title = "Recurring Invoices"
    new_label = "New recurring invoice"
    new_permission = "invoices.post"

    def columns(self):
        freq = dict(FREQUENCIES)
        return [Column("Name", lambda r: r["name"], stretch=True), Column("Customer", lambda r: r["customer_name"]),
                Column("How often", lambda r: freq.get(r["frequency"], r["frequency"])),
                Column("Next invoice", lambda r: fmt_date(r["next_date"]) if r["is_active"] else ""),
                Column("Ends", lambda r: fmt_date(r.get("end_date"))),
                Column("Status", lambda r: "Active" if r["is_active"] else "Stopped",
                       color=lambda r: GREEN if r["is_active"] else GREY)]

    def add_buttons(self, layout):
        run = QPushButton("Post due invoices now")
        run.setEnabled(can(self.api, "invoices.post"))
        run.clicked.connect(self.run_now)
        layout.addWidget(run)

    def on_edit(self, row):
        self._run(row)  # the list already has everything

    def run_now(self) -> None:
        try:
            posted = self.api.post("/api/recurring/run")["posted"]
        except ApiError as exc:
            show_error(self, exc, "Could not post")
            return
        self.refresh()
        self.footer.setText(f"Posted {len(posted)} invoice(s)." if posted else "Nothing is due yet.")
