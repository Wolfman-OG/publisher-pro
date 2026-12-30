"""Checking for and installing updates (Help > Check for Updates).

Releases are published on GitHub (shared/release.py). An update is offered
only when its SHA256SUMS file carries a valid signature from a key the app
ships with (server/licensing/keys.py RELEASE_KEYS), and the downloaded .deb
must match its checksum there. The checked .deb is then opened in Linux Mint's
package installer, which asks for the computer's password, so nobody needs the
terminal. Nothing about the books is sent anywhere: the check is an ordinary
download of the public release list.
"""

from __future__ import annotations

import hashlib
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

import httpx

from server.licensing import ed25519, keys
from shared import __version__
from shared.release import CHECKSUMS, SIGNATURE, UPDATE_REPO


class UpdateError(Exception):
    pass


@dataclass
class Release:
    version: str
    name: str
    notes: str
    url: str
    deb_name: str
    deb_url: str
    deb_size: int
    sums_url: str
    sig_url: str


def parse_version(v: str) -> tuple:
    """'v1.2.3' -> (1, 2, 3, 1); '1.0.0rc1' / '1.0.0~rc1' -> (1, 0, 0, 0, 1) so a release candidate
    comes before the release itself."""
    v = v.strip().lstrip("vV")
    m = re.match(r"^(\d+)\.(\d+)(?:\.(\d+))?(?:[~.-]?(rc|beta|b|alpha|a)\.?(\d+))?", v)
    if not m:
        return (0,)
    nums = tuple(int(x or 0) for x in m.group(1, 2, 3))
    return nums + ((0, int(m.group(5))) if m.group(4) else (1, 0))


def newer(latest: str, current: Optional[str] = None) -> bool:
    return parse_version(latest) > parse_version(current or __version__)


def client(transport=None) -> httpx.Client:
    return httpx.Client(timeout=30, follow_redirects=True, transport=transport,
                        headers={"User-Agent": f"PublisherPro/{__version__}", "Accept": "application/vnd.github+json"})


WINDOWS_ASSET = re.compile(r"^PublisherPro-Setup-[\d.]+\.exe$")


def installer_asset(assets: dict, windows: Optional[bool] = None):
    """The installer for this computer: the .deb on Linux, PublisherPro-Setup-<version>.exe on Windows."""
    if windows is None:
        windows = sys.platform == "win32"
    if windows:
        return next((a for n, a in assets.items() if WINDOWS_ASSET.match(n)), None)
    return next((a for n, a in assets.items() if n.endswith("_amd64.deb")), None)


def latest(http: httpx.Client, repo: str = UPDATE_REPO) -> Optional[Release]:
    try:
        r = http.get(f"https://api.github.com/repos/{repo}/releases/latest")
    except httpx.HTTPError as exc:
        raise UpdateError(f"Couldn't reach GitHub to check for updates ({exc.__class__.__name__}). "
                          "Check the internet connection.") from exc
    if r.status_code == 404:
        return None  # nothing published yet
    if r.status_code >= 400:
        raise UpdateError(f"GitHub answered {r.status_code} when checking for updates; try again later.")
    data = r.json()
    assets = {a["name"]: a for a in data.get("assets", [])}
    deb = installer_asset(assets)
    if deb is None or CHECKSUMS not in assets or SIGNATURE not in assets:
        return None  # an unsigned or incomplete release is never offered
    return Release(version=data.get("tag_name", "").lstrip("vV"), name=data.get("name") or data.get("tag_name", ""),
                   notes=data.get("body") or "", url=data.get("html_url", ""), deb_name=deb["name"],
                   deb_url=deb["browser_download_url"], deb_size=deb.get("size", 0),
                   sums_url=assets[CHECKSUMS]["browser_download_url"], sig_url=assets[SIGNATURE]["browser_download_url"])


def check(http: Optional[httpx.Client] = None) -> Optional[Release]:
    """The newer release, if there is one."""
    own = http is None
    http = http or client()
    try:
        rel = latest(http)
        return rel if rel and newer(rel.version) else None
    finally:
        if own:
            http.close()


def verified_sums(http: httpx.Client, rel: Release) -> dict[str, str]:
    """The checksums of the release's files, once their signature is checked."""
    sums_text = http.get(rel.sums_url).text
    sig_text = http.get(rel.sig_url).text
    kid = re.search(r"key_id\s*=\s*(\S+)", sig_text)
    sig = re.search(r"signature\s*=\s*([0-9a-f]{128})", sig_text)
    public = keys.RELEASE_KEYS.get(kid.group(1)) if kid else None
    if not (public and sig and ed25519.verify(bytes.fromhex(public), sums_text.encode(), bytes.fromhex(sig.group(1)))):
        raise UpdateError("This update isn't signed by the publisher of Publisher Pro, so it won't be installed.")
    out = {}
    for line in sums_text.splitlines():
        parts = line.split()
        if len(parts) == 2:
            out[parts[1].lstrip("*")] = parts[0].lower()
    return out


def download(http: httpx.Client, rel: Release, folder: Path,
             progress: Optional[Callable[[int, int], bool]] = None) -> Path:
    """Download and check the .deb. progress(done, total) may return False to cancel."""
    expected = verified_sums(http, rel).get(rel.deb_name)
    if not expected:
        raise UpdateError("The update's checksum list doesn't include its installer.")
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / rel.deb_name
    partial = target.with_suffix(".part")
    h = hashlib.sha256()
    done = 0
    cancelled = False
    with http.stream("GET", rel.deb_url) as r:
        if r.status_code >= 400:
            raise UpdateError(f"The download failed ({r.status_code}).")
        total = int(r.headers.get("content-length") or rel.deb_size or 0)
        with partial.open("wb") as f:
            for chunk in r.iter_bytes(1 << 16):
                f.write(chunk)
                h.update(chunk)
                done += len(chunk)
                if progress and progress(done, total) is False:
                    cancelled = True
                    break
    if cancelled:   # delete only after the file is closed: Windows can't delete an open file
        partial.unlink(missing_ok=True)
        raise UpdateError("Download cancelled.")
    if h.hexdigest() != expected:
        partial.unlink(missing_ok=True)
        raise UpdateError("The downloaded installer doesn't match its signed checksum, so it was deleted. "
                          "Try again later.")
    partial.replace(target)
    return target


def open_installer(path: Path, runner=subprocess.Popen, windows: Optional[bool] = None) -> None:
    """Open the checked installer: on Windows setup.exe (Windows asks for permission; the app closes
    itself so its files can be replaced); on Linux Mint the .deb in the package installer."""
    if windows is None:
        windows = sys.platform == "win32"
    if windows:
        try:
            runner([str(path), "/SP-", "/CLOSEAPPLICATIONS", "/RESTARTAPPLICATIONS"])
        except OSError as exc:
            raise UpdateError(f"Couldn't start the installer. Double-click {path} to install the update.") from exc
        return
    # Linux Mint 21 and later open .deb files with Captain; older systems with GDebi.
    for cmd in (["captain", str(path)], ["gdebi-gtk", str(path)], ["xdg-open", str(path)]):
        try:
            runner(cmd)
            return
        except FileNotFoundError:
            continue
    raise UpdateError(f"Couldn't open the installer. Double-click {path} to install the update.")
