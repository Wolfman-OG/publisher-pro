"""Trial balance report."""

from __future__ import annotations

from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from client.api_client import ApiClient, ApiError
from client.ui.common import GREEN, RED, RIGHT, date_edit, fmt_date, fmt_money, get_date, show_error


class TrialBalancePanel(QWidget):
    def __init__(self, api: ApiClient, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.as_of = date_edit()
        run = QPushButton("Run report")
        run.clicked.connect(self.refresh)
        top = QHBoxLayout()
        top.addWidget(QLabel("<h2>Trial Balance</h2>"))
        top.addStretch(1)
        top.addWidget(QLabel("As of"))
        top.addWidget(self.as_of)
        top.addWidget(run)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Code", "Account", "Debit", "Credit"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.status = QLabel()

        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self.table)
        layout.addWidget(self.status)
        self.refresh()

    def refresh(self, *_args) -> None:
        try:
            data = self.api.get("/api/reports/trial-balance", as_of=get_date(self.as_of).isoformat())
        except ApiError as exc:
            show_error(self, exc, "Could not run report")
            return
        rows = data["rows"]
        self.table.setRowCount(len(rows) + 1)
        bold = QFont()
        bold.setBold(True)
        for r, row in enumerate(rows):
            for c, text in enumerate([row["code"], row["name"], fmt_money(row["debit"], True),
                                      fmt_money(row["credit"], True)]):
                item = QTableWidgetItem(text)
                if c >= 2:
                    item.setTextAlignment(RIGHT)
                self.table.setItem(r, c, item)
        last = len(rows)
        for c, text in enumerate(["", "Total", fmt_money(data["total_debit"]), fmt_money(data["total_credit"])]):
            item = QTableWidgetItem(text)
            item.setFont(bold)
            if c >= 2:
                item.setTextAlignment(RIGHT)
            self.table.setItem(last, c, item)
        balanced = data["total_debit"] == data["total_credit"]
        self.status.setText(
            f"<span style='color:{GREEN if balanced else RED}'>"
            f"{'In balance' if balanced else 'OUT OF BALANCE'}</span> as of {fmt_date(data['as_of'])}"
        )
