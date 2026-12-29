# Stage 11: Jamaican payroll (version 0.12.0)

## What's new

- **Payroll menu** (Administrator and Accountant roles only): Employees, Timesheets, Pay Runs, New Pay Run, Pay Statutory Deductions (S01), Pay Calculator, Payroll Settings and Rates.
- **Employees**: salary or hourly, weekly, fortnightly or monthly pay, overtime rate, regular allowances and deductions (including approved pension), NIS and NHT exemptions, TRN, NIS number and bank details.
- **Timesheets** for hourly staff, with normal and overtime hours.
- **Pay runs**: a draft with every active employee, one-off items per payslip (bonus, advance), recalculation, then **Approve and post** (the reviewer's name and a tick that an accountant checked it are required), **Pay employees**, and **Void** with a reason.
- **Payslips** as PDFs with the company logo and year-to-date totals.
- **Posting**: wages and the employer's contributions go to expense accounts, and every deduction goes to its own liability account. Net pay is cleared when staff are paid, and each deduction is cleared when the S01 payment is recorded.
- **Reports**: Payroll Register, Statutory Deductions (S01) and Employee Year Totals (P24), with PDF, Excel and CSV export.
- **Pay calculator** for any gross amount and pay date.
- **Dated rates**: every rate has a start date and a source. Pay runs use the rates in force on their pay date. New rates can be added in the app without an update.
- A **minimum-wage warning** appears when anyone is paid less than the national minimum wage.

## In-app user guide (Help > User Guide, F1)

- 13 chapters cover everything from installing to payroll, with 62 screenshots from a sample company.
- The guide can be searched, and the whole guide can be saved as a PDF (about 64 pages) or opened in a web browser.
- Source text is in `docs/help/*.md`. `tests/test_help_screenshots.py` retakes every screenshot and `scripts/build_help.py` builds the pages, so the guide is refreshed with each stage.

## How the deductions are worked out

1. NIS: 3% employee and 3% employer, on gross pay up to the yearly ceiling of $5,000,000, divided across the year's pay periods.
2. Statutory income = gross − employee NIS − approved pension.
3. Education Tax: 2.25% employee and 3.5% employer, on statutory income.
4. NHT: 2% employee and 3% employer, on gross pay.
5. PAYE on statutory income: 0% up to the threshold, then 25%, then 30% on the part above $6,000,000 a year (each divided by the pay periods).
6. HEART/NSTA: 3% employer, on gross pay.

| Rate | From | Value |
| --- | --- | --- |
| PAYE threshold | 1 Apr 2024 | $1,700,088 a year |
| PAYE threshold | 1 Apr 2025 | $1,799,376 a year |
| PAYE threshold | 1 Apr 2026 | $1,902,360 a year |
| PAYE threshold | 1 Apr 2027 | $2,003,496 a year (announced; confirm before April 2027) |
| Minimum wage | 1 Jun 2025 | $16,000 a 40-hour week |
| Minimum wage | 1 Jul 2026 | $17,000 a 40-hour week |

**Sources**: TAJ / JIS notice on the April 2026 threshold; Deloitte Jamaica Tax Highlights 2026; PwC Worldwide Tax Summaries (Jamaica); payroll rate summaries from remote.com and Rivermate. I found no sign that the NIS ceiling has changed since it became $5M in 2022. Please confirm it.

## Important

- **An accountant must confirm the rates** (Payroll > Payroll Settings and Rates > Rates) **and approve each pay run** before staff are paid or anything is filed. The app won't post a pay run unless someone is named as having checked it.
- The S01 and P24 reports give the figures for filling in TAJ's forms. The app does not file anything with TAJ.
- The tests include ten worked examples, including a published $120,000-a-month example. They check the order of the calculation, the NIS ceiling, the PAYE bands, pension relief, exemptions and the change of threshold in April. These are worked examples, not an accountant's sign-off.

## Upgrading

Install the new .deb over 0.11.0. A backup is taken first, and migration 0010 adds four accounts: 2250 Net Wages Payable, 2260 Pension Contributions Payable, 2270 Other Payroll Deductions Payable and 6020 Employer Pension Contributions.

## Checks

- 155 automated tests pass on Python 3.13 and on Python 3.10 (Mint 21), using the wheels bundled in the package.
- A real install of 0.11.0 with data was upgraded to 0.12.0, then payroll was run and the package was purged.
