# Stage 14a: Planning (version 0.15.0)

Stage 14 (Release 2) is split into four iterations, as the build guide planned:
- **14a Planning**: this release.
- **14b Advanced accounting**: foreign currency, fixed assets, loans.
- **14c Accounting extras**: intercompany, mileage, accountant's copy.
- **14d Advanced inventory**: assemblies, units, warehouses, lots and serials, barcodes, FIFO.

Stage 16 (Linux version) is now marked done in the build guide. The Linux Mint version was built first, from stage 1, so its goals were met along the way.

## Job costing

- **Jobs** (Lists > Jobs) have an estimated income and cost. The list shows the estimate, and has **Profit and loss…** and **All jobs' profitability…** buttons.
- **Income**: invoices, sales orders and sales receipts with a job put their income, and the cost of stock sold, on the job in the ledger. A credit note against a job's invoice comes off the job.
- **Costs**: bill, cheque and purchase order lines have a **Job** column; each line can go to a job or none. Journal entry lines can carry a job too (through the API; the journal screen gets it in a later iteration).
- **Labour**: **Add hours…** in Payroll > Timesheets has a Job. Hours are costed at the person's pay rate (hourly rate, or salary ÷ 52 weeks of standard hours), with overtime at their overtime rate. Employer contributions aren't included.
- **Reports**:
  - **Job Profitability**: every job's income, costs, labour, profit and margin, beside its estimate.
  - **Job Profit and Loss**: every line behind one job, with how much of the estimated cost is used.
- Existing invoices and sales receipts with a job were tagged in the ledger by the upgrade, so their income shows on their jobs straight away.

## Budgets

- **Accounting > Budgets**: one budget per financial year, honouring the company's starting month. Each one has an amount for each income and expense account in each month.
- **Start from**: empty, **last year's actual figures**, or a copy of another budget, plus or minus a percentage.
- **The grid**:
  - Type any month.
  - **Spread a yearly amount…** splits a total evenly over 12 months.
  - **Same as first month** copies the first month across.
  - A **Last year** column shows last year's actual figure.
- **Budget vs Actual** report:
  - Columns: actual, budget, over/under, % of budget, the full year's budget, and a **year-end forecast** (actual so far plus the budget for the rest of the year).
  - A part month gets its share of that month's budget by days.

## Forecasts

- **Cash Flow Forecast** report, 13 weeks ahead, from what the books know:
  - Customers' open invoices and suppliers' unpaid bills by their due dates (overdue ones in week 1).
  - Recurring invoices on their next dates.
  - Payroll (each frequency's last pay run, repeating).
  - Statutory deductions (last month's, due on the 14th).
- It shows cash at the start and end of each week, and warns if cash is forecast to go below zero.
- The year-end profit forecast is in Budget vs Actual (above).

## Also

- The **Planning** report group is in the Report Centre and the Reports menu.
- New permission: **budgets.edit** (Administrator and Accountant).
- The user guide has a new chapter, **Planning: jobs, budgets and forecasts**, with 10 screenshots.

## Upgrading

Install over 0.14.0. A backup is taken first. Migration 0012:
- adds the job columns (on journal, bill, cheque, purchase order and timesheet lines);
- adds job estimates;
- adds the budget tables;
- tags existing invoice and sales receipt income with their jobs.

## Checks

- 195 automated tests pass on Python 3.13 and on Python 3.10 (Mint 21), using the wheels bundled in the package.
  - Job costing is tested with an invoice, a credit note, a bill with job and non-job lines, a cheque, a journal line, overtime hours, and voiding the bill.
  - Budgets are tested for a quarter and a part month, a financial year starting in April, and copying last year's actuals plus 10%.
  - The forecast is tested with overdue and future invoices, a bill, and a monthly recurring invoice.
- A real install of 0.14.0 with data was upgraded to 0.15.0, a job's profitability and a budget report were checked on the installed server, and the package was purged.
