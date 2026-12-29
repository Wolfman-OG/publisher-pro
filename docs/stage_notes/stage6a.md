# Stage 6a notes: users, roles, audit log, automatic backups

Version 0.5.0 · Dec 24, 2026 · database version 0005

Stage 6 is built in three parts: **6a** (this), **6b** several companies in one
install, **6c** network mode (server and client computers) with encryption.

## Users and roles

| Role | Can do |
| --- | --- |
| Administrator | Everything, including users, settings and restore |
| Accountant | All bookkeeping, backups, audit log; not users, settings or restore |
| Sales clerk | Customers, items, estimates, PDF import, invoices, payments; no journal, chart of accounts changes or reports |
| Viewer | Look at lists, journal and reports; change nothing |

- `server/security/roles.py` lists each role's permissions. Every API route that
  changes data names the permission it needs and the server refuses others (403,
  with a message naming the role). The app also hides menus and disables buttons
  the role can't use.
- Company > Users (administrators): add users with a temporary password, change
  role, disable (signs them out at once), reset a password. New and reset users
  must choose their own password at their next login.
- There must always be at least one active administrator.
- Existing installs: the first user becomes Administrator when upgrading.

## Audit log

- `audit_log` table: when, who, action, what, and before/after values for edits.
  Recorded in the same transaction as the change, for logins (and failed logins),
  setup, customers, items, accounts, GCT codes, journal entries, estimates,
  invoices, payments, users, password changes, backups, copies, restores and
  settings.
- A database trigger refuses any UPDATE or DELETE of audit rows, even by direct
  database access. Restoring a backup replaces it with the backup's log, and the
  restore itself is then recorded.
- Company > Audit Log: filter by date and area, search, details of each change.

## Automatic backups

- The API service makes a backup every day at a chosen time (default 18:00) and
  keeps the last N automatic backups (default 14). Backups made by hand are never
  deleted automatically. If the computer was off for a whole day, a backup is
  made as soon as it's next on.
- Company > Backup and Restore shows the next automatic backup and how the last
  one went; Automatic backups… changes the schedule (administrators).

## Also fixed

- Restore now also clears database functions before restoring, so backups that
  include the audit log's protection restore cleanly (found by the tests).

## Tests

77 automated tests on Python 3.10 and 3.13, including every role against
representative actions, the audit log's write protection, schedule timing and
retention, and `tests/test_ui_roles.py` through the real screens.
