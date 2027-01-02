# Publisher Pro build guide

Dec 14, 2026 · @O'niel Cole

The app is built in 16 stages. Stages 1–4 give a working model, and stage 13 is the first sellable release. File names below are planned and may change as code is written.

**One guide per system.** This guide is the plan for the whole app: its stages, features and progress. How each
system's version is built, packaged, tested and released is in its own guide:

| System | Guide | Status |
| --- | --- | --- |
| Linux Mint | `docs/build_guide_linux.md` | Built (since 0.1.0) |
| Windows | `docs/build_guide_windows.md` | Built (0.24.0); to be tried on a real Windows PC |
| macOS | `docs/build_guide_macos.md` | Planned, not built: needs a Mac and an Apple Developer account to test |

All three share one GitHub workflow at `.github/workflows/release.yml`.

## How to build

The installer is built on Windows, either on your PC or on a GitHub Actions Windows runner. You need Git, Python 3.12 or newer, Inno Setup and PowerShell. These tools are only for building; customers need none of them.

Once stage 1 has created the scripts, a build on your PC is:

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
pytest
powershell -File scripts\build.ps1
```

The result is `dist\setup.exe`. PostgreSQL and other bundled files are downloaded while building, so the installer itself downloads nothing.

**Repeat for every stage:**

1. Write the code and its tests.
2. Run all tests.
3. Build `setup.exe`.
4. Install it on a clean Windows test machine.
5. Upgrade over the previous stage and check the data is intact.
6. Update the stage notes and tag the version in Git.

## Release workflow

Each project keeps one GitHub Actions workflow at `.github/workflows/release.yml`,
laid out the same way as PyCode's repo:

- every push to `main` and every pull request runs the tests and builds the installers;
- publishing a release on GitHub (Releases > Draft a new release > Create new tag on
  publish) or pushing a `v*` tag attaches the installers to that release;
- one job per platform: `linux` (tests, `.deb`) and `windows` (PyInstaller programs, `setup.exe`, a silent
  install/uninstall smoke test) in the same file, plus an informational `windows-tests` job; the `release` job
  waits for both, signs everything with the `RELEASE_SIGNING_KEY` secret and attaches it (a macOS job would be
  added to the same file).

## Windows track (0.24.0)

Built after the Linux Mint version, from the same code. What differs from the plan below:

| Plan | As built |
| --- | --- |
| `build/client.spec`, `build/server.spec` | `installer/windows/client.spec`, `server.spec` (with `common.py`, `entry_*.py`) |
| `installer/setup.iss` | `installer/windows/setup.iss` (Inno Setup); output `dist\PublisherPro-Setup-<version>.exe` |
| `installer/init_db.ps1` | `publisher-pro-server install-windows` / `uninstall-windows` (`server/windows_setup.py`), run by the installer: one tested Python path instead of PowerShell |
| `installer/api-service.xml` | `installer/windows/PublisherProAPI.xml` (WinSW 2.12.0, service *PublisherProAPI*) |
| Bundled PostgreSQL | EDB PostgreSQL 17 binaries in `pgsql\`, its own cluster in `C:\ProgramData\Publisher Pro\pgdata`, service *PublisherProDB* on 127.0.0.1:5433 |
| `scripts/build.ps1`, `fetch_redist.ps1` | Same names; downloads are listed and pinned in `installer/windows/redist.json`, and `-Release` refuses unpinned files |
| `build/migration.spec`, `requirements-migration.txt` | Not needed: the live QuickBooks connection is part of the desktop app (`client/quickbooks/`), with `pywin32` installed on Windows only |

Data lives in `C:\ProgramData\Publisher Pro` (settings, databases, backups, logs); uninstalling deletes all but the
backups, after a warning. Admin tasks started from the app (forgotten password, network sharing) ask Windows for permission (UAC)
instead of the Linux password prompt. `scripts/smoke_test_windows.ps1` installs silently, makes an invoice PDF and a
backup, reinstalls, resets a password and uninstalls; the workflow runs it on every push.

## Linux Mint track (built first)

The Linux Mint version is being built before the Windows one. What differs from
the Windows plan below:

| Windows plan | Linux Mint version |
| --- | --- |
| PyInstaller programs (`build/*.spec`) | Pre-built wheels for each Mint Python (3.10 to 3.14) in the `.deb`; a private Python environment is built offline at install (`installer/linux/bin/build-venv`) |
| Bundled PostgreSQL | Mint's own PostgreSQL, downloaded by apt during install |
| `installer/setup.iss`, `init_db.ps1` | `installer/linux/` (`control`, `preinst`, `postinst`, `prerm`, `postrm`, `build_deb.sh`) |
| WinSW service (`api-service.xml`) | systemd service `publisher-pro-api.service` |
| `scripts/build.ps1`, `fetch_redist.ps1` | `scripts/build_linux.sh`, `fetch_wheels.sh`, `complete_wheels.py` |

Design rules: end users never need the terminal (install by double-click, reset a
forgotten password from the login screen, uninstall from the Mint menu); removing
the app deletes everything, including company data, except the backups.

Progress: stages 1–4 done (0.4.x); stage 6a done (0.5.0: users and roles, audit log,
automatic backups); stage 6b done (0.6.0: several companies); stage 6c done
(0.7.0: network mode with encryption), completing stage 6; stage 7 done (0.8.0: sales
completion); stage 8 done (0.9.0: purchasing and banking);
stage 9 done (0.10.0: inventory); stage 10 done (0.11.0: reports and forms); stage 11 done (0.12.0: Jamaican payroll, plus the in-app user guide); stage 12 done (0.13.0: QuickBooks Desktop 2024 import from export files, on Linux); stage 13 done as the release candidate (0.14.0: licences, signed updates, security review, large-data tests; 1.0.0 follows the pilots); stage 14 split into 14a–14d and all done (0.15.0 planning, 0.16.0 fixed assets and loans, 0.17.0 foreign currency, 0.18.0 supplier types and offsets, 0.19.0 mileage, intercompany and the accountant's copy, 0.20.0 advanced inventory); stage 15 split into 15a and 15b and both done (0.21.0: email, bank feeds, TAJ filing packs; 0.22.0: country packs for Trinidad and Tobago, Barbados and Guyana); stage 16 (Linux) done, having been built first. After the 16 stages: 16a (0.23.0) named the app Publisher Pro, moves an Accounting App install across, and readies the repository for GitHub (README, signing-key setup). 16b (0.24.0) added the Windows version (installer, build scripts, Windows jobs in `.github/workflows/release.yml`) and stage 5, reading straight from QuickBooks Desktop. 15c (0.25.0) added add-on access (keys, webhooks, developer guide) and industry setups.
Each stage's delivery includes screenshots of the app, and the in-app user guide (Help > User Guide, F1) is updated with them: the guide text is in `docs/help/*.md`, `tests/test_help_screenshots.py` captures the screenshots (`PUBLISHER_PRO_HELP_SHOTS=client/help/images pytest tests/test_help_screenshots.py tests/test_ui_migration.py tests/test_ui_release.py tests/test_ui_planning.py`), and `python3 scripts/build_help.py` builds the pages. Stage 12 was built before stage 5: it reads the files QuickBooks Desktop exports (IIF lists and reports in Excel or CSV), so it runs on Linux and needs no QuickBooks installed; it was built against a simulated QuickBooks company and must be checked with real QuickBooks 2024 exports. Stage 5 (a live qbXML connection to QuickBooks) was added with the Windows version (0.24.0): on Windows the import wizard's **Read from QuickBooks…** reads the same lists and reports through qbXML and writes them in the export formats, so the stage 12 checks, loader and comparison are reused unchanged; it was built against a simulated QuickBooks (`tests/samples/qb_fake.py`) and must be checked with real QuickBooks 2024. Details per stage are in `docs/stage_notes/`.

## Project layout and build files

The app is called **Publisher Pro** (it was called "Accounting App", a placeholder, up to 0.22.0). The Debian package, commands, folders and service are named `publisher-pro`; the main database is `publisher_pro`. Installing 0.23.0 or later over an old `accounting-app` install moves its data across (see stage notes 16a).

```text
publisher_pro/
  client/        desktop screens (PySide6)
  server/        API, business rules, database
  shared/        data formats used by both
  server/migration/  QuickBooks import from export files (stage 12, any platform)
  migration/     live QuickBooks connection (stage 5, Windows only)
  installer/     setup.exe scripts
  build/         PyInstaller settings
  scripts/       build automation
  tests/         automated tests
  docs/          stage notes and user guide
```

| Build file | Purpose |
| --- | --- |
| `pyproject.toml` | Project name, version, test settings |
| `requirements.txt`, `requirements-dev.txt` | Pinned libraries for the app and for building |
| `build/client.spec`, `build/server.spec` | Turn Python code into Windows programs |
| `scripts/fetch_redist.ps1` | Downloads and verifies PostgreSQL and the Visual C++ runtime |
| `scripts/build.ps1` | Tests, packages, builds and signs the installer |
| `installer/setup.iss` | Inno Setup script for `setup.exe` |
| `installer/init_db.ps1` | Creates or upgrades the database |
| `installer/api-service.xml` | Runs the API as a Windows service (using WinSW) |
| `alembic.ini` | Database upgrade settings |
| `.github/workflows/release.yml` | Automatic build on GitHub; attaches installers to GitHub Releases. **Every project keeps its release workflow at this path** (same structure as PyCode's repo), with one job per platform |
| `.gitignore`, `README.md` | Repository basics |

## Stages 1–4: working model

### Stage 1: Foundation and installer (80 h)

Steps: set up the repository, build the service and login screen, add the first-run wizard, then package it. Done when it installs offline on a clean PC.

| Code file | Purpose |
| --- | --- |
| `server/main.py`, `server/config.py`, `server/db.py` | API startup, settings, database connection |
| `server/auth.py` | Login and password hashing |
| `server/migrations/0001_users_company.py` | First database tables |
| `client/main.py`, `client/api_client.py` | App startup and server calls |
| `client/ui/login.py`, `client/ui/setup_wizard.py`, `client/ui/main_window.py` | First screens |
| `shared/schemas.py`, `shared/logging_setup.py` | Data formats and log files |
| `tests/test_auth.py`, `tests/test_health.py` | Tests |

Build files: every file in the build table above.

### Stage 2: Ledger and lists (90 h)

Steps: create ledger tables, enforce balancing, add accounts and tax codes, then customer and item screens. Done when random postings always balance.

| Code file | Purpose |
| --- | --- |
| `server/models/ledger.py`, `server/models/lists.py` | Database tables |
| `server/services/posting.py` | Balanced posting, voids, reversals |
| `server/services/tax.py` | Dated GCT codes |
| `server/routes/accounts.py`, `customers.py`, `items.py`, `journal.py` | API |
| `server/seed/chart_jm.json` | Default chart of accounts |
| `client/ui/accounts.py`, `customers.py`, `items.py`, `journal.py`, `trial_balance.py` | Screens |
| `server/migrations/0002_ledger_lists.py`, `tests/test_posting.py` | Upgrade and tests |

### Stage 3: PDF to estimate (70 h)

Steps: make sample quotes, extract data, match customers and items, review, save. Done when totals are verified and nothing posts to the ledger.

| Code file | Purpose |
| --- | --- |
| `server/pdf/pdf_extractor.py`, `server/pdf/layouts/*.json` | Read quotes using editable layout profiles |
| `server/pdf/item_matcher.py` | Match by code, description and price |
| `server/models/estimates.py`, `server/services/estimates.py`, `server/routes/estimates.py` | Estimate storage and rules |
| `client/ui/pdf_import.py`, `match_review.py`, `estimate_form.py` | Screens |
| `server/migrations/0003_estimates.py` | Upgrade |
| `tests/samples/make_quotes.py`, `tests/test_extractor.py`, `tests/test_matcher.py` | Sample PDFs and tests |

Build files: update `requirements.txt` and `server.spec` for the PDF and matching libraries.

### Stage 4: Invoice and payment (60 h)

Steps: convert estimates, post invoices, take payments, print, back up. Done when a quote reaches a paid invoice on a fresh install.

| Code file | Purpose |
| --- | --- |
| `server/models/sales.py`, `server/services/invoicing.py`, `server/services/payments.py` | Invoices, payments, posting |
| `server/routes/invoices.py`, `server/routes/payments.py` | API |
| `server/forms/estimate_pdf.py`, `server/forms/invoice_pdf.py` | Printed forms |
| `server/services/backup.py` | Backup and restore |
| `client/ui/invoice_form.py`, `payment_form.py`, `open_invoices.py`, `backup.py` | Screens |
| `server/migrations/0004_sales.py`, `tests/test_quote_to_cash.py` | Upgrade and full-path test |

## Stages 5–9

From here, each stage also adds its own database upgrade (`server/migrations/`), tests (`tests/`) and matching screens (`client/ui/`).

### Stage 5: Migration prototype (100 h)

Steps: connect to QuickBooks, read sample data, import it, report what cannot be read. Needs a PC with QuickBooks.

| File | Purpose |
| --- | --- |
| `migration/qb_connection.py` | qbXML connection |
| `migration/readers/accounts.py`, `lists.py`, `transactions.py` | Read company data |
| `migration/probe.py` | Reports what is available |
| `server/services/importer.py` | Loads a test company |
| `build/migration.spec`, `requirements-migration.txt` | Separate Windows-only build |

### Stage 6: Multi-user and security (300 h)

Steps: add install modes, encryption, roles, audit viewer, multiple companies and scheduled backups.

| File | Purpose |
| --- | --- |
| `server/security/roles.py`, `tls.py`, `encryption.py` | Permissions and protection |
| `server/services/audit.py`, `companies.py`, `scheduler.py` | Audit, company files, backups |
| `client/ui/users.py`, `audit_log.py`, `server_settings.py` | Screens |
| `installer/modes.iss`, `installer/firewall.ps1`, `docs/vpn_setup.md` | Server and client installs |

### Stage 7: Sales completion (300 h)

Steps: add jobs and sales orders, then part-invoicing, credits and statements.

| File | Purpose |
| --- | --- |
| `server/services/jobs.py`, `sales_orders.py`, `progress_billing.py` | Order to invoice |
| `server/services/sales_receipts.py`, `credits.py`, `deposits.py` | Money in and refunds |
| `server/services/statements.py`, `price_levels.py`, `recurring.py` | Statements, pricing, repeats |
| `server/forms/statement_pdf.py` | Printed statement |

### Stage 8: Purchasing and banking (350 h)

Steps: add vendors and orders, bills and payments, cheques, statement import and reconciliation.

| File | Purpose |
| --- | --- |
| `server/models/purchasing.py`, `banking.py` | Tables |
| `server/services/purchase_orders.py`, `bills.py`, `expenses.py` | Payables |
| `server/services/banking.py`, `statement_import.py`, `reconciliation.py` | Banking |
| `server/forms/cheque_pdf.py`, `purchase_order_pdf.py` | Printed forms |

### Stage 9: Inventory (350 h)

Steps: add stock movements, average cost, adjustments and reorder alerts.

| File | Purpose |
| --- | --- |
| `server/models/inventory.py` | Stock tables |
| `server/services/stock_moves.py`, `costing.py` | Quantities and average cost |
| `server/services/adjustments.py`, `reorder.py` | Counts and alerts |

## Stages 10–13

### Stage 10: Reports and forms (300 h)

Steps: build one report engine, add the reports, then export, templates and search.

| File | Purpose |
| --- | --- |
| `server/reports/engine.py`, `financial.py`, `sales.py`, `purchases.py`, `inventory.py`, `tax.py` | Reports |
| `server/reports/export.py` | Excel and PDF |
| `server/forms/templates.py` | Editable forms with logo |
| `server/services/search.py`, `attachments.py`, `custom_fields.py`, `list_import.py` | Productivity tools |

### Stage 11: Payroll, Jamaica (450 h)

Steps: define the country interface, add employees and time, calculate pay, post and report. An accountant must approve the results.

| File | Purpose |
| --- | --- |
| `server/countries/base.py` | Country pack interface |
| `server/countries/jm/paye.py`, `contributions.py`, `returns.py`, `rates.json` | Jamaican rules and dated rates |
| `server/payroll/employees.py`, `pay_run.py`, `posting.py`, `timesheets.py` | Payroll |
| `server/forms/payslip_pdf.py` | Payslips |
| `tests/payroll/` | Accountant-approved examples |
| `server/payroll/settings.py`, `server/reports/payroll.py`, `client/ui/payroll.py` | Payroll settings, reports (register, S01, P24) and screens |
| `docs/help/`, `scripts/build_help.py`, `client/ui/help.py` | In-app user guide with screenshots (added with stage 11) |

### Stage 12: QuickBooks migration (350 h)

Steps: extend the prototype to all data, add resume and archive, then compare old and new books.

Built first (0.13.0) from QuickBooks Desktop 2024's own export files, so it runs on Linux: an IIF file of lists (File > Utilities > Export > Lists to IIF Files) and these reports saved to Excel or CSV: Trial Balance, Journal, Open Invoices, Unpaid Bills Detail and Inventory Valuation Summary. Balances come across at a cutover date: one opening entry for the Trial Balance, each open invoice, credit and bill as its own document against a clearing account (which must end at zero), stock from the valuation, and the Journal as a read-only archive. The live qbXML connection (stage 5, 0.24.0) feeds the same loader on Windows: `client/quickbooks/` reads the lists and reports through QBXMLRP2 and writes them as an IIF file and CSV reports.

| File | Purpose |
| --- | --- |
| `client/ui/migration.py` | Guided import screens (File > Import from QuickBooks Desktop) and the QuickBooks Archive |
| `server/migration/readers/` | IIF lists and QuickBooks report exports (xlsx/csv) |
| `server/migration/probe.py` | Checks the files agree before importing |
| `server/migration/mapping.py`, `loader.py`, `store.py` | Account and GCT code mapping; loading in batches that resume safely |
| `server/migration/archive.py`, `reconcile.py` | Read-only archive and comparison with QuickBooks |
| `server/models/migration.py`, `server/migrations/0011_quickbooks_import.py` | Import sessions, record map, archive tables |
| `tests/samples/qb2024.py`, `tests/test_migration.py`, `tests/test_ui_migration.py` | A simulated QuickBooks company and its exports; tests |

### Stage 13: Release 1 (300 h)

Steps: add licensing and updates, sign the installer, write help, review security, run pilots.

Built for Linux Mint as 0.14.0, the release candidate for pilots; it becomes 1.0.0 after the pilots. Licensing as decided: **bought once, updates for life, counted by people signed in at the same time** (across all companies on the server). The trial has full features for 30 days with up to 3 people, then shows a **reminder only**: nothing is ever locked. Updates come from **GitHub Releases** and must be signed.

| File | Purpose |
| --- | --- |
| `server/licensing/ed25519.py`, `licence.py`, `keys.py` | Ed25519 signatures (plain Python, RFC 8032); licence keys, the trial and the count of people signed in; the public keys shipped with the app |
| `tools/make_license.py` | Makes signing keys and customer licences. **Run it on your own computer; keep the secret keys off the repository** |
| `server/routes/licence.py`, `client/ui/licence.py` | Help > Licence: the licence, who is signed in, signing out a computer left on, entering a key; the reminder bar; the user limit at login |
| `client/updates.py`, `client/ui/updates.py`, `shared/release.py` | Help > Check for Updates and the automatic check: signed `SHA256SUMS` from GitHub Releases, download, checksum, then Linux Mint's own installer (Captain or GDebi). Also About (licence agreement, third-party notices) and Help > Save Diagnostics |
| `scripts/sign_release.py`, `.github/workflows/release.yml` | Signs a release (`SHA256SUMS.sig`); the workflow signs with the `RELEASE_SIGNING_KEY` secret. The Linux equivalent of the planned `sign.ps1`/`release.ps1` |
| `LICENSE_AGREEMENT.txt` (draft: needs a lawyer), `scripts/third_party_notices.py` → `THIRD_PARTY_NOTICES.txt` | Documents shipped to customers (`/usr/share/doc/publisher-pro/` and Help > About); the agreement is accepted in the setup wizard |
| `client/help/` (stage 11) | The user guide, with a new chapter on licence, updates and support |
| `docs/security_review.md`, `tests/test_security.py` | Security review: findings, fixes and what's left; tests that every route needs a login, the size limit, password and token storage, lockout |
| `tests/performance/`, `docs/performance.md` | Large-data tests (`PUBLISHER_PRO_PERF=1 pytest tests/performance -s`) and their timings |
| `docs/pilot_plan.md` | How to run the pilots before 1.0.0 |

**Before selling: your own keys.** The `pilot` keys in `server/licensing/keys.py` were made on the build machine. On your own computer:

1. `python3 tools/make_license.py genkey --kind licence --id release1 --out ~/publisher-pro-keys/licence.key`
2. `python3 tools/make_license.py genkey --kind release --id release1 --out ~/publisher-pro-keys/release.key`
3. Put the two printed public keys in `LICENCE_KEYS` and `RELEASE_KEYS` in `server/licensing/keys.py`. Keep the `pilot` entries only while pilot licences are in use.
4. On GitHub: Settings > Secrets and variables > Actions > New repository secret, named `RELEASE_SIGNING_KEY`, containing `release.key`.
5. Keep both key files backed up somewhere safe and private. Anyone with the licence key can make licences; anyone with the release key can sign updates.
6. Set `UPDATE_REPO` in `shared/release.py` to the repository that publishes releases (now `Wolfman-OG/publisher-pro`).

## Stages 14–16

These files are provisional. Stages 14 and 15 will be split into smaller iterations before work starts.

### Stage 14: Release 2 (900 h)

Steps: build one advanced module at a time, releasing each when tested. Split into four iterations, each delivered as its own version:

| Iteration | Version | Contents | Status |
| --- | --- | --- | --- |
| 14a Planning | 0.15.0 | Job costing, budgets, forecasts | Done |
| 14b-1 Fixed assets and loans | 0.16.0 | Fixed asset register, straight-line and reducing-balance depreciation, monthly depreciation runs with undo, selling or scrapping assets with gain/loss, loans with amortisation schedules and interest/principal split payments, asset and loan reports, loan payments in the cash-flow forecast | Done |
| 14b-2 Foreign currency | 0.17.0 | Currencies and dated exchange rates; customers, suppliers and bank accounts in another currency; foreign invoices, payments, bills, bill payments, expenses and cross-currency transfers posted in the home currency; realised gains and losses; month-end revaluation with automatic reversal; Foreign Currency Balances and Exchange Gains and Losses reports | Done |
| Supplier types and invoicing suppliers | 0.18.0 | Supplier types (own list) with filter and group-by-type on the Suppliers list and in Purchases by Supplier / Supplier Balances by Age; invoices to suppliers through a linked customer record, with a new supplier added from the invoice; offsets (contra) of invoices against bills | Done |
| 14c Accounting extras | 0.19.0 | Intercompany transactions posted in both companies at once, with matching balances; vehicles, dated mileage rates, trip log, billing trips on invoices and mileage reports; the accountant's copy (dividing date, restriction, accountant works in a copy, changes file imported back) | Done |
| 14d Advanced inventory | 0.20.0 | Units of measure with their own barcodes and prices; barcodes, scanning on document lines and Code 128 labels; lot (with expiry) and serial-number tracking with earliest-expiry picking and history; warehouses with per-warehouse stock, counts and transfers; assemblies with components and builds; FIFO costing as an alternative to average cost; Stock by Warehouse and Lots and Serial Numbers reports | Done |

14a (done):

| File | Purpose |
| --- | --- |
| `server/services/job_costing.py`, `server/reports/planning.py` | Job costing from the ledger: invoices, sales receipts and credit notes put their job on income and cost-of-sales lines (`post_entry(job_id=...)`); bill, cheque, purchase order and journal lines carry a job per line; labour from timesheet hours at each person's pay rate. Reports: Job Profitability, Job Profit and Loss |
| `server/services/budgets.py`, `server/models/planning.py`, `server/routes/planning.py`, `client/ui/planning.py` | Budgets: an amount per income/expense account per month of the financial year; start from last year's actuals, another budget or empty, with a percentage; the grid screen (Accounting > Budgets). Report: Budget vs Actual, with a year-end forecast (actual to date plus the rest of the budget) |
| `server/services/forecasts.py` | Report: Cash Flow Forecast, 13 weeks (open invoices and bills by due date, recurring invoices, payroll and statutory deductions) |
| `server/migrations/0012_planning.py` | `job_id` on journal, bill, expense, purchase order and timesheet lines (existing invoice and sales receipt postings tagged); job estimates; budget tables |

Still to do in later iterations:

| File | Purpose |
| --- | --- |
| `server/services/fixed_assets.py`, `loans.py`, `server/routes/assets.py`, `server/reports/assets.py`, `client/ui/assets.py` | Fixed assets and loans (14b-1) |
| `server/services/currency.py`, `server/routes/currency.py`, `server/reports/currency.py`, `client/ui/currency.py` | Foreign currency (14b-2) |
| `server/services/intercompany.py`, `mileage.py`, `accountant_copy.py`, `server/routes/extras.py`, `server/reports/extras.py`, `client/ui/extras.py` | Accounting extras (14c) |
| `server/services/warehouses.py`, `fifo.py`, `lots.py`, `assemblies.py`, `server/routes/inventory2.py`, `server/reports/inventory2.py`, `server/forms/labels_pdf.py`, `client/ui/inventory2.py`, `client/ui/stock_columns.py` | Advanced inventory (14d) |
| `server/services/assemblies.py`, `units.py`, `warehouses.py`, `lots_serials.py`, `barcodes.py`, `fifo.py` | Advanced inventory (14d) |

### Stage 15: Release 3 and countries (hours not yet estimated)

Steps: add online services through outside providers, then one country at a time. Split into three iterations. Online card and bank payments and the mobile companion app are left out, at the owner's choice, because they can't be tested yet; their plan is kept as phase 17 at the end of this guide.

| Iteration | Version | Contents | Status |
| --- | --- | --- | --- |
| 15a Online services | 0.21.0 | Email through the business's own SMTP account (password encrypted with a key kept only on the server), editable templates, emailing invoices, estimates, statements, sales receipts, credit notes, purchase orders and payslips with the PDF attached, overdue reminders in a batch, an email log; bank feeds that watch a folder of statement downloads on one computer and import each new CSV/OFX/QFX file once with automatic matching; TAJ filing packs for GCT (Form 4A), S01 and S02 (figures in form order, Excel and PDF worksheets, due-date calendar, filed records with RAIS confirmation numbers) | Done |
| 15b Country packs | 0.22.0 | A country for each company (chosen at setup, fixed once there are transactions): home currency, GCT or VAT accounts, codes and rates, tax-number names on forms and screens; payroll packs for Trinidad and Tobago (NIS earnings classes per Monday, Health Surcharge, PAYE with 70% NIS relief), Barbados (NIS to the ceiling, Resilience and Regeneration Fund, PAYE) and Guyana (NIS to the ceiling, PAYE with the greater of the allowance and one-third); each country's returns and due dates in Tax Filing, with two-month VAT categories A and B | Done |
| 15c Add-ons and industries | 0.25.0 | Add-on keys (the app's own API with a key: per-key permissions, allowed addresses, a per-minute limit, expiry, audit by add-on name), webhooks signed with HMAC-SHA256 and retried, made from the audit log, an OpenAPI description of the stable parts, a developer guide and example add-on; fourteen industry setups (accounts, example items, custom fields, tips) at setup or later | Done |

TAJ files GCT and payroll returns through RAIS eServices, which publishes no file format to upload, so 15a prepares the figures for keying in rather than an upload file. Plaid-style bank connections were not used because no Jamaican bank offers one; the folder feed works with every bank's download.

15a (done):

| File | Purpose |
| --- | --- |
| `server/integrations/email.py` | Email settings (password encrypted with `email.key` in the data folder), templates with placeholders, composing each document's message and PDF, sending over SMTP (STARTTLS, SSL or none), the log |
| `server/integrations/bank_feeds.py` | Bank feeds: which files to take, never the same file twice (SHA-256), import through `statement_import` with matching |
| `server/integrations/efiling.py` | Due dates, the filing calendar, GCT/S01/S02 figures, Excel and PDF filing packs, filed records |
| `server/routes/online.py`, `server/models/online.py`, `server/migrations/0018_online_services.py` | Routes and tables: `email_log`, `bank_feeds`, `bank_feed_files`, `tax_filings` |
| `client/ui/online.py` | Email Settings, the Email window and Email… buttons on documents, Send Overdue Reminders, Email Log, Bank Feeds (with the folder watcher that runs while the app is open), Tax Filing |
| `tests/test_online.py`, `tests/test_ui_online.py`, `docs/help/online.md` | Tests (with a fake mail server), screens with screenshots, user guide chapter |

15b (done):

| File | Purpose |
| --- | --- |
| `server/countries/base.py`, `rates.py`, `__init__.py` | The pack interface: each pack describes its deductions (KEYS, labels, employee and employer sides), payable accounts, exemptions and rate kinds, so posting, returns, reports and screens need no country-specific code; the shared dated-rates loader; `get_pack` and `pack_for(db)` |
| `server/countries/jm/`, `tt/`, `bb/`, `gy/` | Payroll rules and dated `rates.json` for each country, with their sources |
| `server/countries/profile.py` | Each country's currency, tax word and office, tax-number name, starting tax codes, and returns with their due-date rules; `localize()` for report wording |
| `server/countries/setup.py`, `server/routes/country.py`, `server/migrations/0019_countries.py` | `company.country`; setting a new company up for its country (currency, VAT accounts and codes, payroll accounts); Company > Country and Tax Office |
| `server/payroll/returns.py`, `server/payroll/settings.py`, `posting.py`, `server/reports/payroll.py`, `server/forms/payslip_pdf.py` | Payroll figures, accounts, posting, reports and payslips from the company's pack |
| `server/integrations/efiling.py` | The filing calendar and packs for any country: monthly, two-monthly (categories A and B) and yearly returns |
| `client/ui/country.py`, `country_ui.py`, changes in `setup_wizard.py`, `companies.py`, `payroll.py`, `online.py`, `main_window.py` | The country on setup and new company, the country window, VAT wording, payroll columns, exemptions and rates from the pack, the VAT category on Tax Filing |
| `tests/test_countries.py`, `tests/test_ui_countries.py`, `docs/help/countries.md` | Tests (including every Trinidad and Tobago NIS class against the published table), screens with screenshots, user guide chapter |

15c (done, 0.25.0; details in stage notes 15c):

| File | Purpose |
| --- | --- |
| `server/addons/api.py`, `server/addons/webhooks.py`, `server/routes/addons.py`, `server/models/addons.py` | Add-on keys and webhooks |
| `server/seed/industries/*.json`, `server/services/industries.py`, `server/routes/industries.py` | Industry setups |
| `server/migrations/0020_addons_industries.py` | Tables, `company.industry`, the `addon` role |
| `client/ui/addons.py`, `client/ui/industries.py` | Company > Add-on Access, Company > Industry Setup, Kind of business at setup |
| `docs/addon_api.md`, `tools/addon_example.py` | Developer guide and example add-on |

Left out (planned as phase 17, see "Future phase 17" at the end of this guide):

| File | Purpose |
| --- | --- |
| `server/integrations/payments.py` | Online payments by link (17a) |
| `server/routes/companion.py`, `client_web/` | Phone companion (17b) |

### Stage 16: Linux version (done first)

Steps: run all tests on Linux, fix differences, package and test upgrades. QuickBooks migration stays on Windows.

**Done.** The Linux Mint version was built first (from stage 1) rather than ported at the end, so this stage's goals are met:

| File | Purpose |
| --- | --- |
| `installer/linux/build_deb.sh`, `postinst`, `preinst`, `postrm`, `bin/build-venv` | One universal `.deb` for Mint 21/22 and LMDE 7. It carries the app and every library as wheels for Python 3.10–3.14 and builds its Python environment offline at install time (instead of the PyInstaller programs first planned in `build/linux/*.spec`). Upgrades take a backup and migrate every company; removing it deletes everything but the backups |
| `installer/linux/publisher-pro-api.service` | Background service (systemd) |
| `scripts/build_linux.sh`, `fetch_wheels.sh`, `complete_wheels.py`, `third_party_notices.py` | The build: wheels per Python version (with conditions such as Pillow by version worked out per target), notices, the `.deb` |
| `.github/workflows/release.yml` (Linux job) | Tests and builds the `.deb` on every push; signs and attaches it to GitHub Releases |
| Tested at each stage | The full test suite on Python 3.13 and on 3.10 from the bundled wheels; a real install upgraded from the previous version with data; purge removes everything |

QuickBooks migration did not stay on Windows: the file-based import (stage 12) runs on Linux. Only the live qbXML connection (stage 5) needs Windows. The Windows version (0.24.0) reuses the same code; see "Windows track" above.

## Future phase 17: online payments and the phone companion (not built)

**Status:** planned, not built. Both were left out at the owner's choice: first when stage 15a was planned, and again
after 0.25.0, when everything else that could be built without outside services was done.

**Why they were left out.** Every other part of Publisher Pro can be built and tested here, against a real database
and simulated outside systems, and then checked by the owner. These two can't:

- **Online payments** move real money. They need a merchant account with a card processor that serves the business's
  country and pays out into a local bank, that processor's test (sandbox) account, and a way for the processor to
  reach, or be reached by, a server that sits in an office. None of this is available yet, and payment code that has
  only met a simulated processor isn't safe to ship: an amount recorded twice, a payment marked as received that
  wasn't, or a refund that goes wrong are real losses for the business and its customers.
- **The phone companion** needs real phones (Android and iPhone, several screen sizes) and a decision on how phones
  reach the office server from outside, which depends on the business's network.

Building them now would deliver features that look finished but haven't been proven, so they wait until they can be
tested properly.

**Already in place to build on:** the add-on API and keys (15c), signed webhooks (15c), Network Sharing over TLS with
certificate pinning (6c), emailing invoices with templates (15a), payments and their allocation to invoices (4, 7),
bank feeds and statement matching (15a), the audit log (6a) and licences counted by people signed in (13).

### Before starting (checklist)

| Item | Who | Why |
| --- | --- | --- |
| Choose a card processor (or bank merchant service) for each country sold in, with a sandbox, hosted checkout and an API to check a payment's status | Owner | The design below is written against a provider interface, but each provider must be tested |
| Open the merchant account and get sandbox keys | Owner | Needed for every test of 17a |
| Decide how the processor and phones reach the office server: polling only, a small cloud relay, or publishing the server over HTTPS | Owner, with whoever runs the network | Changes how much of 17a and 17b is needed |
| Agree how card fees, payouts and refunds are booked | Accountant | Sets the accounts and postings |
| Phones for testing: at least one Android and one iPhone, plus a tablet | Owner | 17b acceptance tests |
| Estimate the hours once the above are known | Owner and developer | Stage 15 hours were never estimated; 17 shouldn't start without them |

### 17a: Online payments by link

Customers pay an invoice by card (or bank transfer, where the processor offers it) from a **Pay now** link in the
invoice email and on the PDF.

| Part | Plan |
| --- | --- |
| Card details | Never touch Publisher Pro: the customer pays on the processor's hosted page. This keeps the business out of handling card numbers (the lightest PCI DSS level for the merchant) |
| `server/integrations/payments.py` | A provider interface: make a payment link for an amount and currency, check a payment's status, verify a callback's signature, refund. One module per processor behind it, plus a fake one for tests |
| Getting results back | **Polling first:** the server asks the processor about open links every few minutes, which needs nothing opened on the office network. Callbacks only if a relay or public HTTPS address is chosen, and always confirmed by asking the processor before anything is recorded |
| Recording | A received payment is recorded once (by the processor's payment id) against the invoice into the **Card Payments Clearing** account; the payout to the bank clears it, with the fee booked to card fees. Payouts are matched through bank feeds as now |
| Partly paid and foreign currency | A link is for the balance due at the time; a USD invoice gets a USD link where the processor allows it, using the stage 14b-2 currency rules |
| Refunds | From the payment's window, recorded as a refund (stage 7) only after the processor confirms it |
| Database | Migration for `payment_links` (invoice, amount, currency, provider, provider id, status, created, paid, payment id) and provider settings (keys encrypted like the email password) |
| Screens | Company > Online Payments (provider, keys, test mode, which payment methods); a Pay-link column and **Copy link** on invoices; an **Online payments** report; the email templates get a `{pay_link}` placeholder |
| Webhooks | `payment_link.create`, `payment.post` events for add-ons, through the existing audit-log route |
| Tests (here) | Against the fake provider: a link per invoice, polling that records a payment once even if seen twice, part payments, expiry, a refused card, a refund, a payout that clears the clearing account, keys stored encrypted |
| Acceptance (needs the sandbox) | Real sandbox payments of each kind; a payout matched from a bank feed; a refund; switching from test to live keys; one small real payment before going live |

**Done when** the acceptance list passes in the processor's sandbox for each country sold in, and the accountant has
checked the postings.

### 17b: Phone companion

A phone-friendly web app served by Publisher Pro's own server, so there is nothing to install from an app store and
nothing extra to keep up to date.

| Part | Plan |
| --- | --- |
| What it does | Mostly look and act on the go: today's figures (cash, money owed to and by the business), look up a customer's balance and statement, make and email an estimate or invoice, record a payment received, photograph a receipt as an expense with its picture attached, approve a pay run (for those allowed) |
| `client_web/` | A small set of pages (HTML, CSS and a little JavaScript) using the same `/api` routes as the desktop app; no business rules of its own |
| `server/routes/companion.py` | Serves the pages and adds what phones need: smaller summaries, picture uploads resized on the server |
| Sign-in | The person's own username and password, as on the desktop (each phone counts as a signed-in person for the licence); sessions on phones expire sooner; Forgot password stays on the main computer |
| Reaching it | In the office: over Wi-Fi with Network Sharing on. Away from the office: only through what the checklist decides (a VPN, a relay or publishing over HTTPS); nothing is opened by default |
| Tests (here) | Each page in a browser at phone and tablet sizes (automated), permissions per role, picture uploads, sessions expiring |
| Acceptance (needs phones) | Every page on an Android phone, an iPhone and a tablet, in the office and through the chosen outside route; a receipt photo in poor light; slow mobile data |

**Done when** the acceptance list passes on real phones and the outside route has been reviewed for security.

### Order and versions

17a first (it brings money in and builds on what exists), then 17b. Each gets its own version after the last one
released, stage notes, a user guide chapter with screenshots, and the same build, upgrade and removal tests as every
other stage. Both go on the release workflow at `.github/workflows/release.yml` with no new jobs needed.

