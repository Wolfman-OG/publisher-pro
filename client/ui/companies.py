"""Company files: create a new company, delete the current one."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QVBoxLayout,
)

from client.api_client import ApiClient, ApiError
from client.ui.common import esc, show_error
from client.ui.setup_wizard import CURRENCIES, MONTHS, country_combo
from shared import APP_ID


class NewCompanyDialog(QDialog):
    def __init__(self, api: ApiClient, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.created: Optional[dict] = None
        self.setWindowTitle("New company")
        self.setMinimumWidth(480)
        self.name = QLineEdit()
        self.trn = QLineEdit()
        self.trn.setPlaceholderText("123-456-789 (optional)")
        self.address = QPlainTextEdit()
        self.address.setFixedHeight(60)
        self.phone = QLineEdit()
        self.email = QLineEdit()
        self.currency = QComboBox()
        self.currency.addItems(CURRENCIES)
        self.fy = QComboBox()
        self.fy.addItems(MONTHS)
        self.trn_label = QLabel("TRN")
        self.country = country_combo(self._country_changed)
        intro = QLabel("A new company has its own books, users, audit log and backups. It starts with the "
                       "standard chart of accounts and the sales tax codes and payroll rules of its country, plus "
                       "what you choose for its kind of business. "
                       "You'll be its administrator, with your current username and password.")
        intro.setWordWrap(True)
        form = QFormLayout()
        form.addRow("Company name *", self.name)
        form.addRow("Country", self.country)
        from client.ui.industries import IndustryPicker, fetch_industries

        found = fetch_industries(api)
        self.industry = IndustryPicker(found) if found else None
        if self.industry:
            form.addRow("Kind of business", self.industry)
        form.addRow(self.trn_label, self.trn)
        form.addRow("Address", self.address)
        form.addRow("Phone", self.phone)
        form.addRow("Email", self.email)
        form.addRow("Home currency", self.currency)
        form.addRow("Financial year starts", self.fy)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Create company")
        buttons.accepted.connect(self.create)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(intro)
        layout.addLayout(form)
        layout.addWidget(buttons)

    def _country_changed(self, c) -> None:
        self.currency.setCurrentText(c[2])
        self.trn_label.setText(c[3])
        self.trn.setPlaceholderText(c[4])

    def create(self) -> None:
        body = {"name": self.name.text().strip(), "trn": self.trn.text().strip() or None,
                "address": self.address.toPlainText().strip() or None, "phone": self.phone.text().strip() or None,
                "email": self.email.text().strip() or None, "currency": self.currency.currentText(),
                "country": self.country.currentData(), "fiscal_year_start_month": self.fy.currentIndex() + 1,
                **(self.industry.values() if self.industry else {})}
        try:
            self.created = self.api.post("/api/companies", body, timeout=180)
        except ApiError as exc:
            show_error(self, exc, "Could not create the company")
            return
        self.accept()


def remember_company(company_id: str) -> None:
    """The login screen opens on this company next time."""
    QSettings(APP_ID, "client").setValue("login/company", company_id)


def delete_current_company(parent, api: ApiClient) -> bool:
    name = (api.company or {}).get("name", "")
    typed, ok = QInputDialog.getText(
        parent, "Delete this company",
        f"This permanently deletes {name}: its books, users and audit log.\n"
        "A final backup is kept in the first company's backups.\n\n"
        "Type the company's name to confirm:")
    if not ok:
        return False
    try:
        result = api._request("DELETE", "/api/companies/current", params={"confirm_name": typed})
    except ApiError as exc:
        show_error(parent, exc, "Could not delete the company")
        return False
    QMessageBox.information(parent, "Company deleted",
                            f"{esc(name)} was deleted. Final backup: {result['final_backup']}")
    remember_company("main")
    return True
