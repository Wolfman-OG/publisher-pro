"""Stage 13: signed releases and the in-app update check, against a pretend GitHub."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import httpx
import pytest

from client import updates
from server.licensing import ed25519, keys
from scripts import sign_release

SECRET = ed25519.new_secret()
KEY_TEXT = f"key_id = test\nsecret = {SECRET.hex()}\n"
DEB = b"pretend .deb contents " * 1000


@pytest.fixture(autouse=True)
def release_key(monkeypatch):
    monkeypatch.setitem(keys.RELEASE_KEYS, "test", ed25519.public_key(SECRET).hex())
    monkeypatch.setattr(updates.sys, "platform", "linux")  # these releases hold a .deb


def make_release(tmp_path: Path, version="9.1.0", deb=DEB, key=KEY_TEXT, sign=True) -> Path:
    dist = tmp_path / "dist"
    dist.mkdir(exist_ok=True)
    (dist / f"publisher-pro_{version}_amd64.deb").write_bytes(deb)
    (dist / f"publisher-pro_{version}_amd64.deb.sha256").write_text("ignored")
    if sign:
        sign_release.sign(dist, key)
    return dist


def github(dist: Path, version="9.1.0", status=200, swap_deb: bytes = None):
    def handler(request: httpx.Request):
        url = str(request.url)
        if url.endswith("/releases/latest"):
            if status != 200:
                return httpx.Response(status)
            assets = [{"name": f.name, "size": f.stat().st_size,
                       "browser_download_url": f"https://github.example/dl/{f.name}"} for f in dist.iterdir()]
            return httpx.Response(200, json={"tag_name": f"v{version}", "name": f"Publisher Pro {version}",
                                             "body": "## What's new\n- Faster reports", "html_url": "https://x",
                                             "assets": assets})
        name = url.rsplit("/", 1)[-1]
        data = (dist / name).read_bytes()
        if swap_deb is not None and name.endswith(".deb"):
            data = swap_deb
        return httpx.Response(200, content=data, headers={"content-length": str(len(data))})

    return updates.client(httpx.MockTransport(handler))


def test_versions():
    assert updates.parse_version("v1.2.3") > updates.parse_version("1.2.2")
    assert updates.parse_version("1.0.0") > updates.parse_version("1.0.0rc1")
    assert updates.parse_version("1.0.0~rc2") > updates.parse_version("1.0.0rc1")
    assert updates.parse_version("0.14.0") > updates.parse_version("0.13.9")
    assert updates.newer("9.0.0") and not updates.newer("0.0.1")


def test_sign_release_writes_checksums(tmp_path):
    dist = make_release(tmp_path)
    sums = (dist / "SHA256SUMS").read_text()
    assert hashlib.sha256(DEB).hexdigest() in sums and ".sha256" not in sums
    sig = (dist / "SHA256SUMS.sig").read_text()
    assert "key_id = test" in sig
    # Without a key the script explains and signs nothing.
    other = tmp_path / "other"
    other.mkdir()
    (other / "a.deb").write_bytes(b"x")
    sign_release.main([str(other)])
    assert not (other / "SHA256SUMS").exists()


def test_check_finds_a_newer_signed_release(tmp_path):
    dist = make_release(tmp_path)
    rel = updates.check(github(dist))
    assert rel.version == "9.1.0" and rel.deb_name == "publisher-pro_9.1.0_amd64.deb"
    assert "Faster reports" in rel.notes


def test_no_update_when_current_or_unsigned_or_nothing_published(tmp_path):
    dist = make_release(tmp_path, version="0.0.1")
    assert updates.check(github(dist, version="0.0.1")) is None
    (tmp_path / "b").mkdir()
    unsigned = make_release(tmp_path / "b", sign=False)
    assert updates.check(github(unsigned)) is None       # an unsigned release is never offered
    assert updates.check(github(dist, status=404)) is None
    with pytest.raises(updates.UpdateError, match="answered 500"):
        updates.check(github(dist, status=500))


def test_download_checks_signature_and_checksum(tmp_path):
    dist = make_release(tmp_path)
    http = github(dist)
    rel = updates.check(http)
    seen = []
    path = updates.download(http, rel, tmp_path / "Downloads", lambda d, t: seen.append((d, t)) or True)
    assert path.read_bytes() == DEB and seen[-1][0] == len(DEB)
    # A changed installer is refused and deleted.
    http = github(dist, swap_deb=b"something else")
    with pytest.raises(updates.UpdateError, match="doesn't match its signed checksum"):
        updates.download(http, rel, tmp_path / "D2")
    assert not list((tmp_path / "D2").glob("*.deb"))
    # Cancelling.
    with pytest.raises(updates.UpdateError, match="cancelled"):
        updates.download(github(dist), rel, tmp_path / "D3", lambda d, t: False)


def test_a_release_signed_with_another_key_is_refused(tmp_path, monkeypatch):
    forger = f"key_id = test\nsecret = {ed25519.new_secret().hex()}\n"
    dist = make_release(tmp_path, key=forger)
    http = github(dist)
    rel = updates.check(http)
    with pytest.raises(updates.UpdateError, match="isn't signed by the publisher"):
        updates.download(http, rel, tmp_path / "Downloads")


def test_open_installer_tries_mint_first():
    calls = []

    def runner(cmd):
        calls.append(cmd[0])
        if cmd[0] == "captain":
            raise FileNotFoundError
        return None

    updates.open_installer(Path("/tmp/x.deb"), runner, windows=False)
    assert calls == ["captain", "gdebi-gtk"]
