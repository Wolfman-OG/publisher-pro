"""Log file setup used by both the client and the server."""

from __future__ import annotations

import logging
import logging.handlers
import os
import sys
from pathlib import Path
from typing import Optional

FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"


def default_client_log_dir() -> Path:
    """Per-user log folder, following the XDG convention on Linux."""
    if sys.platform.startswith("win"):
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        return base / "PublisherPro" / "logs"
    base = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state"))
    return base / "publisher-pro" / "logs"


def setup_logging(
    name: str,
    log_dir: Optional[Path] = None,
    level: str = "INFO",
    to_stderr: bool = True,
) -> Optional[Path]:
    """Send logs to a rotating file (if the folder is writable) and stderr.

    Returns the log file path, or None if only stderr is used.
    """
    root = logging.getLogger()
    root.setLevel(getattr(logging, str(level).upper(), logging.INFO))
    for handler in list(root.handlers):
        root.removeHandler(handler)
    formatter = logging.Formatter(FORMAT)

    if to_stderr:
        stream = logging.StreamHandler(sys.stderr)
        stream.setFormatter(formatter)
        root.addHandler(stream)

    log_file: Optional[Path] = None
    if log_dir is not None:
        try:
            log_dir.mkdir(parents=True, exist_ok=True)
            log_file = log_dir / f"{name}.log"
            fh = logging.handlers.RotatingFileHandler(
                log_file, maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8"
            )
            fh.setFormatter(formatter)
            root.addHandler(fh)
        except OSError as exc:  # read-only or missing permissions
            logging.getLogger(__name__).warning("File logging disabled: %s", exc)
            log_file = None
    return log_file
