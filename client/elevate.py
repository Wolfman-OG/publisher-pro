"""Running an administrator task from the desktop app on Windows.

Linux uses pkexec (Mint's password prompt). On Windows, the server program is
started with "Run as administrator", so Windows shows its UAC prompt. A program
started that way can't hand back its output directly, so it writes it to a file
(--output-file) that is read here and deleted.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from typing import Optional

CANCELLED = 1223          # ERROR_CANCELLED: the person said No to the UAC prompt


def server_exe() -> Optional[Path]:
    """publisher-pro-server.exe in the install folder (…\\Publisher Pro\\server)."""
    from shared.platform_paths import install_dir

    for p in (install_dir() / "server" / "publisher-pro-server.exe",
              Path(sys.executable).resolve().parent.parent / "server" / "publisher-pro-server.exe"):
        if p.is_file():
            return p
    return None


def _shell_execute_wait(exe: str, params: str, timeout_s: int) -> int:
    """ShellExecuteEx with the "runas" verb, then wait for the program to finish. Returns its exit code."""
    import ctypes
    from ctypes import wintypes

    class SHELLEXECUTEINFOW(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("fMask", ctypes.c_ulong), ("hwnd", wintypes.HWND),
                    ("lpVerb", wintypes.LPCWSTR), ("lpFile", wintypes.LPCWSTR), ("lpParameters", wintypes.LPCWSTR),
                    ("lpDirectory", wintypes.LPCWSTR), ("nShow", ctypes.c_int), ("hInstApp", wintypes.HINSTANCE),
                    ("lpIDList", ctypes.c_void_p), ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY),
                    ("dwHotKey", wintypes.DWORD), ("hIconOrMonitor", wintypes.HANDLE), ("hProcess", wintypes.HANDLE)]

    SEE_MASK_NOCLOSEPROCESS = 0x00000040
    SEE_MASK_NO_CONSOLE = 0x00008000
    info = SHELLEXECUTEINFOW()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = SEE_MASK_NOCLOSEPROCESS | SEE_MASK_NO_CONSOLE
    info.lpVerb = "runas"
    info.lpFile = exe
    info.lpParameters = params
    info.nShow = 0   # SW_HIDE
    if not ctypes.windll.shell32.ShellExecuteExW(ctypes.byref(info)):
        return ctypes.GetLastError() or CANCELLED
    kernel32 = ctypes.windll.kernel32
    kernel32.WaitForSingleObject(info.hProcess, timeout_s * 1000)
    code = wintypes.DWORD()
    kernel32.GetExitCodeProcess(info.hProcess, ctypes.byref(code))
    kernel32.CloseHandle(info.hProcess)
    return code.value


def quote(arg: str) -> str:
    """Quote one argument for a Windows command line."""
    if arg and not any(c in arg for c in ' \t"'):
        return arg
    out, backslashes = '"', 0
    for c in arg:
        if c == "\\":
            backslashes += 1
            continue
        if c == '"':
            out += "\\" * (backslashes * 2 + 1) + '"'
        else:
            out += "\\" * backslashes + c
        backslashes = 0
    return out + "\\" * (backslashes * 2) + '"'


def run_server_elevated(args: list[str], timeout_s: int = 300, runner=_shell_execute_wait) -> tuple[int, str]:
    """Run publisher-pro-server.exe ARGS as administrator. Returns (exit code, its output)."""
    exe = server_exe()
    if exe is None:
        return 127, "Publisher Pro's server program wasn't found. Reinstall Publisher Pro."
    fd, out_path = tempfile.mkstemp(prefix="publisher-pro-", suffix=".txt")
    os.close(fd)
    try:
        params = " ".join(quote(a) for a in [*args, "--output-file", out_path])
        code = runner(str(exe), params, timeout_s)
        text = Path(out_path).read_text(encoding="utf-8", errors="replace") if os.path.exists(out_path) else ""
        return code, text.strip()
    finally:
        try:
            os.unlink(out_path)
        except OSError:
            pass
