#!/usr/bin/env python3
"""Make sure the wheel folder has everything each target Python needs.

`pip download --python-version X` picks compatible wheels for X, but it decides
which *conditional* dependencies to fetch (for example `tomli; python_version <
"3.11"`) using the Python that runs pip, not X. This script walks the full
dependency tree for each target version itself, using each wheel's own
metadata, and downloads anything missing.

Usage:
    complete_wheels.py WHEEL_DIR REQUIREMENTS VERSION [VERSION ...]
        [--app-wheel PATH] [--check-only]

Exit code 0 when every version is complete, 1 otherwise.
"""

from __future__ import annotations

import argparse
import email.parser
import subprocess
import sys
import zipfile
from pathlib import Path

from packaging.markers import default_environment
from packaging.requirements import Requirement
from packaging.tags import Tag, compatible_tags, cpython_tags
from packaging.utils import canonicalize_name, parse_wheel_filename

# Mint 21 has glibc 2.35, so wheels for glibc 2.34 or older are usable.
PLATFORMS = [f"manylinux_2_{minor}_x86_64" for minor in range(34, 16, -1)]
PLATFORMS += ["manylinux2014_x86_64", "linux_x86_64"]
PIP_PLATFORM_ARGS = []
for _p in ("manylinux_2_34_x86_64", "manylinux_2_28_x86_64", "manylinux_2_17_x86_64", "manylinux2014_x86_64"):
    PIP_PLATFORM_ARGS += ["--platform", _p]


def target_environment(version: str) -> dict:
    env = default_environment()
    major, minor = (int(x) for x in version.split("."))
    env.update(
        python_version=f"{major}.{minor}",
        python_full_version=f"{major}.{minor}.0",
        implementation_name="cpython",
        implementation_version=f"{major}.{minor}.0",
        platform_python_implementation="CPython",
        sys_platform="linux",
        platform_system="Linux",
        platform_machine="x86_64",
        os_name="posix",
    )
    return env


def supported_tags(version: str) -> set[Tag]:
    pyver = tuple(int(x) for x in version.split("."))
    tags = set(cpython_tags(python_version=pyver, platforms=PLATFORMS))
    tags |= set(compatible_tags(python_version=pyver, interpreter=f"cp{pyver[0]}{pyver[1]}", platforms=PLATFORMS))
    return tags


def wheel_requires(path: Path) -> list[str]:
    with zipfile.ZipFile(path) as zf:
        meta_name = next(n for n in zf.namelist() if n.endswith(".dist-info/METADATA"))
        meta = email.parser.Parser().parsestr(zf.read(meta_name).decode("utf-8"))
    return meta.get_all("Requires-Dist") or []


def index_wheels(folder: Path, extra: list[Path], tags: set[Tag]) -> dict:
    index: dict[str, list] = {}
    for path in list(folder.glob("*.whl")) + extra:
        name, version, _build, wtags = parse_wheel_filename(path.name)
        if wtags & tags:
            index.setdefault(name, []).append((version, path))
    for entries in index.values():
        entries.sort(key=lambda e: e[0], reverse=True)
    return index


def missing_for(version: str, folder: Path, requirements: list[str], app_wheel: list[Path]) -> list[str]:
    env = target_environment(version)
    index = index_wheels(folder, app_wheel, supported_tags(version))
    missing: dict[str, Requirement] = {}
    seen: set[tuple[str, frozenset]] = set()
    queue = [(Requirement(r), "") for r in requirements]

    while queue:
        req, extra = queue.pop()
        if req.marker is not None and not req.marker.evaluate({**env, "extra": extra}):
            continue
        name = canonicalize_name(req.name)
        key = (name, frozenset(req.extras))
        candidates = [p for v, p in index.get(name, []) if req.specifier.contains(v, prereleases=True)]
        if not candidates:
            missing[f"{name}{req.specifier}"] = req
            continue
        if key in seen:
            continue
        seen.add(key)
        for dep in wheel_requires(candidates[0]):
            dep_req = Requirement(dep)
            for e in [""] + sorted(req.extras):
                queue.append((dep_req, e))
    return sorted(missing)


def download(folder: Path, version: str, specs: list[str]) -> None:
    cmd = [sys.executable, "-m", "pip", "download", "--quiet", "--disable-pip-version-check",
           "--no-deps", "--only-binary=:all:", "--implementation", "cp",
           "--python-version", version, *PIP_PLATFORM_ARGS, "-d", str(folder), *specs]
    subprocess.run(cmd, check=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("wheel_dir", type=Path)
    ap.add_argument("requirements", type=Path)
    ap.add_argument("versions", nargs="+")
    ap.add_argument("--app-wheel", type=Path, action="append", default=[])
    ap.add_argument("--check-only", action="store_true")
    args = ap.parse_args()

    reqs = [line.split("#", 1)[0].strip() for line in args.requirements.read_text().splitlines()]
    reqs = [r for r in reqs if r and not r.startswith("-")]
    for wheel in args.app_wheel:
        name = parse_wheel_filename(wheel.name)[0]
        reqs.append(f"{name}=={parse_wheel_filename(wheel.name)[1]}")

    ok = True
    for version in args.versions:
        for _round in range(10):
            missing = missing_for(version, args.wheel_dir, reqs, args.app_wheel)
            if not missing or args.check_only:
                break
            print(f"   Python {version}: adding {', '.join(missing)}")
            download(args.wheel_dir, version, missing)
        status = "complete" if not missing else "MISSING " + ", ".join(missing)
        print(f"   Python {version}: {status}")
        ok = ok and not missing
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
