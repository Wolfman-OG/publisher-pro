#!/usr/bin/env python3
"""Make Publisher Pro's two signing keys and put their public halves in the app.

Run it once, on your own computer, before the first public release:

    python3 scripts/setup_keys.py --drop-pilot

It makes, in ~/publisher-pro-keys (outside the repository; keep a copy offline):
    licence.key   signs customers' licence keys (tools/make_license.py issue ...)
    release.key   signs each release, so the app only installs updates from you

and writes their public halves into server/licensing/keys.py. --drop-pilot removes
the 'pilot' keys made while the app was being built, so licences and updates
signed with them stop being accepted. Then:

    1. Commit server/licensing/keys.py (it holds only public keys).
    2. Put the release key on GitHub as the RELEASE_SIGNING_KEY secret:
           gh secret set RELEASE_SIGNING_KEY < ~/publisher-pro-keys/release.key
       (or Settings > Secrets and variables > Actions > New repository secret).
    3. Never commit, email or upload the .key files. Anyone who has them can make
       licences or publish updates that the app trusts.
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from server.licensing import ed25519  # noqa: E402

KEYS_PY = ROOT / "server" / "licensing" / "keys.py"


def make_key(path: Path, kind: str, kid: str) -> str:
    if path.exists():
        sys.exit(f"{path} already exists: not overwriting a signing key. Move it away first if you mean to replace it.")
    secret = ed25519.new_secret()
    path.write_text(f"# Publisher Pro {kind} signing key. SECRET: keep offline, never share or commit it.\n"
                    f"key_id = {kid}\nsecret = {secret.hex()}\n")
    path.chmod(0o600)
    return ed25519.public_key(secret).hex()


def set_entry(text: str, table: str, kid: str, public: str, drop_pilot: bool) -> str:
    m = re.search(rf"^{table} = \{{\n(.*?)^\}}", text, re.S | re.M)
    if not m:
        sys.exit(f"Couldn't find {table} in {KEYS_PY}")
    lines = [l for l in m.group(1).splitlines() if l.strip()]
    lines = [l for l in lines if not l.strip().startswith(f'"{kid}"')]
    if drop_pilot:
        lines = [l for l in lines if not l.strip().startswith('"pilot"')]
    lines.append(f'    "{kid}": "{public}",')
    return text[:m.start(1)] + "\n".join(lines) + "\n" + text[m.end(1):]


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dir", default="~/publisher-pro-keys", help="where to save the secret keys")
    ap.add_argument("--id", default=f"pp{date.today():%Y}", help="a short name for this pair of keys")
    ap.add_argument("--drop-pilot", action="store_true", help="stop accepting the pilot keys")
    ap.add_argument("--keys-file", default=str(KEYS_PY), help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    folder = Path(args.dir).expanduser()
    if folder.resolve().is_relative_to(ROOT.resolve()):
        sys.exit("Save the keys outside the repository, so they can't be committed by mistake.")
    folder.mkdir(parents=True, exist_ok=True)
    folder.chmod(0o700)
    lic = make_key(folder / "licence.key", "licence", args.id)
    rel = make_key(folder / "release.key", "release", args.id)
    keys_file = Path(args.keys_file)
    text = keys_file.read_text()
    text = set_entry(text, "LICENCE_KEYS", args.id, lic, args.drop_pilot)
    text = set_entry(text, "RELEASE_KEYS", args.id, rel, args.drop_pilot)
    keys_file.write_text(text)
    print(f"Saved the secret keys in {folder} (licence.key, release.key). Keep a copy offline.")
    print(f"Wrote the public keys to {keys_file}" + (" and removed the pilot keys." if args.drop_pilot else "."))
    print("Next: commit server/licensing/keys.py, then put the release key on GitHub:")
    print(f"    gh secret set RELEASE_SIGNING_KEY < {folder / 'release.key'}")


if __name__ == "__main__":
    main()
