# Email, bank feeds and tax filing

Three ways the app saves you time with the world outside it: sending documents by email, bringing in bank statements as they're downloaded, and getting your GCT and payroll returns ready to file with TAJ.

## Setting up email

The app sends messages through your business's own email account, so they come from your address and replies come back to you. Anyone who can change company settings does this once, at **Company > Email Settings…**.

1. Choose your **Provider**. Gmail, Outlook / Microsoft 365 and Yahoo fill in the server details for you. For any other provider (Flow, Digicel, your web host), type in the **outgoing (SMTP) server**, **port** and **encryption** your provider gives you.
2. Enter the **username** (usually your full email address) and **password**. For Gmail and Microsoft 365, make an **app password** in your account's security settings and use that, not your normal password. Tick **Show** to check what you typed.
3. Enter the **name** and **address** messages are sent as. If replies should go to a different address, enter it in **Replies go to**.
4. Tick **Send me a copy of every message** if you want a copy in your own inbox.
5. Write a **signature**. It goes at the bottom of every message.
6. Enter your own address next to **Test** and click **Save and send a test**. If the test message arrives, you're done.

![Email settings](email_settings)

The password is kept encrypted on the server and is never shown again. To change it, type a new one. Leave the box empty to keep the saved one.

### Message templates

On the **Message templates** tab, choose a kind of message (invoice, estimate, statement, receipt, credit note, purchase order, payslip or overdue reminder) and change its subject and wording. Words in braces are filled in for each message:

| Placeholder | Becomes |
|---|---|
| `{company}` | your company's name |
| `{name}` | the customer's contact (or the customer, supplier or employee name) |
| `{number}` | the document number |
| `{total}` | the amount, with its currency (the balance due, for an open invoice) |
| `{due_date}` | the invoice's due date |
| `{period}` | the statement or pay period |
| `{invoices}` | the list of overdue invoices (reminders only) |
| `{signature}` | your signature |

![Message templates](email_templates)

## Emailing a document

Open an invoice, estimate, sales receipt, credit note or purchase order and click **Email…**. For a statement, use **Reports > Customer Statement…**, choose the customer and dates, and click **Email…**.

The message is filled in from the template, with the customer's email address in **To**. Check it, change anything you like, and click **Send**. The PDF is attached. Click **View attachment** to see it first, or untick the attachment to send the message without it.

- Send to more than one person by separating the addresses with `;` or `,`.
- Put anyone who should get a copy in **Cc**.
- If the window says when the document was last emailed, it has been sent before.

![Emailing an invoice](email_invoice)

> **Tip:** Keep each customer's and supplier's email address up to date in their record, so the **To** box fills itself in.

## Overdue reminders

**Sales > Send Overdue Reminders…** lists every customer with an invoice past its due date, how much is overdue, how old the oldest invoice is, and when they last got a reminder. Tick the customers to remind and click **Send reminders**. Each one gets an email listing their overdue invoices, with their statement attached. Customers with no email address are left unticked and skipped.

![Sending overdue reminders](overdue_reminders)

## Emailing payslips

Once a pay run is approved and posted, open it from **Payroll > Pay Runs** and click **Email payslips…**. Each employee who has an email address gets their own payslip as a PDF. The app tells you who doesn't have an address, so you can print those payslips instead.

## The email log

**Company > Email Log** lists every message the app has sent or tried to send: when, what, to whom, and whether it went. If a message failed, the reason is shown (for example, the email server refused the password).

![The email log](email_log)

## Bank feeds

Jamaican banks don't connect directly to accounting apps, but all of them let you download your statement from online banking. A **bank feed** watches the folder where you save those downloads and brings in each new file by itself.

1. Go to **Banking > Bank Feeds** and click **New bank feed**.
2. Choose the **bank account**, give the feed a name, and choose the **folder** where you save that account's statements (your Downloads folder, or a folder just for that bank).
3. Leave **Files** as it is (CSV, OFX and QFX files) unless your bank uses another kind of file.
4. Click **Save**.

![Setting up a bank feed](bank_feed)

Now, whenever you download a statement from online banking into that folder, the app brings it in within a few minutes while it's open. It works just like **Banking > Import Bank Statement…**: transactions that match what's already in your books are matched for you. The same file is never brought in twice, and if you download a longer statement that overlaps an earlier one, only the new lines are added. When new lines come in, a note appears at the bottom of the window. Finish with **Banking > Match Bank Statement…**.

![Bank feeds](bank_feeds)

- **Check now** checks the folders at once.
- **Files brought in…** shows each file, how many lines it added and matched, and any file that couldn't be read.
- A feed belongs to the computer whose folder it watches, shown in the **Computer** column. Other computers on the network see it but don't check it.
- **Remove** stops watching the folder. Statement lines already brought in are kept.

## Tax filing (GCT, S01 and S02)

TAJ's returns are filed online in RAIS eServices. **Accounting > Tax Filing (GCT, S01, S02)** shows which returns are due, gets the figures ready for each one, and keeps a record of when you filed them.

| Return | How often | Due |
|---|---|---|
| GCT return (Form 4A) | monthly | last working day of the following month |
| S01 monthly payroll return | monthly | 14th of the following month (next working day if that's a weekend) |
| S02 annual payroll return | yearly | 31 March of the following year |

The list shows each return's period, due date and status: **Overdue**, **Due soon** (within a week), **To file**, **Not yet due** or **Filed**. Returns only appear from the month you started using the app (and, for payroll returns, from your first pay run). Tick **Hide filed returns** to see only what's still to do.

![Tax filing](tax_filing)

Double-click a return (or select it and click **Open figures…**) to see its figures, laid out in the order the form asks for them:

- **GCT:** total supplies, zero-rated and exempt supplies, taxable supplies by rate, output tax, purchases and input tax claimed, and the GCT payable or refund due. The figures come from the same invoices, receipts, bills and expenses as **Reports > GCT Summary**.
- **S01:** PAYE, NIS, NHT, Education Tax and HEART/NSTA, both employees' and employer's shares, with the total to remit. The **Employees** tab has each employee's TRN, NIS number, gross pay and deductions for the month.
- **S02:** the year's totals and each employee's figures for the year.

![GCT figures](tax_filing_gct)

![S01 employee detail](tax_filing_s01)

Then:

1. Click **Save spreadsheet…** for an Excel file of the figures (with an Employees sheet for payroll returns), or **View PDF worksheet** to print or save them.
2. Sign in to RAIS eServices and enter the figures on the return.
3. Back in the app, click **Mark as filed…** and enter the date and the confirmation number RAIS gives you. The return shows as **Filed**. If you marked one by mistake, open it and click **Clear filed mark**.

> **Important:** Always check the figures against the current form before you submit. TAJ changes its forms from time to time, and your accountant may need to adjust for things the app doesn't know about.

Marking a return as filed doesn't pay it. Pay payroll deductions with **Payroll > Pay Statutory Deductions (S01)…**, and pay GCT with **Purchases > Write Cheque…** (or a bank transfer) to the GCT Payable account.
