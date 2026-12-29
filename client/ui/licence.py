"""Stage 13 screens: Help > Licence (who may use the app and who is signed in),
entering a licence key, and the reminder bar."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QHeaderView,
                               QLabel, QMessageBox, QPlainTextEdit, QPushButton, QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget)

from client.api_client import ApiClient, ApiError
from client.ui.common import GREEN, GREY, RED, can, esc, fmt_date, parse_datetime, rich, show_error

AMBER_BG = "#fff6dc"


class EnterLicenceDialog(QDialog):
    def __init__(self, api: ApiClient, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.result_status: Optional[dict] = None
        self.setWindowTitle("Enter licence key")
        self.resize(620, 360)
        intro = rich("Paste the licence key you received, from <b>-----BEGIN</b> to <b>END-----</b>, or open the "
                     "<b>.licence</b> file.")
        intro.setWordWrap(True)
        self.text = QPlainTextEdit()
        self.text.setPlaceholderText("-----BEGIN PUBLISHER PRO LICENCE-----\n…\n-----END PUBLISHER PRO LICENCE-----")
        self.text.setStyleSheet("font-family: monospace;")
        open_file = QPushButton("Open licence file…")
        open_file.clicked.connect(self.open_file)
        self.message = rich("")
        self.message.setWordWrap(True)
        box = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.ok = box.addButton("Use this licence", QDialogButtonBox.AcceptRole)
        box.accepted.connect(self.save)
        box.rejected.connect(self.reject)
        row = QHBoxLayout()
        row.addWidget(open_file)
        row.addStretch(1)
        lay = QVBoxLayout(self)
        lay.addWidget(intro)
        lay.addWidget(self.text, 1)
        lay.addLayout(row)
        lay.addWidget(self.message)
        lay.addWidget(box)

    def open_file(self, path: Optional[str] = None) -> None:
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Open licence file", str(Path.home()),
                                                  "Licence files (*.licence *.txt);;All files (*)")
        if path:
            try:
                self.text.setPlainText(Path(path).read_text(encoding="utf-8", errors="replace"))
            except OSError as exc:
                show_error(self, exc, "Could not open the file")

    def save(self) -> None:
        try:
            self.result_status = self.api.put("/api/licence", {"text": self.text.toPlainText()})
        except ApiError as exc:
            self.message.setText(f"<span style='color:{RED}'>{esc(exc.message)}</span>")
            return
        self.accept()


class LicenceDialog(QDialog):
    def __init__(self, api: ApiClient, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.admin = can(api, "settings.manage")
        self.setWindowTitle("Licence")
        self.resize(760, 520)
        self.summary = rich("")
        self.summary.setWordWrap(True)
        self.summary.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Signed in now", "Name", "Company", "Last active"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        for i, mode in enumerate((QHeaderView.ResizeToContents, QHeaderView.Stretch, QHeaderView.Stretch,
                                  QHeaderView.ResizeToContents)):
            self.table.horizontalHeader().setSectionResizeMode(i, mode)
        self.note = QLabel()
        self.note.setWordWrap(True)
        self.note.setStyleSheet(f"color: {GREY};")
        self.enter = QPushButton("Enter licence key…")
        self.enter.clicked.connect(self.enter_key)
        self.sign_out = QPushButton("Sign out selected")
        self.sign_out.clicked.connect(self.sign_out_selected)
        self.remove = QPushButton("Remove licence")
        self.remove.clicked.connect(self.remove_licence)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        for b in (self.enter, self.sign_out, self.remove):
            b.setVisible(self.admin)
        row = QHBoxLayout()
        row.addWidget(self.enter)
        row.addWidget(self.sign_out)
        row.addWidget(self.remove)
        row.addStretch(1)
        row.addWidget(close)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("<h2>Licence</h2>"))
        lay.addWidget(self.summary)
        lay.addWidget(self.table, 1)
        lay.addWidget(self.note)
        lay.addLayout(row)
        self.status: dict = {}
        self.refresh()

    def refresh(self, status: Optional[dict] = None) -> None:
        try:
            self.status = status or self.api.get("/api/licence")
        except ApiError as exc:
            show_error(self, exc, "Could not load the licence")
            return
        st = self.status
        if st["state"] == "licensed":
            text = (f"<span style='color:{GREEN};font-size:12pt'><b>✔ Licensed</b></span> to "
                    f"<b>{esc(st.get('licensee') or '')}</b><br>"
                    f"Licence {esc(st.get('licence_id') or '')}, issued {fmt_date(st.get('issued'))}. "
                    f"Up to <b>{st['users']}</b> people signed in at once, on any number of companies. "
                    "It never expires and includes every update.")
        else:
            left = st.get("trial_days_left", 0)
            colour = RED if left == 0 else ("#8a5a00" if left <= 7 else GREEN)
            text = (f"<span style='color:{colour};font-size:12pt'><b>Trial</b></span> — "
                    + (f"{left} day{'s' if left != 1 else ''} left" if left else "the 30-day trial has ended")
                    + f". Up to <b>{st['users']}</b> people signed in at once. Everything works during and after "
                    "the trial; a licence key removes the reminder and can allow more people.")
        text += f"<br><br><b>{st.get('in_use', 0)} of {st['users']}</b> in use now."
        self.summary.setText(text)
        self.table.setRowCount(0)
        for s in st.get("signed_in", []):
            r = self.table.rowCount()
            self.table.insertRow(r)
            seen = parse_datetime(s["last_seen"]).astimezone().strftime("%H:%M")
            for j, v in enumerate([s["username"], s.get("full_name") or "", s.get("company", s["company_id"]), seen]):
                item = QTableWidgetItem(v)
                item.setData(Qt.UserRole, (s["company_id"], s["session_id"]))
                self.table.setItem(r, j, item)
        self.table.setVisible(self.admin)
        self.note.setText("Someone counts while the app is open on their computer, and for a few minutes after it "
                          "closes. The same person signed in on two computers counts once. If a computer was left "
                          "signed in, select it and click Sign out selected." if self.admin else
                          "Your administrator can see who is signed in and enter a licence key.")
        self.remove.setEnabled(st["state"] == "licensed")

    def enter_key(self) -> None:
        dlg = EnterLicenceDialog(self.api, self)
        if dlg.exec() and dlg.result_status:
            self.refresh(dlg.result_status)

    def sign_out_selected(self) -> None:
        r = self.table.currentRow()
        if r < 0:
            return
        company_id, session_id = self.table.item(r, 0).data(Qt.UserRole)
        who = self.table.item(r, 0).text()
        if who == (self.api.user or {}).get("username"):
            QMessageBox.information(self, "Sign out", "That's you. Use File > Log out to sign yourself out.")
            return
        try:
            self.refresh(self.api._request("DELETE", f"/api/licence/sessions/{company_id}/{session_id}"))
        except ApiError as exc:
            show_error(self, exc)

    def remove_licence(self) -> None:
        if QMessageBox.question(self, "Remove licence",
                                "Remove the licence key from this computer? The app goes back to the trial "
                                "(it keeps working). Keep a copy of the key if you'll need it again.") != QMessageBox.Yes:
            return
        try:
            self.refresh(self.api._request("DELETE", "/api/licence"))
        except ApiError as exc:
            show_error(self, exc)


class ReminderBar(QWidget):
    """A yellow bar at the top of the main window for the trial reminder."""

    def __init__(self, on_open, parent=None) -> None:
        super().__init__(parent)
        self.setStyleSheet(f"background: {AMBER_BG};")
        self.label = rich("")
        self.label.setWordWrap(True)
        self.label.linkActivated.connect(lambda *_: on_open())
        dismiss = QPushButton("Not now")
        dismiss.setFlat(True)
        dismiss.clicked.connect(self.hide)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 4, 10, 4)
        lay.addWidget(self.label, 1)
        lay.addWidget(dismiss)
        self.hide()

    def show_reminder(self, text: Optional[str]) -> None:
        if not text:
            self.hide()
            return
        self.label.setText(f"{esc(text)} <a href='licence'>Licence…</a>")
        self.show()
