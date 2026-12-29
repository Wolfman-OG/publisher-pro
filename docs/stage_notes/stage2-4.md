# Stages 2–4 notes: the working model

Version 0.4.0 · Dec 14, 2026 · database version 0004

## Stage 2: ledger and lists

- **Chart of accounts** loaded from `server/seed/chart_jm.json`: 41 accounts for a
  Jamaican small business, including GCT Payable/Recoverable and the PAYE, NIS,
  NHT, Education Tax and HEART/NSTA payables. Accounts the app posts to itself
  (`system_key`) can be renamed but not retyped or deactivated.
- **GCT codes with dated rates**: S standard (16.5% from 1 Jun 2012, 15% from
  1 Apr 2020), T telephone 25%, TR tourism (10%, rising to 15% on 1 Apr 2027),
  Z zero-rated, E exempt. Each document uses the rate in force on its date. New
  rate changes are added from Lists > GCT Codes. Start dates for T and Z/E are
  placeholders; only the rate changes after them matter.
  Sources: PwC Jamaica tax summary; TAJ (via lookuptax.com) for the 1 April 2020
  change; EY/KPMG 2026-27 budget notes for the tourism change.
- **Customers and items** with search, TRN check, payment terms and an optional
  customer tax code (for exempt customers), which overrides the items' codes.
- **Journal**: balanced posting only (debits = credits, one side per line, at
  least two lines, active accounts), voids (kept on file, excluded from balances)
  and reversals (new entry, swapped sides). Posted entries are never edited.
  Entries made by invoices and payments can only be voided from the document.
- **Trial balance** as of any date.
- Done-when check: 300 random entries with random voids and reversals; the
  ledger and trial balance balance at every date (`tests/test_posting.py`).

## Stage 3: PDF to estimate

- `server/pdf/pdf_extractor.py` reads text PDFs with pdfplumber, using layout
  profiles in `server/pdf/layouts/*.json` (regular expressions for header
  fields, lines and totals). Two are included: code-first quotations and
  description-first estimates. A new supplier layout is a new JSON file.
- Checks: each line's qty x price = amount, lines add up to the PDF subtotal,
  subtotal + GCT = total. Problems are shown as warnings on the review screen.
- `server/pdf/item_matcher.py` matches lines to items by code first, then by
  description similarity, with price as a tie-breaker; and the PDF's customer
  name to your customers.
- Review screen: confirm or change each match, create a missing customer or item
  from the PDF's details, then save as an estimate. Saving re-checks the lines
  against the PDF subtotal on the server.
- Estimates never post to the ledger. Statuses: draft, sent, accepted,
  declined, converted.
- Scanned (image-only) PDFs have no text and are reported as such; OCR is not
  included. Descriptions that wrap onto a second line are not joined yet.
- Done-when check: totals verified and nothing posted
  (`tests/test_quote_to_cash.py::test_estimate_totals_verified_and_nothing_posted`).

## Stage 4: invoice and payment

- **Invoices**, typed in or made from an estimate, post when saved:
  Dr Accounts Receivable (total); Cr income account per item (before GCT);
  Cr GCT Payable. Due date from the customer's terms. Voiding cancels the
  posting (only when no payments are applied).
- **Payments**: applied to open invoices oldest first (editable); the whole
  amount must be applied (customer credits come in stage 7). Dr Bank/Cash,
  Cr Accounts Receivable. Voiding a payment (e.g. a bounced cheque) re-opens
  its invoices.
- **Printed forms**: estimates and invoices as PDFs with company and customer
  TRN, GCT per rate, paid/balance due, and PAID/VOID stamps. Print / PDF opens
  them in the system viewer.
- **Backup and restore** (Company menu): pg_dump backups in
  /var/backups/publisher-pro, save a copy elsewhere, restore (administrators
  only, type RESTORE to confirm). Every restore makes a safety copy first; if a
  restore fails, the data is put back automatically. Older backups are upgraded
  to the current version after restoring. The installer still makes a backup
  before every upgrade.
- Done-when check: a quote PDF reaches a paid invoice on a fresh database, with
  the trial balance correct at each step (`tests/test_quote_to_cash.py`,
  `tests/test_ui_workflow.py` through the real screens).

## Tests

64 automated tests, run on Python 3.13 and on Python 3.10.12 (Mint 21's).
`tests/test_ui_workflow.py` drives the real screens: lists, journal, PDF import
and review, estimate, invoice, payment, trial balance and backup.

## Not yet covered (later stages)

Users and roles (stage 6), credits/deposits/statements (7), purchasing and
banking (8), inventory quantities and costs (9), financial statements and
GCT return reports (10).

## 0.4.1 changes

- **In-app PDF viewer**: clicking an invoice (Invoices, Open Invoices, or after
  creating one from an estimate) opens it as it prints, in a pop-up with zoom,
  fit width, Print… and Save PDF…, plus Receive payment, Void and Details.
  Estimates' View / Print uses the same viewer. Pages are drawn with pdfium,
  which was already in the package, so the installer is no bigger.
- **Removing the app deletes everything**, with no terminal needed (Mint menu >
  right-click > Uninstall): the company database and its account, all backups,
  logs, settings, each user's app settings and cache, and the service account.
  The settings file is now created by the installer rather than registered as a
  package config file, so a reinstall after removal starts cleanly.

## 0.4.2 changes

- **Forgot password?** on the login screen: choose a new password, then Mint asks
  for this computer's administrator password (pkexec with a polkit policy) and the
  password is reset, the account unlocked and old sessions signed out. No terminal.
  On a computer that connects to another computer's server, the screen says to ask
  the administrator instead. Command behind it: `publisher-pro-server reset-password USER`.
- GitHub workflow moved to `.github/workflows/release.yml` (tests and .deb on every
  push; attached to GitHub Releases), as recorded in the build guide.
- The build guide copy in `docs/` now records the release workflow rule and the
  Linux Mint track.
