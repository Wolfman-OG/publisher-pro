"""Custom fields: Company > Custom Fields to define them, and the extra rows
they add to the customer, supplier and item forms."""

from __future__ import annotations

from datetime import date
from typing import Optional

from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from client.api_client import ApiClient, ApiError
from client.ui.common import GREY, show_error

KINDS = [("text", "Text"), ("number", "Number"), ("date", "Date (YYYY-MM-DD)"), ("choice", "A list of choices")]
WHERE = [("customer", "Customers"), ("vendor", "Suppliers"), ("item", "Items")]


class CustomFieldsEditor:
    """Adds a row to a QFormLayout for each active custom field."""

    def __init__(self, api: ApiClient, applies_to: str, form: QFormLayout, values: Optional[dict] = None) -> None:
        self.widgets: dict[str, QWidget] = {}
        try:
            self.fields = api.get("/api/custom-fields", applies_to=applies_to)
        except ApiError:
            self.fields = []
        values = values or {}
        for f in self.fields:
            key = str(f["id"])
            current = values.get(key, "")
            if f["kind"] == "choice":
                w = QComboBox()
                w.addItem("", "")
                for c in f["choices"]:
                    w.addItem(c, c)
                w.setCurrentIndex(max(0, w.findData(current)))
            else:
                w = QLineEdit(str(current))
                if f["kind"] == "date":
                    w.setPlaceholderText("YYYY-MM-DD")
                elif f["kind"] == "number":
                    w.setPlaceholderText("0")
            self.widgets[key] = w
            form.addRow(f["name"], w)

    def values(self) -> dict:
        out = {}
        for key, w in self.widgets.items():
            out[key] = w.currentData() if isinstance(w, QComboBox) else w.text().strip()
        return out


class CustomFieldDialog(QDialog):
    def __init__(self, api: ApiClient, field: Optional[dict] = None, applies_to: str = "customer", parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.field = field
        self.setWindowTitle("Edit custom field" if field else "New custom field")
        f = field or {"applies_to": applies_to, "name": "", "kind": "text", "choices": [], "is_active": True}
        self.where = QComboBox()
        for k, label in WHERE:
            self.where.addItem(label, k)
        self.where.setCurrentIndex(self.where.findData(f["applies_to"]))
        self.where.setEnabled(field is None)
        self.name = QLineEdit(f["name"])
        self.name.setPlaceholderText("For example: Parish")
        self.kind = QComboBox()
        for k, label in KINDS:
            self.kind.addItem(label, k)
        self.kind.setCurrentIndex(self.kind.findData(f["kind"]))
        self.choices = QPlainTextEdit("\n".join(f["choices"]))
        self.choices.setPlaceholderText("One choice per line")
        self.choices.setFixedHeight(90)
        self.kind.currentIndexChanged.connect(lambda *_: self.choices.setEnabled(self.kind.currentData() == "choice"))
        self.choices.setEnabled(f["kind"] == "choice")
        self.active = QCheckBox("Active (show it on the forms)")
        self.active.setChecked(f["is_active"])
        form = QFormLayout(self)
        form.addRow("Add to", self.where)
        form.addRow("Name *", self.name)
        form.addRow("Kind", self.kind)
        form.addRow("Choices", self.choices)
        form.addRow("", self.active)
        box = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        box.accepted.connect(self.save)
        box.rejected.connect(self.reject)
        form.addRow(box)

    def save(self) -> None:
        body = {"applies_to": self.where.currentData(), "name": self.name.text().strip(), "kind": self.kind.currentData(),
                "choices": [c for c in self.choices.toPlainText().splitlines() if c.strip()],
                "is_active": self.active.isChecked(), "position": (self.field or {}).get("position", 0)}
        try:
            if self.field:
                self.api.put(f"/api/custom-fields/{self.field['id']}", body)
            else:
                self.api.post("/api/custom-fields", body)
        except ApiError as exc:
            show_error(self, exc)
            return
        self.accept()


class CustomFieldsDialog(QDialog):
    def __init__(self, api: ApiClient, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.setWindowTitle("Custom fields")
        self.resize(640, 380)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["On", "Name", "Kind", "Status"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.doubleClicked.connect(self.edit)
        add = QPushButton("New field…")
        add.clicked.connect(self.add)
        edit = QPushButton("Edit…")
        edit.clicked.connect(self.edit)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        hint = QLabel("Extra fields for your customers, suppliers or items, such as Parish, Account manager or "
                      "Shelf. They appear on the forms and are searchable. Turn a field off rather than "
                      "losing what's been entered in it.")
        hint.setWordWrap(True)
        hint.setStyleSheet(f"color: {GREY};")
        bottom = QHBoxLayout()
        bottom.addWidget(add)
        bottom.addWidget(edit)
        bottom.addStretch(1)
        bottom.addWidget(close)
        layout = QVBoxLayout(self)
        layout.addWidget(hint)
        layout.addWidget(self.table, 1)
        layout.addLayout(bottom)
        self.refresh()

    def refresh(self) -> None:
        self.fields = self.api.get("/api/custom-fields", include_inactive=True)
        where, kinds = dict(WHERE), dict(KINDS)
        self.table.setRowCount(len(self.fields))
        for r, f in enumerate(self.fields):
            kind = kinds[f["kind"]] + (f": {', '.join(f['choices'])}" if f["kind"] == "choice" else "")
            for c, v in enumerate((where[f["applies_to"]], f["name"], kind, "Active" if f["is_active"] else "Off")):
                self.table.setItem(r, c, QTableWidgetItem(v))

    def add(self) -> None:
        if CustomFieldDialog(self.api, None, parent=self).exec():
            self.refresh()

    def edit(self, *_a) -> None:
        r = self.table.currentRow()
        if 0 <= r < len(self.fields) and CustomFieldDialog(self.api, self.fields[r], parent=self).exec():
            self.refresh()
