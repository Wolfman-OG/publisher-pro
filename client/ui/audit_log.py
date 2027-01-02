"""Audit log viewer: who did what, and when."""

from __future__ import annotations

import json
from datetime import date, timedelta

from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from client.ui.common import (rich, Column, ListPanel, date_edit, esc, get_date, parse_datetime, GREY, RED)

ENTITIES = [("", "Everything"), ("invoice", "Invoices"), ("payment", "Payments"), ("estimate", "Estimates"),
            ("journal", "Journal entries"), ("customer", "Customers"), ("item", "Items"), ("account", "Accounts"),
            ("tax_code", "GCT codes"), ("user", "Users and logins"), ("backup", "Backups"),
            ("settings", "Settings"), ("company", "Company")]
ACTIONS = {"create": "Added", "update": "Changed", "post": "Posted", "void": "Voided", "login": "Logged in",
           "login_failed": "Failed login", "password": "Password", "backup": "Backup", "restore": "Restore",
           "export": "Copied out"}


def when(entry: dict) -> str:
    return parse_datetime(entry["at"]).astimezone().strftime("%d %b %Y  %H:%M:%S")


class AuditEntryDialog(QDialog):
    def __init__(self, entry: dict, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Audit entry")
        self.resize(640, 360)
        header = QLabel(f"<b>{esc(entry['summary'])}</b><br>{when(entry)} &nbsp; by "
                        f"<b>{esc(entry.get('username') or '—')}</b> &nbsp; "
                        f"({ACTIONS.get(entry['action'], entry['action'])}, {esc(entry['entity'])})")
        header.setWordWrap(True)
        layout = QVBoxLayout(self)
        layout.addWidget(header)
        details = entry.get("details") or {}
        changed = {k: v for k, v in details.items() if isinstance(v, list) and len(v) == 2}
        if changed:
            table = QTableWidget(len(changed), 3)
            table.setHorizontalHeaderLabels(["Field", "Before", "After"])
            table.verticalHeader().setVisible(False)
            table.setEditTriggers(QAbstractItemView.NoEditTriggers)
            table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
            for r, (field, (old, new)) in enumerate(changed.items()):
                for c, text in enumerate([field.replace("_", " "), "" if old is None else str(old),
                                          "" if new is None else str(new)]):
                    table.setItem(r, c, QTableWidgetItem(text))
            layout.addWidget(table)
        other = {k: v for k, v in details.items() if k not in changed}
        if other:
            layout.addWidget(rich(esc(json.dumps(other, indent=1))))
        layout.addStretch(1)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        layout.addWidget(close)


class AuditLogPanel(ListPanel):
    title = "Audit Log"
    inactive_toggle = False

    def __init__(self, api, parent=None) -> None:
        self.date_from = date_edit(date.today() - timedelta(days=30))
        self.date_to = date_edit()
        self.entity = QComboBox()
        for key, label in ENTITIES:
            self.entity.addItem(label, key)
        super().__init__(api, parent)
        self.new_button.hide()
        self.edit_button.setText("Show details")
        filters = QHBoxLayout()
        filters.addWidget(QLabel("From"))
        filters.addWidget(self.date_from)
        filters.addWidget(QLabel("to"))
        filters.addWidget(self.date_to)
        filters.addWidget(QLabel("Show"))
        filters.addWidget(self.entity)
        filters.addStretch(1)
        note = QLabel("Entries can't be changed or deleted.")
        note.setStyleSheet(f"color: {GREY};")
        filters.addWidget(note)
        self.layout().insertLayout(1, filters)
        for w in (self.date_from, self.date_to):
            w.dateChanged.connect(self.refresh)
        self.entity.currentIndexChanged.connect(self.refresh)

    def columns(self):
        return [
            Column("When", when),
            Column("Who", lambda r: r.get("username") or ""),
            Column("Action", lambda r: ACTIONS.get(r["action"], r["action"]),
                   color=lambda r: RED if r["action"] in ("void", "login_failed", "restore") else None),
            Column("What", lambda r: r["summary"], stretch=True),
        ]

    def load(self):
        if not hasattr(self, "date_to"):
            return []
        return self.api.get("/api/audit", date_from=get_date(self.date_from).isoformat(),
                            date_to=get_date(self.date_to).isoformat(), entity=self.entity.currentData() or None)

    def on_edit(self, row):
        AuditEntryDialog(row, self).exec()
