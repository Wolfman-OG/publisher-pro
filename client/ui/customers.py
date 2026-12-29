"""Customers."""

from __future__ import annotations

from typing import Optional

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLineEdit,
    QPlainTextEdit,
    QSpinBox,
    QVBoxLayout,
)

from client.ui.country import w as _w
from client.api_client import ApiClient, ApiError
from client.ui.common import RIGHT, Column, ListPanel, fill_combo, fmt_money, show_error, tax_label


class CustomerDialog(QDialog):
    def __init__(self, api: ApiClient, customer: Optional[dict] = None, parent=None,
                 name: str = "") -> None:
        super().__init__(parent)
        self.api = api
        self.customer = customer
        self.saved: Optional[dict] = None
        self.setWindowTitle("Edit customer" if customer else "New customer")
        self.setMinimumWidth(460)

        self.name = QLineEdit(name)
        self.contact = QLineEdit()
        self.email = QLineEdit()
        self.phone = QLineEdit()
        self.address = QPlainTextEdit()
        self.address.setFixedHeight(64)
        self.trn = QLineEdit()
        self.trn.setPlaceholderText("123-456-789 (optional)")
        self.terms = QSpinBox()
        self.terms.setRange(0, 365)
        self.terms.setValue(30)
        self.terms.setSuffix(" days")
        self.tax = QComboBox()
        fill_combo(self.tax, api.get("/api/tax-codes"), tax_label, blank="Use each item's tax code")
        self.price_level = QComboBox()
        fill_combo(self.price_level, [l for l in api.get("/api/price-levels") if l["is_active"]
                                      or (customer and l["id"] == customer.get("price_level_id"))],
                   lambda l: l["name"], blank="Normal prices")
        from client.ui.currency import currency_combo

        self.currency = currency_combo(api, (customer or {}).get("currency"))
        self.notes = QPlainTextEdit()
        self.notes.setFixedHeight(50)
        self.active = QCheckBox("Active")
        self.active.setChecked(True)

        form = QFormLayout()
        form.addRow("Name *", self.name)
        form.addRow("Contact person", self.contact)
        form.addRow("Email", self.email)
        form.addRow("Phone", self.phone)
        form.addRow("Address", self.address)
        form.addRow(_w("TRN"), self.trn)
        form.addRow("Payment terms", self.terms)
        form.addRow("Tax code", self.tax)
        form.addRow("Price level", self.price_level)
        form.addRow("Currency", self.currency)
        form.addRow("Notes", self.notes)
        from client.ui.custom_fields import CustomFieldsEditor

        self.custom = CustomFieldsEditor(api, "customer", form, (customer or {}).get("custom"))
        form.addRow("", self.active)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        if customer:
            from client.ui.attachments import attachments_button

            buttons.addButton(attachments_button(api, "customer", customer["id"], customer["name"], self),
                              QDialogButtonBox.ResetRole)
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)

        if customer:
            self.name.setText(customer["name"])
            self.contact.setText(customer.get("contact_name") or "")
            self.email.setText(customer.get("email") or "")
            self.phone.setText(customer.get("phone") or "")
            self.address.setPlainText(customer.get("address") or "")
            self.trn.setText(customer.get("trn") or "")
            self.terms.setValue(customer.get("terms_days", 30))
            self.tax.setCurrentIndex(max(0, self.tax.findData(customer.get("tax_code_id"))))
            self.notes.setPlainText(customer.get("notes") or "")
            self.price_level.setCurrentIndex(max(0, self.price_level.findData(customer.get("price_level_id"))))
            self.active.setChecked(customer["is_active"])

    def body(self) -> dict:
        def opt(text: str):
            return text.strip() or None

        return {
            "name": self.name.text().strip(),
            "contact_name": opt(self.contact.text()),
            "email": opt(self.email.text()),
            "phone": opt(self.phone.text()),
            "address": opt(self.address.toPlainText()),
            "trn": opt(self.trn.text()),
            "terms_days": self.terms.value(),
            "tax_code_id": self.tax.currentData(),
            "price_level_id": self.price_level.currentData(),
            "currency": self.currency.currentData(),
            "notes": opt(self.notes.toPlainText()),
            "custom": self.custom.values(),
            "is_active": self.active.isChecked(),
        }

    def save(self) -> None:
        try:
            if self.customer:
                self.saved = self.api.put(f"/api/customers/{self.customer['id']}", self.body())
            else:
                self.saved = self.api.post("/api/customers", self.body())
        except ApiError as exc:
            show_error(self, exc)
            return
        self.accept()


class CustomersPanel(ListPanel):
    new_permission = "lists.edit"
    title = "Customers"
    new_label = "New customer"

    def columns(self):
        return [
            Column("Name", lambda r: r["name"], stretch=True),
            Column("Contact", lambda r: r.get("contact_name") or ""),
            Column("Phone", lambda r: r.get("phone") or ""),
            Column("Email", lambda r: r.get("email") or ""),
            Column("Currency", lambda r: r.get("currency") or ""),
            Column("Owes (own currency)", lambda r: fmt_money(r.get("foreign_balance"), blank_zero=True)
                   if r.get("currency") else "", RIGHT),
            Column("Balance owing", lambda r: fmt_money(r.get("balance"), blank_zero=True), RIGHT),
        ]

    def add_buttons(self, layout):
        from PySide6.QtWidgets import QPushButton

        statement = QPushButton("Statement…")
        statement.clicked.connect(self.statement)
        credits = QPushButton("Credits and refunds…")
        credits.clicked.connect(self.credits)
        layout.addWidget(statement)
        layout.addWidget(credits)

    def statement(self):
        from client.ui.sales2 import StatementDialog

        row = self.selected()
        StatementDialog(self.api, row["id"] if row else None, self).exec()

    def credits(self):
        from client.ui.sales2 import CustomerCreditsDialog

        row = self.selected()
        dlg = CustomerCreditsDialog(self.api, row["id"] if row else None, self)
        dlg.exec()
        if dlg.changed:
            self.refresh()

    def load(self):
        return self.api.get("/api/customers", include_inactive=self.show_inactive.isChecked() or None)

    def on_new(self):
        if CustomerDialog(self.api, None, self).exec():
            self.refresh()

    def on_edit(self, row):
        if CustomerDialog(self.api, row, self).exec():
            self.refresh()
