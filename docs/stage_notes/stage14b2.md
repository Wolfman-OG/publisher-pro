# Stage 14b-2: foreign currency (version 0.17.0)

## What's new

**Currencies and rates** (Lists > Currencies and Exchange Rates…)
- Eleven currencies ready to turn on: US, Canadian, Trinidad, Barbados, Cayman, East Caribbean and Bahamian dollars, plus the pound, euro and yuan. Only the home currency (JMD) is on to start with.
- Dated exchange rates (JMD per 1 unit). Each document uses the latest rate on or before its date, and the rate can be changed on any document.

**Foreign customers, suppliers and bank accounts**
- A Currency field on customers, suppliers and bank/cash accounts. It's locked once they have transactions.
- The Customers and Suppliers lists show balances in their own currency and in JMD.

**Documents in another currency**
- Invoices, customer payments, bills, bill payments and expenses are entered in the customer's, supplier's or bank account's currency, with an exchange-rate line that shows the JMD equivalent.
- Everything is posted to the ledger in JMD at the document's rate. Receivable, payable and foreign bank lines also keep the foreign amount.
- **Realised gains and losses**: when a payment clears an invoice or bill at a different rate, the difference goes to the new account 4960 *Foreign Exchange Gain or Loss*. The final payment clears exactly what's left, so no stray cents remain in receivables or payables.
- Unused foreign payments can be applied to later invoices, and the rate difference is settled at that point.
- **Transfers between currencies** record the amount sent and the amount that arrived.
- Printed invoices show the currency. Customer statements are in the customer's own currency.

**Month-end revaluation** (Accounting > Revalue Foreign Currency…)
- Shows each foreign balance (bank accounts, customers, suppliers): its value in the books, its value at the month-end rate, and the gain or loss.
- Posts the unrealised gain or loss to the new account 4970 and reverses it the next day. The rates used are saved, and a revaluation can be undone.

**Reports**: Foreign Currency Balances, and Exchange Gains and Losses. Customer Balances by Age and Unpaid Bills show foreign documents in JMD.

**User guide**: a new chapter, *Foreign currency*, with 10 screenshots.

## Not yet in foreign currency
Credit notes, sales receipts, refunds, other deposits, reconciling a foreign bank account, and manual journal entries to a foreign bank account. The app explains this if someone tries.

## Technical
- Migration 0014:
  - New tables `currencies`, `exchange_rates` and `revaluations`.
  - A `currency` column on customers, vendors and accounts.
  - `currency` and `exchange_rate` columns on invoices, payments, bills, bill payments and expenses.
  - `home_total` and `home_paid` on invoices and bills (filled in from existing data).
  - `home_amount` on payment allocations.
  - `to_amount` on bank transfers.
  - `currency` and `foreign_amount` on journal lines.
  - Adds accounts 4960 and 4970.
- API:
  - `/api/currencies` (GET, PUT `{code}`), `/api/currencies/{code}/rates`, `/api/exchange-rate`, `/api/exchange-rates` (POST, DELETE).
  - `/api/foreign-balances`, `/api/revaluations` (GET, POST, `/preview`, `/{id}/undo`).
  - Document endpoints accept an optional `exchange_rate`; transfers accept `to_amount`.
- Tests:
  - `tests/test_currency.py` (8 tests): gains on payments, exact clearing over part payments, US$ bank account, bills, expenses, transfers, revaluation and reversal, prepayments, statements, guards and reports.
  - `tests/test_ui_currency.py` (screens).
