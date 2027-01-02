"""File > Import Lists: customers, suppliers or items from a CSV or Excel file."""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Optional

from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout,
                               QHeaderView, QLabel, QMessageBox, QPushButton, QRadioButton, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget, QGridLayout, QGroupBox)

from client.api_client import ApiClient, ApiError
from client.ui.common import (GREEN, GREY, RED, show_error, AMBER)

KINDS = [("customer", "Customers"), ("vendor", "Suppliers"), ("item", "Items")]


class ImportDialog(QDialog):
    def __init__(self, api: ApiClient, parent=None, kind: str = "customer") -> None:
        super().__init__(parent)
        self.api = api
        self.setWindowTitle("Import a list")
        self.resize(980, 640)
        self.data_b64: Optional[str] = None
        self.filename = ""
        self.preview_data: Optional[dict] = None
        self.outcome: Optional[dict] = None
        self.kind = QComboBox()
        for k, label in KINDS:
            self.kind.addItem(label, k)
        self.kind.setCurrentIndex(self.kind.findData(kind))
        self.kind.currentIndexChanged.connect(lambda *_: self.load_preview(None))
        self.file_label = QLabel("No file chosen")
        choose = QPushButton("Choose file…")
        choose.clicked.connect(lambda: self.choose())
        top = QHBoxLayout()
        top.addWidget(QLabel("Import"))
        top.addWidget(self.kind)
        top.addWidget(QLabel("from"))
        top.addWidget(self.file_label, 1)
        top.addWidget(choose)
        self.mapping_box = QGroupBox("Which column holds what")
        self.mapping_grid = QGridLayout(self.mapping_box)
        self.combos: dict[str, QComboBox] = {}
        self.table = QTableWidget(0, 0)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.skip = QRadioButton("Skip names already in the app")
        self.skip.setChecked(True)
        self.update_mode = QRadioButton("Update them from the file")
        refresh = QPushButton("Check again")
        refresh.clicked.connect(lambda: self.load_preview(self.mapping()))
        self.go = QPushButton("Import")
        self.go.setDefault(True)
        self.go.setEnabled(False)
        self.go.clicked.connect(self.run)
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        bottom = QHBoxLayout()
        bottom.addWidget(self.skip)
        bottom.addWidget(self.update_mode)
        bottom.addStretch(1)
        bottom.addWidget(refresh)
        bottom.addWidget(self.go)
        bottom.addWidget(close)
        hint = QLabel("Use a CSV or Excel file with a row of headings, for example a list exported from "
                      "QuickBooks or a spreadsheet. Nothing is saved until you click Import; if any row has a "
                      "problem, nothing is imported.")
        hint.setWordWrap(True)
        hint.setStyleSheet(f"color: {GREY};")
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(hint)
        layout.addWidget(self.mapping_box)
        layout.addWidget(QLabel("Preview (first 200 rows):"))
        layout.addWidget(self.table, 1)
        layout.addWidget(self.status)
        layout.addLayout(bottom)

    def choose(self, path: Optional[str] = None) -> None:
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Choose the file", str(Path.home()),
                                                  "Spreadsheets (*.csv *.xlsx *.txt)")
            if not path:
                return
        try:
            self.data_b64 = base64.b64encode(Path(path).read_bytes()).decode()
        except OSError as exc:
            show_error(self, exc, "Could not read the file")
            return
        self.filename = Path(path).name
        self.file_label.setText(self.filename)
        self.load_preview(None)

    def mapping(self) -> dict:
        return {f: c.currentData() for f, c in self.combos.items() if c.currentData()}

    def load_preview(self, mapping: Optional[dict]) -> None:
        if not self.data_b64:
            return
        try:
            p = self.api.post(f"/api/import/{self.kind.currentData()}/preview",
                              {"filename": self.filename, "content_base64": self.data_b64, "mapping": mapping})
        except ApiError as exc:
            show_error(self, exc, "Could not read the file")
            return
        self.preview_data = p
        # Mapping combos
        while self.mapping_grid.count():
            w = self.mapping_grid.takeAt(0).widget()
            if w:
                w.deleteLater()
        self.combos = {}
        for i, f in enumerate(p["fields"]):
            combo = QComboBox()
            combo.addItem("(not in the file)", None)
            for h in p["headings"]:
                combo.addItem(h, h)
            combo.setCurrentIndex(max(0, combo.findData(p["mapping"].get(f["key"]))))
            label = f["label"] + (" *" if f["key"] in p["required"] else "")
            self.mapping_grid.addWidget(QLabel(label), i // 4, (i % 4) * 2)
            self.mapping_grid.addWidget(combo, i // 4, (i % 4) * 2 + 1)
            self.combos[f["key"]] = combo
        # Preview rows
        labels = {f["key"]: f["label"] for f in p["fields"]}
        keys = [k for k in labels if k in p["mapping"] or k in (mapping or {})]
        self.table.clear()
        self.table.setColumnCount(len(keys) + 2)
        self.table.setHorizontalHeaderLabels(["Row", "Status"] + [labels[k] for k in keys])
        self.table.setRowCount(len(p["rows"]))
        colours = {"new": GREEN, "exists": AMBER, "error": RED}
        words = {"new": "New", "exists": "Already in the app", "error": "Problem"}
        for r, row in enumerate(p["rows"]):
            vals = row["values"]
            custom = vals.get("custom", {})
            cells = [str(row["row"]), words[row["status"]] + (f": {row['problem']}" if row["problem"] else "")]
            for k in keys:
                v = custom.get(k.split(":", 1)[1], "") if k.startswith("custom:") else vals.get(k, "")
                cells.append(str(v))
            for c, v in enumerate(cells):
                item = QTableWidgetItem(v)
                if c == 1:
                    item.setForeground(QColor(colours[row["status"]]))
                self.table.setItem(r, c, item)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        new = sum(1 for r in p["rows"] if r["status"] == "new")
        exists = sum(1 for r in p["rows"] if r["status"] == "exists")
        bad = sum(1 for r in p["rows"] if r["status"] == "error")
        if p.get("problem"):
            self.status.setText(f"<span style='color:{RED}'>{p['problem']}</span>")
        else:
            self.status.setText(f"{p['row_count']} rows: {new} new, {exists} already in the app"
                                + (f", <span style='color:{RED}'>{bad} with a problem</span>" if bad else ""))
        self.go.setEnabled(not p.get("problem") and bad == 0)

    def run(self) -> None:
        try:
            self.outcome = self.api.post(f"/api/import/{self.kind.currentData()}", {
                "filename": self.filename, "content_base64": self.data_b64, "mapping": self.mapping(),
                "mode": "update" if self.update_mode.isChecked() else "skip"})
        except ApiError as exc:
            show_error(self, exc, "Could not import")
            return
        r = self.outcome
        if r["errors"]:
            show_error(self, ValueError("Nothing was imported. " + "; ".join(
                f"row {e['row']}: {e['problem']}" for e in r["errors"][:5])), "Problems in the file")
            return
        QMessageBox.information(self, "Imported", f"{r['added']} added, {r['updated']} updated, "
                                                  f"{r['skipped']} skipped.")
        self.accept()
