# Publisher Pro build guide: Linux Mint

How the Linux Mint version is built, packaged, tested and released. The stage plan and the features themselves are in
the main build guide (`docs/Publisher_Pro_build_guide.md`); Windows and macOS have their own guides
(`docs/build_guide_windows.md`, `docs/build_guide_macos.md`).

**Status:** built and released since 0.1.0 (the first platform). Current version: 0.26.0.

## What users get

One file, `publisher-pro_<version>_amd64.deb`, for every supported system:

| System | Python it uses |
| --- | --- |
| Linux Mint 21.x | 3.10 |
| Linux Mint 22.x | 3.12 |
| LMDE 7 | 3.13 |

Users double-click it (or install it with the Software Manager). No terminal is needed for anything: installing,
updating, a forgotten password, network sharing or removing it.

## What the .deb does

| When | What happens | Where |
| --- | --- | --- |
| Before installing | If the old *Accounting App* is there, its data, database and settings are moved across (with a safety copy first) | `installer/linux/preinst` |
| Installing | apt installs what's needed from Mint's own repositories (Python, PostgreSQL, pkexec); the app's own libraries come inside the .deb as wheels for each Python version, so nothing is downloaded from PyPI on the user's computer | `installer/linux/control` |
| After installing | Builds the program's Python environment in `/opt/publisher-pro/venv` from the bundled wheels (`bin/build-venv`); creates the `publisher-pro` system account, folders and database; on an upgrade, backs up every company first; runs database upgrades; starts the `publisher-pro-api` service; adds the menu entry | `installer/linux/postinst` |
| Running | The API server runs as a systemd service; the desktop app is a menu entry (`publisher-pro`) | `publisher-pro-api.service`, `publisher-pro.desktop` |
| Admin tasks from the app | Forgotten password and network sharing ask for the computer's password through pkexec | `com.publisherpro.policy`, `bin/reset-password`, `bin/network-sharing` |
| Removing | Stops the service and deletes **everything**: databases, backups, settings, logs, the account, the firewall rule | `installer/linux/prerm`, `postrm` |

| Folder | Holds |
| --- | --- |
| `/opt/publisher-pro` | The program, its wheels and its Python environment |
| `/etc/publisher-pro/server.conf` | Server settings |
| `/var/lib/publisher-pro` | Data (TLS keys, email keys, attachments) |
| `/var/backups/publisher-pro` | Backups |
| `/var/log/publisher-pro` | Logs |

## Building it on your computer

Needs Linux Mint (or Ubuntu/Debian), Python 3.10 or later with pip and venv, `dpkg-deb`, and internet access to PyPI
(to fetch the wheels). The tests also need PostgreSQL.

```bash
sudo apt install python3-pip python3-venv postgresql
cd publisher-pro
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt -e .

# tests (uses a PostgreSQL account that may create databases)
export PUBLISHER_PRO_TEST_ADMIN_URL="postgresql+psycopg:///postgres?host=/var/run/postgresql"
sudo -u postgres createuser -s "$USER"      # once, so your account can create test databases
python -m pytest

# the .deb (add SKIP_TESTS=1 to skip the tests)
bash scripts/build_linux.sh
```

The result is `dist/publisher-pro_<version>_amd64.deb` (about 165 MB, because it carries every library for every
supported Python version).

`scripts/build_linux.sh` runs the tests, builds the app's wheel, fetches the library wheels for Python 3.10 to 3.14
(`scripts/fetch_wheels.sh`, `scripts/complete_wheels.py`), writes the third-party notices, and packs the .deb
(`installer/linux/build_deb.sh`).

## Testing a build

Before each release, on a spare Mint computer or virtual machine:

1. **Fresh install:** install the .deb, open Publisher Pro from the menu, set up a company, make an invoice and open
   its PDF, make a backup.
2. **Upgrade:** install the previous version, add some data, then install the new one. Everything must still be
   there, and a pre-upgrade backup must be in `/var/backups/publisher-pro`.
3. **Oldest Python:** do 1 on Linux Mint 21 (Python 3.10) as well as the newest Mint.
4. **Removal:** remove it with `sudo apt purge publisher-pro` (or Synaptic) and check that `/opt/publisher-pro`,
   `/var/lib/publisher-pro`, the `publisher-pro` account and the databases are gone, and that
   `/var/backups/publisher-pro` is still there.

## Complete (no download) installers

`scripts/build_offline.sh` makes one `.run` file per Mint family. It is run inside that Mint (the
`linuxmintd/...` containers) and collects every package the `.deb` needs, so rebuild them for each release to carry
current updates. `scripts/test_offline.sh` then installs it on a clean copy with no network, installs over itself,
removes it and checks only the backups remain. The `offline` job in `linux.yml` does both.

## Releasing

Linux has its own workflow, **`.github/workflows/linux.yml`**. It runs on every push to `main` and every pull
request: it installs Python 3.10 (the oldest supported), runs the tests and builds the .deb, kept with the run as
`publisher-pro-linux`. When you tag a version (`git tag v0.26.0 && git push --tags`) or publish a GitHub Release, the
`release` job in **`release.yml`** signs `SHA256SUMS` with the `RELEASE_SIGNING_KEY` secret and attaches the .deb, so the app's
**Help > Check for Updates** offers it.

Before the first public release: run `python3 scripts/setup_keys.py --drop-pilot` once on your own computer and add
`~/publisher-pro-keys/release.key` as the `RELEASE_SIGNING_KEY` secret (see the README).

## Known limits

- 64-bit Intel/AMD (`amd64`) only. ARM computers would need an `arm64` .deb, built the same way on an ARM machine.
- Reading straight from QuickBooks Desktop (stage 5) is Windows-only, because QuickBooks only runs there. On Linux,
  QuickBooks is imported from its export files.
