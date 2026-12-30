"""Stage 13: Ed25519, licence keys, the trial, and counting users signed in at once."""

from __future__ import annotations

import sys
from datetime import date, timedelta

import pytest

from server.licensing import ed25519, keys, licence
from tests.conftest import login

SECRET = ed25519.new_secret()


@pytest.fixture(autouse=True)
def test_key(monkeypatch, roomy_trial):
    monkeypatch.setitem(keys.LICENCE_KEYS, "test", ed25519.public_key(SECRET).hex())
    monkeypatch.setattr(licence, "TRIAL_USERS", 3)


def make(users=3, **extra):
    details = {"product": "publisher-pro", "id": "AL-TEST-1", "licensee": "Port Antonio Hardware Ltd",
               "email": "accounts@pah.com.jm", "users": users, "issued": "2026-12-26", "kind": "perpetual",
               "updates": "lifetime", "key": "test", **extra}
    return licence.make(details, SECRET)


def test_ed25519_rfc8032_vectors():
    sk = bytes.fromhex("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60")
    assert ed25519.public_key(sk).hex() == "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a"
    sig = ed25519.sign(sk, b"")
    assert sig.hex() == ("e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bacc61e3970"
                         "1cf9b46bd25bf5f0595bbe24655141438e7a100b")
    assert ed25519.verify(ed25519.public_key(sk), b"", sig)
    assert not ed25519.verify(ed25519.public_key(sk), b"x", sig)
    sk2 = bytes.fromhex("4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb")
    assert ed25519.sign(sk2, b"\x72").hex() == (
        "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da085ac1e43e15996e458f3613d0f11d8c387b2e"
        "aeb4302aeeb00d291612bb0c00")


def test_ed25519_agrees_with_cryptography():
    crypto = pytest.importorskip("cryptography.hazmat.primitives.asymmetric.ed25519")
    for n in range(5):
        sk = ed25519.new_secret()
        msg = bytes(range(n * 37 % 256)) * (n + 1)
        theirs = crypto.Ed25519PrivateKey.from_private_bytes(sk)
        from cryptography.hazmat.primitives import serialization

        pub = theirs.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        assert pub == ed25519.public_key(sk)
        assert theirs.sign(msg) == ed25519.sign(sk, msg)
        assert ed25519.verify(pub, msg, theirs.sign(msg))


def test_read_licence():
    text = make(users=5)
    d = licence.read(text)
    assert d["users"] == 5 and d["licensee"] == "Port Antonio Hardware Ltd"
    # Pasted with extra spaces and line breaks, or without the BEGIN/END lines, it still reads.
    body = text.split("\n")[1:-2]
    assert licence.read("  " + "\n\n".join(body) + "  ")["users"] == 5


def test_tampered_or_foreign_licences_are_refused():
    import base64
    import json

    text = make(users=1)
    token = "".join(text.strip().split("\n")[1:-1])
    body_b64, sig = token.split(".")
    body = json.loads(base64.urlsafe_b64decode(body_b64 + "=" * (-len(body_b64) % 4)))
    body["users"] = 50
    forged = base64.urlsafe_b64encode(json.dumps(body, separators=(",", ":"), sort_keys=True).encode()).decode().rstrip("=")
    with pytest.raises(licence.LicenceError, match="signature doesn't match"):
        licence.read(f"{forged}.{sig}")
    other = ed25519.new_secret()
    with pytest.raises(licence.LicenceError, match="signature doesn't match"):
        licence.read(licence.make({"product": "publisher-pro", "users": 3, "key": "test"}, other))
    with pytest.raises(licence.LicenceError, match="different product"):
        licence.read(licence.make({"product": "other", "users": 3, "key": "test"}, SECRET))
    with pytest.raises(licence.LicenceError, match="isn't a licence key"):
        licence.read("hello")
    with pytest.raises(licence.LicenceError, match="damaged"):
        licence.read("abc.def")


def test_make_license_tool(tmp_path, monkeypatch, capsys):
    from tools import make_license

    key = tmp_path / "keys" / "licence.key"
    make_license.main(["genkey", "--out", str(key), "--id", "mine"])
    out = capsys.readouterr().out
    public = out.strip().splitlines()[-1].split('"')[3]
    if sys.platform != "win32":  # Windows has no Unix file permissions
        assert oct(key.stat().st_mode)[-3:] == "600"
    with pytest.raises(SystemExit):
        make_license.main(["genkey", "--out", str(key), "--id", "mine"])  # never overwrites
    monkeypatch.setitem(keys.LICENCE_KEYS, "mine", public)
    make_license.main(["issue", "--key", str(key), "--licensee", "Folly Point Builders", "--users", "4",
                       "--out-dir", str(tmp_path)])
    issued = (tmp_path / "Folly Point Builders.licence").read_text()
    d = licence.read(issued)
    assert d["users"] == 4 and d["key"] == "mine" and d["kind"] == "perpetual" and d["updates"] == "lifetime"


def test_trial_and_reminders(api, settings):
    st = api.get("/api/licence").json()
    assert st["state"] == "trial" and st["users"] == 3 and st["trial_days_left"] == 30
    assert st["reminder"] is None and st["in_use"] == 1 and st["signed_in"][0]["username"] == "admin"
    licence.trial_path(settings).write_text((date.today() - timedelta(days=40)).isoformat())
    st = api.get("/api/licence").json()
    assert st["trial_days_left"] == 0 and "trial has ended" in st["reminder"]
    assert api.get("/api/customers").status_code == 200  # reminders only: nothing is locked
    assert login(api).status_code == 200


def test_enter_licence_and_user_limit(api, settings):
    r = api.put("/api/licence", json={"text": "-----BEGIN PUBLISHER PRO LICENCE-----\nnot a licence\n"})
    assert r.status_code == 400
    r = api.put("/api/licence", json={"text": make(users=2)})
    assert r.status_code == 200, r.text
    st = r.json()
    assert st["state"] == "licensed" and st["users"] == 2 and st["licensee"] == "Port Antonio Hardware Ltd"
    if sys.platform != "win32":  # Windows has no Unix file permissions
        assert oct(licence.licence_path(settings).stat().st_mode)[-3:] == "640"
    for name in ("marcia", "devon"):
        assert api.post("/api/users", json={"username": name, "full_name": name.title(), "password": "Secret123",
                                            "role": "sales", "must_change_password": False}).status_code == 201
    first = login(api, "marcia", "Secret123")
    assert first.status_code == 200            # admin + marcia = 2
    again = login(api, "marcia", "Secret123")
    assert again.status_code == 200            # the same person on a second computer counts once
    full = login(api, "devon", "Secret123")
    assert full.status_code == 403 and "All 2 users this licence allows are signed in" in full.json()["detail"]
    # A non-administrator sees the count but not who.
    st = api.get("/api/licence", headers={"Authorization": f"Bearer {first.json()['token']}"}).json()
    assert st["in_use"] == 2 and st["signed_in"] == []
    # The administrator signs marcia out to free her place.
    st = api.get("/api/licence").json()
    for s in [s for s in st["signed_in"] if s["username"] == "marcia"]:
        assert api.delete(f"/api/licence/sessions/{s['company_id']}/{s['session_id']}").status_code == 200
    assert login(api, "devon", "Secret123").status_code == 200
    # Only administrators change the licence.
    clerk = {"Authorization": f"Bearer {login(api, 'admin').json()['token']}"}
    assert api.delete("/api/licence", headers=clerk).status_code == 200
    assert api.get("/api/licence").json()["state"] == "trial"


def test_signed_out_users_free_their_place(api, settings):
    api.put("/api/licence", json={"text": make(users=1)})
    api.post("/api/users", json={"username": "lorna", "full_name": "Lorna", "password": "Secret123",
                                 "role": "sales", "must_change_password": False})
    r = login(api, "lorna", "Secret123")
    assert r.status_code == 403 and r.json()["detail"].startswith("The 1 user this licence allows is already signed in")
    api.post("/api/auth/logout")
    assert login(api, "lorna", "Secret123").status_code == 200


def test_damaged_licence_file_falls_back_to_trial(api, settings):
    licence.licence_path(settings).write_text("rubbish")
    assert api.get("/api/licence").json()["state"] == "trial"
