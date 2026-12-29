"""Stage 15a screens: emailing documents, bank feeds, and tax filing."""

from __future__ import annotations

import base64
import fnmatch
import hashlib
import socket
from datetime import date, timedelta
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
                               QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox,
                               QPlainTextEdit, QPushButton, QSpinBox, QTableWidget, QTableWidgetItem, QTabWidget,
                               QVBoxLayout, QWidget)

from client.api_client import ApiClient, ApiError
from client.ui.common import (GREEN, GREY, RED, RIGHT, Column, ListPanel, can, confirm, date_edit, esc, fmt_date,
                              fmt_money, get_date, rich, show_error)

AMBER = "#8a5a00"
DOC_WORDS = {"invoice": "invoice", "estimate": "estimate", "statement": "statement", "sales_receipt": "receipt",
             "credit_note": "credit note", "purchase_order": "purchase order", "payslip": "payslip",
             "reminder": "overdue reminder", "test": "test message"}


def _table(headers, stretch=0) -> QTableWidget:
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.verticalHeader().setVisible(False)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    t.setAlternatingRowColors(True)
    for i in range(len(headers)):
        t.horizontalHeader().setSectionResizeMode(i, QHeaderView.Stretch if i == stretch else
                                                  QHeaderView.ResizeToContents)
    return t


def _cell(text, right=False, colour=None, bold=False) -> QTableWidgetItem:
    it = QTableWidgetItem("" if text is None else str(text))
    if right:
        it.setTextAlignment(RIGHT)
    if colour:
        it.setForeground(QColor(colour))
    if bold:
        f = it.font()
        f.setBold(True)
        it.setFont(f)
    return it


def _note(text: str) -> QLabel:
    label = rich(text)
    label.setWordWrap(True)
    return label


def _when(value) -> str:
    return (value or "")[:16].replace("T", " ")


# == email ===================================================================================================

PRESETS = {  # host, port, security
    "Gmail / Google Workspace": ("smtp.gmail.com", 587, "starttls"),
    "Outlook / Microsoft 365": ("smtp.office365.com", 587, "starttls"),
    "Yahoo Mail": ("smtp.mail.yahoo.com", 465, "ssl"),
    "Flow / other provider": ("", 587, "starttls"),
}
TEMPLATE_NAMES = {"invoice": "Invoice", "estimate": "Estimate", "statement": "Statement",
                  "sales_receipt": "Sales receipt", "credit_note": "Credit note", "purchase_order": "Purchase order",
                  "payslip": "Payslip", "reminder": "Overdue reminder"}
PLACEHOLDERS = ("{company} {name} {number} {total} {due_date} {period} {invoices} {signature}")


class EmailSettingsDialog(QDialog):
    """Company > Email Settings: the account messages are sent from, and the templates."""

    def __init__(self, api: ApiClient, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.setWindowTitle("Email settings")
        self.resize(720, 560)
        s = api.get("/api/email/settings")
        tabs = QTabWidget()
        # -- account
        acct = QWidget()
        form = QFormLayout(acct)
        self.preset = QComboBox()
        self.preset.addItem("Choose your email provider…", None)
        for name in PRESETS:
            self.preset.addItem(name, name)
        self.preset.currentIndexChanged.connect(self._preset)
        self.host = QLineEdit(s["host"])
        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.port.setValue(int(s["port"]))
        self.security = QComboBox()
        for label, key in (("STARTTLS (usually port 587)", "starttls"), ("SSL (usually port 465)", "ssl"),
                           ("None (not recommended)", "none")):
            self.security.addItem(label, key)
        self.security.setCurrentIndex(max(0, self.security.findData(s["security"])))
        self.username = QLineEdit(s["username"])
        self.password = QLineEdit()
        self.password.setPlaceholderText("Saved - type to change" if s["password_saved"] else "")
        from client.ui.widgets import show_password_toggle

        pw_row = QHBoxLayout()
        pw_row.addWidget(self.password, 1)
        pw_row.addWidget(show_password_toggle(self.password, text="Show"))
        self.from_name = QLineEdit(s["from_name"])
        self.from_address = QLineEdit(s["from_address"])
        self.reply_to = QLineEdit(s["reply_to"])
        self.bcc_me = QCheckBox("Send me a copy of every message")
        self.bcc_me.setChecked(bool(s["bcc_me"]))
        self.signature = QPlainTextEdit(s["signature"])
        self.signature.setFixedHeight(70)
        form.addRow(_note("Messages go out from your own email account, so replies come back to you. For Gmail and "
                         "Microsoft 365, use an <b>app password</b> (made in your account's security settings) "
                         "rather than your normal password."))
        form.addRow("Provider", self.preset)
        form.addRow("Outgoing (SMTP) server", self.host)
        form.addRow("Port", self.port)
        form.addRow("Encryption", self.security)
        form.addRow("Username", self.username)
        form.addRow("Password", pw_row)
        form.addRow("Send as (name)", self.from_name)
        form.addRow("Send from (address)", self.from_address)
        form.addRow("Replies go to", self.reply_to)
        form.addRow("", self.bcc_me)
        form.addRow("Signature", self.signature)
        test_row = QHBoxLayout()
        self.test_to = QLineEdit(s["from_address"])
        self.test_to.setPlaceholderText("Address to send a test to")
        test = QPushButton("Save and send a test")
        test.clicked.connect(self.send_test)
        test_row.addWidget(self.test_to, 1)
        test_row.addWidget(test)
        form.addRow("Test", test_row)
        tabs.addTab(acct, "Email account")
        # -- templates
        tpl = QWidget()
        tl = QVBoxLayout(tpl)
        self.templates = api.get("/api/email/templates")
        self.kind = QComboBox()
        for k, name in TEMPLATE_NAMES.items():
            self.kind.addItem(name, k)
        self.subject = QLineEdit()
        self.body = QPlainTextEdit()
        self.kind.currentIndexChanged.connect(self._show_template)
        self.subject.textEdited.connect(self._keep_template)
        self.body.textChanged.connect(self._keep_template)
        self._current = None
        row = QHBoxLayout()
        row.addWidget(QLabel("Message for"))
        row.addWidget(self.kind, 1)
        tl.addLayout(row)
        tl.addWidget(QLabel("Subject"))
        tl.addWidget(self.subject)
        tl.addWidget(QLabel("Message"))
        tl.addWidget(self.body, 1)
        hint = QLabel(f"Words in braces are filled in for each message: {PLACEHOLDERS}")
        hint.setWordWrap(True)
        hint.setStyleSheet(f"color: {GREY};")
        tl.addWidget(hint)
        tabs.addTab(tpl, "Message templates")
        self._show_template()
        self.tabs = tabs
        box = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        box.accepted.connect(self.save)
        box.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(tabs)
        lay.addWidget(box)

    def _preset(self) -> None:
        name = self.preset.currentData()
        if name:
            host, port, sec = PRESETS[name]
            if host:
                self.host.setText(host)
            self.port.setValue(port)
            self.security.setCurrentIndex(self.security.findData(sec))

    def _show_template(self) -> None:
        self._current = None
        k = self.kind.currentData()
        self.subject.setText(self.templates[k]["subject"])
        self.body.setPlainText(self.templates[k]["body"])
        self._current = k

    def _keep_template(self) -> None:
        if self._current:
            self.templates[self._current] = {"subject": self.subject.text(), "body": self.body.toPlainText()}

    def _values(self) -> dict:
        return {"host": self.host.text().strip(), "port": self.port.value(), "security": self.security.currentData(),
                "username": self.username.text().strip(), "password": self.password.text() or None,
                "from_name": self.from_name.text().strip(), "from_address": self.from_address.text().strip(),
                "reply_to": self.reply_to.text().strip(), "bcc_me": self.bcc_me.isChecked(),
                "signature": self.signature.toPlainText().strip()}

    def _save(self) -> bool:
        try:
            self.api.put("/api/email/settings", self._values())
            self.api.put("/api/email/templates", self.templates)
            self.password.clear()
            self.password.setPlaceholderText("Saved - type to change")
            return True
        except ApiError as exc:
            show_error(self, exc)
            return False

    def send_test(self) -> None:
        if not self._save():
            return
        try:
            self.api._request("POST", "/api/email/test", timeout=60, json={"to": self.test_to.text().strip()})
        except ApiError as exc:
            show_error(self, exc, "Test message not sent")
            return
        QMessageBox.information(self, "Email settings", f"A test message was sent to {self.test_to.text().strip()}.")

    def save(self) -> None:
        if self._save():
            self.accept()


class EmailDialog(QDialog):
    """Check the message, then send a document by email with its PDF attached."""

    def __init__(self, api: ApiClient, doc_type: str, doc_id: int, parent=None, **params) -> None:
        super().__init__(parent)
        self.api, self.doc_type, self.doc_id, self.params = api, doc_type, doc_id, params
        self.setWindowTitle(f"Email {DOC_WORDS.get(doc_type, 'document')}")
        self.resize(640, 520)
        c = api.get(f"/api/email/compose/{doc_type}/{doc_id}", **params)
        self.c = c
        lay = QVBoxLayout(self)
        if not c["configured"]:
            warn = _note(f"<span style='color:{AMBER}'><b>Email isn't set up yet.</b></span> Set up the account "
                        "messages are sent from first.")
            setup = QPushButton("Set up email…")
            setup.clicked.connect(self._setup)
            row = QHBoxLayout()
            row.addWidget(warn, 1)
            row.addWidget(setup)
            lay.addLayout(row)
        if c.get("last_sent"):
            lay.addWidget(rich(f"<span style='color:{GREY}'>Last emailed {_when(c['last_sent']['sent_at'])} to "
                               f"{esc(c['last_sent']['to'])}</span>"))
        form = QFormLayout()
        self.to = QLineEdit(c["to"])
        self.to.setPlaceholderText("name@example.com; another@example.com")
        self.cc = QLineEdit()
        self.subject = QLineEdit(c["subject"])
        form.addRow("To", self.to)
        form.addRow("Cc", self.cc)
        form.addRow("Subject", self.subject)
        lay.addLayout(form)
        self.body = QPlainTextEdit(c["body"])
        lay.addWidget(self.body, 1)
        att = QHBoxLayout()
        self.attach = QCheckBox(f"Attach {c['attachment']}")
        self.attach.setChecked(True)
        look = QPushButton("View attachment")
        look.clicked.connect(self.view)
        att.addWidget(self.attach, 1)
        att.addWidget(look)
        lay.addLayout(att)
        box = QDialogButtonBox(QDialogButtonBox.Cancel)
        self.send_button = box.addButton("Send", QDialogButtonBox.AcceptRole)
        self.send_button.setDefault(True)
        box.accepted.connect(self.send)
        box.rejected.connect(self.reject)
        lay.addWidget(box)
        if not c["to"]:
            self.to.setFocus()

    def _setup(self) -> None:
        if EmailSettingsDialog(self.api, self).exec():
            c = self.api.get(f"/api/email/compose/{self.doc_type}/{self.doc_id}", **self.params)
            self.subject.setText(c["subject"])
            self.body.setPlainText(c["body"])

    def view(self) -> None:
        from client.ui.pdf_viewer import show_pdf

        show_pdf(self, self.api, f"/api/email/attachment/{self.doc_type}/{self.doc_id}",
                 self.c["attachment"].removesuffix(".pdf"), self.c["attachment"], **self.params)

    def send(self) -> None:
        body = {"to": self.to.text().strip(), "cc": self.cc.text().strip(), "subject": self.subject.text().strip(),
                "body": self.body.toPlainText(), "attach": self.attach.isChecked(), **self.params}
        try:
            self.api._request("POST", f"/api/email/send/{self.doc_type}/{self.doc_id}", timeout=90, json=body)
        except ApiError as exc:
            show_error(self, exc, "Not sent")
            return
        self.accept()


def email_button(api: ApiClient, doc_type: str, doc_id: int, parent, **params) -> QPushButton:
    b = QPushButton("Email…")
    b.setObjectName("email_button")

    def go():
        try:
            dlg = EmailDialog(api, doc_type, doc_id, parent, **params)
        except ApiError as exc:
            show_error(parent, exc, "Email")
            return
        if dlg.exec():
            QMessageBox.information(parent, "Email", f"The {DOC_WORDS[doc_type]} was sent to {dlg.to.text().strip()}.")

    b.clicked.connect(go)
    return b


def _batch_result(parent, title: str, r: dict) -> None:
    lines = [f"Sent: {len(r['sent'])}"]
    for s in r["skipped"]:
        lines.append(f"Not sent ({s['reason']}): {s.get('name') or s['id']}")
    for f in r["failed"]:
        lines.append(f"Failed for {f['to']}: {f['reason']}")
    QMessageBox.information(parent, title, "\n".join(lines))


def email_payslips(api: ApiClient, run: dict, parent) -> None:
    missing = [l["employee_name"] for l in run["lines"] if not l.get("employee_email")]
    text = f"Email each employee their payslip for {run['number']}?"
    if missing:
        text += f"\n\nNo email address (not sent): {', '.join(missing)}"
    if not confirm(parent, "Email payslips", text):
        return
    try:
        r = api._request("POST", f"/api/email/payslips/{run['id']}", timeout=600)
    except ApiError as exc:
        show_error(parent, exc, "Payslips not sent")
        return
    _batch_result(parent, "Email payslips", r)


class RemindersDialog(QDialog):
    """Sales > Send Overdue Reminders."""

    def __init__(self, api: ApiClient, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.setWindowTitle("Send overdue reminders")
        self.resize(820, 460)
        self.rows = api.get("/api/email/overdue")
        lay = QVBoxLayout(self)
        lay.addWidget(_note("Each ticked customer gets an email listing their overdue invoices, with their "
                           "statement attached."))
        self.table = _table(["", "Customer", "Email", "Invoices", "Overdue", "Oldest", "Last reminder"], 1)
        self.table.setRowCount(len(self.rows))
        for i, r in enumerate(self.rows):
            tick = QTableWidgetItem()
            tick.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
            tick.setCheckState(Qt.Checked if r["email"] else Qt.Unchecked)
            self.table.setItem(i, 0, tick)
            self.table.setItem(i, 1, _cell(r["name"]))
            self.table.setItem(i, 2, _cell(r["email"] or "no email address", colour=None if r["email"] else RED))
            self.table.setItem(i, 3, _cell(r["invoices"], True))
            self.table.setItem(i, 4, _cell(fmt_money(r["overdue"]), True))
            self.table.setItem(i, 5, _cell(f"{r['oldest_days']} days", True,
                                           RED if r["oldest_days"] > 60 else AMBER if r["oldest_days"] > 30 else None))
            self.table.setItem(i, 6, _cell(_when(r["last_reminder"]) or "never"))
        lay.addWidget(self.table, 1)
        if not self.rows:
            lay.addWidget(rich("<b>No customer has an overdue invoice.</b>"))
        box = QDialogButtonBox(QDialogButtonBox.Close)
        send = box.addButton("Send reminders", QDialogButtonBox.AcceptRole)
        send.setEnabled(bool(self.rows))
        box.accepted.connect(self.send)
        box.rejected.connect(self.reject)
        lay.addWidget(box)

    def send(self) -> None:
        ids = [self.rows[i]["id"] for i in range(len(self.rows))
               if self.table.item(i, 0).checkState() == Qt.Checked]
        if not ids:
            show_error(self, ValueError("Tick at least one customer."), "Reminders")
            return
        try:
            r = self.api._request("POST", "/api/email/reminders", timeout=600, json={"ids": ids})
        except ApiError as exc:
            show_error(self, exc, "Reminders not sent")
            return
        _batch_result(self, "Overdue reminders", r)
        self.accept()


class EmailLogPanel(ListPanel):
    title = "Email Log"
    inactive_toggle = False

    def columns(self):
        return [Column("Sent", lambda r: _when(r["sent_at"])),
                Column("What", lambda r: (DOC_WORDS.get(r["doc_type"] or "", "") + " " + (r["doc_number"] or "")).strip()),
                Column("To", lambda r: r["to"] + (f" (cc {r['cc']})" if r.get("cc") else "")),
                Column("Subject", lambda r: r["subject"], stretch=True),
                Column("Result", lambda r: "Sent" if r["status"] == "sent" else f"Failed: {r['error']}",
                       color=lambda r: GREEN if r["status"] == "sent" else RED),
                Column("By", lambda r: r.get("username") or "")]

    def add_buttons(self, layout):
        self.new_button.hide()
        self.edit_button.hide()

    def load(self):
        return self.api.get("/api/email/log")


# == bank feeds ================================================================================================

def this_computer() -> str:
    return socket.gethostname() or "this computer"


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def check_feed(api: ApiClient, feed: dict) -> dict:
    """Look in one feed's folder and send the new statement files to the server."""
    folder = Path(feed["folder"]).expanduser()
    out = {"feed": feed["name"], "new": 0, "added": 0, "matched": 0, "problems": []}
    if not folder.is_dir():
        out["problems"].append(f"The folder {folder} isn't there")
        api.post(f"/api/bank-feeds/{feed['id']}/checked", {"result": out["problems"][0]})
        return out
    seen = set(api.get(f"/api/bank-feeds/{feed['id']}/seen"))
    pats = [p.strip().lower() for p in feed["pattern"].split(";") if p.strip()]
    files = sorted((p for p in folder.iterdir() if p.is_file() and any(fnmatch.fnmatch(p.name.lower(), x)
                                                                         for x in pats)),
                   key=lambda p: p.stat().st_mtime)
    for p in files:
        if p.stat().st_size > 20 * 1024 * 1024 or _sha(p) in seen:
            continue
        r = api._request("POST", f"/api/bank-feeds/{feed['id']}/files", timeout=120,
                         json={"filename": p.name, "content_base64": base64.b64encode(p.read_bytes()).decode()})
        if r["status"] == "imported":
            out["new"] += 1
            out["added"] += r["added"]
            out["matched"] += r["matched"]
        elif r["status"] == "failed":
            out["problems"].append(f"{p.name}: {r['result']}")
    if not out["new"] and not out["problems"]:
        api.post(f"/api/bank-feeds/{feed['id']}/checked", {"result": "No new statement files"})
    return out


def check_all(api: ApiClient) -> list[dict]:
    results = []
    for f in api.get("/api/bank-feeds", computer=this_computer()):
        if f["enabled"]:
            try:
                results.append(check_feed(api, f))
            except (ApiError, OSError) as exc:
                results.append({"feed": f["name"], "new": 0, "added": 0, "matched": 0, "problems": [str(exc)]})
    return results


class FeedWatcher(QObject):
    """While the app is open, checks this computer's bank feed folders every few minutes."""

    def __init__(self, api: ApiClient, on_new=None, minutes: int = 5, parent=None) -> None:
        super().__init__(parent)
        self.api, self.on_new = api, on_new
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.run)
        self.timer.start(minutes * 60_000)
        QTimer.singleShot(20_000, self.run)

    def run(self) -> None:
        if not can(self.api, "banking.post"):
            return
        try:
            res = check_all(self.api)
        except ApiError:
            return
        added = sum(r["added"] for r in res)
        if added and self.on_new:
            self.on_new(added, sum(r["matched"] for r in res))


class BankFeedDialog(QDialog):
    def __init__(self, api: ApiClient, feed: Optional[dict], parent=None) -> None:
        super().__init__(parent)
        self.api, self.feed = api, feed
        self.setWindowTitle("Bank feed")
        self.resize(600, 0)
        self.account = QComboBox()
        for a in api.get("/api/banking/accounts"):
            self.account.addItem(f"{a['code']} {a['name']}", a["id"])
        self.name = QLineEdit()
        self.folder = QLineEdit()
        browse = QPushButton("Browse…")
        browse.clicked.connect(self.browse)
        frow = QHBoxLayout()
        frow.addWidget(self.folder, 1)
        frow.addWidget(browse)
        self.pattern = QLineEdit("*.csv;*.ofx;*.qfx")
        self.enabled = QCheckBox("Check this folder automatically while the app is open")
        self.enabled.setChecked(True)
        self.computer = feed["computer"] if feed else this_computer()
        form = QFormLayout(self)
        form.addRow(_note("Save your bank's statement downloads (CSV, OFX or QFX from online banking) into one "
                         "folder. The app checks the folder every few minutes and brings in each new file, "
                         "matching the transactions for you. The same file is never brought in twice."))
        form.addRow("Bank account", self.account)
        form.addRow("Name", self.name)
        form.addRow("Folder", frow)
        form.addRow("Files", self.pattern)
        form.addRow("", self.enabled)
        form.addRow("Computer", QLabel(self.computer + ("" if self.computer == this_computer()
                                                        else "  (another computer)")))
        if feed:
            self.account.setCurrentIndex(max(0, self.account.findData(feed["account_id"])))
            self.name.setText(feed["name"])
            self.folder.setText(feed["folder"])
            self.pattern.setText(feed["pattern"])
            self.enabled.setChecked(feed["enabled"])
        else:
            self.folder.setText(str(Path.home() / "Downloads"))
        box = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        box.accepted.connect(self.save)
        box.rejected.connect(self.reject)
        form.addRow(box)

    def browse(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Folder where statements are saved", self.folder.text())
        if d:
            self.folder.setText(d)

    def save(self) -> None:
        body = {"account_id": self.account.currentData(), "name": self.name.text().strip(),
                "computer": self.computer, "folder": self.folder.text().strip(),
                "pattern": self.pattern.text().strip(), "enabled": self.enabled.isChecked()}
        try:
            if self.feed:
                self.api.put(f"/api/bank-feeds/{self.feed['id']}", body)
            else:
                self.api.post("/api/bank-feeds", body)
        except ApiError as exc:
            show_error(self, exc)
            return
        self.accept()


class FeedFilesDialog(QDialog):
    def __init__(self, api: ApiClient, feed: dict, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Files brought in - {feed['name']}")
        self.resize(760, 380)
        rows = api.get(f"/api/bank-feeds/{feed['id']}/files")
        t = _table(["Brought in", "File", "New lines", "Matched", "Result"], 4)
        t.setRowCount(len(rows))
        for i, r in enumerate(rows):
            bad = r["result"].startswith("Not imported")
            t.setItem(i, 0, _cell(_when(r["imported_at"])))
            t.setItem(i, 1, _cell(r["filename"]))
            t.setItem(i, 2, _cell(r["added"], True))
            t.setItem(i, 3, _cell(r["matched"], True))
            t.setItem(i, 4, _cell(r["result"], colour=RED if bad else None))
        box = QDialogButtonBox(QDialogButtonBox.Close)
        box.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(t)
        lay.addWidget(box)


class BankFeedsPanel(ListPanel):
    title = "Bank Feeds"
    new_label = "New bank feed"
    new_permission = "banking.post"
    inactive_toggle = False

    def columns(self):
        return [Column("Feed", lambda r: r["name"]), Column("Account", lambda r: r["account"]),
                Column("Folder", lambda r: r["folder"], stretch=True),
                Column("Computer", lambda r: r["computer"] + (" (this one)" if r["computer"] == this_computer() else "")),
                Column("On", lambda r: "Yes" if r["enabled"] else "No", color=lambda r: None if r["enabled"] else GREY),
                Column("Files", lambda r: r["files"], RIGHT), Column("Lines", lambda r: r["added"], RIGHT),
                Column("Matched", lambda r: r["matched"], RIGHT),
                Column("Last checked", lambda r: f"{_when(r['last_checked'])}  {r.get('last_result') or ''}".strip())]

    def add_buttons(self, layout):
        for label, slot in (("Check now", self.check_now), ("Files brought in…", self.files), ("Remove", self.remove),
                            ("Match bank statement…", self.match)):
            b = QPushButton(label)
            b.clicked.connect(slot)
            layout.addWidget(b)

    def load(self):
        return self.api.get("/api/bank-feeds")

    def _row(self):
        return self.selected()

    def on_new(self):
        if BankFeedDialog(self.api, None, self).exec():
            self.refresh()

    def on_edit(self, row):
        if can(self.api, "banking.post") and BankFeedDialog(self.api, row, self).exec():
            self.refresh()

    def check_now(self):
        res = check_all(self.api)
        self.refresh()
        if not res:
            QMessageBox.information(self, "Bank feeds", "No bank feeds are set up on this computer.")
            return
        lines = []
        for r in res:
            lines.append(f"{r['feed']}: {r['new']} new file(s), {r['added']} new line(s), {r['matched']} matched")
            lines += [f"    {p}" for p in r["problems"]]
        QMessageBox.information(self, "Bank feeds", "\n".join(lines))

    def files(self):
        row = self._row()
        if row:
            FeedFilesDialog(self.api, row, self).exec()

    def remove(self):
        row = self._row()
        if row and confirm(self, "Remove bank feed", f"Stop watching {row['folder']} for {row['name']}?\n\n"
                                                    "Statement lines already brought in are kept."):
            try:
                self.api.delete(f"/api/bank-feeds/{row['id']}")
            except ApiError as exc:
                show_error(self, exc)
            self.refresh()

    def match(self):
        w = self.window()
        if hasattr(w, "match_statement"):
            w.match_statement()


# == tax filing ==================================================================================================

STATUS_COLOURS = {"filed": GREEN, "overdue": RED, "due soon": AMBER, "to file": None, "not yet due": GREY,
                  "period ends today": GREY}


def period_label(row: dict) -> str:
    p = row["period"]
    if len(p) == 4:
        return f"Year {p}"
    end = date(int(p[:4]), int(p[5:]), 1)
    if row.get("frequency") == "bimonthly":
        start = (end - timedelta(days=1)).replace(day=1)
        return f"{start:%B} to {end:%B %Y}"
    return end.strftime("%B %Y")


class FiledDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Mark as filed")
        self.when = date_edit(date.today())
        self.reference = QLineEdit()
        self.reference.setPlaceholderText("The confirmation or reference number from RAIS")
        self.notes = QLineEdit()
        form = QFormLayout(self)
        form.addRow("Filed on", self.when)
        form.addRow("Confirmation", self.reference)
        form.addRow("Notes", self.notes)
        box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        form.addRow(box)


class FilingDialog(QDialog):
    """The figures for one return, laid out for entering on TAJ's portal."""

    def __init__(self, api: ApiClient, kind: str, period: str, parent=None) -> None:
        super().__init__(parent)
        self.api, self.kind, self.period = api, kind, period
        self.resize(980, 640)
        lay = QVBoxLayout(self)
        self.head = rich("")
        lay.addWidget(self.head)
        self.tabs = QTabWidget()
        first = api.get(f"/api/tax-filing/{kind}/{period}")
        self.is_tax = first.get("return_kind", "tax" if kind == "gct" else "payroll") == "tax"
        self.summary = _table(["", "Amount", first.get("tax_word", "GCT")] if self.is_tax else ["", "Amount"], 0)
        self.tabs.addTab(self.summary, "Return")
        self.detail = None
        if not self.is_tax:
            self.detail = QTableWidget()
            self.detail.verticalHeader().setVisible(False)
            self.detail.setEditTriggers(QAbstractItemView.NoEditTriggers)
            self.tabs.addTab(self.detail, "Employees")
        lay.addWidget(self.tabs, 1)
        note = QLabel(f"Enter these figures on the {first.get('authority', 'TAJ')}'s portal "
                      f"({first.get('portal', 'RAIS eServices')}) or on the paper form. Check each figure against "
                      "the current form before you submit it.")
        note.setWordWrap(True)
        note.setStyleSheet(f"color: {GREY};")
        lay.addWidget(note)
        bar = QHBoxLayout()
        for label, slot in (("Save spreadsheet…", self.save_xlsx), ("View PDF worksheet", self.view_pdf)):
            b = QPushButton(label)
            b.clicked.connect(slot)
            bar.addWidget(b)
        self.mark = QPushButton()
        self.mark.clicked.connect(self.toggle_filed)
        self.mark.setEnabled(can(api, "tax.edit"))
        bar.addWidget(self.mark)
        bar.addStretch(1)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        bar.addWidget(close)
        lay.addLayout(bar)
        self.load(first)

    def load(self, data: Optional[dict] = None) -> None:
        d = data or self.api.get(f"/api/tax-filing/{self.kind}/{self.period}")
        self.data = d
        self.setWindowTitle(f"{d['name']} - {period_label(d)}")
        filed = d.get("filed")
        status = (f"<span style='color:{GREEN}'><b>Filed {fmt_date(filed['filed_on'])}</b>"
                  + (f", confirmation {esc(filed['reference'])}" if filed.get("reference") else "") + "</span>"
                  if filed else f"Due <b>{fmt_date(d['due_date'])}</b>")
        self.head.setText(f"<h3>{esc(d['name'])} &nbsp; {period_label(d)}</h3>{status}")
        rows = d["summary"]
        self.summary.setRowCount(len(rows))
        for i, r in enumerate(rows):
            head = r["amount"] is None and r["tax"] is None
            self.summary.setItem(i, 0, _cell(r["label"], bold=head))
            amt = r["amount"]
            if amt is not None:
                amt = str(int(float(amt))) if r["label"] == "Number of employees" else fmt_money(amt)
            self.summary.setItem(i, 1, _cell(amt, True, bold=r["label"].startswith(("Total to remit", "Total statutory"))))
            if self.is_tax:
                self.summary.setItem(i, 2, _cell(fmt_money(r["tax"]) if r["tax"] is not None else "", True,
                                                 bold=r["label"].split(" ")[1:2] in (["payable"], ["refund"])))
        if self.detail is not None:
            cols = d["detail_columns"]
            self.detail.setColumnCount(len(cols))
            self.detail.setHorizontalHeaderLabels([c[1] for c in cols])
            self.detail.setRowCount(len(d["detail"]))
            for i, e in enumerate(d["detail"]):
                for j, (k, _) in enumerate(cols):
                    v = e[k]
                    money_col = k not in ("name", "trn", "nis_number", "periods")
                    self.detail.setItem(i, j, _cell(fmt_money(v) if money_col else v, money_col))
            self.detail.resizeColumnsToContents()
        self.mark.setText("Clear filed mark" if filed else "Mark as filed…")

    def save_xlsx(self) -> None:
        name = f"{self.kind.upper()} {self.period}.xlsx"
        path, _ = QFileDialog.getSaveFileName(self, "Save spreadsheet", str(Path.home() / name), "Excel (*.xlsx)")
        if not path:
            return
        try:
            Path(path).write_bytes(self.api.get_bytes(f"/api/tax-filing/{self.kind}/{self.period}/xlsx"))
        except (ApiError, OSError) as exc:
            show_error(self, exc, "Not saved")

    def view_pdf(self) -> None:
        from client.ui.pdf_viewer import show_pdf

        show_pdf(self, self.api, f"/api/tax-filing/{self.kind}/{self.period}/pdf",
                 f"{self.data['name']} {period_label(self.data)}", f"{self.kind.upper()} {self.period}.pdf")

    def toggle_filed(self) -> None:
        try:
            if self.data.get("filed"):
                if confirm(self, "Clear filed mark", "Mark this return as not filed?"):
                    self.load(self.api.delete(f"/api/tax-filing/{self.kind}/{self.period}/filed"))
                return
            dlg = FiledDialog(self)
            if dlg.exec():
                self.load(self.api.post(f"/api/tax-filing/{self.kind}/{self.period}/filed",
                                        {"filed_on": get_date(dlg.when).isoformat(),
                                         "reference": dlg.reference.text().strip(), "notes": dlg.notes.text().strip()}))
        except ApiError as exc:
            show_error(self, exc)


class TaxFilingPanel(QWidget):
    """Accounting > Tax Filing: what's due, what's filed, and the figures for each return."""

    def __init__(self, api: ApiClient, parent=None) -> None:
        super().__init__(parent)
        self.api = api
        self.year = QComboBox()
        this = date.today().year
        for y in range(this + 1, this - 6, -1):
            self.year.addItem(str(y), y)
        self.year.setCurrentIndex(1)
        self.year.currentIndexChanged.connect(self.refresh)
        self.only_open = QCheckBox("Hide filed returns")
        self.only_open.toggled.connect(self.refresh)
        top = QHBoxLayout()
        top.addWidget(QLabel("<h2>Tax Filing</h2>"))
        top.addStretch(1)
        self.category = None
        try:
            fs = api.get("/api/tax-filing/settings")
        except ApiError:
            fs = {}
        if fs.get("vat_categories"):
            self.category = QComboBox()
            self.category.setObjectName("vat_category")
            self.category.addItem("VAT periods end Jan, Mar, May, Jul, Sep, Nov (A)", "A")
            self.category.addItem("VAT periods end Feb, Apr, Jun, Aug, Oct, Dec (B)", "B")
            self.category.setCurrentIndex(max(0, self.category.findData(fs.get("vat_category", "B"))))
            self.category.setEnabled(can(api, "tax.edit"))
            self.category.currentIndexChanged.connect(self._category)
            top.addWidget(self.category)
        top.addWidget(self.only_open)
        top.addWidget(QLabel("Year"))
        top.addWidget(self.year)
        self.table = _table(["Return", "Period", "Due", "Status", "Filed on", "Confirmation"], 0)
        self.table.doubleClicked.connect(self.open)
        self.summary = rich("")
        bar = QHBoxLayout()
        open_b = QPushButton("Open figures…")
        open_b.clicked.connect(self.open)
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self.refresh)
        bar.addWidget(open_b)
        bar.addStretch(1)
        bar.addWidget(self.summary)
        bar.addWidget(refresh)
        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(self.table, 1)
        lay.addLayout(bar)
        self.refresh()

    def _category(self) -> None:
        try:
            self.api.put("/api/tax-filing/settings", {"vat_category": self.category.currentData()})
        except ApiError as exc:
            show_error(self, exc)
        self.refresh()

    def refresh(self) -> None:
        try:
            rows = self.api.get("/api/tax-filing/calendar", year=self.year.currentData())
        except ApiError as exc:
            show_error(self, exc, "Tax filing")
            rows = []
        if self.only_open.isChecked():
            rows = [r for r in rows if r["status"] != "filed"]
        self.rows = rows
        self.table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            c = STATUS_COLOURS.get(r["status"])
            self.table.setItem(i, 0, _cell(r["name"]))
            self.table.setItem(i, 1, _cell(period_label(r)))
            self.table.setItem(i, 2, _cell(fmt_date(r["due_date"])))
            self.table.setItem(i, 3, _cell(r["status"].capitalize(), colour=c, bold=r["status"] in ("overdue",
                                                                                                   "due soon")))
            self.table.setItem(i, 4, _cell(fmt_date(r["filed_on"]) if r["filed_on"] else ""))
            self.table.setItem(i, 5, _cell(r["reference"] or ""))
        over = sum(1 for r in rows if r["status"] == "overdue")
        soon = sum(1 for r in rows if r["status"] == "due soon")
        self.summary.setText((f"<span style='color:{RED}'><b>{over} overdue</b></span> &nbsp; " if over else "")
                             + (f"<span style='color:{AMBER}'><b>{soon} due within a week</b></span>" if soon else ""))

    def open(self) -> None:
        r = self.table.currentRow()
        if 0 <= r < len(self.rows):
            row = self.rows[r]
            try:
                FilingDialog(self.api, row["kind"], row["period"], self).exec()
            except ApiError as exc:
                show_error(self, exc, "Tax filing")
            self.refresh()
