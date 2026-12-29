# Fixed assets and loans

## Fixed assets

The fixed asset register keeps track of the things your business owns and uses for years, such as vehicles, equipment, computers and buildings. It works out their depreciation each month.

### Adding an asset

Buy the asset as usual: enter the bill or cheque to the asset account (for example *1510 Motor Vehicles*). Then add it to the register:

1. Open **Accounting > Fixed Assets** and click **New asset**.
2. Enter its name, category, serial number, the date you bought it and what it cost.
3. Choose how it **depreciates**:
   - **Straight line**: the same amount each month over its **useful life**. A van over 60 months with a salvage value of 600,000 depreciates (cost − salvage) ÷ 60 a month.
   - **Reducing balance**: a yearly **rate** on what's left, a twelfth each month. It depreciates more in the early years.
4. **Salvage value** is what you expect it to be worth at the end. It never depreciates below that.
5. For an asset you bought **before using Publisher Pro**, set **Depreciate from** to when you started here, and enter the **Depreciation already taken**. That depreciation is already in your books, so nothing extra is posted.
6. Click **Save**. The **Depreciation schedule** tab shows every month ahead.

![A new fixed asset](asset_new)

![The asset's depreciation schedule](asset_schedule)

### Posting depreciation

Usually once a month, choose **Accounting > Run Depreciation…** (or **Run depreciation…** in the asset list):

1. Choose the month to post up to, usually the month just ended.
2. Check the list: every asset and month not yet depreciated.
3. Click **Post depreciation**. Each month is posted as one journal entry on its last day, debiting depreciation expense and crediting accumulated depreciation.

If you post the wrong month, **Undo the last run…** voids the most recent month so you can post it again. Once an asset has had depreciation posted, its cost and method can't change, though its name and notes can.

![Running depreciation](depreciation_run)

![The fixed asset list](fixed_assets_list)

### Selling or scrapping an asset

Select the asset and click **Sell or scrap…**. Post depreciation up to the month before first. Enter the date, what it sold for (nothing, if scrapped) and the account the money went into.

The asset and its depreciation come out of the books. The difference between the price and its book value goes to *Gain or Loss on Disposal of Assets*.

![Selling an asset](asset_dispose)

**Reports > Fixed Asset Register** shows every asset's cost, depreciation and book value on any date. **Depreciation** (in the Report Centre) shows what was posted for each asset in a period.

![The fixed asset register](report_fixed_asset_register)

> Tip: This is book depreciation for your accounts. Capital allowances for income tax follow their own rates, so your accountant works those out separately.

## Loans

Keep track of what your business has borrowed, such as a bank loan, a vehicle loan or hire purchase, and how each payment splits between interest and the loan.

### Adding a loan

1. Open **Accounting > Loans** and click **New loan**.
2. Enter the name, the lender, the **amount borrowed**, the yearly **interest rate**, when it started, when the first payment is due, and the **term** in months.
3. Leave **Monthly payment** as *Worked out for you* to have the app calculate the payment that pays it off over the term, or type the payment from your loan agreement.
4. **Money received into**: choose the bank account the loan was paid into, and the app records it (bank up, loan owed up). For a loan you already had **before using Publisher Pro**, choose *Already in the books* and enter **Still owed** today.
5. Click **Save**. The **Schedule** tab shows every payment, with its interest and principal, until it's paid off.

![A new loan](loan_new)

### Recording a payment

Open the loan and click **Record a payment…**. The date, amount and interest are filled in from the schedule. Interest is charged monthly on what's still owed. If your lender's statement shows a different interest amount, change it.

The payment comes out of the bank: the principal reduces the loan, and the interest goes to *Interest Expense*. An extra payment reduces what's owed and shortens the schedule. A payment entered by mistake can be voided.

![Recording a loan payment](loan_payment)

![The loan's schedule](loan_schedule)

![The list of loans](loans_list)

**Reports > Loans** shows what's owed on each loan, the next payment and the interest paid. Double-click a loan for its full schedule. Loan payments also appear in the **Cash Flow Forecast**.

![The loans report](report_loans)
