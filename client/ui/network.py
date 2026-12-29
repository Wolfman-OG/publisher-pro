"""Network mode: share this computer's Publisher Pro, or connect to another's."""

from __future__ import annotations

import shutil
import subprocess
import time
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
)

from client.api_client import DEFAULT_SERVER_URL, ApiClient, ApiError
from client.ui.common import GREEN, GREY, RED, esc, show_error
from shared import APP_ID

NETWORK_HELPER = "/opt/publisher-pro/bin/network-sharing"
DEFAULT_PORT = 8766


def run_network_helper(action: str) -> tuple[bool, str]:
    """The computer asks for its administrator password (Mint) or permission (Windows UAC),
    then sharing is turned on or off."""
    from shared.platform_paths import WINDOWS

    if WINDOWS:
        from client import elevate

        code, out = elevate.run_server_elevated(["network", action])
        if code == 0:
            return True, out
        if code == elevate.CANCELLED:
            return False, "Administrator permission was not given, so nothing was changed."
        return False, (out.splitlines() or ["Network sharing could not be changed."])[-1]
    if shutil.which("pkexec") is None or not Path(NETWORK_HELPER).exists():
        return False, "Network sharing is not available on this computer. Reinstall Publisher Pro."
    try:
        result = subprocess.run(["pkexec", NETWORK_HELPER, action], text=True, capture_output=True, timeout=300)
    except subprocess.TimeoutExpired:
        return False, "No answer from the password prompt. Try again."
    if result.returncode == 0:
        return True, result.stdout.strip()
    if result.returncode in (126, 127):
        return False, "The computer's administrator password was not entered, so nothing was changed."
    return False, (result.stderr.strip().splitlines() or ["Network sharing could not be changed."])[-1]


# -- saved connection --------------------------------------------------------------

def saved_server() -> tuple[str, Optional[str]]:
    s = QSettings(APP_ID, "client")
    return str(s.value("server/url", DEFAULT_SERVER_URL)), (s.value("server/cert_pem") or None)


def save_server(url: str, pem: Optional[str]) -> None:
    s = QSettings(APP_ID, "client")
    s.setValue("server/url", url)
    if pem:
        s.setValue("server/cert_pem", pem)
    else:
        s.remove("server/cert_pem")
    s.setValue("login/company", "main")


def server_label(api: ApiClient) -> str:
    if not api.is_remote:
        return "This computer"
    from urllib.parse import urlparse

    return urlparse(api.base_url).hostname or api.base_url


class NetworkSharingDialog(QDialog):
    """On the computer that holds the data (administrators)."""

    def __init__(self, api: ApiClient, parent=None, runner=run_network_helper) -> None:
        super().__init__(parent)
        self.api = api
        self.runner = runner
        self.setWindowTitle("Network sharing")
        self.setMinimumWidth(560)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.toggle = QPushButton()
        self.toggle.clicked.connect(self.switch)
        self.message = QLabel()
        self.message.setWordWrap(True)
        note = QLabel("Connections from other computers are encrypted. For offices in different places, "
                      "use a VPN rather than opening this port to the internet.")
        note.setWordWrap(True)
        note.setStyleSheet(f"color: {GREY};")
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        row = QHBoxLayout()
        row.addWidget(self.toggle)
        row.addStretch(1)
        row.addWidget(close)
        layout = QVBoxLayout(self)
        layout.addWidget(self.status)
        layout.addWidget(self.message)
        layout.addWidget(note)
        layout.addLayout(row)
        self.refresh()

    def refresh(self) -> None:
        try:
            self.info = self.api.get("/api/network")
        except ApiError as exc:
            self.status.setText(esc(exc.message))
            self.toggle.setEnabled(False)
            return
        i = self.info
        if i["enabled"]:
            addresses = ", ".join(i["addresses"]) or "(no network address found)"
            self.status.setText(
                f"<b style='color:{GREEN}'>Sharing is ON.</b> Other computers can connect.<br><br>"
                f"On the other computer, choose <b>Connect to another computer…</b> on the login screen "
                f"and enter:<br>&nbsp;&nbsp;Address: <b>{esc(i['hostname'])}</b> or <b>{esc(addresses)}</b>"
                f"<br>&nbsp;&nbsp;Port: <b>{i['port']}</b><br><br>"
                f"Check that it shows this fingerprint:<br><code>{esc(i['fingerprint'] or '')}</code>")
            self.toggle.setText("Turn sharing off…")
        else:
            self.status.setText(f"<b style='color:{GREY}'>Sharing is OFF.</b> Only this computer can use "
                                "Publisher Pro.<br><br>Turn it on to let other computers on your network "
                                "connect. Mint will ask for this computer's administrator password.")
            self.toggle.setText("Turn sharing on…")
        self.toggle.setEnabled(not self.api.is_remote)
        if self.api.is_remote:
            self.message.setText("Change this on the computer that holds the data.")

    def switch(self) -> None:
        action = "off" if self.info["enabled"] else "on"
        QApplication.setOverrideCursor(Qt.WaitCursor)
        ok, message = self.runner(action)
        QApplication.restoreOverrideCursor()
        if not ok:
            self.message.setStyleSheet(f"color: {RED};")
            self.message.setText(message)
            return
        self.message.setStyleSheet(f"color: {GREEN};")
        self.message.setText("Done. The accounting service restarted.")
        self._wait_for_server()
        self.refresh()

    def _wait_for_server(self, seconds: float = 20.0) -> None:
        deadline = time.monotonic() + seconds
        time.sleep(1.0)
        while time.monotonic() < deadline:
            try:
                self.api.health()
                return
            except ApiError:
                QApplication.processEvents()
                time.sleep(0.5)


class ConnectDialog(QDialog):
    """On another computer: find the server, check its fingerprint, trust it."""

    def __init__(self, api: ApiClient, parent=None, fetch=None) -> None:
        super().__init__(parent)
        from shared.tls import fetch_certificate

        self.api = api
        self.fetch = fetch or fetch_certificate
        self.pem: Optional[str] = None
        self.setWindowTitle("Connect to another computer")
        self.setMinimumWidth(560)
        intro = QLabel("Enter the name or address of the computer that holds the accounting data. "
                       "It's shown on that computer under <b>Company > Network Sharing</b>.")
        intro.setWordWrap(True)
        self.host = QLineEdit()
        self.host.setPlaceholderText("e.g. office-pc or 192.168.1.20")
        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.port.setValue(DEFAULT_PORT)
        check = QPushButton("Find it")
        check.clicked.connect(self.find)
        row = QHBoxLayout()
        row.addWidget(self.host, 1)
        row.addWidget(QLabel("Port"))
        row.addWidget(self.port)
        row.addWidget(check)
        self.found = QLabel()
        self.found.setTextFormat(Qt.RichText)
        self.found.setWordWrap(True)
        self.found.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.buttons = QDialogButtonBox()
        self.trust = self.buttons.addButton("The fingerprints match — connect", QDialogButtonBox.AcceptRole)
        self.trust.setEnabled(False)
        local = self.buttons.addButton("Use this computer instead", QDialogButtonBox.ResetRole)
        self.buttons.addButton(QDialogButtonBox.Cancel)
        self.trust.clicked.connect(self.connect_to)
        local.clicked.connect(self.use_local)
        self.buttons.rejected.connect(self.reject)
        form = QFormLayout()
        form.addRow("Computer", row)
        layout = QVBoxLayout(self)
        layout.addWidget(intro)
        layout.addLayout(form)
        layout.addWidget(self.found)
        layout.addWidget(self.buttons)

    def url(self) -> str:
        host = self.host.text().strip()
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"  # IPv6
        return f"https://{host}:{self.port.value()}"

    def find(self) -> None:
        from shared.tls import fingerprint

        host = self.host.text().strip()
        self.trust.setEnabled(False)
        if not host:
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            self.pem = self.fetch(host, self.port.value())
        except OSError as exc:
            QApplication.restoreOverrideCursor()
            self.found.setStyleSheet(f"color: {RED};")
            self.found.setText(f"Couldn't reach {esc(host)} on port {self.port.value()} ({esc(exc)}). Check "
                                "that network sharing is on there, and that both computers are on the same network.")
            return
        QApplication.restoreOverrideCursor()
        self.found.setStyleSheet("")
        self.found.setText(f"Found it. Its fingerprint is:<br><code>{esc(fingerprint(self.pem))}</code><br><br>"
                            "Check that this matches the fingerprint on that computer's Network Sharing screen. "
                            "If it doesn't, don't connect.")
        self.trust.setEnabled(True)

    def connect_to(self) -> None:
        if not self.pem:
            return
        test = ApiClient(self.url(), pinned_pem=self.pem)
        try:
            test.health()
        except ApiError as exc:
            show_error(self, exc, "Could not connect")
            return
        finally:
            test.close()
        save_server(self.url(), self.pem)
        self.api.reconfigure(self.url(), self.pem)
        self.accept()

    def use_local(self) -> None:
        save_server(DEFAULT_SERVER_URL, None)
        self.api.reconfigure(DEFAULT_SERVER_URL, None)
        self.accept()
