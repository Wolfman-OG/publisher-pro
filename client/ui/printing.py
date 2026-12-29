"""Open PDFs (estimates, invoices) produced by the server in the in-app viewer."""

from __future__ import annotations

from PySide6.QtWidgets import QWidget

from client.api_client import ApiClient


def open_pdf(parent: QWidget, api: ApiClient, path: str, filename: str, title: str = "") -> None:
    from client.ui.pdf_viewer import show_pdf

    show_pdf(parent, api, path, title or filename.removesuffix(".pdf"), filename)
