"""scripts/setup_keys.py makes both keys and writes their public halves into keys.py."""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def load():
    spec = importlib.util.spec_from_file_location("setup_keys", ROOT / "scripts" / "setup_keys.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_setup_keys(tmp_path):
    mod = load()
    keys_py = tmp_path / "keys.py"
    keys_py.write_text('LICENCE_KEYS = {\n    "pilot": "00",\n}\n\nRELEASE_KEYS = {\n    "pilot": "00",\n}\n')
    mod.main(["--dir", str(tmp_path / "k"), "--id", "pp2027", "--drop-pilot", "--keys-file", str(keys_py)])
    text = keys_py.read_text()
    ns: dict = {}
    exec(text, ns)
    assert set(ns["LICENCE_KEYS"]) == {"pp2027"} and set(ns["RELEASE_KEYS"]) == {"pp2027"}
    lic = (tmp_path / "k" / "licence.key").read_text()
    assert re.search(r"^secret = [0-9a-f]{64}$", lic, re.M) and (sys.platform == "win32" or (tmp_path / "k" / "licence.key").stat().st_mode & 0o077 == 0)
    # signs and verifies with the written public key
    from server.licensing import ed25519

    secret = bytes.fromhex(re.search(r"secret = (\w+)", lic).group(1))
    assert ed25519.verify(bytes.fromhex(ns["LICENCE_KEYS"]["pp2027"]), b"x", ed25519.sign(secret, b"x"))
    with pytest.raises(SystemExit):   # never overwrites a key
        mod.main(["--dir", str(tmp_path / "k"), "--id", "pp2027", "--keys-file", str(keys_py)])
    with pytest.raises(SystemExit):   # never inside the repository
        mod.main(["--dir", str(ROOT / "keys"), "--keys-file", str(keys_py)])
