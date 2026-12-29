"""Chart of accounts and GCT codes."""

from __future__ import annotations

from typing import Optional

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from client.ui.country import w as _w
from client.api_client import ApiClient, ApiError
from client.ui.common import (
    RIGHT,
    Column,
    ListPanel,
    date_edit,
    fmt_date,
    fmt_money,
    fmt_rate,
    get_date,
    show_error,
)

TYPE_LABELS = {"asset": "Asset", "liability": "Liability", "equity": "Equity",
               "income": "Income", "expense": "Expense"}


def nice(key: str) -> str:
    return key.replace("_", " ").capitalize()


class AccountDialog(QDialog):
    def __init__(self, api: ApiClient, account: Optional[dict] = None, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.account = account
        self.setWindowTitle("Edit account" if account else "New account")
        self.types = api.get("/api/account-types")

        self.code = QLineEdit()
        self.name = QLineEdit()
        self.type = QComboBox()
        for key in self.types:
            self.type.addItem(TYPE_LABELS[key], key)
        self.subtype = QComboBox()
        self.description = QPlainTextEdit()
        self.description.setFixedHeight(60)
        from client.ui.currency import currency_combo

        self.currency = currency_combo(api, (account or {}).get("currency"))
        self.subtype.currentIndexChanged.connect(self._currency_allowed)
        self.active = QCheckBox("Active")
        self.active.setChecked(True)
        self.type.currentIndexChanged.connect(self._fill_subtypes)

        form = QFormLayout()
        form.addRow("Code *", self.code)
        form.addRow("Name *", self.name)
        form.addRow("Type", self.type)
        form.addRow("Detail type", self.subtype)
        form.addRow("Currency", self.currency)
        form.addRow("Description", self.description)
        form.addRow("", self.active)
        if account and account.get("system_key"):
            note = QLabel("The app posts to this account automatically, so its type is fixed.")
            note.setWordWrap(True)
            form.addRow("", note)

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)

        if account:
            self.code.setText(account["code"])
            self.name.setText(account["name"])
            self.type.setCurrentIndex(self.type.findData(account["type"]))
            self._fill_subtypes()
            self.subtype.setCurrentIndex(self.subtype.findData(account["subtype"]))
            self.currency.setCurrentIndex(max(0, self.currency.findData(account.get("currency"))))
            self.description.setPlainText(account.get("description") or "")
            self.active.setChecked(account["is_active"])
            if account.get("system_key"):
                self.type.setEnabled(False)
                self.subtype.setEnabled(False)
                self.active.setEnabled(False)
        else:
            self._fill_subtypes()
        self._currency_allowed()

    def _currency_allowed(self, *_a) -> None:
        ok = self.subtype.currentData() in ("bank", "cash")
        self.currency.setEnabled(ok)
        if not ok:
            self.currency.setCurrentIndex(0)

    def _fill_subtypes(self) -> None:
        self.subtype.clear()
        for key in self.types[self.type.currentData()]:
            self.subtype.addItem(nice(key), key)

    def save(self) -> None:
        body = {
            "code": self.code.text().strip(),
            "name": self.name.text().strip(),
            "type": self.type.currentData(),
            "subtype": self.subtype.currentData(),
            "description": self.description.toPlainText().strip() or None,
            "currency": self.currency.currentData() if self.currency.isEnabled() else None,
            "is_active": self.active.isChecked(),
        }
        try:
            if self.account:
                self.api.put(f"/api/accounts/{self.account['id']}", body)
            else:
                self.api.post("/api/accounts", body)
        except ApiError as exc:
            show_error(self, exc)
            return
        self.accept()


class AccountsPanel(ListPanel):
    new_permission = "accounts.edit"
    title = "Chart of Accounts"
    new_label = "New account"

    def columns(self):
        return [
            Column("Code", lambda r: r["code"]),
            Column("Name", lambda r: r["name"], stretch=True),
            Column("Type", lambda r: TYPE_LABELS[r["type"]]),
            Column("Detail type", lambda r: nice(r["subtype"])),
            Column("Balance", lambda r: fmt_money(r.get("balance")), RIGHT),
        ]

    def load(self):
        return self.api.get("/api/accounts", include_inactive=self.show_inactive.isChecked() or None)

    def on_new(self):
        if AccountDialog(self.api, None, self).exec():
            self.refresh()

    def on_edit(self, row):
        if AccountDialog(self.api, row, self).exec():
            self.refresh()


class TaxRateDialog(QDialog):
    def __init__(self, api: ApiClient, tax_code: dict, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.tax_code = tax_code
        self.setWindowTitle(f"New rate for {tax_code['code']}")
        self.date = date_edit()
        self.rate = QDoubleSpinBox()
        self.rate.setRange(0, 99.99)
        self.rate.setDecimals(2)
        self.rate.setSuffix(" %")
        history = "\n".join(f"{fmt_date(r['effective_from'])}:  {fmt_rate(r['rate'])}" for r in tax_code["rates"])
        form = QFormLayout()
        form.addRow("Rate history", QLabel(history))
        form.addRow("New rate starts on", self.date)
        form.addRow("New rate", self.rate)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Documents dated on or after the start date use the new rate;\n"
                                "earlier documents keep the old one."))
        layout.addLayout(form)
        layout.addWidget(buttons)

    def save(self) -> None:
        try:
            self.api.post(f"/api/tax-codes/{self.tax_code['id']}/rates",
                          {"effective_from": get_date(self.date).isoformat(), "rate": f"{self.rate.value():.2f}"})
        except ApiError as exc:
            show_error(self, exc)
            return
        self.accept()


class TaxCodeDialog(QDialog):
    def __init__(self, api: ApiClient, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.setWindowTitle(_w("New GCT code"))
        self.code = QLineEdit()
        self.code.setMaxLength(10)
        self.name = QLineEdit()
        self.kind = QComboBox()
        for key, label in (("taxable", "Taxable"), ("zero", "Zero-rated"), ("exempt", "Exempt")):
            self.kind.addItem(label, key)
        self.rate = QDoubleSpinBox()
        self.rate.setRange(0, 99.99)
        self.rate.setSuffix(" %")
        self.date = date_edit()
        form = QFormLayout()
        form.addRow("Code *", self.code)
        form.addRow("Name *", self.name)
        form.addRow("Kind", self.kind)
        form.addRow("Rate", self.rate)
        form.addRow("Rate starts on", self.date)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)

    def save(self) -> None:
        try:
            self.api.post("/api/tax-codes", {
                "code": self.code.text().strip(), "name": self.name.text().strip(),
                "kind": self.kind.currentData(), "rate": f"{self.rate.value():.2f}",
                "effective_from": get_date(self.date).isoformat()})
        except ApiError as exc:
            show_error(self, exc)
            return
        self.accept()


class TaxCodesPanel(ListPanel):
    new_permission = "tax.edit"

    @property
    def title(self):
        return _w("GCT Codes")

    new_label = "New code"
    inactive_toggle = False
    searchable = False

    def columns(self):
        kinds = {"taxable": "Taxable", "zero": "Zero-rated", "exempt": "Exempt"}
        return [
            Column("Code", lambda r: r["code"]),
            Column("Name", lambda r: r["name"], stretch=True),
            Column("Kind", lambda r: kinds[r["kind"]]),
            Column("Rate today", lambda r: fmt_rate(r["current_rate"]) if r["current_rate"] is not None else "—", RIGHT),
            Column("Next change", lambda r: self._next_change(r)),
        ]

    @staticmethod
    def _next_change(r):
        from datetime import date

        future = [x for x in r["rates"] if date.fromisoformat(x["effective_from"]) > date.today()]
        return f"{fmt_rate(future[0]['rate'])} from {fmt_date(future[0]['effective_from'])}" if future else ""

    def add_buttons(self, layout: QHBoxLayout) -> None:
        b = QPushButton("Add rate change…")
        b.clicked.connect(self._add_rate)
        layout.addWidget(b)

    def load(self):
        return self.api.get("/api/tax-codes")

    def on_new(self):
        if TaxCodeDialog(self.api, self).exec():
            self.refresh()

    def on_edit(self, row):
        if TaxRateDialog(self.api, row, self).exec():
            self.refresh()

    def _add_rate(self):
        row = self.selected()
        if row:
            self.on_edit(row)
