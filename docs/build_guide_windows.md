# Publisher Pro build guide: Windows

How the Windows version is built, packaged, tested and released. The stage plan and the features themselves are in
the main build guide (`docs/Publisher_Pro_build_guide.md`); Linux Mint and macOS have their own guides
(`docs/build_guide_linux.md`, `docs/build_guide_macos.md`).

**Status:** built in 0.24.0 from the same code as the Linux version. The installer test and the test suite pass on
GitHub's Windows machine (December 30, 2026).
The GitHub workflow builds and test-installs it on a Windows machine on every push. It still has to be tried on a real
Windows PC (see "To check on Windows").

## What users get

`PublisherPro-Setup-<version>.exe`, for Windows 10 and 11 (64-bit). It carries everything: the app, its server,
PostgreSQL 17 and the service wrapper. Users double-click it and click **Yes** when Windows asks; nothing else is
downloaded or typed.

## What setup.exe does

| Where | What |
| --- | --- |
| `C:\Program Files\Publisher Pro\client\PublisherPro.exe` | The desktop app (PyInstaller) |
| `C:\Program Files\Publisher Pro\server\publisher-pro-server.exe` | The API server (PyInstaller) |
| `C:\Program Files\Publisher Pro\pgsql\` | PostgreSQL 17 (the EDB binaries, trimmed) |
| `C:\Program Files\Publisher Pro\PublisherProAPI.exe` + `.xml` | WinSW 2.12.0, which runs the server as a Windows service |
| `C:\ProgramData\Publisher Pro\` | `server.conf`, `data\` (database passwords), `pgdata\`, `backups\`, `logs\`, `tls\` |

After copying the files, setup runs `publisher-pro-server.exe install-windows --app-dir "<app folder>"`
(`server/windows_setup.py`), which:

1. makes the data folders and limits them to Administrators, SYSTEM and the service accounts;
2. on a first install, creates a private database with random passwords (scram-sha-256, listening only on
   127.0.0.1:5433), run by the **PublisherProDB** service;
3. creates the app's database account and database;
4. on an upgrade, backs up every company first (the last 10 kept in `backups\before-upgrade-*`);
5. writes `server.conf`, keeping the user's own network settings, and runs the database upgrades;
6. installs and starts the **PublisherProAPI** service.

**Uninstalling** (Settings > Apps) warns that all data will be deleted, then removes both services and the firewall
rule and deletes `C:\ProgramData\Publisher Pro`. Setup steps are logged to `C:\ProgramData\Publisher Pro\logs\setup.log`.

**In the app:** a forgotten password and network sharing ask Windows for permission (UAC) instead of the Linux
password prompt (`client/elevate.py`); updates download the new setup.exe from GitHub, check its signature and run it.
**File > Import from QuickBooks Desktop** can read straight from QuickBooks on the same PC (**Read from QuickBooks…**,
stage 5).

## Files

| File | Purpose |
| --- | --- |
| `installer/windows/server.spec`, `client.spec`, `common.py`, `entry_*.py` | PyInstaller recipes for the two programs |
| `installer/windows/setup.iss` | The Inno Setup script for setup.exe |
| `installer/windows/PublisherProAPI.xml` | The service definition for WinSW |
| `installer/windows/redist.json` | The downloads bundled in setup.exe (PostgreSQL, WinSW), with their SHA-256 |
| `installer/windows/publisher-pro.ico` | The icon |
| `server/windows_setup.py`, `shared/platform_paths.py` | Install/uninstall steps; Windows folders and settings |
| `client/elevate.py`, `client/quickbooks/` | UAC prompts; the live QuickBooks connection |
| `scripts/build.ps1`, `scripts/fetch_redist.ps1`, `scripts/smoke_test_windows.ps1` | Build, fetch the downloads, test-install |

## Building it on a Windows PC

Needs Windows 10 or 11 with Python 3.12 (from python.org, "Add to PATH" ticked), Git and Inno Setup 6.

```powershell
cd publisher-pro
powershell -ExecutionPolicy Bypass -File scripts\build.ps1            # add -SkipTests to skip the tests
```

`build.ps1` makes a `.venv-win` environment, installs the requirements, runs the tests (they need a PostgreSQL), builds
both programs with PyInstaller into `dist\windows`, checks the server starts (`version`) and the app passes its
self-test (`PublisherPro.exe --self-test`), downloads PostgreSQL and WinSW (`fetch_redist.ps1`, checked against
`redist.json`), and runs Inno Setup. The result is `dist\PublisherPro-Setup-<version>.exe`.

With `-Release`, the build refuses any download whose SHA-256 isn't written in `redist.json`; the workflow uses it for
tagged releases.

## Testing a build

`scripts\smoke_test_windows.ps1 dist\PublisherPro-Setup-<version>.exe`, on a throw-away Windows PC or virtual machine,
installs silently and checks:

1. both services are running and the server answers;
2. a company can be set up, an invoice PDF made and a backup taken;
3. the app passes its self-test;
4. installing again over itself keeps the data;
5. a password can be reset;
6. uninstalling removes the services and folders.

The workflow runs it on pushes to `main` and on pull requests. It gives up on a setup that runs for more than 10
minutes and keeps the setup logs with the run (`windows-logs`). By hand, also: open the app from the Start menu, log in, and try
**Read from QuickBooks…** with QuickBooks Desktop open.

## Releasing

The GitHub workflow is at **`.github/workflows/release.yml`** (the same place in every project). Its jobs:

| Job | Runs on | What it does |
| --- | --- | --- |
| `windows` | windows-2022 | Builds setup.exe (release mode on tags), runs the smoke test, keeps it as `publisher-pro-windows`; logs are kept if it fails |
| `windows-tests` | windows-2022 | The tests against the runner's PostgreSQL; for information only, it doesn't block a release |
| `linux` | ubuntu | Tests and builds the .deb |
| `release` | ubuntu | On a tag or published release: signs the .deb and setup.exe together (`SHA256SUMS`, `SHA256SUMS.sig`) and attaches them |

## To check on Windows

- **PostgreSQL's SHA-256:** the download can't be checked in advance, so `redist.json` starts without it. The first
  Windows build prints it in the **Build setup.exe** step's log (`fetch_redist.ps1`). Check it, put it in
  `installer/windows/redist.json`, and push before tagging a release.
- **Uninstall:** one test run left the *PublisherProDB* service behind. A fallback removal was added and later runs
  passed, but the cause isn't confirmed.
- **A real PC:** install, use and uninstall it once by hand.
- **SmartScreen:** setup.exe isn't code-signed yet, so Windows warns ("More info > Run anyway") until a code-signing
  certificate is bought and added to the build.
- **The service account:** the API service runs as LocalSystem for now; it can move to a lower-privilege account once
  it's proven.
- **QuickBooks:** reading straight from QuickBooks was built against a simulated QuickBooks; try it on a copy of a
  real company file (QuickBooks Desktop 2022 or later).
