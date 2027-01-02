"""Estimates: list and form (new, edit, print, status, turn into an invoice)."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Optional

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QToolButton,
    QVBoxLayout,
)

from client.api_client import ApiClient, ApiError
from client.ui.common import (
    GREEN,
    GREY,
    RED,
    RIGHT,
    Column,
    ListPanel,
    can,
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
from client.ui.printing import open_pdf

STATUS_COLOURS = {"draft": GREY, "sent": BLUE, "accepted": GREEN, "declined": RED, "converted": GREEN}


class EstimateDialog(QDialog):
    def __init__(self, api: ApiClient, estimate: Optional[dict] = None, parent=None, prefill: Optional[dict] = None) -> None:
        super().__init__(parent)
        self.api = api
        self.estimate = estimate
        self.saved: Optional[dict] = None
        self.invoice: Optional[dict] = None
        self.order: Optional[dict] = None
        editable = estimate is None or estimate["status"] in ("draft", "sent")
        self.setWindowTitle(f"Estimate {estimate['number']}" if estimate else "New estimate")
        self.resize(960, 600)

        self.customers = api.get("/api/customers")
        self.customer = QComboBox()
        fill_combo(self.customer, self.customers, lambda c: c["name"], blank="Choose a customer…")
        self.customer.currentIndexChanged.connect(self._customer_changed)
        self.date = date_edit()
        self.expiry = date_edit(date.today() + timedelta(days=30))
        self.reference = QLineEdit()
        self.memo = QLineEdit()
        form = QFormLayout()
        form.addRow("Customer *", self.customer)
        top = QHBoxLayout()
        top.addWidget(QLabel("Date"))
        top.addWidget(self.date)
        top.addWidget(QLabel("Valid until"))
        top.addWidget(self.expiry)
        top.addWidget(QLabel("Reference"))
        top.addWidget(self.reference)
        form.addRow(top)
        form.addRow("Notes", self.memo)

        self.lines = LinesEditor(api.get("/api/items"), api.get("/api/tax-codes"), read_only=not editable)
        self.status = QLabel()

        buttons = QHBoxLayout()
        buttons.addWidget(self.status)
        buttons.addStretch(1)
        if estimate:
            print_button = QPushButton("View / Print")
            print_button.clicked.connect(lambda: open_pdf(self, api, f"/api/estimates/{estimate['id']}/pdf",
                                                          f"{estimate['number']}.pdf",
                                                          f"Estimate {estimate['number']} — {estimate['customer_name']}"))
            buttons.addWidget(print_button)
            if can(api, "estimates.edit"):
                from client.ui.online import email_button

                buttons.addWidget(email_button(api, "estimate", estimate["id"], self))
            if estimate["status"] != "converted":
                mark = QToolButton()
                mark.setText("Mark as")
                mark.setPopupMode(QToolButton.InstantPopup)
                menu = QMenu(mark)
                for s in ("sent", "accepted", "declined", "draft"):
                    if s != estimate["status"]:
                        menu.addAction(s.capitalize(), lambda s=s: self.mark(s))
                mark.setMenu(menu)
                buttons.addWidget(mark)
                to_order = QPushButton("Create sales order")
                to_order.setEnabled(estimate["status"] in ("draft", "sent", "accepted"))
                to_order.clicked.connect(self.make_order)
                buttons.addWidget(to_order)
                to_invoice = QPushButton("Create invoice…")
                to_invoice.setEnabled(estimate["status"] not in ("declined", "converted"))
                to_invoice.clicked.connect(self.make_invoice)
                buttons.addWidget(to_invoice)
        if editable:
            save = QPushButton("Save")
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

        if estimate:
            self._load(estimate)
            for w in (self.customer, self.date, self.expiry, self.reference, self.memo):
                w.setEnabled(editable)
        elif prefill:
            self._prefill(prefill)
        else:
            for _ in range(3):
                self.lines.add_line()

    def _customer(self) -> Optional[dict]:
        return next((c for c in self.customers if c["id"] == self.customer.currentData()), None)

    def _customer_changed(self) -> None:
        c = self._customer()
        self.lines.set_customer_tax_code(c.get("tax_code_id") if c else None)

    def _load(self, e: dict) -> None:
        self.customer.setCurrentIndex(max(0, self.customer.findData(e["customer_id"])))
        set_date(self.date, e["estimate_date"])
        if e.get("expiry_date"):
            set_date(self.expiry, e["expiry_date"])
        self.reference.setText(e.get("reference") or "")
        self.memo.setText(e.get("memo") or "")
        for l in e["lines"]:
            self.lines.add_line(l["item_id"], l["description"], l["quantity"], l["unit_price"], l["tax_code_id"])
        colour = STATUS_COLOURS.get(e["status"], GREY)
        text = f"<b style='color:{colour}'>{e['status'].upper()}</b> &nbsp; Total {fmt_money(e['total'])}"
        if e.get("source_filename"):
            text += f" &nbsp; from {esc(e['source_filename'])}"
        self.status.setText(text)

    def _prefill(self, p: dict) -> None:
        if p.get("customer_id"):
            self.customer.setCurrentIndex(max(0, self.customer.findData(p["customer_id"])))
        if p.get("estimate_date"):
            set_date(self.date, p["estimate_date"])
        self.reference.setText(p.get("reference") or "")
        for l in p.get("lines", []):
            self.lines.add_line(l.get("item_id"), l["description"], l["quantity"], l["unit_price"])

    def body(self) -> dict:
        return {
            "customer_id": self.customer.currentData(),
            "estimate_date": get_date(self.date).isoformat(),
            "expiry_date": get_date(self.expiry).isoformat(),
            "reference": self.reference.text().strip() or None,
            "memo": self.memo.text().strip() or None,
            "lines": self.lines.lines(),
        }

    def save(self) -> bool:
        body = self.body()
        if body["customer_id"] is None:
            show_error(self, ValueError("Choose a customer."))
            return False
        if not body["lines"]:
            show_error(self, ValueError("Add at least one line."))
            return False
        try:
            if self.estimate:
                self.saved = self.api.put(f"/api/estimates/{self.estimate['id']}", body)
            else:
                self.saved = self.api.post("/api/estimates", body)
        except ApiError as exc:
            show_error(self, exc)
            return False
        self.accept()
        return True

    def mark(self, status: str) -> None:
        try:
            self.saved = self.api.post(f"/api/estimates/{self.estimate['id']}/status", {"status": status})
        except ApiError as exc:
            show_error(self, exc)
            return
        self.accept()

    def make_invoice(self) -> None:
        """Invoice all of it, or part (a deposit or a stage of the work)."""
        from client.ui.sales2 import PartInvoiceDialog

        dlg = PartInvoiceDialog(self.api, "estimate", self.estimate, self)
        if dlg.exec():
            self.invoice = dlg.invoice
            self.accept()

    def make_order(self) -> None:
        if not confirm(self, "Create sales order",
                       f"Turn estimate {self.estimate['number']} into a sales order?\n"
                       "You can then invoice it in parts as the work is done."):
            return
        try:
            self.order = self.api.post(f"/api/estimates/{self.estimate['id']}/sales-order")
        except ApiError as exc:
            show_error(self, exc, "Could not create the sales order")
            return
        self.accept()


class EstimatesPanel(ListPanel):
    new_permission = "estimates.edit"
    title = "Estimates"
    new_label = "New estimate"
    inactive_toggle = False

    def __init__(self, api: ApiClient, parent=None, open_invoice=None, open_order=None) -> None:
        self.open_invoice = open_invoice
        self.open_order = open_order
        super().__init__(api, parent)

    def columns(self):
        return [
            Column("Number", lambda r: r["number"]),
            Column("Date", lambda r: fmt_date(r["estimate_date"])),
            Column("Customer", lambda r: r["customer_name"], stretch=True),
            Column("Reference", lambda r: r.get("reference") or ""),
            Column("Total", lambda r: fmt_money(r["total"]), RIGHT),
            Column("Status", lambda r: r["status"].capitalize(), color=lambda r: STATUS_COLOURS.get(r["status"])),
        ]

    def add_buttons(self, layout):
        imp = QPushButton("Import quote PDF…")
        imp.clicked.connect(self.import_pdf)
        layout.addWidget(imp)

    def load(self):
        return self.api.get("/api/estimates")

    def _after(self, dlg: EstimateDialog) -> None:
        self.refresh()
        if dlg.invoice and self.open_invoice:
            self.open_invoice(dlg.invoice)
        if dlg.order and self.open_order:
            self.open_order(dlg.order)

    def on_new(self):
        dlg = EstimateDialog(self.api, None, self)
        if dlg.exec():
            self._after(dlg)

    def on_edit(self, row):
        dlg = EstimateDialog(self.api, self.api.get(f"/api/estimates/{row['id']}"), self)
        dlg.exec()
        self._after(dlg)

    def import_pdf(self):
        from client.ui.pdf_import import import_quote_pdf

        if import_quote_pdf(self, self.api):
            self.refresh()
