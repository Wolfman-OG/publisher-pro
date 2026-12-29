"""Shared by the two PyInstaller recipes (server.spec, client.spec)."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def package_files(*packages):
    """Every file of these packages (Python sources included), at the same place inside the
    bundle, so code that finds its files next to itself (migrations, rates, layouts, help) works."""
    out = []
    for pkg in packages:
        for f in (ROOT / pkg).rglob("*"):
            if f.is_file() and "__pycache__" not in f.parts and f.suffix not in (".pyc", ".pyo"):
                out.append((str(f), str(f.parent.relative_to(ROOT))))
    return out
