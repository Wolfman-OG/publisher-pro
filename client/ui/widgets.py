"""Small reusable widgets."""

from __future__ import annotations

from PySide6.QtWidgets import QCheckBox, QLineEdit


def show_password_toggle(*fields: QLineEdit, text: str = "Show password") -> QCheckBox:
    """A checkbox that shows or hides what is typed in the given password boxes."""
    box = QCheckBox(text)
    box.setObjectName("show_password")

    def apply(checked: bool) -> None:
        mode = QLineEdit.Normal if checked else QLineEdit.Password
        for field in fields:
            field.setEchoMode(mode)

    box.toggled.connect(apply)
    apply(False)
    return box
