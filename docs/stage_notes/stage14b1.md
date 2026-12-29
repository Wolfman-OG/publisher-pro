# Stage 14b-1: fixed assets and loans (version 0.16.0)

Stage 14b was split in two. This part adds fixed assets with depreciation, and loans. Foreign currency follows in 14b-2.

## What's new

**Fixed assets** (Accounting > Fixed Assets)
- A register of assets with name, category, serial number, location, purchase date, cost and salvage value.
- Straight-line depreciation (over a useful life in months) or reducing-balance depreciation (a yearly rate on what's left). It never goes below the salvage value.
- For assets bought before using the app: a "depreciate from" date and the depreciation already taken.
- A full month-by-month depreciation schedule for each asset.
- **Run Depreciation…** posts every month not yet depreciated, up to the month you choose. Each month is one journal entry (Dr depreciation expense, Cr accumulated depreciation). **Undo the last run** voids the most recent month.
- Once depreciation has been posted, an asset's cost and method are locked.
- **Sell or scrap…** takes the asset and its depreciation out of the books, records the money received, and posts the gain or loss to the new account 4950 *Gain or Loss on Disposal of Assets*.

**Loans** (Accounting > Loans)
- Amount, yearly rate, start date, first payment date and term. The level monthly payment is calculated for you, or you can enter your own.
- The money received can be recorded into a bank account. An existing loan can be entered with what's still owed.
- An amortisation schedule showing each payment's interest, principal and the balance after it.
- **Record a payment…** pre-fills the next scheduled payment, splits it into interest (to the new account 6950 *Interest Expense*) and principal, and can be voided.

**Reports** (new "Assets and loans" group)
- Fixed Asset Register (as of a date), Depreciation by asset (for a period), Loans (as of a date), Loan Schedule (for one loan).
- The Cash Flow Forecast now includes loan payments.

**User guide**: a new chapter, *Fixed assets and loans*, with 11 screenshots and step-by-step how-tos.

## Technical
- Migration 0013: `fixed_assets`, `depreciation_runs`, `depreciation_lines`, `loans`, `loan_payments`. Adds accounts 4950 and 6950 to existing companies if they're missing.
- Numbering: FA-00001 for assets, LN-00001 for loans.
- API: `/api/fixed-assets`, `/api/depreciation/{due,run,runs,undo}`, `/api/fixed-assets/{id}/dispose`, `/api/loans`, `/api/loans/{id}/payments`, `/api/loan-payments/{id}/void`. Changes need *Post journal entries* permission; viewing needs *View reports*.
- Tests: `tests/test_assets_loans.py` (6 tests) and `tests/test_ui_assets.py`. The full suite is 202 passed, 2 skipped.

## Notes
- This is book depreciation. Jamaican capital allowances for income tax use their own rates and are worked out separately.
- Loan interest is calculated monthly on the balance (rate ÷ 12). If a lender's statement differs, the interest on a payment can be changed.
