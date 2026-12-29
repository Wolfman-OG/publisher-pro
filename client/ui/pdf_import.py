"""Pick a quote PDF, have the server read it, then review and save."""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox, QWidget

from client.api_client import ApiClient, ApiError
from client.ui.common import show_error
from shared import APP_ID


def read_pdf(api: ApiClient, path: Path) -> dict:
    data = path.read_bytes()
    return api.post("/api/pdf/extract", {"filename": path.name,
                                         "content_base64": base64.b64encode(data).decode("ascii")})


def import_quote_pdf(parent: QWidget, api: ApiClient, path: Optional[str] = None) -> Optional[dict]:
    """Returns the saved estimate, or None if cancelled."""
    settings = QSettings(APP_ID, "client")
    if path is None:
        start = str(settings.value("import/last_folder", str(Path.home())))
        path, _ = QFileDialog.getOpenFileName(parent, "Import quote PDF", start, "PDF files (*.pdf)")
        if not path:
            return None
    file = Path(path)
    settings.setValue("import/last_folder", str(file.parent))
    QApplication.setOverrideCursor(Qt.WaitCursor)
    try:
        data = read_pdf(api, file)
    except (ApiError, OSError) as exc:
        QApplication.restoreOverrideCursor()
        show_error(parent, exc, "Could not read the PDF")
        return None
    QApplication.restoreOverrideCursor()
    if not data["lines"]:
        QMessageBox.warning(parent, "Import quote PDF",
                            "No item lines were recognised in this PDF.\n\n" + "\n".join(data.get("warnings", [])))
        return None

    from client.ui.match_review import MatchReviewDialog

    dlg = MatchReviewDialog(api, data, parent)
    if dlg.exec() and dlg.saved:
        QMessageBox.information(parent, "Estimate saved",
                                f"Saved as estimate {dlg.saved['number']} for {dlg.saved['customer_name']}, "
                                f"total {dlg.saved['total']}.")
        return dlg.saved
    return None
