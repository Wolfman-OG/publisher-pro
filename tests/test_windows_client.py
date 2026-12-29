"""The desktop app's Windows paths, checked on Linux with stand-ins for Windows itself."""

from __future__ import annotations

from pathlib import Path

import pytest

from client import elevate, updates


def test_quote_follows_windows_rules():
    assert elevate.quote("admin") == "admin"
    assert elevate.quote("C:\\Program Files\\x") == '"C:\\Program Files\\x"'
    assert elevate.quote('say "hi"') == '"say \\"hi\\""'
    assert elevate.quote("ends\\ with\\") == '"ends\\ with\\\\"'


def test_run_server_elevated_reads_the_output_file(monkeypatch, tmp_path):
    exe = tmp_path / "server" / "publisher-pro-server.exe"
    exe.parent.mkdir()
    exe.write_text("")
    monkeypatch.setattr(elevate, "server_exe", lambda: exe)
    seen = {}

    def fake_runner(path, params, timeout):
        seen["path"], seen["params"] = path, params
        out = params.split("--output-file ")[1].strip('"')
        Path(out).write_text("Network sharing on\nPort: 8766\n")
        return 0

    code, out = elevate.run_server_elevated(["network", "on"], runner=fake_runner)
    assert code == 0 and out.endswith("Port: 8766") and seen["params"].startswith("network on --output-file ")
    out_file = seen["params"].split("--output-file ")[1].strip('"')
    assert not Path(out_file).exists()       # cleaned up
    code, _ = elevate.run_server_elevated(["network", "on"], runner=lambda *a: elevate.CANCELLED)
    assert code == elevate.CANCELLED


def test_windows_password_reset_uses_a_temporary_file(monkeypatch, tmp_path):
    from client.ui import login

    exe = tmp_path / "publisher-pro-server.exe"
    exe.write_text("")
    monkeypatch.setattr(elevate, "server_exe", lambda: exe)
    got = {}

    def runner(path, params, timeout):
        parts = params.split(" ")
        pw_file = parts[parts.index("--password-file") + 1].strip('"')
        got["password"] = Path(pw_file).read_text()
        got["args"] = parts[:3]
        Path(parts[parts.index("--output-file") + 1].strip('"')).write_text("Password reset for admin\n")
        return 0

    ok, msg = login.run_reset_windows("admin", "New-Pass-8488", "main", runner=runner)
    assert ok and msg == "Password reset for admin"
    assert got == {"password": "New-Pass-8488", "args": ["reset-password", "admin", "main"]}
    ok, msg = login.run_reset_windows("admin", "x", runner=lambda *a: elevate.CANCELLED)
    assert not ok and "permission was not given" in msg


def test_updates_pick_the_installer_for_the_computer(tmp_path):
    assets = {"publisher-pro_0.24.0_amd64.deb": {"name": "deb"}, "PublisherPro-Setup-0.24.0.exe": {"name": "exe"},
              "SHA256SUMS": {}, "SHA256SUMS.sig": {}}
    assert updates.installer_asset(assets, windows=True)["name"] == "exe"
    assert updates.installer_asset(assets, windows=False)["name"] == "deb"
    started = []
    updates.open_installer(tmp_path / "PublisherPro-Setup-0.24.0.exe", runner=started.append, windows=True)
    assert started[0][0].endswith("PublisherPro-Setup-0.24.0.exe") and "/CLOSEAPPLICATIONS" in started[0]


def test_reset_password_reads_and_deletes_the_password_file(tmp_path, monkeypatch):
    """The server side of the Windows reset: --password-file, and --output-file for the result."""
    import subprocess
    import sys

    pw = tmp_path / "pw.txt"
    pw.write_text("short")
    out = tmp_path / "out.txt"
    r = subprocess.run([sys.executable, "-m", "server.main", "reset-password", "admin", "main", "--password-file",
                        str(pw), "--output-file", str(out)], capture_output=True, text=True,
                       env={"PATH": "/usr/bin:/bin", "PUBLISHER_PRO_LOG_DIR": "", "PUBLISHER_PRO_CONFIG": "/nonexistent",
                            "PYTHONPATH": str(Path(__file__).resolve().parents[1])})
    assert r.returncode == 3                      # too short, so nothing changed
    assert not pw.exists() and "at least" in out.read_text().lower()


def test_platform_defaults():
    from shared import platform_paths as pp

    win = pp.defaults(windows=True)
    assert str(win["config"]).endswith("server.conf") and "Publisher Pro" in str(win["data"])
    assert win["db_url"].endswith("@127.0.0.1:5433/publisher_pro")
    assert pp.defaults(windows=False)["data"] == Path("/var/lib/publisher-pro")
