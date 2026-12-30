#!/usr/bin/env python3
"""Sign a release: write SHA256SUMS for the files in dist/ and SHA256SUMS.sig,
an Ed25519 signature the app checks before installing an update.

    python3 scripts/sign_release.py dist/ --key ~/publisher-pro-keys/release.key
    # or, on GitHub, with the secret key in the RELEASE_SIGNING_KEY secret:
    RELEASE_SIGNING_KEY="key_id = ...\nsecret = ..." python3 scripts/sign_release.py dist/

Make the key once with:
    python3 tools/make_license.py genkey --kind release --id release1 --out ~/publisher-pro-keys/release.key
and put the printed public key in RELEASE_KEYS in server/licensing/keys.py.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from server.licensing import ed25519  # noqa: E402


def sums(folder: Path) -> str:
    lines = []
    for f in sorted(folder.iterdir()):
        if f.is_file() and f.name not in ("SHA256SUMS", "SHA256SUMS.sig") and not f.name.endswith(".sha256"):
            lines.append(f"{hashlib.sha256(f.read_bytes()).hexdigest()}  {f.name}")
    return "\n".join(lines) + "\n"


def sign(folder: Path, key_text: str) -> tuple[Path, Path]:
    kid = re.search(r"key_id\s*=\s*(\S+)", key_text)
    sec = re.search(r"secret\s*=\s*([0-9a-f]{64})", key_text)
    if not kid or not sec:
        raise SystemExit("That isn't a release signing key")
    text = sums(folder)
    sig = ed25519.sign(bytes.fromhex(sec.group(1)), text.encode())
    (folder / "SHA256SUMS").write_bytes(text.encode())  # exactly the signed bytes, on Windows too
    (folder / "SHA256SUMS.sig").write_text(f"key_id = {kid.group(1)}\nsignature = {sig.hex()}\n")
    return folder / "SHA256SUMS", folder / "SHA256SUMS.sig"


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder")
    ap.add_argument("--key", help="the release signing key file (or set RELEASE_SIGNING_KEY)")
    args = ap.parse_args(argv)
    key = Path(args.key).expanduser().read_text() if args.key else os.environ.get("RELEASE_SIGNING_KEY", "")
    if not key.strip():
        print("No release signing key: SHA256SUMS not signed (the app won't offer this release as an update).")
        return
    a, b = sign(Path(args.folder), key.replace("\\n", "\n"))
    print(f"Wrote {a} and {b}")


if __name__ == "__main__":
    main()
