# Planning: jobs, budgets and forecasts

## Job costing

A **job** is a piece of work for a customer, such as a renovation, a contract or an event. Publisher Pro shows what each job has earned and cost, so you can see whether it's making money.

### Setting up a job

Open **Lists > Jobs** and click **New job**. Choose the customer and give the job a name. If you priced the work, enter the **Estimated income** and **Estimated cost**, so you can compare as it goes.

![A job with its estimate](job_estimate)

### Charging income and costs to a job

- **Invoices, sales orders and sales receipts**: choose the **Job** on the form. The income, and the cost of any stock sold, go to the job.
- **Bills, cheques and purchase orders**: each line has a **Job** column. Choose the job for lines that belong to it and leave the rest as *(no job)*.
- **Credit notes** against a job's invoice come off the job's income.
- **Hours**: in **Payroll > Timesheets**, choose the job when you **Add hours…**. Labour is costed at each person's pay rate.

![A bill with one line charged to a job](job_on_bill)

![Timesheets with a job](timesheets_with_jobs)

### How the jobs are doing

**Reports > Job Profitability** lists every job with its income, costs, labour, profit and margin, beside its estimate. Double-click a job, or select it in **Lists > Jobs** and click **Profit and loss…**, to see everything behind it.

![Job profitability](report_job_profitability)

![One job's profit and loss](report_job_detail)

> Tip: Labour is worked out from timesheet hours at each person's pay rate. Employer contributions (NIS, NHT, Education Tax, HEART) aren't added, so true labour cost is a little higher.

## Budgets

A budget sets what you expect to earn and spend on each income and expense account, month by month, for a financial year.

### Making a budget

1. Open **Accounting > Budgets** and click **New budget**.
2. Choose the financial year and what to start from:
   - **Empty**, to type the amounts.
   - **Last year's actual figures**, the usual choice once you have a year of books.
   - **A copy of another budget**.

   Enter a percentage under **Add or take off** to raise or lower everything, for example 10% for growth.

   ![Making a new budget](budget_new)

3. The budget grid opens. Type an amount in any month. Income and expenses are both entered as positive amounts.
   - **Spread a yearly amount…**: select an account's row, type the year's total, and it's split evenly across the 12 months.
   - **Same as first month**: copies the first month across the year.
   - **Last year**: the column on the right shows last year's actual figure for comparison.
4. Click **Save**.

![The budget grid](budget_grid)

![The list of budgets](budgets_list)

### Budget against actual

**Reports > Budget vs Actual** (or **Budget vs actual…** in the budget list) compares your actual income and expenses for any period with the budget:

- **Over / under budget** is the difference. For income, a negative difference means you earned less than planned. For expenses, a positive difference means you spent more.
- **% of budget** shows how much of the budget has been used.
- **Budget for the year** is the whole year's budget.
- **Year-end forecast** is what the year should end at: actual so far plus the budget for the rest of the year.

When a period covers part of a month, it gets that month's budget in proportion to the days.

![Budget vs actual](report_budget_vs_actual)

## The cash-flow forecast

**Reports > Cash Flow Forecast** shows the money expected in and out of your bank and cash accounts, week by week, for the next 13 weeks:

- **Money in**: customers' open invoices by their due dates, and recurring invoices on their next dates.
- **Money out**: unpaid bills by their due dates, payroll (each pay frequency's last pay run, repeating), statutory deductions (last month's, due on the 14th), and loan payments from each loan's schedule.
- Overdue invoices and bills are counted in the first week.
- The last rows show cash at the start and end of each week. If cash is forecast to go below zero, the note says so, so you can chase payments or plan ahead.

![The cash-flow forecast](report_cash_flow_forecast)

> Tip: The forecast only knows what's in the books. GCT payments and one-off spending aren't included, so keep some room.
