# Publisher Pro build guide: macOS

How a macOS version would be built, packaged, tested and released. The stage plan and the features themselves are in
the main build guide (`docs/Publisher_Pro_build_guide.md`); Linux Mint and Windows have their own guides
(`docs/build_guide_linux.md`, `docs/build_guide_windows.md`).

**Status: planned, not built.** Like online payments and the phone companion (phase 17 in the main guide), a macOS
version can't be tested yet:

- It needs a **Mac** to try it on, for both Apple Silicon (M1 and later) and, if older Macs are to be supported,
  Intel.
- macOS blocks apps from unknown developers. Publisher Pro would need an **Apple Developer Program** membership
  (a yearly fee) to sign and notarise the app; without it, users would see "can't be opened" and need workarounds.

The code is already written to run on more than one system (`shared/platform_paths.py`, the PySide6 desktop app,
the Python server), so most of the work is packaging, as it was for Windows.

## What users would get

`PublisherPro-<version>.dmg`: open it and drag Publisher Pro to Applications. On first start, the app sets up its
server and database (asking for the Mac's password once), like the Windows installer does.

## How it would work

| Part | Plan |
| --- | --- |
| The programs | The desktop app and the server built with PyInstaller as one `Publisher Pro.app` bundle (`universal2`, or separate arm64 and x86_64 builds) |
| The database | PostgreSQL's macOS binaries inside the app bundle, with its own private database in `/Library/Application Support/Publisher Pro/pgdata`, listening only on 127.0.0.1:5433, random passwords (as on Windows) |
| Running in the background | Two **launchd** services (`com.publisherpro.db`, `com.publisherpro.api`) in `/Library/LaunchDaemons`, started at boot |
| Setting up | `publisher-pro-server install-macos`, a sibling of `install-windows` in `server/windows_setup.py` (renamed to cover both): folders, database, launchd services, pre-upgrade backups, database upgrades |
| Folders | Program: `/Applications/Publisher Pro.app`. Data, backups, logs, settings: `/Library/Application Support/Publisher Pro` |
| Admin tasks | A forgotten password and network sharing ask for the Mac's password (an authorisation prompt) instead of pkexec or UAC |
| Firewall | Network sharing allows the server through the macOS application firewall |
| Removing | An **Uninstall Publisher Pro** command in the app (macOS apps have no uninstaller): stops and removes the services, deletes all data after a warning, then the app is dragged to the Bin |
| Updates | The app downloads the new `.dmg` from GitHub, checks the signature, and opens it |
| QuickBooks | Import from export files only: QuickBooks Desktop for Mac has no SDK, so reading straight from QuickBooks stays Windows-only |

## Files it would add

| File | Purpose |
| --- | --- |
| `installer/macos/publisher-pro.spec` | PyInstaller recipe for the app bundle |
| `installer/macos/com.publisherpro.db.plist`, `com.publisherpro.api.plist` | launchd services |
| `installer/macos/entitlements.plist` | What the signed app is allowed to do (needed for notarisation) |
| `installer/macos/publisher-pro.icns` | The icon |
| `scripts/build_macos.sh` | Build, sign, notarise, make the .dmg |
| `scripts/smoke_test_macos.sh` | Install, use, upgrade and remove, like the Windows smoke test |

## Before starting (checklist)

| Item | Why |
| --- | --- |
| A Mac (Apple Silicon), and an Intel Mac if those are to be supported | For building by hand and the acceptance tests |
| Apple Developer Program membership, with a **Developer ID Application** certificate | Signing and notarisation, so macOS opens the app without warnings |
| Decide the oldest macOS to support (for example macOS 13) | Sets the PySide6 and PostgreSQL versions |
| Add the certificate and an app-specific password to GitHub as secrets | So the workflow can sign and notarise |

## Building, testing and releasing

- **On a Mac:** `bash scripts/build_macos.sh` would run the tests, build the app with PyInstaller, sign it with the
  Developer ID certificate, send it to Apple for notarisation, and make `dist/PublisherPro-<version>.dmg`.
- **Tests here:** the existing test suite already runs on any system with PostgreSQL; a `macos` job would run it, plus
  the smoke test on GitHub's macOS machine.
- **Release:** a `macos` job is added to **`.github/workflows/release.yml`** (the same place in every project), on a
  `macos-14` runner, next to the `linux` and `windows` jobs. The `release` job then signs the .dmg into the same
  `SHA256SUMS` and attaches it with the other installers.

## Acceptance (needs a Mac)

Install from the .dmg on a clean Mac; set up a company, make an invoice and open its PDF, make a backup; restart the Mac
and check the services come back; upgrade from the previous version; network sharing from another computer; forgotten
password; uninstall and check every folder and service is gone.

**Done when** the acceptance list passes on Apple Silicon (and Intel, if supported) and the .dmg opens without any
macOS warning.
