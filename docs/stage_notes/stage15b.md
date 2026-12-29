# Stage 15b: country packs for Trinidad and Tobago, Barbados and Guyana (0.22.0)

## What's new

- **A country for each company**, chosen in the setup wizard or File > New Company (Jamaica, Trinidad and Tobago, Barbados, Guyana). It sets the home currency, renames the sales tax accounts (GCT or VAT), puts in the country's tax codes and rates, names the statutory payroll accounts and puts away the ones that don't apply. Company > Country and Tax Office shows it; it can be changed only while the company has no transactions. Jamaican companies are unchanged (existing companies get country JM in migration 0019).
- **Wording**: VAT, the tax office and the tax number's name (BIR file number, TIN) on screens, forms, reports and the filing packs.
- **Payroll packs**, each with dated rates and sources in its `rates.json`:
  - Trinidad and Tobago: NIS by the 16 earnings classes, per Monday in the pay period, one-third employee and two-thirds employer, at 13.2% (2016), 16.2% (5 Jan 2026) and 19.2% (4 Jan 2027). The test checks every class at 16.2% against the published contributions. Health Surcharge TT$8.25 or 4.80 a week. PAYE: TT$90,000 allowance, 25% to TT$1 million, 30% above, after 70% of employee NIS.
  - Barbados: NIS 11% / 12.75% to the ceiling (BBD 5,280 in 2025, 5,360 in 2026, 5,450 in 2027); Resilience and Regeneration Fund 0.25% each on all pay (from April 2025); PAYE with the BBD 25,000 allowance at 12.5% / 28.5% (to 2025) and 11.5% / 27.5% (from 2026) on taxable income over BBD 50,000.
  - Guyana: NIS 5.6% / 8.4% to GYD 280,000 a month; PAYE with free pay the greater of GYD 130,000 (2025) or 140,000 (2026) a month and one-third of pay, at 25% to GYD 260,000 (2025) or 280,000 (2026) a month of chargeable income and 35% above.
- **Tax filing** for each country: Trinidad and Tobago (VAT every two months by the 25th; PAYE and Health Surcharge, and NIS, by the 15th; TD4 summary by 28 February), Barbados (VAT every two months by the 21st; PAYE and NIS by the 15th), Guyana (VAT monthly by the 21st; PAYE Form 5 by the 14th; NIS by the 15th; Form 2 by 28 February). Two-month VAT periods follow category A or B, chosen on the Tax Filing screen.

## How it's built

The pack interface (`server/countries/base.py`) now describes each pack: its deductions and their names, which side pays them, the payable accounts, the exemptions and the rate kinds. Posting, the monthly and year figures (`server/payroll/returns.py`), reports, payslips, the filing packs and the screens read that, so adding another country means a new pack folder and an entry in `server/countries/profile.py`.

## Not included

- Barbados has no annual PAYE return since 2019 (returns are monthly), so none is listed.
- Minimum wage checks are in the Jamaican and Trinidad and Tobago packs only.
- Guyana's overtime and second-job allowances (up to GYD 50,000 a month each) and insurance-premium deductions aren't worked out automatically; mark such pay as not taxable or adjust the employee's items.

## Tests

- `tests/test_countries.py` (6 tests): the three packs against hand-worked figures, the Trinidad and Tobago NIS table, new companies in each country, a Trinidad and Tobago pay run posted to the right accounts, VAT over a two-month period, the filing calendar and categories, localized reports, and the country being fixed once there are transactions.
- `tests/test_ui_countries.py`: the country on setup, the country window, and a Trinidad and Tobago company's pay run, rates, invoice, VAT codes and tax filing, with screenshots.

## Check with an accountant

All rates are as published by the end of 2026 (sources in each `rates.json`). Budgets change them every year; new rates can be added in Payroll Settings without an update.
