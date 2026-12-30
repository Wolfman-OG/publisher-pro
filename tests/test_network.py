"""Stage 6c: network mode with encryption."""

from __future__ import annotations

import sys
import os
import threading
import time

import pytest
import uvicorn

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from client.api_client import ApiClient, ServerUnreachable  # noqa: E402
from server.main import create_app, main, set_config_value  # noqa: E402
from server.security.tls import make_self_signed  # noqa: E402
from shared.tls import fetch_certificate, fingerprint, fingerprint_file  # noqa: E402
from tests.test_ui import free_port  # noqa: E402


@pytest.fixture()
def certs(tmp_path):
    a = (tmp_path / "a.crt", tmp_path / "a.key")
    b = (tmp_path / "b.crt", tmp_path / "b.key")
    make_self_signed(*a, ips=["10.0.0.5"])
    make_self_signed(*b)
    return a, b


@pytest.fixture()
def tls_server(settings, database, certs):
    """The API over TLS, as other computers see it in network mode."""
    (cert, key), _ = certs
    port = free_port()
    config = uvicorn.Config(create_app(settings, database), host="127.0.0.1", port=port, log_config=None,
                            ssl_certfile=str(cert), ssl_keyfile=str(key))
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    yield f"https://127.0.0.1:{port}", port
    server.should_exit = True
    thread.join(5)


def test_certificate_and_fingerprint(certs):
    (cert, key), (other, _) = certs
    pem = cert.read_text()
    from cryptography import x509

    c = x509.load_pem_x509_certificate(pem.encode())
    sans = c.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert "localhost" in sans.get_values_for_type(x509.DNSName)
    assert {str(i) for i in sans.get_values_for_type(x509.IPAddress)} >= {"127.0.0.1", "10.0.0.5"}
    fp = fingerprint(pem)
    assert len(fp.split()) == 16 and fp == fingerprint_file(cert) != fingerprint_file(other)
    if sys.platform != "win32":  # Windows has no Unix file permissions
        assert oct(key.stat().st_mode)[-3:] == "640"


def test_pinned_connection(tls_server, certs):
    url, port = tls_server
    (cert, _), (other, _) = certs
    presented = fetch_certificate("127.0.0.1", port)
    assert fingerprint(presented) == fingerprint_file(cert)

    trusted = ApiClient(url, pinned_pem=cert.read_text())
    assert trusted.health()["status"] == "ok"
    assert trusted.is_remote is False  # 127.0.0.1 here; a real server address is remote
    trusted.close()

    impostor = ApiClient(url, pinned_pem=other.read_text())
    with pytest.raises(ServerUnreachable, match="different security certificate"):
        impostor.health()
    impostor.close()

    unpinned = ApiClient(url)  # an unknown self-signed certificate is never accepted silently
    with pytest.raises(ServerUnreachable):
        unpinned.health()
    unpinned.close()


def test_config_edit_keeps_comments(tmp_path):
    conf = tmp_path / "server.conf"
    conf.write_text("# my note\n[server]\nhost = 127.0.0.1\n\n[network]\n# comment\nenabled = false\nport = 8766\n")
    set_config_value(conf, "network", "enabled", "true")
    set_config_value(conf, "security", "session_hours", "8")
    text = conf.read_text()
    assert "# my note" in text and "# comment" in text
    assert "enabled = true" in text and "enabled = false" not in text
    assert "[security]\nsession_hours = 8" in text


def test_network_command(tmp_path, monkeypatch, capsys):
    conf = tmp_path / "server.conf"
    conf.write_text("[network]\nenabled = false\nport = 8766\n"
                    f"cert = {tmp_path}/tls/server.crt\nkey = {tmp_path}/tls/server.key\n")
    monkeypatch.setenv("PUBLISHER_PRO_CONFIG", str(conf))
    monkeypatch.setenv("PUBLISHER_PRO_NO_SYSTEM_CHANGES", "1")
    monkeypatch.setenv("PUBLISHER_PRO_LOG_DIR", "")
    assert main(["network", "on"]) == 0
    out = capsys.readouterr().out
    assert "Network sharing on" in out and "Fingerprint:" in out
    assert (tmp_path / "tls" / "server.crt").is_file()
    assert "enabled = true" in conf.read_text()
    first = fingerprint_file(tmp_path / "tls" / "server.crt")
    assert main(["network", "off"]) == 0 and "enabled = false" in conf.read_text()
    assert main(["network", "on"]) == 0  # the same certificate is kept, so other computers stay trusted
    assert fingerprint_file(tmp_path / "tls" / "server.crt") == first


def test_network_status_api(api, settings, certs):
    (cert, key), _ = certs
    settings.tls_cert, settings.network_enabled = cert, True
    info = api.get("/api/network").json()
    assert info["enabled"] is True and info["port"] == 8766
    assert info["fingerprint"] == fingerprint_file(cert)


def test_connect_and_sharing_screens(tls_server, certs, set_up_client, monkeypatch):
    from PySide6.QtWidgets import QApplication

    from client.ui.network import ConnectDialog, NetworkSharingDialog, saved_server

    QApplication.instance() or QApplication([])
    url, port = tls_server
    (cert, _), _ = certs
    local = ApiClient("http://127.0.0.1:1")
    dlg = ConnectDialog(local)
    dlg.host.setText("127.0.0.1")
    dlg.port.setValue(port)
    dlg.find()
    assert fingerprint_file(cert) in dlg.found.text() and dlg.trust.isEnabled()
    dlg.connect_to()
    assert dlg.result() == ConnectDialog.Accepted
    assert local.base_url == url and local.health()["status"] == "ok"
    assert saved_server() == (url, cert.read_text())
    assert [c["name"] for c in local.companies()] == ["Blue Mountain Hardware Ltd"]

    back = ConnectDialog(local)
    back.use_local()
    assert saved_server()[0] == "http://127.0.0.1:8765" and saved_server()[1] is None

    bad = ConnectDialog(local)
    bad.host.setText("127.0.0.1")
    bad.port.setValue(free_port())  # nothing listening
    bad.find()
    assert "Couldn't reach" in bad.found.text() and not bad.trust.isEnabled()

    # Sharing screen with a stand-in for Mint's password prompt.
    shared = ApiClient(url, pinned_pem=cert.read_text())
    shared.login("admin", "Secret123")
    calls = []
    sharing = NetworkSharingDialog(shared, runner=lambda a: (calls.append(a), (True, "ok"))[1])
    assert "OFF" in sharing.status.text() and sharing.toggle.text() == "Turn sharing on…"
    sharing.switch()
    assert calls == ["on"] and "Done" in sharing.message.text()


def test_wizard_offers_connecting_elsewhere():
    from PySide6.QtWidgets import QApplication

    from client.ui.setup_wizard import SetupWizard

    QApplication.instance() or QApplication([])
    wiz = SetupWizard(ApiClient("http://127.0.0.1:1"))
    wiz.page(wiz.startId()).connect_button.click()
    assert wiz.connect_requested and wiz.result() == SetupWizard.Rejected
