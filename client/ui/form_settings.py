"""Company > Form Settings: logo, colour and wording on printed forms."""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel,
                               QLineEdit, QPlainTextEdit, QPushButton, QVBoxLayout)

from client.api_client import ApiClient, ApiError
from client.ui.common import show_error


class FormSettingsDialog(QDialog):
    def __init__(self, api: ApiClient, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.setWindowTitle("Form settings")
        self.setMinimumWidth(620)
        s = api.get("/api/settings/forms")
        self.logo_b64: Optional[str] = None      # a new logo chosen here
        self.remove_logo = False
        self.current_logo = s.get("logo_png")
        self.logo = QLabel()
        self.logo.setFixedSize(260, 90)
        self.logo.setAlignment(Qt.AlignCenter)
        self.logo.setStyleSheet("border: 1px dashed #aaa; background: white;")
        choose = QPushButton("Choose logo…")
        choose.clicked.connect(self.choose_logo)
        remove = QPushButton("Remove")
        remove.clicked.connect(self.clear_logo)
        self.accent = s["accent"]
        self.colour = QPushButton()
        self.colour.setFixedWidth(120)
        self.colour.clicked.connect(self.pick_colour)
        self.invoice_footer = QLineEdit(s.get("invoice_footer") or "")
        self.invoice_footer.setPlaceholderText("Thank you for your business. Please quote the invoice number with your payment.")
        self.estimate_footer = QLineEdit(s.get("estimate_footer") or "")
        self.estimate_footer.setPlaceholderText("Prices are valid until the date shown.")
        self.payment = QPlainTextEdit(s.get("payment_instructions") or "")
        self.payment.setPlaceholderText("For example:\nNCB Half Way Tree, account 123456789 (JMD)\nCheques payable to …")
        self.payment.setFixedHeight(80)
        self.codes = QCheckBox("Show item codes on forms")
        self.codes.setChecked(s.get("show_item_codes", True))
        logo_row = QHBoxLayout()
        logo_row.addWidget(self.logo)
        side = QVBoxLayout()
        side.addWidget(choose)
        side.addWidget(remove)
        side.addStretch(1)
        logo_row.addLayout(side)
        logo_row.addStretch(1)
        form = QFormLayout()
        form.addRow("Logo", logo_row)
        form.addRow("Colour", self.colour)
        form.addRow("Invoice footer", self.invoice_footer)
        form.addRow("Estimate footer", self.estimate_footer)
        form.addRow("How to pay\n(on invoices and statements)", self.payment)
        form.addRow("", self.codes)
        preview = QPushButton("Preview…")
        preview.clicked.connect(self.preview)
        save = QPushButton("Save")
        save.setDefault(True)
        save.clicked.connect(self.save)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        bottom = QHBoxLayout()
        bottom.addWidget(preview)
        bottom.addStretch(1)
        bottom.addWidget(save)
        bottom.addWidget(cancel)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addLayout(bottom)
        self._show_logo(self.current_logo)
        self._show_colour()

    def _show_logo(self, b64: Optional[str]) -> None:
        if not b64:
            self.logo.setPixmap(QPixmap())
            self.logo.setText("No logo")
            return
        pix = QPixmap()
        pix.loadFromData(base64.b64decode(b64))
        self.logo.setPixmap(pix.scaled(self.logo.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def _show_colour(self) -> None:
        self.colour.setText(self.accent)
        text = "white" if QColor(self.accent).lightness() < 140 else "black"
        self.colour.setStyleSheet(f"background: {self.accent}; color: {text};")

    def choose_logo(self, path: Optional[str] = None) -> None:
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Choose your logo", str(Path.home()),
                                                  "Pictures (*.png *.jpg *.jpeg *.gif *.bmp)")
        if not path:
            return
        data = Path(path).read_bytes()
        self.logo_b64 = base64.b64encode(data).decode()
        self.remove_logo = False
        self._show_logo(self.logo_b64)

    def clear_logo(self) -> None:
        self.logo_b64, self.remove_logo = None, True
        self._show_logo(None)

    def pick_colour(self) -> None:
        c = QColorDialog.getColor(QColor(self.accent), self, "Form colour")
        if c.isValid():
            self.accent = c.name()
            self._show_colour()

    def body(self) -> dict:
        return {"accent": self.accent, "invoice_footer": self.invoice_footer.text(),
                "estimate_footer": self.estimate_footer.text(), "payment_instructions": self.payment.toPlainText(),
                "show_item_codes": self.codes.isChecked(), "logo_base64": self.logo_b64,
                "remove_logo": self.remove_logo}

    def preview(self) -> None:
        from client.ui.pdf_viewer import PdfViewerDialog

        try:
            data = self.api.post_bytes("/api/settings/forms/preview", self.body())
        except ApiError as exc:
            show_error(self, exc, "Could not make the preview")
            return
        PdfViewerDialog("Sample invoice", data, "sample invoice.pdf", self).exec()

    def save(self) -> None:
        try:
            self.api.put("/api/settings/forms", self.body())
        except ApiError as exc:
            show_error(self, exc)
            return
        self.accept()
