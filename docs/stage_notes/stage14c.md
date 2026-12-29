# Stage 14c: accounting extras (version 0.19.0)

## What's new

**Vehicle mileage** (Lists > Vehicles; Accounting > Mileage)
- Vehicles with licence plates. Dated mileage rates per km: a **cost** rate for reports and a **billing** rate for customers.
- A trip log with date, vehicle, driver, odometer readings (the distance is worked out, and the next trip starts from the last reading), purpose, customer and job, and a billable flag.
- **Invoice mileage…** bills chosen trips with one invoice line per trip at the billing rate. Billed trips show their invoice, and voiding the invoice frees them to bill again.
- Reports: Mileage by Vehicle, and Mileage by Customer.

**Intercompany** (Accounting > Intercompany)
- Between company files in the same install. Four kinds: we charge them, we send them money, they charge us, they send us money.
- Each transaction is posted in both companies at once, through a new **Intercompany Balances** account (1450) in each. It needs a login with the same username in the other company.
- The balances are checked against the other company's books ("Matches"). Voiding from either side voids both.
- Report: Intercompany Balances.

**The accountant's copy** (Company > Accountant's Copy…; Company > Open a Client's Accountant's Copy…)
- The business makes a copy file (*.acopy*) with a dividing date. Until the changes come back, nothing on or before that date can be posted, voided or changed, and a reminder shows in the status bar.
- The accountant opens the file as a company of their own. There they can make journal entries dated on or before the dividing date, void journal entries, and add or change accounts. Their changes are exported to a small *.achanges* file.
- The business previews and imports the changes, which posts them and lifts the restriction. Alternatively it can remove the restriction. A changes file only works with the copy it came from, and only once.

**User guide**: a new chapter, *Mileage, intercompany and the accountant's copy*, with 10 screenshots.

## Technical
- Migration 0016: new tables `intercompany_entries`, `vehicles`, `mileage_rates` and `mileage_trips`, plus account 1450 *Intercompany Balances* (system key `intercompany`). Numbering prefix IC.
- The restriction is checked in `post_entry` and `void_entry`, so it covers every kind of transaction.
- API:
  - `/api/vehicles`, `/api/mileage/rates`, `/api/mileage/trips`, `/api/mileage/invoice`.
  - `/api/intercompany` (with `/companies`, `/companies/{id}/accounts`, `/balances` and `/{id}/void`).
  - `/api/accountant-copy` (GET, POST, DELETE, `/file`, `/changes`, `/changes/file`, `/changes/preview`, `/changes/import`).
  - `POST /api/companies/accountant-copy`.
- Tests: `tests/test_extras.py` (4 tests) and `tests/test_ui_extras.py` (screens).
