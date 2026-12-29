# Sales

## The flow of a sale

Estimate (quote) → Sales order (optional) → Invoice → Payment. You can start at any step. For a cash sale, use a **sales receipt** instead of an invoice.

## Estimates

Open **Sales > New Estimate…**, pick the customer, then add lines.

![An estimate](estimate_form)

- **View / Print** shows the estimate as a PDF to send.
- **Mark as** records whether it was accepted or declined.
- **Create sales order** or **Create invoice…** turns it into the next step, so you don't type it again.

### Importing a supplier's quote PDF

**Sales > Import Quote PDF…** (Ctrl+I) reads a quote PDF and turns it into an estimate.

1. Choose the PDF.
2. Check what was read. Lines matched to your items are filled in. For a new product, select the line and click **Create item from selected line…**.
3. Compare the subtotal with the PDF's subtotal, then save. Nothing is posted to your accounts.

### Invoicing part of a job

When you invoice an estimate or sales order, you can bill all of it or only part (for example a 50% deposit, or only the items delivered).

![Invoicing part of an estimate](part_invoice)

## Sales orders

**Sales > Sales Orders** records what a customer has ordered before you invoice it.

![A sales order](sales_order)

## Invoices

1. Click **Sales > New Invoice…** (Ctrl+N).
2. Pick the **Customer**. Their terms set the due date.
3. Add lines: choose an item, type the quantity. GCT is worked out for you.
4. Click **Save and post**.

![A new invoice](invoice_form)

Open any invoice from **Sales > Invoices** to see it as a PDF, print it, email it or record a payment.

![A printed invoice with the company logo](invoice_pdf)

### Recurring invoices

For rent, maintenance contracts or monthly fees, open an invoice and make it recurring. **Sales > Recurring Invoices** shows them all and creates each one when it's due.

![Recurring invoices](recurring_invoices)

## Receiving payments

1. Click **Sales > Receive Payment…** (Ctrl+R).
2. Pick the customer, the amount, the method (cash, cheque, transfer or card) and which account it goes into.
3. The open invoices are ticked oldest first. Change the amounts if the customer is paying particular invoices.
4. Click **Save payment**.

![Receiving a payment](receive_payment)

If the customer pays more than they owe, the extra is kept as a **credit** you can apply later or refund.

## Sales receipts

For a sale paid on the spot, use **Sales > New Sales Receipt…**. It's an invoice and payment in one.

## Credit notes, credits and refunds

- **Sales > Credit Notes** records returns and price reductions. Tick **Items were returned: put them back in stock** for returned goods.
- **Sales > Customer Credits and Refunds…** shows a customer's unused credits. Click **Use on an invoice…** or **Refund…**.

![A customer's credits](customer_credits)

## Statements

**Reports > Customer Statement…** (or **Statement…** on the customer list) shows every invoice, payment and credit for a period, with the amounts by age.

![Choosing a statement](statement_dialog)

![A customer statement](statement_pdf)

**Sales > Open Invoices** lists everything still owed to you.
