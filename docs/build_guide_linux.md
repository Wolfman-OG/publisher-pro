# Publisher Pro build guide: Linux Mint

How the Linux Mint version is built, packaged, tested and released. The stage plan and the features themselves are in
the main build guide (`docs/Publisher_Pro_build_guide.md`); Windows and macOS have their own guides
(`docs/build_guide_windows.md`, `docs/build_guide_macos.md`).

**Status:** built and released since 0.1.0 (the first platform). Current version: 0.26.0.

## What users get

One file, `publisher-pro_<version>_amd64.deb`, for Linux Mint 21.x, 22.x and LMDE 7. Like the Windows installer it
carries its own Python, PostgreSQL 17 and any libraries a Mint desktop may lack, so installing it downloads nothing.
Users double-click it. No terminal is needed for installing, updating, a forgotten password, network sharing or
removing it. PostgreSQL and Python fixes reach users through new releases, so release when either has a security fix.

## What the .deb does

| When | What happens | Where |
| --- | --- | --- |
| Before installing | If the old *Accounting App* is there, its data, database and settings are moved across (with a safety copy first) | `installer/linux/preinst` |
| Installing | Unpacks everything into `/opt/publisher-pro`; nothing is downloaded | `installer/linux/control` |
| After installing | Creates the `publisher-pro` account, folders and the app's own database cluster; moves companies over from the system's PostgreSQL (versions up to 0.25.0); backs up every company before an upgrade; runs database upgrades; starts the services | `installer/linux/postinst` |
| Running | The database and the API server run as systemd services; the desktop app is a menu entry (`publisher-pro`) | `publisher-pro-db.service`, `publisher-pro-api.service`, `publisher-pro.desktop` |
| Admin tasks from the app | Forgotten password and network sharing ask for the computer's password through pkexec | `com.publisherpro.policy`, `bin/reset-password`, `bin/network-sharing` |
| Removing | Stops the services and deletes the databases, settings, logs, the account and the firewall rule. **Backups are kept** | `installer/linux/prerm`, `postrm` |

| Folder | Holds |
| --- | --- |
| `/opt/publisher-pro` | The program, its Python, PostgreSQL and libraries |
| `/etc/publisher-pro/server.conf` | Server settings |
| `/var/lib/publisher-pro` | Data (the database in `pgdata`, TLS keys, email keys, attachments) |
| `/var/backups/publisher-pro` | Backups |
| `/var/log/publisher-pro` | Logs |

## Building it on your computer

Needs Docker and internet access. The package is put together inside Ubuntu 22.04 (the base of Mint 21), with
PostgreSQL from apt.postgresql.org and a standalone Python fetched by `uv`:

```bash
cd publisher-pro
bash scripts/build_linux.sh
```

The result is `dist/publisher-pro_<version>_amd64.deb`. Run the tests separately with `pytest` (they need a
PostgreSQL account that may create databases). On GitHub, `linux.yml` builds the package and tries it on each Mint
with the network off (`scripts/test_linux_deb.sh`), including an upgrade from the old kind of install.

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
