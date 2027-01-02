"""Login screen."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QPushButton,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
)

from client.api_client import ApiClient, ApiError
from client.ui import ICON_PATH
from client.ui.widgets import show_password_toggle
from shared import APP_NAME
from client.ui.common import BLUE, GREEN, RED


class LoginDialog(QDialog):
    def __init__(self, api: ApiClient, company_name: str = "", username: str = "", parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.setWindowTitle(f"Log in — {APP_NAME}")
        self.setWindowIcon(QIcon(str(ICON_PATH)))
        self.setMinimumWidth(380)

        logo = QLabel()
        logo.setPixmap(QPixmap(str(ICON_PATH)).scaled(56, 56, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        logo.setAlignment(Qt.AlignCenter)

        title = QLabel(f"<h2>{APP_NAME}</h2>")
        title.setAlignment(Qt.AlignCenter)
        subtitle = QLabel(company_name or "")
        self.subtitle_label = subtitle
        subtitle.setAlignment(Qt.AlignCenter)
        subtitle.setObjectName("subtitle")
        subtitle.setTextFormat(Qt.PlainText)

        self.username = QLineEdit(username)
        self.username.setObjectName("username")
        self.password = QLineEdit()
        self.password.setObjectName("password")
        self.show_password = show_password_toggle(self.password)

        # Company picker, shown when there is more than one company.
        from PySide6.QtCore import QSettings
        from PySide6.QtWidgets import QComboBox

        from shared import APP_ID

        self.settings = QSettings(APP_ID, "client")
        self.company = QComboBox()
        self.company.setObjectName("company")
        try:
            companies = api.companies()
        except ApiError:
            companies = [{"id": "main", "name": company_name or "Main company"}]
        for c in companies:
            self.company.addItem(c["name"], c["id"])
        last = self.settings.value("login/company", api.company_id)
        self.company.setCurrentIndex(max(0, self.company.findData(last)))
        self.company.currentIndexChanged.connect(self._company_changed)

        form = QFormLayout()
        self.company_label = QLabel("Company")
        form.addRow(self.company_label, self.company)
        form.addRow("Username", self.username)
        self._show_company_row()
        form.addRow("Password", self.password)
        form.addRow("", self.show_password)

        self.error = QLabel()
        self.error.setObjectName("error")
        self.error.setStyleSheet(f"color: {RED};")
        self.error.setWordWrap(True)
        self.error.hide()

        self.forgot = QPushButton("Forgot password?")
        self.forgot.setFlat(True)
        self.forgot.setStyleSheet(f"color: {BLUE}; text-align: left;")
        self.forgot.setCursor(Qt.PointingHandCursor)
        self.forgot.clicked.connect(self.forgot_password)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Log in")
        buttons.accepted.connect(self.try_login)
        buttons.rejected.connect(self.reject)
        self.buttons = buttons

        layout = QVBoxLayout(self)
        layout.addWidget(logo)
        layout.addWidget(title)
        layout.addWidget(subtitle)
        layout.addSpacing(8)
        layout.addLayout(form)
        layout.addWidget(self.error)
        from client.ui.network import server_label

        self.server_button = QPushButton(f"Server: {server_label(api)}  ·  Connect to another computer…")
        self.server_button.setFlat(True)
        self.server_button.setStyleSheet(f"color: {BLUE}; text-align: left;")
        self.server_button.setCursor(Qt.PointingHandCursor)
        self.server_button.clicked.connect(self.connect_other)
        links = QVBoxLayout()
        links.setSpacing(0)
        links.addWidget(self.forgot, 0, Qt.AlignLeft)
        links.addWidget(self.server_button, 0, Qt.AlignLeft)
        layout.addLayout(links)
        layout.addWidget(buttons)

        if self.company.count() > 1:
            subtitle.setText(self.company.currentText())
        (self.password if username else self.username).setFocus()

    def connect_other(self) -> None:
        from client.ui.network import ConnectDialog, server_label

        if not ConnectDialog(self.api, self).exec():
            return
        self.server_button.setText(f"Server: {server_label(self.api)}  ·  Connect to another computer…")
        self.company.blockSignals(True)
        self.company.clear()
        try:
            for c in self.api.companies():
                self.company.addItem(c["name"], c["id"])
        except ApiError as exc:
            self.show_error(exc.message)
        self.company.blockSignals(False)
        self._company_changed()

    def _show_company_row(self) -> None:
        many = self.company.count() > 1
        self.company_label.setVisible(many)
        self.company.setVisible(many)

    def _company_changed(self) -> None:
        self._show_company_row()
        self.subtitle_label.setText(self.company.currentText())
        self.error.hide()

    def forgot_password(self) -> None:
        self.api.company_id = self.company.currentData() or "main"
        dlg = ForgotPasswordDialog(self.api, self.username.text().strip() or "admin", self)
        if dlg.exec():
            self.username.setText(dlg.username.text().strip().lower())
            self.password.clear()
            self.password.setFocus()
            self.error.setStyleSheet(f"color: {GREEN};")
            self.error.setText("Password changed. Log in with your new password.")
            self.error.show()

    def show_error(self, message: str) -> None:
        self.error.setStyleSheet(f"color: {RED};")
        self.error.setText(message)
        self.error.show()

    def try_login(self) -> None:
        username = self.username.text().strip()
        password = self.password.text()
        if not username or not password:
            self.show_error("Enter your username and password.")
            return
        self.api.company_id = self.company.currentData() or "main"
        try:
            self.api.login(username, password)
            self.settings.setValue("login/company", self.api.company_id)
        except ApiError as exc:
            self.password.clear()
            self.password.setFocus()
            self.show_error(exc.message)
            return
        self.accept()


RESET_HELPER = "/opt/publisher-pro/bin/reset-password"


def is_local(api: ApiClient) -> bool:
    from urllib.parse import urlparse

    return (urlparse(api.base_url).hostname or "") in ("127.0.0.1", "localhost", "::1")


def run_reset_windows(username: str, password: str, company_id: str = "main", runner=None) -> tuple[bool, str]:
    """Windows asks for administrator permission (UAC), then the password is reset. The new password
    goes through a temporary file only this Windows account can read, deleted straight after."""
    import os
    import tempfile

    from client import elevate

    fd, path = tempfile.mkstemp(prefix="publisher-pro-", suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(password)
    try:
        kwargs = {"runner": runner} if runner else {}
        code, out = elevate.run_server_elevated(["reset-password", username, company_id, "--password-file", path],
                                                **kwargs)
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass
    if code == 0:
        return True, out.splitlines()[-1] if out else "Password reset"
    if code == elevate.CANCELLED:
        return False, "Administrator permission was not given, so nothing was changed."
    return False, (out.splitlines() or ["The password could not be reset."])[-1]


def run_reset(username: str, password: str, company_id: str = "main") -> tuple[bool, str]:
    """Ask for the computer's administrator password (Mint: pkexec; Windows: UAC), then reset."""
    import shutil
    import subprocess

    from pathlib import Path

    from shared.platform_paths import WINDOWS

    if WINDOWS:
        return run_reset_windows(username, password, company_id)

    if shutil.which("pkexec") is None or not Path(RESET_HELPER).exists():
        return False, ("Password reset is not available on this computer. "
                       "Reinstall Publisher Pro to add it.")
    try:
        result = subprocess.run(["pkexec", RESET_HELPER, username, company_id], input=password + "\n", text=True,
                                capture_output=True, timeout=300)
    except subprocess.TimeoutExpired:
        return False, "No answer from the password prompt. Try again."
    if result.returncode == 0:
        return True, result.stdout.strip()
    if result.returncode in (126, 127):
        return False, "The computer's administrator password was not entered, so nothing was changed."
    return False, (result.stderr.strip().splitlines() or ["The password could not be reset."])[-1]


class ForgotPasswordDialog(QDialog):
    """Reset a forgotten password on the computer where Publisher Pro is installed.
    Mint asks for this computer's administrator password first."""

    def __init__(self, api: ApiClient, username: str = "admin", parent=None, runner=run_reset) -> None:
        super().__init__(parent)
        from client.ui.widgets import show_password_toggle
        from shared.schemas import check_password_strength, normalise_username

        self.api = api
        self.runner = runner
        self._check_password = check_password_strength
        self._check_username = normalise_username
        self.setWindowTitle("Reset a forgotten password")
        self.setMinimumWidth(460)

        intro = QLabel(
            "Choose a new password. When you click <b>Reset password</b>, Linux Mint asks for "
            "<b>this computer's administrator password</b> (the one you use to install software) "
            "to confirm it's you."
        )
        intro.setWordWrap(True)
        self.username = QLineEdit(username)
        self.username.setObjectName("reset_username")
        self.new = QLineEdit()
        self.confirm = QLineEdit()
        self.show_password = show_password_toggle(self.new, self.confirm)
        self.status = QLabel()
        self.status.setWordWrap(True)

        form = QFormLayout()
        form.addRow("Username", self.username)
        form.addRow("New password", self.new)
        form.addRow("Confirm new password", self.confirm)
        form.addRow("", self.show_password)

        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.reset_button = self.buttons.button(QDialogButtonBox.Ok)
        self.reset_button.setText("Reset password")
        self.buttons.accepted.connect(self.reset)
        self.buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(intro)
        layout.addLayout(form)
        layout.addWidget(self.status)
        layout.addWidget(self.buttons)

        if not is_local(api):
            self.status.setText("This computer connects to Publisher Pro on another computer. "
                                "Ask your administrator to reset your password from Company > Users.")
            for w in (self.username, self.new, self.confirm, self.reset_button):
                w.setEnabled(False)
            return
        for w in (self.username, self.new, self.confirm):
            w.textChanged.connect(self.update_status)
        self.update_status()
        (self.new if username else self.username).setFocus()

    def problem(self) -> str:
        try:
            self._check_username(self.username.text())
            self._check_password(self.new.text())
        except ValueError as exc:
            return str(exc)
        if self.new.text() != self.confirm.text():
            return "The two passwords do not match."
        return ""

    def update_status(self) -> None:
        problem = self.problem() if (self.new.text() or self.confirm.text()) else ""
        self.status.setStyleSheet(f"color: {RED};" if problem else f"color: {GREEN};")
        self.status.setText(problem or ("\u2713 Ready to reset." if self.new.text() else ""))
        self.reset_button.setEnabled(not self.problem())

    def reset(self) -> None:
        if self.problem():
            return
        ok, message = self.runner(self.username.text().strip().lower(), self.new.text(), self.api.company_id)
        if not ok:
            self.status.setStyleSheet(f"color: {RED};")
            self.status.setText(message)
            return
        self.accept()
