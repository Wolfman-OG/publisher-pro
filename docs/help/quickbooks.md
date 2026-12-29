# Moving from QuickBooks

If you use **QuickBooks Desktop** (made for 2024), Publisher Pro can bring your company across: your accounts, customers and jobs, suppliers, items, every balance, each open invoice and unpaid bill, your stock, and your QuickBooks history for reference.

You don't need QuickBooks on this computer. You export some files from QuickBooks on the computer where it's installed, then bring them here. **On Windows, with QuickBooks on the same computer**, Publisher Pro can read everything straight from QuickBooks instead, with no exporting (see [Reading straight from QuickBooks](#reading-straight-from-quickbooks)).

> Tip: Do this in a **new, empty company** (**File > New Company**). Pick a date to switch over, usually the end of a month or of your financial year. Everything comes across as it stood in QuickBooks at the end of that day.

## Step 1: Export the files from QuickBooks

Sign in to QuickBooks as the administrator. Save all of these in one folder (a USB drive is fine), using the **same date** for every report.

1. **Lists**: choose **File > Utilities > Export > Lists to IIF Files**. Tick **Chart of Accounts**, **Customer:Job List**, **Vendor List**, **Item List** and **Terms List**, click **OK** and save the file.
2. **Trial Balance**: choose **Reports > Accountant & Taxes > Trial Balance**. Set **Dates** to Custom, with From and To both your switch-over date. Click **Excel > Create New Worksheet** (or **Export**) and save it as an Excel workbook (.xlsx) or a CSV file.
3. **Open Invoices**: choose **Reports > Customers & Receivables > Open Invoices** for your date, and export it the same way.
4. **Unpaid Bills Detail**: choose **Reports > Vendors & Payables > Unpaid Bills Detail** for your date.
5. **Inventory Valuation Summary** (if you track stock): choose **Reports > Inventory > Inventory Valuation Summary** for your date.
6. **Journal** (to keep your history): choose **Reports > Accountant & Taxes > Journal** with Dates set to **All**.

> Tip: It helps to reconcile your bank accounts in QuickBooks up to your date before exporting.

## Step 2: Start the import

In Publisher Pro, choose **File > Import from QuickBooks Desktop…**. The first page repeats the list of files to export.

![The import wizard](qb_wizard_intro)

## Step 3: Add the files

Click **Add files…** and choose the files you exported. You can add them all at once, or a few at a time. The app works out what each file is.

Underneath, it checks the files before anything is brought in:

- **✖ Must be fixed**: something is missing or doesn't agree, for example a report for a different date. Fix it and add the file again. A newer copy of a report replaces the old one.
- **▲ Check this**: worth looking at, but the import can go ahead.
- **● Note**: for information.

![Files still missing](qb_wizard_files_missing)

Check the **Opening balances at** date (it's taken from the Trial Balance), and that **Dates in the files** matches how your computer writes dates. In Jamaica that's usually day/month/year.

When every file is in and nothing is marked ✖, click **Next**.

![All the files added and checked](qb_wizard_files)

## Reading straight from QuickBooks

On a Windows computer that has QuickBooks Desktop (Pro, Premier or Enterprise) installed, you can skip Step 1.

1. Open QuickBooks with your company file and sign in as the administrator. Close any windows open inside QuickBooks.
2. In Publisher Pro, choose **File > Import from QuickBooks Desktop…**, click **Next**, then click **Read from QuickBooks…**.
3. Check the **Opening balances at** date. Leave **Keep all the history** ticked to keep every past transaction, or untick it and choose the date the history should start from.
4. Click **Read from QuickBooks**.

![Reading straight from QuickBooks](qb_live_dialog)

The first time, QuickBooks asks whether to let Publisher Pro read the company file. Choose **Yes, whenever this QuickBooks company file is open** and click **Continue**. Publisher Pro only reads; nothing in QuickBooks changes.

Publisher Pro reads the lists and the same five reports, then checks them exactly as it checks exported files. Carry on from Step 4.

![The lists and reports read from QuickBooks](qb_live_files)

If something goes wrong, the message says what to do: for example, QuickBooks isn't open, a window is open inside it, or QuickBooks was told not to let Publisher Pro in. To change that answer later, in QuickBooks go to **Edit > Preferences > Integrated Applications > Company Preferences**.

> Tip: A big company file with many years of history can take several minutes to read. Keep QuickBooks open until it finishes.

## Step 4: Choose the accounts

Each QuickBooks account goes into an account here:

- Accounts that do the same job in both programs are matched to this app's own: Accounts Receivable, Accounts Payable, Inventory Asset, Sales Tax Payable (GCT payable), GCT input tax, Retained Earnings and Cost of Goods Sold.
- Every other account becomes a **New account** with QuickBooks' name and number. A number that's already used here gets the next free one.

To use an account that already exists here, pick it in **Account here**. For a new account you can change the **New code**, **New name** and **Type**.

![Choosing accounts](qb_wizard_accounts)

## Step 5: GCT codes and options

QuickBooks marks items and customers with a sales tax code, usually **Tax** or **Non**. Choose the GCT code each one becomes. **Tax** normally becomes the standard rate and **Non** becomes Exempt (or Zero-rated, if that's what you used it for).

![GCT codes and options](qb_wizard_gct)

Options:

- **Keep the QuickBooks history** as a read-only archive (needs the Journal).
- **Bring in inactive customers, suppliers and items**. They stay inactive.
- **Make unused starting accounts inactive** when you finish. This tidies away the accounts this app started with that you didn't use. You can make any of them active again later.

## Step 6: Import

Click **Start the import**. Each part shows its progress.

You can click **Stop**, close the window or even turn off the computer. Open **File > Import from QuickBooks Desktop…** again and click **Carry on**: it picks up where it stopped, without bringing anything in twice. If something goes wrong, the message says what. The part that failed is undone, so you can fix the problem and carry on.

![An import that was stopped part way](qb_wizard_import_stopped)

### What comes across, and how

- **Lists**: customers with their contacts, addresses, terms and TRN; QuickBooks jobs as jobs; suppliers (with the name to print on cheques); items with prices, costs, accounts and GCT codes. Sub-accounts are named *Parent - Child*.
- **Opening balances**: one journal entry on your date with every balance from the Trial Balance.
- **Open invoices** come across one by one, so customers can pay them here as normal. Unused credits become credit notes you can use or refund.
- **Unpaid bills** come across one by one, ready to pay. A supplier credit becomes a balance on the supplier's account. Take it off when you next pay that supplier.
- **Stock**: the quantity and value of each item, from the Inventory Valuation Summary.
- **History**: every transaction in the Journal goes into the **QuickBooks Archive**. It's kept for reference; it isn't added to your books again.

QuickBooks sales tax items, subtotals, discounts, groups and payment items aren't brought in as items, because this app handles GCT, discounts and payments differently.

## Step 7: Check against QuickBooks

When everything is in, the app compares the new books with QuickBooks on your date: every account, each customer's and supplier's balance, and each stock item's quantity and value.

![Everything matches QuickBooks](qb_wizard_check)

Each tab shows QuickBooks, Here and the Difference. The *QuickBooks Migration Clearing* account is used while the balances come across and must end at zero.

![The stock comparison](qb_wizard_check_stock)

Use **Print / PDF…** or **Save as Excel…** to give the comparison to your accountant. If anything doesn't match, the difference is shown in red. Usually one of the reports was for a different date. Your accountant can correct small differences with a journal entry; then click **Compare again**.

When you're happy, click **Finish**.

![The imported customers with their balances](qb_imported_customers)

## The QuickBooks Archive

**Reports > QuickBooks Archive** lists the QuickBooks history. Search by number, name, memo or account, pick a type or dates, and double-click a transaction to see its lines. You can save the list to Excel or print it.

![The QuickBooks Archive](qb_archive)

![One archived transaction](qb_archive_entry)

## Good to know

- **Payroll** isn't brought across from QuickBooks. Set up your employees in **Payroll > Employees** and start paying them here from your switch-over date.
- **Bank reconciliation**: your bank balance comes across as one opening amount. Cheques and deposits that hadn't cleared the bank in QuickBooks by your date are part of that amount, not listed one by one. Choosing a date just after you reconciled in QuickBooks keeps these few; your accountant can help with the first reconciliation here.
- **To start again** after the import has loaded, delete the company you imported into (**Company > Delete This Company…**, which works for every company except the first one set up on this computer) and import into a new one. Until you click **Start the import**, you can close the wizard and change files and choices as often as you like.
