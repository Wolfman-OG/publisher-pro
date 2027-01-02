"""Desktop app entry point: connect to the server, run setup if needed, log in."""

from __future__ import annotations

import logging
import os
import sys
import time
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QSettings
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from client.api_client import DEFAULT_SERVER_URL, ApiClient, ApiError
from client.ui import ICON_PATH
from shared import APP_ID, APP_NAME, __version__
from shared.logging_setup import default_client_log_dir, setup_logging

log = logging.getLogger("client")

SERVER_HELP = (
    "Check that the Publisher Pro service is running. In a terminal, run:\n\n"
    "    systemctl status publisher-pro-api\n\n"
    "and if it is stopped:\n\n"
    "    sudo systemctl start publisher-pro-api"
)
if sys.platform == "win32":
    SERVER_HELP = ("Check that the Publisher Pro service is running: open Services (press the Windows key, type "
                   "services), find \"Publisher Pro\" and choose Start. Restarting the computer also starts it.")


def server_url(settings: QSettings) -> str:
    return os.environ.get("PUBLISHER_PRO_SERVER_URL") or str(
        settings.value("server/url", DEFAULT_SERVER_URL)
    )


def wait_for_server(api: ApiClient, app: QApplication, seconds: float = 15.0) -> Optional[str]:
    """Give a just-started service a few seconds to come up. Returns an error or None."""
    deadline = time.monotonic() + seconds
    last_error = ""
    while True:
        try:
            api.health()
            return None
        except ApiError as exc:
            last_error = exc.message
        if time.monotonic() >= deadline:
            return last_error
        app.processEvents()
        time.sleep(0.5)


class AppController:
    """Moves the user between setup, login and the main window."""

    def __init__(self, app: QApplication, api: ApiClient) -> None:
        self.app = app
        self.api = api
        self.window = None
        self.company_name = ""
        self.last_username = ""

    def start(self) -> int:
        while True:
            error = wait_for_server(self.api, self.app)
            if error is None:
                break
            help_text = SERVER_HELP if not self.api.is_remote else \
                "Check that the other computer is on, that network sharing is on there, and that both are on the same network."
            box = QMessageBox(QMessageBox.Critical, APP_NAME, f"{error}\n\n{help_text}",
                              QMessageBox.Retry | QMessageBox.Close)
            other = box.addButton("Connect to another computer…", QMessageBox.ActionRole)
            box.exec()
            if box.clickedButton() is other:
                from client.ui.network import ConnectDialog

                ConnectDialog(self.api).exec()
                continue
            if box.standardButton(box.clickedButton()) != QMessageBox.Retry:
                return 1

        try:
            if self.api.needs_setup():
                from client.ui.setup_wizard import SetupWizard

                wizard = SetupWizard(self.api)
                if wizard.exec() != SetupWizard.Accepted:
                    if not wizard.connect_requested:
                        return 0
                    from client.ui.network import ConnectDialog

                    if not ConnectDialog(self.api).exec():
                        return 0
                    return self.start()  # start again against the chosen server
                self.last_username = wizard.created_username
                self.company_name = wizard.company_page.values()["name"]
        except ApiError as exc:
            QMessageBox.critical(None, APP_NAME, exc.message)
            return 1

        if not self.show_login():
            return 0
        return self.app.exec()

    def show_login(self) -> bool:
        from client.ui.login import LoginDialog
        from client.ui.main_window import MainWindow

        dialog = LoginDialog(self.api, self.company_name, self.last_username)
        if dialog.exec() != LoginDialog.Accepted:
            return False
        self.company_name = (self.api.company or {}).get("name", "")
        self.last_username = (self.api.user or {}).get("username", "")
        if (self.api.user or {}).get("must_change_password"):
            from client.ui.main_window import ChangePasswordDialog

            if ChangePasswordDialog(self.api, None, required=True).exec() != ChangePasswordDialog.Accepted:
                self.api.logout()
                return self.show_login()
            self.api.user["must_change_password"] = False
        self.window = MainWindow(self.api)
        self.window.logged_out.connect(self._after_logout)
        self.window.closed.connect(self.app.quit)
        from client.ui import appearance

        if appearance.load().maximised:
            self.window.showMaximized()
        else:
            self.window.show()
        return True

    def _after_logout(self) -> None:
        if not self.show_login():
            self.app.quit()


def self_test(report: str) -> int:
    """PublisherPro.exe --self-test FILE: load every screen module, the icon, the user guide and
    the legal texts, build the login window, write the result to FILE and exit. Used by the
    Windows build on GitHub (a windowed program has no console to print to)."""
    import importlib
    import pkgutil
    import traceback

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    lines = [f"{APP_NAME} {__version__}"]
    code = 0
    try:
        app = QApplication.instance() or QApplication(sys.argv[:1])
        app.setWindowIcon(QIcon(str(ICON_PATH)))
        import client.ui as ui

        names = [m.name for m in pkgutil.iter_modules(ui.__path__)]
        for name in names:
            importlib.import_module(f"client.ui.{name}")
        lines.append(f"screens: {len(names)} modules")
        from client.ui.help import HELP_DIR
        from client.ui.updates import legal_text

        pages = list(HELP_DIR.glob("*.html"))
        assert pages and (HELP_DIR / "images").is_dir(), "user guide missing"
        lines.append(f"user guide: {len(pages)} pages")
        assert "wasn't found" not in legal_text("LICENSE_AGREEMENT.txt"), "licence agreement missing"
        assert not QIcon(str(ICON_PATH)).isNull(), "icon missing"
        from client.ui.login import LoginDialog

        LoginDialog(ApiClient("http://127.0.0.1:9"), "Test Ltd", "admin")
        lines.append("login window: ok")
        from client import updates  # signature checking for updates

        assert updates.installer_asset({"PublisherPro-Setup-1.0.0.exe": {"n": 1}}, windows=True)
        lines.append("ok")
    except Exception:  # noqa: BLE001
        lines.append(traceback.format_exc())
        code = 1
    Path(report).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return code


def main() -> int:
    if "--self-test" in sys.argv:
        i = sys.argv.index("--self-test")
        return self_test(sys.argv[i + 1] if i + 1 < len(sys.argv) else "self-test.txt")
    log_file = setup_logging("client", default_client_log_dir(), "INFO")
    log.info("%s %s starting (log: %s)", APP_NAME, __version__, log_file)

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(APP_ID)
    app.setApplicationVersion(__version__)
    app.setDesktopFileName(APP_ID)  # links windows to the menu entry and icon
    app.setWindowIcon(QIcon(str(ICON_PATH)))
    # Windows come and go (setup, login, main window); quit only when asked.
    app.setQuitOnLastWindowClosed(False)
    # Theme and text size (File > Preferences), before any screen picks its colours.
    from client.ui import appearance

    appearance.apply(app)

    from client.ui.network import saved_server

    url, pem = saved_server()
    api = ApiClient(os.environ.get("PUBLISHER_PRO_SERVER_URL") or url, pinned_pem=pem)
    try:
        return AppController(app, api).start()
    finally:
        api.close()


if __name__ == "__main__":
    sys.exit(main())
