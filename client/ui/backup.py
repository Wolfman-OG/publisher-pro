"""Backup and restore."""

from __future__ import annotations

import base64
from pathlib import Path

from PySide6.QtCore import QTime, Qt
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QInputDialog,
    QLabel,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTimeEdit,
)

from client.api_client import ApiError
from client.ui.common import (GREY, RIGHT, Column, ListPanel, parse_datetime, show_error, GREEN, RED)

KINDS = {"manual": "Made by you", "scheduled": "Automatic", "before-restore": "Safety copy before a restore",
         "uploaded": "Copied in from a file", "pre-upgrade": "Before an app upgrade"}


def nice_size(n: int) -> str:
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:,.0f} {unit}" if unit == "bytes" else f"{n:,.1f} {unit}"
        n /= 1024
    return str(n)


class BackupPanel(ListPanel):
    new_permission = "backup.create"
    title = "Backup and Restore"
    new_label = "Back up now"
    inactive_toggle = False
    searchable = False

    def columns(self):
        return [
            Column("Made", lambda r: parse_datetime(r["created_at"]).astimezone().strftime("%d %b %Y  %H:%M")),
            Column("Kind", lambda r: KINDS.get(r["kind"], r["kind"])),
            Column("File", lambda r: r["name"], stretch=True),
            Column("Size", lambda r: nice_size(r["size"]), RIGHT),
        ]

    def add_buttons(self, layout):
        from client.ui.common import can

        self.edit_button.setText("Save a copy…")
        restore = QPushButton("Restore…")
        restore.clicked.connect(self.restore)
        layout.addWidget(restore)
        upload = QPushButton("Restore from a file…")
        upload.clicked.connect(self.restore_from_file)
        layout.addWidget(upload)
        for b in (restore, upload):
            if not can(self.api, "backup.restore"):
                b.setEnabled(False)
                b.setToolTip("Only an administrator can restore")
        schedule = QPushButton("Automatic backups…")
        schedule.clicked.connect(self.edit_schedule)
        layout.addWidget(schedule)
        note = QLabel("Keep a copy somewhere other than this computer, such as a USB drive.")
        note.setStyleSheet(f"color: {GREY};")
        layout.addWidget(note)

    def load(self):
        self._show_schedule()
        return self.api.get("/api/backups")

    def _show_schedule(self) -> None:
        try:
            s = self.api.get("/api/backups/schedule")
        except ApiError:
            return
        if not hasattr(self, "schedule_label"):
            self.schedule_label = QLabel()
            self.layout().insertWidget(1, self.schedule_label)
        if not s["enabled"]:
            text = f"<span style='color:{RED}'>Automatic backups are off.</span>"
        else:
            nxt = parse_datetime(s["next_run"]).astimezone().strftime("%d %b %Y at %H:%M") if s["next_run"] else ""
            text = f"Automatic backup every day at {s['time']}, keeping the last {s['keep']}. Next: {nxt}."
            if s.get("last_result"):
                ok = s["last_result"].startswith("OK")
                text += (f" &nbsp; Last: <span style='color:{GREEN if ok else RED}'>"
                         f"{'succeeded' if ok else s['last_result']}</span>")
        self.schedule_label.setText(text)

    def edit_schedule(self) -> None:
        from client.ui.common import can

        dlg = ScheduleDialog(self.api, can(self.api, "settings.manage"), self)
        if dlg.exec():
            self.refresh()

    def on_new(self):
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            made = self.api.post("/api/backups")
        except ApiError as exc:
            QApplication.restoreOverrideCursor()
            show_error(self, exc, "Backup failed")
            return
        QApplication.restoreOverrideCursor()
        self.refresh()
        QMessageBox.information(self, "Backup", f"Backup made: {made['name']}")

    def on_edit(self, row):
        target, _ = QFileDialog.getSaveFileName(self, "Save a copy of the backup", str(Path.home() / row["name"]),
                                                "Backups (*.dump)")
        if not target:
            return
        try:
            Path(target).write_bytes(self.api.get_bytes(f"/api/backups/{row['name']}"))
        except (ApiError, OSError) as exc:
            show_error(self, exc, "Could not save the copy")
            return
        QMessageBox.information(self, "Backup", f"Copy saved to {target}")

    def restore(self, row=None):
        row = row or self.selected()
        if not row:
            show_error(self, ValueError("Select a backup first."), "Restore")
            return
        word, ok = QInputDialog.getText(
            self, "Restore backup",
            f"This replaces ALL current data with the backup made "
            f"{self.columns()[0].value(row)}.\nA safety copy of the current data is made first.\n\n"
            "Type RESTORE to continue:")
        if not ok or word.strip().upper() != "RESTORE":
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            result = self.api.post(f"/api/backups/{row['name']}/restore")
        except ApiError as exc:
            QApplication.restoreOverrideCursor()
            show_error(self, exc, "Restore failed")
            return
        QApplication.restoreOverrideCursor()
        QMessageBox.information(
            self, "Restore complete",
            f"The data has been restored.\nSafety copy of the previous data: {result['safety_backup']}\n\n"
            "Close and reopen the app, then log in again.")
        QApplication.quit()

    def restore_from_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose a backup file", str(Path.home()), "Backups (*.dump)")
        if not path:
            return
        try:
            data = Path(path).read_bytes()
            uploaded = self.api.post("/api/backups/upload", {"filename": Path(path).name,
                                                             "content_base64": base64.b64encode(data).decode()})
        except (ApiError, OSError) as exc:
            show_error(self, exc, "Could not use that file")
            return
        self.refresh()
        self.restore(uploaded)


class ScheduleDialog(QDialog):
    def __init__(self, api, editable: bool, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.setWindowTitle("Automatic backups")
        s = api.get("/api/backups/schedule")
        self.enabled = QCheckBox("Make a backup automatically every day")
        self.enabled.setChecked(s["enabled"])
        self.time = QTimeEdit(QTime.fromString(s["time"], "HH:mm"))
        self.time.setDisplayFormat("HH:mm")
        self.keep = QSpinBox()
        self.keep.setRange(1, 365)
        self.keep.setValue(s["keep"])
        self.keep.setSuffix(" backups")
        form = QFormLayout(self)
        form.addRow(self.enabled)
        form.addRow("Time of day", self.time)
        form.addRow("Keep the last", self.keep)
        note = QLabel("If the computer is off at that time, the backup is made when it's next on.\n"
                      "Backups you make yourself are never deleted automatically.")
        note.setStyleSheet(f"color: {GREY};")
        form.addRow(note)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        if not editable:
            for w in (self.enabled, self.time, self.keep, buttons.button(QDialogButtonBox.Save)):
                w.setEnabled(False)
            form.addRow(QLabel("Only an administrator can change this."))

    def save(self) -> None:
        try:
            self.api.put("/api/backups/schedule", {"enabled": self.enabled.isChecked(),
                                                   "time": self.time.time().toString("HH:mm"),
                                                   "keep": self.keep.value()})
        except ApiError as exc:
            show_error(self, exc)
            return
        self.accept()
