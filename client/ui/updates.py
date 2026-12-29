"""Stage 13 screens: Help > Check for Updates, the automatic check when the app
starts, Help > Save Diagnostics, and the legal texts in Help > About."""

from __future__ import annotations

import json
import platform
import threading
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QLabel, QMessageBox,
                               QPlainTextEdit, QProgressBar, QPushButton, QTextBrowser, QVBoxLayout)

from client import updates
from client.api_client import ApiClient, ApiError
from client.ui.common import GREEN, GREY, RED, esc, rich, show_error
from shared import __version__

LEGAL_DIR = Path(__file__).resolve().parents[1] / "legal"


def auto_check_enabled() -> bool:
    import os

    if os.environ.get("PUBLISHER_PRO_NO_UPDATE_CHECK"):
        return False
    return QSettings().value("updates/auto", True, type=bool)


def auto_check_setting() -> bool:
    """What the person chose (the tick box), whatever the environment says."""
    return QSettings().value("updates/auto", True, type=bool)


def set_auto_check(on: bool) -> None:
    QSettings().setValue("updates/auto", bool(on))


class Background:
    """Run a function on another thread; poll() from the GUI thread for the result."""

    def __init__(self, fn, *args):
        self.result = self.error = None
        self.done = False

        def run():
            try:
                self.result = fn(*args)
            except Exception as exc:  # noqa: BLE001
                self.error = exc
            self.done = True

        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()


class UpdateDialog(QDialog):
    def __init__(self, parent=None, release: Optional[updates.Release] = None, http=None) -> None:
        super().__init__(parent)
        self.http = http
        self.release = release
        self.downloaded: Optional[Path] = None
        self.cancel_requested = False
        self.setWindowTitle("Check for updates")
        self.resize(640, 460)
        self.heading = rich("")
        self.heading.setWordWrap(True)
        self.notes = QTextBrowser()
        self.notes.setOpenExternalLinks(True)
        self.progress = QProgressBar()
        self.progress.hide()
        self.message = rich("")
        self.message.setWordWrap(True)
        self.auto = QCheckBox("Check for updates automatically when the app starts")
        self.auto.setChecked(auto_check_setting())
        self.auto.toggled.connect(set_auto_check)
        self.install = QPushButton("Download and install")
        self.install.clicked.connect(self.download_and_install)
        self.cancel = QPushButton("Cancel download")
        self.cancel.clicked.connect(lambda: setattr(self, "cancel_requested", True))
        self.cancel.hide()
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        row = QHBoxLayout()
        row.addWidget(self.auto)
        row.addStretch(1)
        row.addWidget(self.install)
        row.addWidget(self.cancel)
        row.addWidget(close)
        lay = QVBoxLayout(self)
        lay.addWidget(self.heading)
        lay.addWidget(self.notes, 1)
        lay.addWidget(self.progress)
        lay.addWidget(self.message)
        lay.addLayout(row)
        if release is None:
            self.check()
        else:
            self.show_release()

    def _http(self):
        return self.http or updates.client()

    def check(self) -> None:
        self.heading.setText(f"You have version <b>{__version__}</b>. Checking for a newer one…")
        self.install.hide()
        self.notes.hide()
        try:
            self.release = updates.check(self._http())
        except updates.UpdateError as exc:
            self.heading.setText(f"You have version <b>{__version__}</b>.")
            self.message.setText(f"<span style='color:{RED}'>{esc(str(exc))}</span>")
            return
        if self.release is None:
            self.heading.setText(f"<span style='color:{GREEN};font-size:12pt'><b>✔ You have the latest "
                                 f"version</b></span> ({__version__}).")
            return
        self.show_release()

    def show_release(self) -> None:
        rel = self.release
        self.heading.setText(f"<span style='font-size:12pt'><b>Version {esc(rel.version)} is available</b></span> "
                             f"(you have {__version__}). It's signed by the publisher and is checked before it's "
                             "installed. Your books are kept; a backup is made automatically first.")
        self.notes.setMarkdown(rel.notes or "No release notes.")
        self.notes.show()
        self.install.show()

    def download_and_install(self, folder: Optional[Path] = None, open_installer=updates.open_installer) -> None:
        folder = folder or (Path.home() / "Downloads")
        self.install.setEnabled(False)
        self.cancel.show()
        self.progress.show()
        self.message.setText("Downloading…")
        self.cancel_requested = False

        def progress(done, total):
            self.progress.setRange(0, max(total, 1))
            self.progress.setValue(done)
            from PySide6.QtWidgets import QApplication

            QApplication.processEvents()
            return not self.cancel_requested

        try:
            self.downloaded = updates.download(self._http(), self.release, folder, progress)
        except updates.UpdateError as exc:
            self.message.setText(f"<span style='color:{RED}'>{esc(str(exc))}</span>")
            self.install.setEnabled(True)
            self.cancel.hide()
            return
        self.cancel.hide()
        try:
            open_installer(self.downloaded)
        except updates.UpdateError as exc:
            self.message.setText(esc(str(exc)))
            return
        self.message.setText(f"<span style='color:{GREEN}'><b>Downloaded and checked.</b></span> The package "
                             "installer is open: click <b>Install</b> and enter this computer's password. When it "
                             "finishes, close Publisher Pro and open it again. If the accounting data is on another "
                             f"computer, update that computer too.<br><span style='color:{GREY}'>Saved as "
                             f"{esc(str(self.downloaded))}</span>")


class AutoUpdateCheck:
    """Check once in the background when the main window opens; call on_found(release) if newer."""

    def __init__(self, on_found, delay_ms: int = 4000) -> None:
        self.on_found = on_found
        self.job: Optional[Background] = None
        if auto_check_enabled():
            QTimer.singleShot(delay_ms, self.start)

    def start(self) -> None:
        self.job = Background(updates.check)
        self._poll()

    def _poll(self) -> None:
        if not self.job.done:
            QTimer.singleShot(500, self._poll)
            return
        if self.job.result is not None:
            self.on_found(self.job.result)


# -- diagnostics ------------------------------------------------------------------------------------

def save_diagnostics(api: ApiClient, path: Path) -> Path:
    """A zip for support: versions, settings and counts. No customer names, amounts or passwords."""
    info = {"app_version": __version__, "saved_at": datetime.now().isoformat(timespec="seconds"),
            "python": platform.python_version(), "platform": platform.platform(), "server": api.base_url}
    try:
        info["os_release"] = Path("/etc/os-release").read_text() if Path("/etc/os-release").exists() \
            else __import__("platform").platform()
    except OSError:
        pass
    try:
        server = api.get("/api/system/diagnostics")
    except ApiError as exc:
        server = {"error": exc.message}
    try:
        lic = api.get("/api/licence")
        lic.pop("signed_in", None)
        lic.pop("email", None)
    except ApiError as exc:
        lic = {"error": exc.message}
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("README.txt", "Publisher Pro diagnostics, for support.\n\nThis file has the app's version, the "
                                 "computer's system details, the server's settings, how many records each company "
                                 "has and the end of the server's log (which names users when they log in). It has no "
                                 "customer or supplier names, no amounts and no passwords.\n")
        z.writestr("client.json", json.dumps(info, indent=2))
        z.writestr("server.json", json.dumps(server, indent=2, default=str))
        z.writestr("licence.json", json.dumps(lic, indent=2, default=str))
    return path


def save_diagnostics_dialog(api: ApiClient, parent=None) -> None:
    default = Path.home() / f"Publisher Pro diagnostics {datetime.now():%Y-%m-%d}.zip"
    path, _ = QFileDialog.getSaveFileName(parent, "Save diagnostics", str(default), "Zip file (*.zip)")
    if not path:
        return
    try:
        save_diagnostics(api, Path(path))
    except OSError as exc:
        show_error(parent, exc, "Could not save")
        return
    QMessageBox.information(parent, "Diagnostics saved",
                            f"Saved {Path(path).name}. Email it to your support contact with a note of what "
                            "happened. It has no customer names, amounts or passwords.")


# -- About and the legal texts ------------------------------------------------------------------------

def legal_text(name: str) -> str:
    for folder in (LEGAL_DIR, Path("/usr/share/doc/publisher-pro")):
        try:
            return (folder / name).read_text(encoding="utf-8")
        except OSError:
            continue
    return f"{name} wasn't found."


class TextDialog(QDialog):
    def __init__(self, title: str, text: str, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(760, 600)
        view = QPlainTextEdit(text)
        view.setReadOnly(True)
        view.setStyleSheet("font-family: monospace;")
        box = QDialogButtonBox(QDialogButtonBox.Close)
        box.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(view)
        lay.addWidget(box)


class AboutDialog(QDialog):
    def __init__(self, api: ApiClient, app_name: str, icon=None, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"About {app_name}")
        try:
            lic = api.get("/api/licence")
            who = (f"Licensed to {esc(lic.get('licensee') or '')} ({lic['users']} users)" if lic["state"] == "licensed"
                   else f"Trial ({lic.get('trial_days_left', 0)} days left)")
        except ApiError:
            who = ""
        head = rich(f"<h2>{esc(app_name)}</h2>Version {__version__}<br>{who}<br>"
                    f"<span style='color:{GREY}'>Server: {esc(api.base_url)}</span>")
        agreement = QPushButton("Licence agreement")
        agreement.clicked.connect(lambda: TextDialog("Licence agreement", legal_text("LICENSE_AGREEMENT.txt"), self).exec())
        notices = QPushButton("Third-party notices")
        notices.clicked.connect(lambda: TextDialog("Third-party notices", legal_text("THIRD_PARTY_NOTICES.txt"), self).exec())
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        row = QHBoxLayout()
        row.addWidget(agreement)
        row.addWidget(notices)
        row.addStretch(1)
        row.addWidget(close)
        lay = QVBoxLayout(self)
        if icon is not None:
            pic = QLabel()
            pic.setPixmap(icon.pixmap(64, 64))
            lay.addWidget(pic)
        lay.addWidget(head)
        lay.addLayout(row)
