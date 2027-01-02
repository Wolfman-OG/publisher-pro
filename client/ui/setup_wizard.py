"""First-run wizard: company details and the first administrator."""

from __future__ import annotations

import logging

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QPushButton,
    QComboBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QVBoxLayout,
    QWizard,
    QWizardPage,
)

from client.api_client import ApiClient, ApiError
from client.ui import ICON_PATH
from shared import APP_NAME
from client.ui.widgets import show_password_toggle
from shared.schemas import check_password_strength, normalise_username
from client.ui.common import BLUE, GREEN, GREY, RED

log = logging.getLogger(__name__)

MONTHS = ["January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December"]
CURRENCIES = ["JMD", "USD", "TTD", "BBD", "GYD", "XCD", "CAD", "GBP"]
# code, name, home currency, what the tax number is called, an example
COUNTRIES = [("JM", "Jamaica", "JMD", "TRN", "123-456-789 (optional)"),
             ("TT", "Trinidad and Tobago", "TTD", "BIR file number", "optional"),
             ("BB", "Barbados", "BBD", "TIN", "optional"),
             ("GY", "Guyana", "GYD", "TIN", "optional")]


def country_combo(on_change) -> QComboBox:
    """Choosing the country sets the home currency and what the tax number is called."""
    combo = QComboBox()
    combo.setObjectName("country")
    for code, name, *_ in COUNTRIES:
        combo.addItem(name, code)
    combo.currentIndexChanged.connect(lambda i: on_change(COUNTRIES[i]))
    return combo


class WelcomePage(QWizardPage):
    def __init__(self) -> None:
        super().__init__()
        self.setTitle(f"Welcome to {APP_NAME}")
        text = QLabel(
            "This short setup creates your company file and the administrator "
            "account you will use to log in.<br><br>"
            "You can change company details later. Keep the administrator "
            "password somewhere safe: it cannot be recovered."
        )
        text.setWordWrap(True)
        self.connect_button = QPushButton("This computer connects to Publisher Pro on another computer…")
        self.connect_button.setFlat(True)
        self.connect_button.setStyleSheet(f"color: {BLUE}; text-align: left;")
        from PySide6.QtWidgets import QCheckBox

        self.accept_box = QCheckBox("I have read and accept the licence agreement")
        self.accept_box.toggled.connect(self.completeChanged)
        read = QPushButton("Read the licence agreement…")
        read.setFlat(True)
        read.setStyleSheet(f"color: {BLUE}; text-align: left;")
        read.clicked.connect(self.read_agreement)
        layout = QVBoxLayout(self)
        layout.addWidget(text)
        layout.addSpacing(12)
        layout.addWidget(read)
        layout.addWidget(self.accept_box)
        layout.addStretch(1)
        layout.addWidget(self.connect_button)

    def read_agreement(self) -> None:
        from client.ui.updates import TextDialog, legal_text

        TextDialog("Licence agreement", legal_text("LICENSE_AGREEMENT.txt"), self).exec()

    def isComplete(self) -> bool:  # noqa: N802 - Qt naming
        return self.accept_box.isChecked()


class CompanyPage(QWizardPage):
    def __init__(self, industries: list | None = None) -> None:
        super().__init__()
        self.setTitle("Company details")
        self.setSubTitle("These appear on estimates, invoices and reports.")
        self.name = QLineEdit()
        self.name.setObjectName("company_name")
        self.trn = QLineEdit()
        self.trn.setObjectName("trn")
        self.trn.setPlaceholderText("123-456-789 (optional)")
        self.address = QPlainTextEdit()
        self.address.setFixedHeight(64)
        self.phone = QLineEdit()
        self.email = QLineEdit()
        self.currency = QComboBox()
        self.currency.addItems(CURRENCIES)
        self.fy_month = QComboBox()
        self.fy_month.addItems(MONTHS)
        self.trn_label = QLabel("TRN")
        self.country = country_combo(self._country_changed)

        form = QFormLayout(self)
        form.addRow("Company name *", self.name)
        form.addRow("Country", self.country)
        self.industry = None
        if industries:   # Stage 15c: a ready start for the kind of business
            from client.ui.industries import IndustryPicker

            self.industry = IndustryPicker(industries)
            form.addRow("Kind of business", self.industry)
        form.addRow(self.trn_label, self.trn)
        form.addRow("Address", self.address)
        form.addRow("Phone", self.phone)
        form.addRow("Email", self.email)
        form.addRow("Home currency", self.currency)
        form.addRow("Financial year starts", self.fy_month)
        self.registerField("company_name*", self.name)

    def values(self) -> dict:
        return {
            "name": self.name.text().strip(),
            "trn": self.trn.text().strip() or None,
            "address": self.address.toPlainText().strip() or None,
            "phone": self.phone.text().strip() or None,
            "email": self.email.text().strip() or None,
            "currency": self.currency.currentText(),
            "country": self.country.currentData(),
            "fiscal_year_start_month": self.fy_month.currentIndex() + 1,
            **(self.industry.values() if self.industry else {}),
        }

    def _country_changed(self, c) -> None:
        self.currency.setCurrentText(c[2])
        self.trn_label.setText(c[3])
        self.trn.setPlaceholderText(c[4])

    def validatePage(self) -> bool:
        trn = self.trn.text().replace("-", "").replace(" ", "")
        if self.country.currentData() == "JM" and trn and not (trn.isdigit() and len(trn) == 9):
            QMessageBox.warning(self, "Check TRN", "The TRN must be 9 digits.")
            return False
        return True


class AdminPage(QWizardPage):
    def __init__(self) -> None:
        super().__init__()
        self.setTitle("Administrator account")
        self.setSubTitle("This user can do everything, including adding other users later.")
        self.full_name = QLineEdit()
        self.full_name.setObjectName("full_name")
        self.username = QLineEdit("admin")
        self.username.setObjectName("admin_username")
        self.password = QLineEdit()
        self.password.setObjectName("admin_password")
        self.confirm = QLineEdit()
        self.confirm.setObjectName("admin_confirm")
        self.show_password = show_password_toggle(self.password, self.confirm)
        hint = QLabel("At least 8 characters, with a letter and a number.")
        hint.setStyleSheet(f"color: {GREY};")
        # Live feedback: says exactly what is wrong while typing.
        self.status = QLabel()
        self.status.setObjectName("password_status")
        self.status.setWordWrap(True)

        form = QFormLayout(self)
        form.addRow("Your name *", self.full_name)
        form.addRow("Username *", self.username)
        form.addRow("Password *", self.password)
        form.addRow("Confirm password *", self.confirm)
        form.addRow("", self.show_password)
        form.addRow("", hint)
        form.addRow("", self.status)
        # Not registered as "mandatory" fields: Qt treats a mandatory field as
        # incomplete while it still holds its starting value, which kept the
        # button disabled when the pre-filled username "admin" was kept.
        # isComplete() below decides instead.
        self.registerField("full_name", self.full_name)
        self.registerField("admin_username", self.username)
        self.registerField("admin_password", self.password)

        for field in (self.full_name, self.username, self.password, self.confirm):
            field.textChanged.connect(self.update_status)
            field.textChanged.connect(self.completeChanged)
        self.update_status()

    def isComplete(self) -> bool:  # noqa: N802 - Qt naming
        """Enables "Create company" once every box is filled in and valid."""
        return bool(self.full_name.text().strip()) and not self.problem()

    def values(self) -> dict:
        return {
            "username": self.username.text().strip(),
            "full_name": self.full_name.text().strip(),
            "password": self.password.text(),
        }

    def problem(self) -> str:
        """The first thing wrong on this page, or "" if all is well."""
        if not self.full_name.text().strip():
            return "Enter your name."
        try:
            normalise_username(self.username.text())
        except ValueError as exc:
            return str(exc)
        try:
            check_password_strength(self.password.text())
        except ValueError as exc:
            return str(exc)
        if self.password.text() != self.confirm.text():
            return "The two passwords do not match."
        return ""

    def update_status(self) -> None:
        if not (self.password.text() or self.confirm.text()):
            self.status.clear()
            return
        problem = self.problem()
        if problem:
            self.status.setText(problem)
            self.status.setStyleSheet(f"color: {RED};")
        else:
            self.status.setText("\u2713 Everything is OK. Click Create company.")
            self.status.setStyleSheet(f"color: {GREEN};")

    def validatePage(self) -> bool:
        problem = self.problem()
        if problem:
            log.info("Setup admin page not accepted: %s", problem)
            QMessageBox.warning(self, "Check details", problem)
            return False
        return True


class SetupWizard(QWizard):
    def __init__(self, api: ApiClient, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.setWindowTitle(f"Set up {APP_NAME}")
        self.setWindowIcon(QIcon(str(ICON_PATH)))
        self.setWizardStyle(QWizard.ModernStyle)
        self.setMinimumSize(600, 540)
        from client.ui.industries import fetch_industries

        self.company_page = CompanyPage(fetch_industries(api))
        self.admin_page = AdminPage()
        self.connect_requested = False
        welcome = WelcomePage()
        welcome.connect_button.clicked.connect(self._connect_instead)
        self.welcome_page = welcome
        self.addPage(welcome)
        self.addPage(self.company_page)
        self.addPage(self.admin_page)
        self.setButtonText(QWizard.FinishButton, "Create company")
        self.created_username = ""

    def _connect_instead(self) -> None:
        self.connect_requested = True
        self.reject()

    def accept(self) -> None:
        try:
            self.api.setup(self.company_page.values(), self.admin_page.values())
        except ApiError as exc:
            log.warning("Setup failed: %s", exc.message)
            QMessageBox.critical(self, "Setup failed", exc.message)
            return
        self.created_username = self.admin_page.values()["username"].lower()
        super().accept()
