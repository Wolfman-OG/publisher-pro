# Stage 7 notes: sales completion

Version 0.8.0 · Dec 26, 2026 · database version **0006** (new: `0006_sales_completion`).
Installing over 0.7.x backs up every company first, then upgrades each database.

## What's new (all on the Sales and Lists menus)

| Feature | Where | What it does |
| --- | --- | --- |
| Jobs | Lists > Jobs | A project for a customer (for example "Villa 3 roof"). Estimates, sales orders, invoices, receipts and recurring invoices can name a job; the list shows how much each job has been invoiced. |
| Sales orders | Sales > Sales Orders, or **Create sales order** on an estimate | Confirms an order without touching the accounts. Status goes open → partial → closed (or cancelled). |
| Part-invoicing (progress billing) | **Create invoice…** on an estimate or sales order | Invoice how much of each line you choose, or a percentage of the whole job (for example a 30% deposit). The rest stays open for later invoices. Voiding an invoice gives its quantities back. |
| Sales receipts | Sales > Sales Receipts | A sale paid on the spot: income and GCT go straight to cash or bank and never through receivables. Has its own printed copy and can be voided. |
| Credit notes | Sales > Credit Notes, or **Credit note…** on an invoice | Returns, discounts, corrections. Reverses the income and GCT. Taken off an invoice at once, or left as credit on the customer's account. |
| Customer credits and refunds | Sales > Customer Credits and Refunds…, or **Credits and refunds…** on the Customers list | Unused payments and credit notes can be used on any unpaid invoice of that customer, or paid back (cash, cheque, transfer). |
| Overpayments | Receive Payment | Receiving more than you apply is now allowed: the extra stays as a customer credit (the screen says so). Applying more than received is still refused. |
| Statements | Reports > Customer Statement…, or **Statement…** on the Customers list | Opening balance, every invoice, receipt, credit note, payment and refund in the period with a running balance, the closing balance and unpaid invoices by age (current, 1–30, 31–60, 61–90, over 90 days). Opens in the PDF viewer to print or save. |
| Price levels | Lists > Price Levels; choose one on a customer | A percentage up or down on every item (for example −10%), plus fixed special prices for chosen items. Picking an item for that customer fills in their price. |
| Recurring invoices | Sales > Recurring Invoices | Weekly, monthly, every 3 months or yearly, with an optional end date. The service posts each one on its date by itself (also catching up missed ones, oldest first, never twice); **Post due invoices now** does it immediately. The audit log shows these as "(automatic)". |

Every new document has a printed copy (sales order, sales receipt, credit note,
statement) and every action is in the audit log.

## Who can do what

| Action | Permission (roles) |
| --- | --- |
| Jobs, price levels | lists.edit (admin, accountant, sales) |
| Sales orders | estimates.edit (admin, accountant, sales) |
| Sales receipts, credit notes, recurring invoices, part-invoicing | invoices.post (admin, accountant, sales) |
| Using credits, refunds | payments.post (admin, accountant) |
| Viewing anything, statements | everyone, including viewer |

## How the books are kept

- Sales receipt: Dr cash/bank, Cr income per line, Cr GCT payable.
- Credit note: Dr income, Dr GCT payable, Cr accounts receivable.
- Refund: Dr accounts receivable, Cr cash/bank.
- Customer balances and statements are read from the receivables ledger, so a
  credit shows as a negative balance ("In credit" on the statement).
- A credit note or payment that has been used can't be voided until what it
  paid is undone, and an invoice with credits applied can't be voided while
  they are applied.

## Changes from the build guide

- The guide lists `deposits.py`. Deposits are covered by part-invoicing (a
  percentage invoice) and by payments received ahead of an invoice, which stay
  as a customer credit, so no separate deposits service was needed.

## Files

- `server/models/sales2.py`, `server/migrations/0006_sales_completion.py`
- `server/services/`: `jobs.py`, `sales_orders.py`, `progress_billing.py`,
  `sales_receipts.py`, `credits.py`, `statements.py`, `price_levels.py`,
  `recurring.py` (plus changes to `invoicing.py`, `payments.py`, `estimates.py`,
  `documents.py`, `scheduler.py`)
- `server/routes/sales2.py`
- `server/forms/statement_pdf.py`, `server/forms/sales_docs_pdf.py`
- `client/ui/sales2.py` (plus changes to the customer, estimate, invoice and
  payment screens, the lines grid and the menus)
- Tests: `tests/test_sales_completion.py`, `tests/test_ui_sales.py`
