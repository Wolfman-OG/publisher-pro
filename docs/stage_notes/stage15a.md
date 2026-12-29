# Stage 15a: email, bank feeds and TAJ filing packs (0.21.0)

Stage 15 was split in two. 15a adds the online services the owner chose (email, bank feeds, e-filing files for TAJ). 15b adds the Trinidad and Tobago, Barbados and Guyana country packs. Online payments and the mobile app were left out for now.

## What's new

- **Email** (Company > Email Settings): sends through the business's own SMTP account. Presets for Gmail, Microsoft 365 and Yahoo. The password is encrypted with a random key stored only on the server (`/var/lib/publisher-pro/email.key`, mode 600) and is never sent back to the app. Templates per document with `{placeholders}`. **Email…** buttons on invoices, estimates, sales receipts, credit notes, purchase orders and the customer statement; **Email payslips…** on a posted pay run; **Sales > Send Overdue Reminders…**; **Company > Email Log**. Each message attaches the same PDF as View / Print.
- **Bank feeds** (Banking > Bank Feeds): a feed is a folder on one computer where statement downloads are saved. While the app is open on that computer it checks every 5 minutes (and 20 seconds after starting), sends each new CSV/OFX/QFX file to the server, and the server imports it through the existing statement import with automatic matching. Files are recognised by SHA-256, so none is imported twice; overlapping statements only add new lines (the existing line fingerprints).
- **Tax filing** (Accounting > Tax Filing): calendar of GCT (Form 4A, due the last working day of the next month), S01 (due the 14th, moved to Monday at weekends) and S02 (31 March) returns, starting from the first month with entries (payroll returns from the first pay run). Each return opens with its figures in form order, an Employees tab for S01/S02, an Excel file and a PDF worksheet, and a "Mark as filed" record with the RAIS confirmation number.

## Why filing packs rather than upload files

TAJ's GCT and payroll returns are filed in RAIS eServices, which doesn't publish an upload file format. The app therefore prepares the figures for keying in, in the form's order, and keeps the filing record. If TAJ publishes a format, a writer can be added in `server/integrations/efiling.py` without other changes.

## Database

Migration `0018_online_services`: `email_log`, `bank_feeds`, `bank_feed_files`, `tax_filings`. Email settings and templates are stored in `app_settings` (`email_settings`, `email_templates`).

## Permissions

Emailing a document needs the permission to create it (invoices.post, estimates.edit, purchases.post, payroll.run). Email settings need settings.manage. Bank feeds need banking.post. Tax filing figures need reports.view (payroll.view for S01/S02); marking as filed needs tax.edit.

## Tests

- `tests/test_online.py` (9 tests): settings and encrypted password, sending with a fake SMTP server, templates, statements, overdue reminders, payslips, bank feed de-duplication and failures, due dates, GCT/S01/S02 figures, Excel/PDF output, filed records and the calendar.
- `tests/test_ui_online.py`: every new screen, with screenshots for the guide.

## Check against TAJ's current forms

The GCT figures follow Form 4A's layout (supplies, zero-rated and exempt, taxable by rate, output tax, input tax, payable or refund). Line numbers on TAJ's form are not printed by the app because they change between versions. Users are told to check each figure before submitting.
