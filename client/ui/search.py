"""Search everything from one box: names, numbers, references, cheques, amounts."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPushButton,
                               QTableWidget, QTableWidgetItem, QVBoxLayout)

from client.api_client import ApiClient, ApiError
from client.ui.common import GREY, RIGHT, fmt_date, fmt_money, show_error


class SearchDialog(QDialog):
    def __init__(self, api: ApiClient, text: str = "", parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.setWindowTitle("Search")
        self.resize(900, 520)
        self.box = QLineEdit(text)
        self.box.setPlaceholderText("Name, phone, document number, reference, cheque number or amount…")
        self.box.setClearButtonEnabled(True)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(300)
        self.timer.timeout.connect(self.run)
        self.box.textChanged.connect(lambda *_: self.timer.start())
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Found", "Details", "Date", "Amount", "Type"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.doubleClicked.connect(self.open_selected)
        h = self.table.horizontalHeader()
        for c in range(5):
            h.setSectionResizeMode(c, QHeaderView.Stretch if c == 1 else QHeaderView.ResizeToContents)
        self.count = QLabel()
        self.count.setStyleSheet(f"color: {GREY};")
        open_btn = QPushButton("Open")
        open_btn.clicked.connect(self.open_selected)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        bottom = QHBoxLayout()
        bottom.addWidget(self.count, 1)
        bottom.addWidget(open_btn)
        bottom.addWidget(close)
        layout = QVBoxLayout(self)
        layout.addWidget(self.box)
        layout.addWidget(self.table, 1)
        layout.addLayout(bottom)
        self.results: list[dict] = []
        if text:
            self.run()

    def run(self) -> None:
        q = self.box.text().strip()
        try:
            self.results = self.api.get("/api/search", q=q) if len(q) >= 2 else []
        except ApiError as exc:
            show_error(self, exc, "Search failed")
            return
        self.table.setRowCount(len(self.results))
        for r, row in enumerate(self.results):
            for c, v in enumerate((row["title"], row.get("detail") or "", fmt_date(row.get("date")),
                                   fmt_money(row["amount"]) if row.get("amount") else "", row["label"])):
                item = QTableWidgetItem(v)
                if c == 3:
                    item.setTextAlignment(RIGHT)
                self.table.setItem(r, c, item)
        self.count.setText(f"{len(self.results)} found" if q else "")

    def open_selected(self, *_a) -> None:
        from client.ui.reports import open_document

        r = self.table.currentRow()
        if 0 <= r < len(self.results):
            row = self.results[r]
            if not open_document(self, self.api, row["type"], row["id"]):
                show_error(self, ValueError(f"Open the {row['label'].lower()} from its own list."), row["title"])
