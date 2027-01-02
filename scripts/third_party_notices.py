#!/usr/bin/env python3
"""Write THIRD_PARTY_NOTICES.txt: every open-source package bundled in the .deb,
its version and licence, and the licence texts that come with it.

    python3 scripts/third_party_notices.py packaging/wheels  # (the folder of bundled wheels)

Run by scripts/build_linux.sh; the result is shipped in /usr/share/doc/publisher-pro/
and shown in Help > About.
"""

from __future__ import annotations

import email.parser
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

NOTES = {
    "pyside6-essentials": "Qt for Python is used under the GNU LGPL v3. It is loaded as separate, replaceable "
                          "libraries from /opt/publisher-pro/python; you may replace them with a compatible "
                          "version. Source: https://code.qt.io/cgit/pyside/pyside-setup.git",
    "shiboken6": "Used under the GNU LGPL v3 (see Qt for Python above).",
    "psycopg": "Used under the GNU LGPL v3, as a separate, replaceable library. Source: https://github.com/psycopg/psycopg",
    "psycopg-binary": "Used under the GNU LGPL v3, as a separate, replaceable library. It contains the PostgreSQL "
                      "client library (PostgreSQL licence) and OpenSSL (Apache 2.0).",
}


def licence_of(meta) -> str:
    expr = meta.get("License-Expression")
    if expr:
        return expr
    lic = (meta.get("License") or "").strip()
    if lic and len(lic) < 80 and "\n" not in lic:
        return lic
    classifiers = [c.split("::")[-1].strip() for c in meta.get_all("Classifier") or [] if c.startswith("License ::")]
    return "; ".join(classifiers) or (lic.splitlines()[0][:80] if lic else "see licence text")


def read(folder: Path) -> list[dict]:
    seen = {}
    for whl in sorted(folder.glob("*.whl")):
        with zipfile.ZipFile(whl) as z:
            meta_name = next((n for n in z.namelist() if n.endswith(".dist-info/METADATA")), None)
            if not meta_name:
                continue
            meta = email.parser.Parser().parsestr(z.read(meta_name).decode("utf-8", "replace"))
            name = meta["Name"]
            key = re.sub(r"[-_.]+", "-", name).lower()
            if key in ("pip", "publisher-pro"):
                continue
            if key in seen:  # the same package in another version (for another Python)
                if meta["Version"] not in seen[key]["version"].split(" / "):
                    seen[key]["version"] += f" / {meta['Version']}"
                continue
            dist = meta_name.rsplit("/", 1)[0]
            texts = []
            for n in z.namelist():
                base = n.rsplit("/", 1)[-1].upper()
                if n.startswith(dist + "/") and re.match(r"(LICEN[CS]E|COPYING|NOTICE|AUTHORS)", base) and not n.endswith("/"):
                    texts.append((n.split(dist + "/", 1)[1], z.read(n).decode("utf-8", "replace").strip()))
            seen[key] = {"name": name, "version": meta["Version"], "licence": licence_of(meta),
                         "home": meta.get("Home-page") or next((u.split(",", 1)[1].strip() for u in
                                                                meta.get_all("Project-URL") or []), ""),
                         "texts": texts, "note": NOTES.get(key)}
    return sorted(seen.values(), key=lambda d: d["name"].lower())


def write(folder: Path, out: Path) -> int:
    pkgs = read(folder)
    lines = ["ACCOUNTING APP - THIRD-PARTY NOTICES", "",
             "Publisher Pro includes the open-source software below. Each is used under its own licence,",
             "reproduced here. Nothing in the Publisher Pro licence agreement limits your rights under these",
             "licences. The app also uses PostgreSQL and Python from your Linux system.", "",
             "SUMMARY", ""]
    for p in pkgs:
        lines.append(f"  {p['name']} {p['version']} - {p['licence']}")
    lines += ["", "=" * 78]
    for p in pkgs:
        lines += ["", f"{p['name']} {p['version']}", f"Licence: {p['licence']}"]
        if p["home"]:
            lines.append(f"Website: {p['home']}")
        if p["note"]:
            lines.append(f"Note: {p['note']}")
        for name, text in p["texts"]:
            lines += ["", f"--- {name} ---", text]
        lines += ["", "-" * 78]
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return len(pkgs)


if __name__ == "__main__":
    folder = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "packaging" / "wheels")
    n = write(folder, ROOT / "THIRD_PARTY_NOTICES.txt")
    (ROOT / "client" / "legal" / "THIRD_PARTY_NOTICES.txt").write_text((ROOT / "THIRD_PARTY_NOTICES.txt").read_text())
    print(f"THIRD_PARTY_NOTICES.txt: {n} packages")
