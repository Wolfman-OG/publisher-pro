# Countries: Trinidad and Tobago, Barbados and Guyana

The app works for businesses in **Jamaica**, **Trinidad and Tobago**, **Barbados** and **Guyana**. Each company has a country. It decides:

- the home currency (JMD, TTD, BBD or GYD);
- what sales tax is called (GCT in Jamaica, VAT elsewhere), its accounts and its codes and rates;
- what the tax number is called (TRN, BIR file number or TIN), on forms, customers, suppliers and employees;
- the payroll deductions and how they're worked out;
- the returns in **Accounting > Tax Filing**, with their due dates.

Everything else in this guide works the same in every country. Wherever the guide says GCT or TAJ, read VAT and your country's tax office.

## Choosing the country

When you set up the app, or make another company with **File > New Company…**, choose the **Country**. The home currency and the name of the tax number change to match.

![Choosing the country](setup_country)

To check the country later, open **Company > Country and Tax Office…**. It shows the tax office, the currency, the sales tax, the payroll deductions and the returns. You can change the country there until the company has its first transaction. After that it's fixed, because the books are kept in that country's currency and tax.

![Country and tax office](country_dialog)

## Sales tax (VAT)

A new company starts with its country's codes:

| Country | Codes |
|---|---|
| Trinidad and Tobago | VAT standard rate 12.5%, zero-rated, exempt |
| Barbados | VAT standard rate 17.5%, mobile telecommunications 22%, hotel accommodation 10%, zero-rated, exempt |
| Guyana | VAT standard rate 14%, zero-rated, exempt |

They're in **Lists > VAT Codes**, where you can add a code or a new rate with the date it starts, as described in [Lists](lists.html). Invoices, bills, reports and printed forms say VAT, and the VAT accounts in the chart are **VAT Recoverable (Input Tax)** and **VAT Payable (Output Tax)**.

![VAT codes](tt_vat_codes)

![A Trinidad and Tobago invoice with VAT](tt_invoice)

## Payroll

Payroll works as described in [Payroll](payroll.html), with each country's deductions. The pay run shows a column for each one, and payslips, the Payroll Register and the year totals follow suit.

### Trinidad and Tobago

- **National Insurance (NIS):** paid for each contribution week, that is, each Monday in the pay period. The employee's weekly earnings fall in one of 16 earnings classes (monthly pay is classed by its monthly band). Each class has a fixed weekly contribution: one-third from the employee and two-thirds from the employer. The total rate is 16.2% from 5 January 2026 and 19.2% from 4 January 2027.
- **Health Surcharge:** TT$8.25 a week where weekly earnings are over TT$109 (TT$470 a month), otherwise TT$4.80, for each Monday in the period.
- **PAYE:** pay less 70% of the employee's NIS and any approved pension, less the TT$90,000 personal allowance (shared over the year's pay periods), at 25% up to TT$1 million a year and 30% above.

![A Trinidad and Tobago pay run](tt_pay_run)

### Barbados

- **National Insurance (NIS):** 11% from the employee and 12.75% from the employer, on pay up to the insurable earnings ceiling (BBD 5,360 a month or 1,238 a week in 2026; 5,450 and 1,258 in 2027).
- **Resilience and Regeneration Fund:** 0.25% each from the employee and the employer, on all pay.
- **PAYE:** pay less approved pension, less the BBD 25,000 basic allowance, at 11.5% on the first BBD 50,000 of taxable income and 27.5% above (from 2026; 12.5% and 28.5% before).

### Guyana

- **National Insurance (NIS):** 5.6% from the employee and 8.4% from the employer, on pay up to GYD 280,000 a month (64,615 a week).
- **PAYE:** the personal allowance (free pay) is GYD 140,000 a month or one-third of pay, whichever is more (from 2026). Chargeable income is pay less free pay, the employee's NIS and approved pension, taxed at 25% up to GYD 280,000 a month and 35% above.

### Exemptions, rates and settings

On an employee's **Exemptions and bank** tab, the choices match the country, for example *No Health Surcharge* in Trinidad and Tobago. In **Payroll > Payroll Settings and Rates…**, the payable accounts are the country's, and the **Rates** tab lists its rates with where each came from. When a rate changes, add the new one with the date it starts, as in Jamaica.

![Trinidad and Tobago payroll rates](tt_payroll_rates)

> **Important:** The rates are as published at the end of 2026. Ask your accountant to confirm them, and check each country's budget for changes.

## Tax filing

**Accounting > Tax Filing** lists the country's returns:

| Country | Return | Due |
|---|---|---|
| Trinidad and Tobago | VAT return (every two months) | 25th of the month after the period |
| | PAYE and Health Surcharge monthly return | 15th of the next month |
| | NIS monthly contributions | 15th of the next month |
| | TD4 summary (employer's annual return) | 28 February |
| Barbados | VAT return (every two months) | 21st of the month after the period |
| | PAYE monthly return | 15th of the next month |
| | NIS monthly contributions (with the Resilience and Regeneration Fund) | 15th of the next month |
| Guyana | VAT return (monthly) | 21st of the next month |
| | PAYE monthly return (Form 5) | 14th of the next month |
| | NIS monthly contributions | 15th of the next month |
| | Form 2 (employer's annual return) | 28 February |

A due date on a weekend moves to the next working day.

In Trinidad and Tobago and Barbados, VAT periods are two months long and end either in January, March, May and so on (**category A**) or in February, April, June and so on (**category B**). Your registration certificate says which. Choose it in the box at the top of the Tax Filing screen.

![Tax filing in Trinidad and Tobago](tt_tax_filing)

Open a return to see its figures, save them as a spreadsheet or a PDF worksheet, and mark the return as filed with its confirmation number, as described in [Email, bank feeds and tax filing](online.html).

![A VAT return](tt_vat_return)

![NIS figures for each employee](tt_nis_return)

Record what you pay with **Payroll > Pay Statutory Deductions…**.
