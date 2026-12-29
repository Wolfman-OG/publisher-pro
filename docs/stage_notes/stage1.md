# Stage 1 notes: foundation and installer (Linux Mint)

Version 0.1.2 · Dec 14, 2026

## Changes

- **0.1.2**: fixed the "Create company" button staying disabled in first-run
  setup when the pre-filled username "admin" was kept (Qt treats a mandatory
  field as incomplete while it holds its starting value). Added "Show password"
  to setup, login and change password, and a live message saying exactly what
  is wrong. The screen test now clicks the real buttons.
- **0.1.1**: fixed install failing on Mint 21 (Python 3.10) with
  "No matching distribution found for tomli". The build now walks each target
  Python's full dependency tree (`scripts/complete_wheels.py`) instead of
  trusting pip's choice, and the package was test-installed offline on a real
  Python 3.10.12 from Ubuntu 22.04, where all 23 tests pass.
- **0.1.0**: first build.

## What works

- **API service** (`publisher-pro-api`): FastAPI on `127.0.0.1:8765`, run by systemd
  as the `publisher-pro` system account, with hardening (read-only system,
  no home access, private /tmp).
- **Database**: PostgreSQL `publisher_pro`, created at install. The service
  connects over the local socket with peer authentication, so no database
  password exists anywhere. Upgrades run with Alembic (`server/migrations/`).
- **Login**: Argon2id password hashes, session tokens stored only as SHA-256
  hashes, 12-hour sliding sessions, lockout for 5 minutes after 5 wrong
  passwords, identical errors for unknown users and wrong passwords.
- **First-run wizard**: company name, TRN (checked as 9 digits, stored
  as 123-456-789), address, phone, email, home currency (JMD default),
  financial year start month, and the first administrator.
- **Main window**: company details, change password, log out, server status.
- **Logs**: server in `/var/log/publisher-pro/api.log` (and the journal),
  client in `~/.local/state/publisher-pro/logs/client.log`.

## How the one-package-for-all-Mint design works

- The `.deb` contains pre-built wheels of every Python library for Python
  3.10 (Mint 21), 3.11, 3.12 (Mint 22), 3.13 (LMDE 7) and 3.14.
- At install, `/opt/publisher-pro/bin/build-venv` builds a private Python
  environment with the system's own `python3`, offline, from those wheels.
- `apt` downloads PostgreSQL and the Qt system libraries from the Mint sources.
- If a Mint release upgrade changes the system Python, the service rebuilds the
  environment on its next start (`ExecStartPre`), or run
  `sudo dpkg-reconfigure publisher-pro`.
- Every compiled library needs glibc 2.34 or older (Mint 21 has 2.35); the build
  script refuses newer wheels.

This replaces the guide's PyInstaller plan for Linux (`build/linux/*.spec`):
building with PyInstaller on a newer system would not run on Mint 21.

## Tested (in Claude's Ubuntu 24.04 workspace)

| Check | Result |
| --- | --- |
| 23 automated tests (auth, setup, health, migrations, screens) against PostgreSQL 16 | Pass |
| `apt install ./publisher-pro_0.1.0_amd64.deb`, with PostgreSQL stopped beforehand | Pass: started it, created account, database and tables |
| Service health, file ownership, config permissions (640) | Pass |
| Desktop app on a real X display (xcb), setup → login → main window | Pass |
| Upgrade 0.1.0 → 0.1.1: pre-upgrade backup made, data intact, login works | Pass |
| Purge: app removed, database and backups kept | Pass |
| Highest glibc needed by any bundled library | 2.34 (Mint 21 has 2.35) |
| Code uses nothing newer than Python 3.10 (vermin) | Pass |
| Dependency tree complete for Python 3.10–3.14 (`complete_wheels.py`) | Pass |
| Real offline install + all 23 tests on Python 3.10.12 (Mint 21's version) | Pass |
| Every dependency name exists on Ubuntu 22.04 and 24.04 | Pass |

## Not yet tested — please check on your Mint PC

- A real Mint desktop: menu entry and icon, how the windows look in Cinnamon.
- systemd starting the service at install and at boot (the workspace has no systemd).
- LMDE 7 directly (Mint 21's Python was tested; its systemd and desktop were not). Debian's package lists were not reachable from
  the workspace, so LMDE 7 package names are checked by knowledge, not by apt.

## Known limits / next steps

- The package is about 113 MB because it carries Qt for five Python versions'
  worth of libraries; Qt itself is shared, so most of that is Qt.
- No offline installer yet: the first install needs internet for PostgreSQL.
- Only this computer can connect (host 127.0.0.1). Network use comes in stage 6.
- Windows build files from the guide (`installer/setup.iss`, `build.ps1`, etc.)
  are not written yet; the server and client code are cross-platform.
