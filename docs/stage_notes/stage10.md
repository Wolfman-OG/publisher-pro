# Stage 10 notes: reports and forms

Version 0.11.0 · Dec 26, 2026 · database version **0009** (new: `0009_reports_tools`).
Installing over 0.10.x backs up every company first, then upgrades each database.

## Reports (Reports menu, or Reports > Report Centre)

One report engine draws every report the same way: on screen, as a PDF to
print or save, or as an Excel or CSV file.

| Group | Report | What it shows |
| --- | --- | --- |
| Financial | Profit and Loss | Income, cost of sales, gross profit, expenses, net profit; optionally beside the previous period or the same period last year, with the % change |
| | Balance Sheet | Assets, liabilities and equity on a date. Equity shows retained earnings (profit of earlier financial years) and this year's net income separately, using the company's financial year start |
| | Cash Flow | Operating, investing and financing activities (indirect method), cash at the start and end |
| | General Ledger | Every entry in each account (or one account) with running balances |
| | Trial Balance | Every account's debit or credit balance |
| Sales | Sales by Customer | Sales before GCT, GCT, total and share for each customer (invoices and sales receipts less credit notes) |
| | Sales by Item | Quantity, sales, cost of sales and margin per item (cost and margin for stock items) |
| | Customer Balances by Age | What each customer owes: current, 1–30, 31–60, 61–90, over 90 days |
| Purchases | Purchases by Supplier | Bills and expenses before GCT per supplier or payee |
| | Supplier Balances by Age | What is owed to each supplier, by age |
| Inventory | Stock Value | Quantity, average cost and value per item **on any date** |
| | Stock Movement | Opening quantity, in, out and closing for a period |
| Tax | GCT Summary | Output GCT on sales and input GCT on purchases by tax code, and the GCT payable or refund due, for the GCT return. It checks itself against the GCT accounts in the ledger |
| | GCT Detail | Every document with GCT in the period |

- **Periods**: This month, Last month, This quarter, Last quarter, This year,
  Year to date, Last year, or any dates.
- **Drill down**: double-click an account to open its general ledger for the
  same period (in its own tab); double-click a customer, supplier, item or
  document to open it.
- **Print / PDF** opens the report in the PDF viewer (print or save from
  there). **Save as Excel** keeps numbers as numbers, with formats, bold totals
  and frozen headings.
- The GCT Summary reminds you to check the figures against the boxes on TAJ's
  current GCT return form before filing.

## Forms with your logo (Company > Form Settings)

- **Logo** (PNG or JPEG): shown at the top of invoices, estimates, sales
  orders, sales receipts, credit notes, purchase orders and statements. Large
  pictures are shrunk automatically.
- **Colour**: the colour of titles, table headings and totals.
- **Invoice footer** and **estimate footer** wording.
- **How to pay**: your bank details or payment wording, printed on invoices
  and statements.
- **Show item codes** on forms (on or off).
- **Preview** shows a sample invoice before saving.

## Productivity tools

- **Search** (the box at the top right, or Ctrl+F): customers, suppliers,
  items (including their custom fields), and documents by number, reference,
  supplier's invoice number, cheque number, payee or **amount** (type 4,969.15).
  Double-click a result to open it.
- **Attachments**: an Attachments button on customers, suppliers, invoices,
  sales documents, purchase orders, bills and expenses. Keep receipts, scanned
  bills, contracts or photos with the record (10 MB each). Files are stored in
  the company's data, so backups include them.
- **Custom fields** (Company > Custom Fields): extra fields on customers,
  suppliers or items: text, number, date or a list of choices (for example
  Parish). They appear on the forms, are searchable, and can be filled by list
  import. Turning a field off hides it without losing what was entered.
- **Import lists** (File > Import Lists): customers, suppliers or items from a
  CSV or Excel file, such as a list exported from QuickBooks. Columns are
  matched by their headings (you can change the matching); a preview shows
  each row as New, Already in the app, or Problem (with the reason). Names
  already in the app are skipped or updated, as you choose. If any row has a
  problem, nothing is imported.

## Who can do what

Reports need reports.view (everyone except sales clerks). Form settings and
custom fields need settings.manage (administrators). Importing lists needs
lists.edit. New permission **attachments.edit** to add and remove attachments
(administrators, accountants and sales clerks); everyone can open them.

## Screenshots

From this stage on, each delivery includes screenshots of the app's new
screens, taken from a demo company (`tests/samples/demo_company.py`):
three months of trading for a made-up building supplier.

## Not in this stage

Report scheduling and emailing, saved custom report layouts and a report
designer are not included.

## Files

- `server/reports/`: `engine.py`, `financial.py`, `sales.py`, `purchases.py`,
  `inventory.py`, `tax.py`, `export.py`
- `server/forms/templates.py` (plus the logo, colour and wording in every form)
- `server/services/search.py`, `attachments.py`, `custom_fields.py`, `list_import.py`
- `server/models/tools.py`, `server/migrations/0009_reports_tools.py`
- `server/routes/reports.py`, `server/routes/tools.py`
- `client/ui/reports.py`, `form_settings.py`, `search.py`, `attachments.py`,
  `custom_fields.py`, `list_import.py`
- Tests: `tests/test_reports.py`, `tests/test_tools.py`, `tests/test_ui_reports.py`
