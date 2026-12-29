"""The connection to QuickBooks Desktop through the QuickBooks SDK (Windows only).

QuickBooks must be open with the company file. The first time, QuickBooks asks
whether to let Publisher Pro read the file; choose "Yes, whenever this QuickBooks
company file is open" (or "Yes, prompt each time"). Reading needs no changes in
QuickBooks and changes nothing in it: only query requests are sent.

The SDK's request processor (QBXMLRP2) comes with QuickBooks Desktop. Publisher Pro
connects as a 64-bit program; QuickBooks Desktop 2022 and later accept that.
"""

from __future__ import annotations

import logging
import sys
from typing import Optional

log = logging.getLogger("client.quickbooks")

APP_ID = ""
APP_NAME = "Publisher Pro"
LOCAL_QBD = 1                 # ctLocalQBD
OPEN_DO_NOT_CARE = 2          # omDontCare: use the file that's open, whatever the mode


class QuickBooksError(RuntimeError):
    pass


def available() -> bool:
    return sys.platform == "win32"


class Connection:
    """with Connection() as qb: qb.request(xml) -> xml"""

    def __init__(self, company_file: str = "", dispatch=None) -> None:
        self.company_file = company_file
        self._dispatch = dispatch
        self.rp = None
        self.ticket: Optional[str] = None

    def __enter__(self) -> "Connection":
        self.open()
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def open(self) -> None:
        dispatch = self._dispatch
        if dispatch is None:
            if not available():
                raise QuickBooksError("Reading straight from QuickBooks works on Windows, where QuickBooks Desktop "
                                      "is installed. On this computer, use exported files instead.")
            try:
                import pythoncom
                import win32com.client
            except ImportError as exc:
                raise QuickBooksError("The QuickBooks connection isn't installed with this copy of Publisher Pro.") \
                    from exc
            pythoncom.CoInitialize()
            dispatch = win32com.client.Dispatch
        try:
            self.rp = dispatch("QBXMLRP2.RequestProcessor")
        except Exception as exc:  # noqa: BLE001 - COM errors
            raise QuickBooksError("QuickBooks Desktop (and its SDK request processor) wasn't found on this computer."
                                  ) from exc
        try:
            self.rp.OpenConnection2(APP_ID, APP_NAME, LOCAL_QBD)
            self.ticket = self.rp.BeginSession(self.company_file, OPEN_DO_NOT_CARE)
        except Exception as exc:  # noqa: BLE001
            self.close()
            raise QuickBooksError(explain(exc)) from exc
        log.info("Connected to QuickBooks")

    def request(self, xml: str) -> str:
        if self.rp is None or self.ticket is None:
            raise QuickBooksError("Not connected to QuickBooks")
        try:
            return self.rp.ProcessRequest(self.ticket, xml)
        except Exception as exc:  # noqa: BLE001
            raise QuickBooksError(explain(exc)) from exc

    def close(self) -> None:
        if self.rp is not None:
            try:
                if self.ticket:
                    self.rp.EndSession(self.ticket)
            except Exception:  # noqa: BLE001
                pass
            try:
                self.rp.CloseConnection()
            except Exception:  # noqa: BLE001
                pass
        self.rp, self.ticket = None, None


def explain(exc: Exception) -> str:
    """QuickBooks' COM errors in words a person can act on."""
    text = str(exc)
    hints = [
        ("80040408", "QuickBooks isn't open. Open QuickBooks Desktop with the company file, then try again."),
        ("80040416", "QuickBooks is open with a different company file, or none. Open the company file to import."),
        ("80040414", "A window is open in QuickBooks (such as a message or a form). Close it and try again."),
        ("8004041D", "QuickBooks didn't allow Publisher Pro to read the company file. In QuickBooks, go to Edit > "
                     "Preferences > Integrated Applications > Company Preferences and allow Publisher Pro."),
        ("8004041A", "QuickBooks didn't allow Publisher Pro to read the company file. In QuickBooks, go to Edit > "
                     "Preferences > Integrated Applications > Company Preferences and allow Publisher Pro."),
        ("80040410", "QuickBooks is in single-user mode on another computer, or the file is busy. Try again."),
    ]
    upper = text.upper()
    code_arg = exc.args[0] if exc.args and isinstance(exc.args[0], int) else None
    if code_arg is not None:   # pywin32 gives the HRESULT as a (negative) number
        upper += f" {code_arg & 0xFFFFFFFF:08X}"
    for code, hint in hints:
        if code in upper:
            return hint
    return f"QuickBooks answered with an error: {text}"
