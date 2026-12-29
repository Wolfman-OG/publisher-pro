# Pilot plan (Release 1)

Before calling this version 1.0, run it alongside QuickBooks (or the current books) with two or three real businesses for at least one full month, including a month end, a GCT return and a payroll run.

## Choosing pilots

- One shop that sells stock (inventory, GCT, cash and credit sales).
- One service business with staff (payroll, NIS/NHT/Education Tax/PAYE, S01).
- If possible, one coming from QuickBooks Desktop 2024. This tests the import with real files, which is the main thing still unproven.
- Each needs a Linux Mint 22 computer (21 works too), and an accountant willing to check the figures.

## Setting each one up

1. Install the `.deb`. They accept the licence agreement during setup.
2. Issue a pilot licence:
   `python3 tools/make_license.py issue --key <pilot licence key> --licensee "<business>" --users <n>`
   Send them the `.licence` file to enter in **Help > Licence**.
3. Move their books in: **File > Import from QuickBooks Desktop…**, or set up opening balances.
4. Turn on automatic backups, and show them **Save a copy…** to a USB drive.

## What to check each week

- [ ] Invoices, payments, bills and cheques match what they'd have done before.
- [ ] Bank reconciliation agrees with the bank statement.
- [ ] GCT summary agrees with what the accountant would file.
- [ ] Payroll: payslips and the S01 agree with the accountant's figures.
- [ ] Stock on hand agrees with a count.
- [ ] Nothing was confusing. Note the screen and what they expected (the user guide may need a line).
- [ ] Any error: **Help > Save Diagnostics…**, then email the zip with a note.

## Finishing

- Month-end reports (profit and loss, balance sheet, trial balance) agree with the old books.
- Fix what was found, update the user guide, run the large-data tests and `pip-audit`, then release **1.0.0** signed with your own keys.

## Feedback form (copy for each pilot)

| Date | Screen | What happened | What you expected | Diagnostics sent? |
| --- | --- | --- | --- | --- |
