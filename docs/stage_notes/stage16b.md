# 16b: the Windows version, and reading straight from QuickBooks (0.24.0)

Two pieces that need Windows, built and tested as far as Linux allows. Both must be checked on Windows: the
GitHub workflow builds and smoke-tests the installer on a Windows runner, and the QuickBooks connection needs a
Windows PC with QuickBooks Desktop.

## Windows version

### What the installer does

`PublisherPro-Setup-<version>.exe` (Inno Setup) installs:

| Where | What |
| --- | --- |
| `C:\Program Files\Publisher Pro\client\PublisherPro.exe` | the desktop app (PyInstaller) |
| `C:\Program Files\Publisher Pro\server\publisher-pro-server.exe` | the API server (PyInstaller) |
| `C:\Program Files\Publisher Pro\pgsql\` | PostgreSQL 17 binaries (EDB zip, trimmed) |
| `C:\Program Files\Publisher Pro\PublisherProAPI.exe` + `.xml` | WinSW 2.12.0, runs the server as a service |
| `C:\ProgramData\Publisher Pro\` | `server.conf`, `data\` (database passwords), `pgdata\`, `backups\`, `logs\`, `tls\` |

After copying the files it runs `publisher-pro-server.exe install-windows --app-dir "<app>"`
(`server/windows_setup.py`), which:

1. makes the data folders and limits them to Administrators, SYSTEM and the service accounts;
2. on first install, creates a database cluster with random passwords (`initdb`, scram-sha-256, listening only on
   127.0.0.1:5433) and registers it as the **PublisherProDB** service (NetworkService);
3. creates the `publisher-pro` database account and the `publisher_pro` database;
4. on an upgrade, backs up every company first (`pg_dump`, last 10 kept in `backups\before-upgrade-*`);
5. writes `server.conf` (keeping the person's own `[server]` and `[network]` settings) and runs the database
   upgrades;
6. installs and starts the **PublisherProAPI** service.

Uninstalling warns that all data will be deleted, then runs `uninstall-windows`: stops and removes both services,
removes the firewall rule and deletes `C:\ProgramData\Publisher Pro` and the app's per-user settings.
Every step is logged to `C:\ProgramData\Publisher Pro\logs\setup.log` (uninstall: `%TEMP%\publisher-pro-uninstall.log`).

### Changes in the app

- `shared/platform_paths.py`: one place for the default folders, database address and service names on each
  system. `server/config.py` uses it, reads `[data] dir` and `[database] bin`, and no longer treats `%` in a
  password as a placeholder.
- Backups find `pg_dump`/`pg_restore` in the bundled `pgsql\bin` and run without a console window.
- **Forgotten password** and **network sharing** on Windows ask Windows for permission (UAC) and run the server
  program elevated (`client/elevate.py`). The new password goes through a temporary file that is deleted at once,
  never the command line. Network sharing adds or removes the firewall rule *Publisher Pro network sharing*
  (private and domain networks) and restarts the service.
- **Updates**: on Windows the app downloads `PublisherPro-Setup-<version>.exe` from the release, checks it against
  the signed `SHA256SUMS`, and runs it (`/SP- /CLOSEAPPLICATIONS /RESTARTAPPLICATIONS`).
- `PublisherPro.exe --self-test FILE` checks the built app: every screen module loads, the guide and its pictures,
  the legal text, the icon, the login window and the update picker. The build and the workflow run it.

### Building

`scripts\build.ps1` (Windows, Python 3.12, Inno Setup 6): virtual environment, PyInstaller for both programs,
the server's `version` and the client's self-test, `scripts\fetch_redist.ps1` (downloads PostgreSQL and WinSW and
checks them against `installer\windows\redist.json`), then Inno Setup. `-Release` refuses any download that isn't
pinned. `scripts\smoke_test_windows.ps1` installs silently, checks the services and `/health`, creates a company,
an invoice PDF and a backup, checks the client self-test, reinstalls over itself (data kept), resets a password
and uninstalls (services and folders gone).

### `.github/workflows/release.yml`

| Job | Runs on | What |
| --- | --- | --- |
| `linux` | ubuntu | tests, builds the `.deb` |
| `windows` | windows-2022 | `build.ps1` (release mode on tags), smoke test, uploads `setup.exe`; logs on failure |
| `windows-tests` | windows-2022 | the test suite against the runner's PostgreSQL; informational (doesn't block) |
| `release` | ubuntu | on a tag or published release: signs the `.deb` and `setup.exe` (`SHA256SUMS.sig`) and attaches them |

### Tested here (Linux)

- `install-windows`/`uninstall-windows` against a real PostgreSQL cluster made by the code: first install, the
  wrong password refused, an upgrade with its pre-upgrade backup, uninstall removing everything
  (`tests/test_windows_setup.py`).
- Elevation, quoting, the password file, update asset choice and the installer command (`tests/test_windows_client.py`).
- Both PyInstaller recipes built on Linux: the server program migrates a new database, serves, sets up a company,
  makes an invoice PDF, a report and a backup; the client passes its self-test.
- Every pinned library has a Windows (win_amd64) wheel.

### To check on Windows

- The first workflow run prints PostgreSQL's SHA-256 (the EDB download is blocked in this build environment): check
  it, put it in `installer/windows/redist.json`, then tag releases.
- The API service runs as LocalSystem for now; it can move to a lower-privilege account once tested.
- `windows-tests` is informational until it's green on the runner.
- The installer isn't code-signed yet, so Windows SmartScreen will warn ("More info > Run anyway") until a
  code-signing certificate is added.

## Stage 5: reading straight from QuickBooks Desktop

On Windows, the import wizard's files page has **Read from QuickBooks…**. With QuickBooks Desktop open on the
same computer, it reads the company through the QuickBooks SDK's request processor (QBXMLRP2, through
`pywin32`), sending only queries (qbXML 13.0): nothing in QuickBooks changes.

| Read | qbXML |
| --- | --- |
| Accounts, customers and jobs, suppliers, items | `AccountQueryRq`, `CustomerQueryRq`, `VendorQueryRq`, `ItemQueryRq` in pages of 500 (iterators) |
| Terms, sales tax codes | `TermsQueryRq`, `SalesTaxCodeQueryRq` |
| Trial Balance, Inventory Valuation Summary | `GeneralSummaryReportQueryRq` at the opening-balance date |
| Journal | `GeneralDetailReportQueryRq` from the chosen start (default: all history) to the date |
| Open Invoices, Unpaid Bills Detail | `GeneralDetailReportQueryRq` at the date |

`client/quickbooks/exporter.py` writes what comes back in QuickBooks' own export formats: an IIF file of lists
(account types, special accounts and item types mapped to IIF codes; account names numbered as QuickBooks' IIF
export numbers them) and the five reports as CSV, laid out as QuickBooks lays them out (names indented one column
per group, `Total …` rows). They are then added to the import like exported files, so the checks, mapping,
loading, resume and comparison are the stage 12 ones, unchanged. QuickBooks' connection errors are explained in
plain words (QuickBooks not open, a window open in it, access refused and where to change that).

### Tested here

`tests/samples/qb_fake.py` stands in for QBXMLRP2 and answers qbXML from the sample company (Port Antonio
Hardware Ltd). `tests/test_qb_live.py`: what Publisher Pro writes from the answers reads exactly like the sample
company's own export files (lists, and each of the five reports), the same whether read one record per page or all
at once; only queries are sent; the session is closed; errors are explained. `tests/test_ui_qb_live.py`: through the
wizard, read from the stand-in QuickBooks, import, and the comparison says everything matches.

### To check with real QuickBooks

The stand-in follows the qbXML reference, but real QuickBooks 2024 may lay reports out slightly differently (for
example extra columns or how account numbers appear). Run a read against a copy of a real company file and compare;
anything that differs shows up in the wizard's checks or the final comparison before anything is relied on.
Publisher Pro connects as a 64-bit program, which QuickBooks Desktop 2022 and later accept.

## User guide

- Getting started: installing on Windows, uninstalling, the forgotten-password permission prompt on Windows.
- Moving from QuickBooks: *Reading straight from QuickBooks*, with two new screenshots.
- Troubleshooting: the Windows service names.
