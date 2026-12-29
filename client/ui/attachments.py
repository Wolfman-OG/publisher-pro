"""Attachments: files kept with a customer, supplier, item or document."""

from __future__ import annotations

import base64
import tempfile
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QInputDialog, QLabel,
                               QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout)

from client.api_client import ApiClient, ApiError
from client.ui.common import GREY, RIGHT, can, confirm, show_error


def human_size(n: int) -> str:
    for unit in ("bytes", "KB", "MB"):
        if n < 1024 or unit == "MB":
            return f"{n:.0f} {unit}" if unit == "bytes" else f"{n:.1f} {unit}"
        n /= 1024
    return ""


class AttachmentsDialog(QDialog):
    def __init__(self, api: ApiClient, owner_type: str, owner_id: int, title: str, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.owner_type, self.owner_id = owner_type, owner_id
        self.changed = False
        self.setWindowTitle(f"Attachments: {title}")
        self.resize(680, 360)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["File", "Size", "Added", "Note"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.doubleClicked.connect(self.open_selected)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        allowed = can(api, "attachments.edit")
        add = QPushButton("Add file…")
        add.setEnabled(allowed)
        add.clicked.connect(lambda: self.add())
        open_btn = QPushButton("Open")
        open_btn.clicked.connect(self.open_selected)
        save = QPushButton("Save a copy…")
        save.clicked.connect(self.save_selected)
        remove = QPushButton("Remove")
        remove.setEnabled(allowed)
        remove.clicked.connect(self.remove_selected)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        hint = QLabel("Receipts, scanned bills, contracts, photos (10 MB each at most). They're kept in the "
                      "company's data, so backups include them.")
        hint.setWordWrap(True)
        hint.setStyleSheet(f"color: {GREY};")
        bottom = QHBoxLayout()
        for b in (add, open_btn, save, remove):
            bottom.addWidget(b)
        bottom.addStretch(1)
        bottom.addWidget(close)
        layout = QVBoxLayout(self)
        layout.addWidget(self.table, 1)
        layout.addWidget(hint)
        layout.addLayout(bottom)
        self.files: list[dict] = []
        self.refresh()

    def refresh(self) -> None:
        self.files = self.api.get("/api/attachments", owner_type=self.owner_type, owner_id=self.owner_id)
        self.table.setRowCount(len(self.files))
        for r, f in enumerate(self.files):
            for c, v in enumerate((f["filename"], human_size(f["size"]), (f.get("created_at") or "")[:10],
                                   f.get("note") or "")):
                item = QTableWidgetItem(v)
                if c == 1:
                    item.setTextAlignment(RIGHT)
                self.table.setItem(r, c, item)

    def add(self, path: Optional[str] = None, note: Optional[str] = None) -> None:
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Choose a file to attach", str(Path.home()))
            if not path:
                return
            note, _ok = QInputDialog.getText(self, "Note", "A note about this file (optional):")
        try:
            self.api.post("/api/attachments", {"owner_type": self.owner_type, "owner_id": self.owner_id,
                                               "filename": Path(path).name, "note": note or None,
                                               "content_base64": base64.b64encode(Path(path).read_bytes()).decode()})
        except (ApiError, OSError) as exc:
            show_error(self, exc, "Could not attach the file")
            return
        self.changed = True
        self.refresh()

    def _selected(self) -> Optional[dict]:
        r = self.table.currentRow()
        return self.files[r] if 0 <= r < len(self.files) else None

    def _fetch(self, f: dict) -> bytes:
        return self.api.get_bytes(f"/api/attachments/{f['id']}/file")

    def open_selected(self, *_a) -> None:
        f = self._selected()
        if not f:
            return
        try:
            folder = Path(tempfile.mkdtemp(prefix="publisher-pro-"))
            path = folder / f["filename"]
            path.write_bytes(self._fetch(f))
        except (ApiError, OSError) as exc:
            show_error(self, exc, "Could not open the file")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def save_selected(self) -> None:
        f = self._selected()
        if not f:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save a copy", str(Path.home() / f["filename"]))
        if path:
            try:
                Path(path).write_bytes(self._fetch(f))
            except (ApiError, OSError) as exc:
                show_error(self, exc, "Could not save the file")

    def remove_selected(self) -> None:
        f = self._selected()
        if not f or not confirm(self, "Remove attachment", f"Remove {f['filename']}?"):
            return
        try:
            self.api._request("DELETE", f"/api/attachments/{f['id']}")
        except ApiError as exc:
            show_error(self, exc, "Could not remove it")
            return
        self.changed = True
        self.refresh()


def attachments_button(api: ApiClient, owner_type: str, owner_id: Optional[int], title: str, parent) -> QPushButton:
    """A button that shows how many files are attached and opens the list."""
    button = QPushButton("Attachments…")

    def label() -> None:
        try:
            n = len(api.get("/api/attachments", owner_type=owner_type, owner_id=owner_id))
        except ApiError:
            n = 0
        button.setText(f"Attachments ({n})…" if n else "Attachments…")

    def show() -> None:
        AttachmentsDialog(api, owner_type, owner_id, title, parent).exec()
        label()

    button.clicked.connect(show)
    if owner_id is None:
        button.setEnabled(False)
        button.setToolTip("Save first, then attach files")
    else:
        label()
    return button
