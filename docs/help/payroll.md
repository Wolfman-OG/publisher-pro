# Payroll

Publisher Pro works out Jamaican payroll: NIS, NHT, Education Tax, income tax (PAYE) and the HEART/NSTA levy. It makes payslips, posts wages to your accounts and gives you the figures for your monthly S01 and yearly P24.

> Tip: **Have your accountant check the rates and every pay run before you pay staff or file with TAJ.** The app uses the rates set in **Payroll > Payroll Settings and Rates…**, which an accountant should confirm. Every pay run must be approved by name before it is posted.

Only the **Administrator** and **Accountant** roles can see payroll.

## How it's worked out

For each employee, each pay day:

1. **NIS**: 3% from the employee and 3% from the company, on gross pay up to the yearly NIS ceiling (shared across the year's pay days).
2. **Statutory income** = gross pay − employee NIS − approved pension.
3. **Education Tax**: 2.25% from the employee and 3.5% from the company, on statutory income.
4. **NHT**: 2% from the employee and 3% from the company, on gross pay.
5. **Income tax (PAYE)** on statutory income: nothing up to the tax-free threshold for the pay period, 25% above that, and 30% on the part above $6 million a year (worked out per pay period).
6. **HEART/NSTA**: 3% from the company, on gross pay.

Rates follow the **pay date**, so a pay run dated in April 2026 uses the threshold from 1 April 2026.

## Setting up payroll

Open **Payroll > Payroll Settings and Rates…**.

- **General and accounts**: the company's NIS and NHT numbers, whether the company pays HEART/NSTA, and which accounts wages and deductions post to. The defaults suit most businesses.
- **Rates**: every rate and threshold with the date it starts and where it came from. When the law changes, click **Add a rate…** with the new start date. Earlier pay runs keep the old rate.

![Payroll rates, each with its start date and source](payroll_rates)

## Employees

**Payroll > Employees** lists your staff.

![The employee list](employees_list)

Click **New…** and fill in each tab:

- **Details**: name, job title, **TRN**, **NIS number**, start date. Untick **Active (included in pay runs)** when someone leaves.
- **Pay**: **Salary (a yearly amount)** or **Hourly** with the hourly rate, how often they're paid, their standard hours and the **Overtime** rate (1.5 times by default).
- **Allowances and deductions**: things paid or taken every pay day, such as a travel allowance, an approved pension percentage, a loan repayment or union dues.
- **Exemptions and bank**: anything they're exempt from (for example **No NIS** for someone aged 70 or over, or **No NHT** for someone 65 or over) and their bank details for the payslip.

![An employee record](employee_form)

A pay run warns you if anyone's pay is below the national minimum wage.

## Timesheets

For hourly staff, enter hours in **Payroll > Timesheets**: click **Add hours…**, pick the employee and date, and type normal and overtime hours. A pay run picks up all hours in its period.

![Timesheets](timesheets)

## Doing a pay run

1. **Payroll > New Pay Run…**. Choose how often (for example monthly), the **Period from** and to dates, and the **Pay date**.

   ![Starting a pay run](new_pay_run)

2. The pay run opens as a **DRAFT**. Every active employee paid that way is included, with hours from timesheets and their regular allowances and deductions.

   ![A draft pay run](pay_run)

3. To change someone's pay this time only (a bonus, overtime, an advance to take back), select them and click **Payslip…**. Add one-off items. The deductions are worked out again when you save.

   ![Changing one payslip](payslip_edit)

4. Use **Add employee…** or **Remove** to change who's in this run. **Recalculate** works everything out again (for example after you change a rate). **Payslips** shows them all as a PDF to check.
5. When your accountant has checked it, click **Approve and post…**. Type who checked it, tick **An accountant has checked these payslips and the deductions**, and click **Approve and post**. The wages and deductions are posted to your accounts and the payslips are locked.
6. When you pay staff, click **Pay employees…**. Choose the bank account and date. This clears net wages payable.

To redo a posted run, click **Void…** and give a reason, then make a new run. A draft can simply be deleted.

![A payslip](payslip_pdf)

Each payslip covers one pay period only. It shows the hours for that period, the earnings, the deductions and the net pay. For hourly staff these are the hours they're paid for. For salaried staff they're the hours on their timesheets, or, if none were entered, the **standard hours** for the period (their pay is the same either way). For a whole year's figures, use the employee year totals report.

**Payroll > Pay Runs** lists every run and its status.

![The pay run list](pay_runs_list)

## Paying statutory deductions (S01)

Each month, the deductions taken from staff plus the company's share must be paid to TAJ by the **14th of the following month**.

1. Run **Reports > Statutory Deductions (S01)** for the month and use the figures to fill in your S01 return with TAJ.

   ![S01 figures for the month](report_s01)

2. After you pay, open **Payroll > Pay Statutory Deductions (S01)…**, choose the month, the account it was paid from, the date and the TAJ receipt number, and click **Record payment**.

![Recording the S01 payment](statutory_payment)

## Year end (P24 and P25)

**Reports > Employee Year Totals (P24)** gives each employee's gross pay and deductions for the year, for their P24 and your P25 annual return.

> Tip: The S01 and P24 reports give you the figures. You still file the returns with TAJ yourself, or your accountant does.

## The pay calculator

**Payroll > Pay Calculator…** shows the deductions and take-home pay for any gross amount, pay frequency and date. It's useful for job offers and checking a payslip.

![The pay calculator](pay_calculator)
