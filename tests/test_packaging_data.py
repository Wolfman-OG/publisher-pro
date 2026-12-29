"""Every data file the server reads at run time is declared as package data, so the installed app has it."""

from __future__ import annotations

from pathlib import Path

import pytest

tomllib = pytest.importorskip("tomllib")  # Python 3.11+; the 3.10 run still checks the installed files

ROOT = Path(__file__).resolve().parents[1]


def test_every_json_in_the_server_is_packaged():
    config = tomllib.loads((ROOT / "pyproject.toml").read_text())
    declared = config["tool"]["setuptools"]["package-data"]
    missing = []
    for f in (ROOT / "server").rglob("*.json"):
        if "__pycache__" in f.parts:
            continue
        rel = f.relative_to(ROOT)
        package = ".".join(rel.parent.parts)
        patterns = declared.get(package, [])
        parent_pkg = ".".join(rel.parent.parts[:-1])
        nested = declared.get(parent_pkg, [])
        if not any(f.match(p) for p in patterns) and not any(
                (rel.parent.name + "/" + f.name) == p or f.match(p) for p in nested):
            missing.append(str(rel))
    assert not missing, f"Not packaged: {missing}"
