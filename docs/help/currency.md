# Foreign currency

Bill customers and pay suppliers in other currencies, and keep bank accounts in US dollars or any other currency. Everything still adds up in your home currency (Jamaican dollars), so your Profit and Loss, Balance Sheet and GCT reports work as usual.

## Turning on a currency and saving rates

1. Choose **Lists > Currencies and Exchange Rates…**.
2. Tick each currency you use, for example **USD**.
3. Select the currency, choose a date, type the rate and click **Save rate**. The rate is **how many Jamaican dollars one unit is worth**. For US$1 = J$157.45, type 157.45.

Save a rate whenever it changes, or at least once a month. Each document uses the latest rate on or before its date, and you can change the rate on any document before you save it.

![Currencies and exchange rates](currencies)

## Customers, suppliers and bank accounts in another currency

- **Customer or supplier**: open them (or click **New customer** / **New supplier**) and choose their **Currency**. Their invoices, bills and payments are then in that currency.
- **Bank account**: in **Lists > Chart of Accounts**, add a bank account (for example *1015 NCB US$ Account*) and choose its **Currency**. Only bank and cash accounts can be in a foreign currency.

Once a customer, supplier or account has transactions, its currency can't be changed. Add a new one instead.

The Customers and Suppliers lists show each balance in the customer's or supplier's own currency and in Jamaican dollars.

![A customer billed in US dollars](customer_currency)

![The customer list with currencies](customers_currency)

## Invoicing in another currency

Create the invoice as usual. When you choose a foreign customer, an extra line appears under the notes: **Amounts in USD at [rate] JMD per 1 USD**, and the total in Jamaican dollars.

- Type the prices in the customer's currency.
- The rate is filled in from your saved rates for the invoice date. Change it if the rate you agreed was different.
- The printed invoice shows the currency, and the customer's statement is in their currency.

![An invoice in US dollars](invoice_foreign)

## Receiving a foreign payment

Use **Sales > Receive Payment** as usual. Choose the customer and the app picks your bank account in their currency, if you have one. You can also deposit into your Jamaican-dollar account, which records the payment as converted.

The rate is the one for the payment date. If the bank converted at a different rate, type the rate the bank used.

**Exchange gains and losses**: the invoice was booked at its own rate. If the rate is different when the customer pays, the difference is a **realised exchange gain or loss**. The app posts it to *4960 Foreign Exchange Gain or Loss* for you.

Example: you invoice US$1,000 at 155 (J$155,000), and the customer pays when the rate is 157. You receive J$157,000, so J$2,000 is an exchange gain.

![Receiving a payment in US dollars](payment_foreign)

## Bills, paying bills and expenses

Bills from a foreign supplier are entered in their currency, the same way invoices are. You can pay them from a bank account in that currency or from a Jamaican-dollar account. Any difference from the bill's rate is an exchange gain or loss.

An expense or cheque paid from a foreign bank account is in that account's currency.

![A bill in US dollars](bill_foreign)

## Moving money between currencies

Use **Banking > Transfer Between Accounts…**. When the two accounts are in different currencies, enter the **amount sent** and the **amount that arrived**, as shown on your bank statement. Leave the amount that arrived at 0 to have it worked out at the day's rate. Any difference from the day's rate is an exchange gain or loss.

![A transfer from the US$ account](transfer_foreign)

## Month-end revaluation

What's owed to you, what you owe and money in foreign bank accounts change value in Jamaican dollars as rates move. At month end, show them at the month-end rate:

1. Choose **Accounting > Revalue Foreign Currency…**.
2. Choose the date (usually the last day of the month) and check or type each currency's rate.
3. Check the list: each balance, its value in the books, its value at the new rate and the gain or loss.
4. Click **Post revaluation**.

The **unrealised gain or loss** goes to *4970 Unrealised Foreign Exchange Gain or Loss*. It's dated that day and reversed automatically the next day, so later payments are still measured against each invoice's or bill's own rate. **Undo a revaluation…** removes one posted by mistake.

![Revaluing foreign balances at month end](revaluation)

## Reports

- **Reports > Foreign Currency Balances**: every foreign balance on a date, its value in the books and at the latest rate.
- **Reports > Exchange Gains and Losses**: the realised and unrealised gains and losses in a period, each linked to its entry.
- **Customer Balances by Age** and **Unpaid Bills** show foreign documents in Jamaican dollars at their own rate.

![Foreign currency balances](report_foreign_balances)

![Exchange gains and losses](report_exchange_gains)

## Not yet available in a foreign currency

Credit notes, sales receipts, refunds, other deposits, bank reconciliation of a foreign account, and journal entries to a foreign bank account aren't available in a foreign currency yet. The app tells you if you try. Use an invoice, payment, bill, expense or transfer instead.
