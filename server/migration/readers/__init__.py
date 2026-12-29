"""Read one exported file: work out what it is, then parse it into plain data
(saved with the import so each step doesn't read the file again)."""

from __future__ import annotations

from typing import Any, Optional

from server.migration.readers import iif, reports
from server.migration.readers.common import ReadError, load_rows

LABELS = {"iif": "Lists (IIF)", **reports.KINDS}


def read(filename: str, data: bytes, date_order: Optional[str] = None) -> tuple[str, dict[str, Any]]:
    """(kind, parsed data). Raises ReadError with a message for the person importing."""
    if not data:
        raise ReadError(f"{filename} is empty")
    if filename.lower().endswith(".iif") or (not filename.lower().endswith((".xlsx", ".csv")) and iif.looks_like_iif(data)):
        return "iif", iif.summary(iif.parse(data))
    rows = load_rows(filename, data)
    kind = reports.identify(rows)
    if kind is None:
        raise ReadError(f"{filename} isn't one of the reports this import reads (Trial Balance, Journal, "
                        "Open Invoices, Unpaid Bills Detail or Inventory Valuation Summary)")
    try:
        return kind, reports.parse(kind, rows, date_order)
    except ReadError as exc:
        raise ReadError(f"{filename} ({reports.KINDS[kind]}): {exc}") from exc
