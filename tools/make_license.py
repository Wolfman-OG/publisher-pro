#!/usr/bin/env python3
"""Make licence keys for Publisher Pro. Run this on YOUR computer only.

    # once: make your signing key (keep the file safe and private, off GitHub)
    python3 tools/make_license.py genkey --out ~/publisher-pro-keys/licence.key --id release1
    #   then put the printed public key in server/licensing/keys.py (LICENCE_KEYS) and rebuild

    # for each customer
    python3 tools/make_license.py issue --key ~/publisher-pro-keys/licence.key \\
        --licensee "Port Antonio Hardware Ltd" --email accounts@pah.com.jm --users 3

The licence is printed and saved as '<licensee>.licence'. Send it to the customer;
they paste it into Company > Licence. Anyone with the signing key can make
licences, so never share it or put it in the repository.
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from server.licensing import ed25519, licence  # noqa: E402


def read_key(path: str) -> tuple[str, bytes]:
    text = Path(path).expanduser().read_text()
    kid = re.search(r"^key_id\s*=\s*(\S+)", text, re.M)
    sec = re.search(r"^secret\s*=\s*([0-9a-f]{64})", text, re.M)
    if not kid or not sec:
        sys.exit(f"{path} isn't a signing key made by this tool")
    return kid.group(1), bytes.fromhex(sec.group(1))


def genkey(args) -> None:
    out = Path(args.out).expanduser()
    if out.exists():
        sys.exit(f"{out} already exists; not overwriting a signing key")
    out.parent.mkdir(parents=True, exist_ok=True)
    secret = ed25519.new_secret()
    out.write_text(f"# Publisher Pro {args.kind} signing key. SECRET: keep offline, never share or commit it.\n"
                   f"key_id = {args.id}\nsecret = {secret.hex()}\n")
    out.chmod(0o600)
    table = "LICENCE_KEYS" if args.kind == "licence" else "RELEASE_KEYS"
    print(f"Saved the secret key to {out}")
    print(f"Add this line to {table} in server/licensing/keys.py, then rebuild:")
    print(f'    "{args.id}": "{ed25519.public_key(secret).hex()}",')


def issue(args) -> None:
    kid, secret = read_key(args.key)
    lic_id = args.id or f"PP-{date.today():%Y%m%d}-{re.sub(r'[^A-Z0-9]', '', args.licensee.upper())[:8]}"
    details = {"product": licence.PRODUCT, "id": lic_id, "licensee": args.licensee, "email": args.email,
               "users": args.users, "issued": date.today().isoformat(), "kind": "perpetual",
               "updates": "lifetime", "key": kid}
    text = licence.make(details, secret)
    from server.licensing import keys

    if kid in keys.LICENCE_KEYS:
        licence.read(text)  # checked with the public key the app ships with
    else:
        print(f"Note: key '{kid}' isn't in server/licensing/keys.py yet, so the app won't accept this licence "
              "until you add its public key and rebuild.", file=sys.stderr)
    name = re.sub(r"[^\w .-]", "", args.licensee).strip() or "licence"
    out = Path(args.out_dir).expanduser() / f"{name}.licence"
    out.write_text(text)
    print(text)
    print(f"Saved to {out}")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("genkey", help="make a new signing key")
    g.add_argument("--out", required=True)
    g.add_argument("--id", required=True, help="a short name for the key, e.g. release1")
    g.add_argument("--kind", choices=["licence", "release"], default="licence")
    g.set_defaults(fn=genkey)
    i = sub.add_parser("issue", help="make a licence for a customer")
    i.add_argument("--key", required=True)
    i.add_argument("--licensee", required=True)
    i.add_argument("--email", default="")
    i.add_argument("--users", type=int, required=True)
    i.add_argument("--id")
    i.add_argument("--out-dir", default=".")
    i.set_defaults(fn=issue)
    args = ap.parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main()
