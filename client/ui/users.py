"""Users and roles (administrators only)."""

from __future__ import annotations

from typing import Optional

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
)

from client.api_client import ApiClient, ApiError
from client.ui.common import rich, GREY, RED, Column, ListPanel, esc, fmt_date, show_error
from client.ui.widgets import show_password_toggle

ROLE_LABELS = {"admin": "Administrator", "accountant": "Accountant", "sales": "Sales clerk", "viewer": "Viewer"}


class UserDialog(QDialog):
    def __init__(self, api: ApiClient, user: Optional[dict] = None, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.user = user
        self.saved: Optional[dict] = None
        self.setWindowTitle(f"User {user['username']}" if user else "New user")
        self.setMinimumWidth(480)
        self.roles = {r["role"]: r for r in api.get("/api/roles")}

        self.username = QLineEdit()
        self.full_name = QLineEdit()
        self.role = QComboBox()
        for key, label in ROLE_LABELS.items():
            self.role.addItem(label, key)
        self.role.currentIndexChanged.connect(self._describe)
        self.can = QLabel()
        self.can.setWordWrap(True)
        self.can.setStyleSheet(f"color: {GREY};")
        self.password = QLineEdit()
        self.active = QCheckBox("Active (can log in)")
        self.active.setChecked(True)

        form = QFormLayout()
        form.addRow("Username *", self.username)
        form.addRow("Full name *", self.full_name)
        form.addRow("Role", self.role)
        form.addRow("", self.can)
        if user is None:
            form.addRow("Temporary password *", self.password)
            form.addRow("", show_password_toggle(self.password))
            hint = QLabel("They choose their own password the first time they log in.")
            hint.setStyleSheet(f"color: {GREY};")
            form.addRow("", hint)
        else:
            form.addRow("", self.active)
            reset = QPushButton("Reset password…")
            reset.clicked.connect(self.reset_password)
            form.addRow("Password", reset)
            last = fmt_date((user.get("last_login_at") or "")[:10]) or "never"
            form.addRow("Last login", QLabel(last))

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)

        if user:
            self.username.setText(user["username"])
            self.username.setEnabled(False)
            self.full_name.setText(user["full_name"])
            self.role.setCurrentIndex(self.role.findData(user["role"]))
            self.active.setChecked(user["is_active"])
        else:
            self.role.setCurrentIndex(self.role.findData("sales"))
        self._describe()

    def _describe(self) -> None:
        info = self.roles.get(self.role.currentData())
        if info:
            self.can.setText("Can " + "; ".join(info["can"]) + ".")

    def save(self) -> None:
        try:
            if self.user:
                self.saved = self.api.put(f"/api/users/{self.user['id']}", {
                    "full_name": self.full_name.text().strip(), "role": self.role.currentData(),
                    "is_active": self.active.isChecked()})
            else:
                self.saved = self.api.post("/api/users", {
                    "username": self.username.text().strip(), "full_name": self.full_name.text().strip(),
                    "role": self.role.currentData(), "password": self.password.text()})
        except ApiError as exc:
            show_error(self, exc)
            return
        self.accept()

    def reset_password(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle(f"Reset password for {self.user['username']}")
        pw = QLineEdit()
        form = QFormLayout(dlg)
        form.addRow(rich(f"Give {esc(self.user['full_name'])} a temporary password. "
                           "They must choose their own when they next log in."))
        form.addRow("Temporary password", pw)
        form.addRow("", show_password_toggle(pw))
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        form.addRow(buttons)
        if not dlg.exec():
            return
        try:
            self.api.post(f"/api/users/{self.user['id']}/reset-password", {"password": pw.text()})
        except ApiError as exc:
            show_error(self, exc, "Could not reset the password")
            return
        from PySide6.QtWidgets import QMessageBox

        QMessageBox.information(self, "Password reset", f"{self.user['username']}'s password has been reset.")


class UsersPanel(ListPanel):
    new_permission = "users.manage"
    title = "Users"
    new_label = "New user"
    inactive_toggle = False

    def columns(self):
        return [
            Column("Username", lambda r: r["username"]),
            Column("Name", lambda r: r["full_name"], stretch=True),
            Column("Role", lambda r: ROLE_LABELS.get(r["role"], r["role"])),
            Column("Status", lambda r: "Active" if r["is_active"] else "Disabled",
                   color=lambda r: None if r["is_active"] else RED),
            Column("Must change password", lambda r: "Yes" if r["must_change_password"] else ""),
            Column("Last login", lambda r: fmt_date((r.get("last_login_at") or "")[:10])),
        ]

    def load(self):
        return self.api.get("/api/users")

    def on_new(self):
        if UserDialog(self.api, None, self).exec():
            self.refresh()

    def on_edit(self, row):
        if UserDialog(self.api, row, self).exec():
            self.refresh()
