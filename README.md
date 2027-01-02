# Publisher Pro

Desktop accounting for small businesses in **Jamaica, Trinidad and Tobago,
Barbados and Guyana**: a PySide6 desktop app talking to a local API server, with
PostgreSQL holding the data. It runs on Linux Mint and on Windows 10 and 11. The
Windows version is test-installed automatically, but hasn't been tried on a real
Windows PC yet. A macOS version is planned. See `CHANGELOG.md` for what has changed.

Publisher Pro was called "Accounting App" (a placeholder) up to version 0.22.0.

## What it does

- **Sales:** estimates (including turning a supplier's PDF quote into an estimate),
  sales orders, invoices, sales receipts, credit notes, statements, recurring
  invoices, price levels, jobs, emailing documents and overdue reminders.
- **Purchases and banking:** suppliers and supplier types, purchase orders, bills,
  cheques, expenses, transfers, bank statement import and matching, bank feeds
  from a downloads folder, reconciliation, offsets.
- **Inventory:** average or FIFO cost, warehouses and transfers, units of measure,
  lots and serial numbers, assemblies, barcodes and labels.
- **Accounting:** chart of accounts, journal entries, GCT or VAT codes, budgets,
  job costing, cash-flow forecast, fixed assets and loans, foreign currency with
  revaluation, intercompany entries, mileage, the accountant's copy.
- **Payroll** for each country: Jamaica (PAYE, NIS, NHT, Education Tax, HEART),
  Trinidad and Tobago (PAYE, NIS, Health Surcharge), Barbados (PAYE, NIS,
  Resilience and Regeneration Fund) and Guyana (PAYE, NIS). Includes payslips,
  statutory payments and year-end figures.
- **Tax filing:** a calendar of each country's returns with their figures, as
  Excel and PDF worksheets, and a record of when each was filed.
- **Reports** with PDF and Excel export; your logo on printed forms.
- **Several companies, several users** with roles, an audit log, automatic
  backups, encrypted network sharing, licence keys and signed updates.
- **QuickBooks Desktop 2024 import** from its export files, or on Windows
  straight from QuickBooks (qbXML).
- **Add-ons**: other programs (a web shop, a till, Power Automate) use the API
  with their own keys, and webhooks tell them what happened; see
  `docs/addon_api.md`. **Industry setups** give a new company a ready start.
- Not included: online payments and a phone companion. They can't be tested yet,
  so they're planned for later (see "Future phase 17" in the build guide).
- A built-in **user guide** with screenshots (Help > User Guide, F1).

## Install on Linux Mint (21.x, 22.x or LMDE 7, 64-bit)

Double-click `publisher-pro_<version>_amd64.deb` and choose **Install Package**.
No terminal is needed. Or, in a terminal:

```bash
sudo apt install ./publisher-pro_0.26.0_amd64.deb
```

`apt` downloads PostgreSQL and the system libraries from the Mint software
sources. The Python libraries come inside the package.

**To install without internet**, use the complete installer for your version of
Mint, which carries everything and downloads nothing:

| Your computer | File |
|---|---|
| Linux Mint 21.x | `publisher-pro_<version>_offline_mint21.run` |
| Linux Mint 22.x | `publisher-pro_<version>_offline_mint22.run` |
| LMDE 7 | `publisher-pro_<version>_offline_lmde7.run` |

Copy it to the computer (a USB drive is fine), open a terminal in its folder and
run it, for example:

```bash
sudo sh publisher-pro_0.26.0_offline_mint22.run
```

It never removes anything from the computer; if it can't install without doing
so, it stops and says so.

Installing either way:

1. creates the `publisher-pro` system account and its folders,
2. builds a private Python environment in `/opt/publisher-pro/venv`,
3. creates the `publisher_pro` database (it's backed up before every upgrade),
4. starts the `publisher-pro-api` background service.

Then open **Publisher Pro** from the menu. The first time, a short setup asks for
your company, its country and the administrator login.

**Upgrading from Accounting App (0.22.0 or earlier):** install the Publisher Pro
`.deb` the same way. It first makes a safety copy of every company database
(in `/var/backups/publisher-pro/before-rename-<date>/`). It then moves the
companies, backups and settings to Publisher Pro and removes the old package.
Your companies, users, licence and settings carry over.

### Useful commands

| Task | Command |
| --- | --- |
| Service status | `systemctl status publisher-pro-api` |
| Service log | `journalctl -u publisher-pro-api` or `/var/log/publisher-pro/api.log` |
| Database version | `sudo -u publisher-pro publisher-pro-server check` |
| Share with other computers | On this computer: Company > **Network Sharing…**. On the others: login screen > **Connect to another computer…** |
| Forgotten password | Login screen > **Forgot password?** (asks for this computer's administrator password) |
| Repair after a Mint upgrade | `sudo dpkg-reconfigure publisher-pro` |
| Upgrade | Help > **Check for Updates**, or install the newer `.deb` the same way. A backup is made first |
| Remove | Mint menu: right-click **Publisher Pro** > **Uninstall** |

**Removing the app deletes the company files and data**: the databases, logs,
settings and each user's app files. **Backups are kept** in
`/var/backups/publisher-pro` (copy them out with `sudo`).

## Build from source

Needs Python 3.10+, `dpkg-deb`, internet access to PyPI, and PostgreSQL for the tests.

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements-dev.txt
pip install -e .
sudo -u postgres createuser --createdb "$USER"   # once, for the tests
pytest
scripts/build_linux.sh
```

The result is `dist/publisher-pro_<version>_amd64.deb`.

## Install on Windows (10 or 11, 64-bit)

Run `PublisherPro-Setup-<version>.exe` and click **Yes** when Windows asks. The
installer carries everything: the app, its server, PostgreSQL 17 and the service
wrapper (WinSW). It:

1. puts the programs in `C:\Program Files\Publisher Pro`,
2. creates a private database in `C:\ProgramData\Publisher Pro\pgdata`, run by
   the **PublisherProDB** service on 127.0.0.1:5433 with random passwords,
3. starts the **PublisherProAPI** service (backing up each company before an upgrade).

Uninstalling (Settings > Apps) removes the services and deletes all data except the backups
(`C:\ProgramData\Publisher Pro\backups`), after a warning.

**Building it** (on Windows with Python 3.12, Git and Inno Setup 6):
`powershell -File scripts\build.ps1` gives `dist\PublisherPro-Setup-<version>.exe`;
`scripts\smoke_test_windows.ps1` installs, uses and uninstalls it. The GitHub
workflow does both on every push.

**Pinned downloads:** `installer/windows/redist.json` lists the downloads with their
SHA-256. When you change a version, update its hash (`fetch_redist.ps1` prints it);
release builds (tags) refuse unpinned downloads.

## Releasing on GitHub

Each system has its own workflow: `.github/workflows/linux.yml` runs the tests and
builds the `.deb`, and `.github/workflows/windows.yml` builds and tries out the
Windows `setup.exe`. Both run on every push to `main` and every pull request. When
you publish a release, `.github/workflows/release.yml` runs both and attaches the
installers, signed with your release key.

**Once, before the first public release:** make your own signing keys:

```bash
python3 scripts/setup_keys.py --drop-pilot        # saves ~/publisher-pro-keys/{licence,release}.key
git commit -am "Publisher Pro signing keys (public halves)" && git push
gh secret set RELEASE_SIGNING_KEY < ~/publisher-pro-keys/release.key
```

**Each release:** set the version in `pyproject.toml` and `shared/__init__.py`, push,
then tag it: `git tag v0.26.0 && git push --tags`. Or use Releases >
Draft a new release on GitHub. The app finds updates in the
`Wolfman-OG/publisher-pro` repository (set in `shared/release.py`).

**Licences for customers:**
`python3 tools/make_license.py issue --key ~/publisher-pro-keys/licence.key --licensee "Name Ltd" --users 3`

Keep the `.key` files off GitHub and backed up offline. `.gitignore` already
excludes `*.key`.

## Layout

```text
client/      desktop screens (PySide6), the user guide (client/help)
  quickbooks/  reading straight from QuickBooks Desktop (Windows, qbXML)
server/      API, business rules, database
  migrations/  database upgrades, one per stage
  countries/   country packs: jm, tt, bb, gy (payroll rules, rates, returns)
  integrations/ email, bank feeds, tax filing packs
  migration/   QuickBooks Desktop import
  addons/      add-on keys and webhooks
  seed/        standard chart of accounts, industry setups
  reports/, forms/, services/, routes/, models/
shared/      data formats used by both
installer/   linux/ = .deb scripts, systemd service, menu entry
             windows/ = PyInstaller recipes, Inno Setup script, WinSW service, downloads list
scripts/     build, signing and key tools
tools/       licence keys for customers, an example add-on
tests/       automated tests (pytest)
docs/        build guide, stage notes, user guide source (docs/help)
```

## Licence

Proprietary. Copyright (c) 2026 O'niel Cole. See `LICENSE_AGREEMENT.txt`.
Third-party components are listed in `THIRD_PARTY_NOTICES.txt`.
