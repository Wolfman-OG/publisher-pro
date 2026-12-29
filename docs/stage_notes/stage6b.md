# Stage 6b notes: several companies

Version 0.6.0 · Dec 24, 2026 · database version 0005 (unchanged)

- Like QuickBooks company files: each company has **its own PostgreSQL
  database**, so its books, users, audit log, settings and backups are separate.
- The list of companies is `/var/lib/publisher-pro/companies.json`
  (`server/services/companies.py`). The first company keeps the original
  database (`publisher_pro`) and the id `main`; added companies get databases
  named `publisher_pro_<id>`.
- Every request carries an `X-Company` header (default `main`); the server uses
  that company's database for the request. A login token only works for the
  company it was issued by.
- **File > New Company…** (administrators): name, TRN, address, currency and
  financial year; the new company starts with the standard Jamaican chart of
  accounts and GCT codes, and the person creating it becomes its administrator
  with the same username and password.
- **Login screen**: a Company picker appears once there is more than one
  company; it remembers the last one. **File > Switch Company…** returns to it.
- **Company > Delete This Company…** (administrators, not the first company):
  type the name to confirm; a final backup is kept in the first company's backup
  folder; the deletion is recorded in the first company's audit log.
- Backups: the first company's in `/var/backups/publisher-pro`, others in a
  subfolder named after the company id. Automatic backups run for every
  company, each on its own schedule.
- Installer: the service account may now create databases (CREATEDB); upgrades
  back up and upgrade every company; uninstalling deletes every company's
  database. Forgot password? resets the password in the company chosen on the
  login screen.

Tests: 82 automated tests, including separation of books, users, tokens, audit
logs and backups between companies, deletion, the admin commands across
companies, and `tests/test_ui_companies.py` through the screens.
