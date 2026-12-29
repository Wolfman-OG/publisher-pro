# Stage 12: Importing from QuickBooks Desktop (version 0.13.0)

## What's new

- **File > Import from QuickBooks Desktop…** is a guided wizard: what to export, adding the files, a check, accounts, GCT codes and options, the import, and the comparison.
- It reads **QuickBooks Desktop 2024's own export files**, so it runs on Linux with no QuickBooks installed:
  - **Lists (IIF)**: chart of accounts, customers and jobs, suppliers, items and terms.
  - **Reports saved to Excel (.xlsx) or CSV**: Trial Balance, Journal, Open Invoices, Unpaid Bills Detail and Inventory Valuation Summary.
- **Checks before importing**: missing files, a trial balance that doesn't balance, reports for different dates, open items that don't add up to Accounts Receivable or Payable, names not found in the lists, and the date order of CSV files (day/month/year or month/day/year).
- **Account matching**: accounts with the same job are matched to the app's own (receivables, payables, inventory, GCT payable and input tax, retained earnings, cost of goods sold). Every other account becomes a new account with QuickBooks' name and number, and everything can be changed.
- **GCT codes**: QuickBooks' Tax and Non (and any codes of your own) are matched to GCT codes.
- **What comes across**:
  - **Lists**: customers (with TRN, terms and addresses), jobs, suppliers (with the name to print on cheques) and items (prices, costs, accounts, GCT code, preferred supplier, reorder point).
  - **Balances**: one opening entry for the trial balance at the cutover date.
  - **Open items**: each open invoice, each customer credit (as a credit note) and each unpaid bill as its own document, ready to pay or use. Supplier credits become a balance on the supplier's account.
  - **Stock**: quantity and value on hand.
  - **History**: the Journal goes into a read-only **QuickBooks Archive** (Reports > QuickBooks Archive), with search, transaction detail, Excel and PDF.
- **Resume**: the import runs in batches, and each one is saved as it finishes. Stopping, closing or a failure (that batch is undone) is followed by **Carry on**, which continues where it stopped without making anything twice.
- **Comparison**: after loading, every account, each customer's and supplier's balance, and each stock item's quantity and value are compared with QuickBooks. The stock total is also checked against the inventory account, and the clearing account must be zero. The comparison can be saved as PDF or Excel for your accountant.
- **Finish** makes the clearing account, QuickBooks' inactive accounts and (if chosen) the app's unused starting accounts inactive. Payroll accounts stay active.
- The user guide has a new chapter, **Moving from QuickBooks**, with the export steps and 13 screenshots.

## Important

- **This was built and tested against a simulated QuickBooks 2024 company** (`tests/samples/qb2024.py`): its IIF lists and reports are laid out as QuickBooks lays them out, and all worked out from the same transactions. **It must be checked with real QuickBooks 2024 exports** before a client's books are moved. Small layout differences (a renamed column, a different heading) are expected and quick to fix once a real file is available. A QuickBooks sample company file is ideal for this.
- Import into a **new, empty company**: the import refuses a company that already has transactions.
- **Not brought across**:
  - Payroll (set up employees here and start from the cutover date).
  - QuickBooks sales tax items, subtotals, discounts, groups and payment items (not items here).
  - Item-specific price levels (IIF can't export them).
  - Uncleared bank items as separate lines (they're part of the opening bank balance).
- Supplier credits are a balance on the supplier's account, because this app has no supplier credit form yet.
- The live qbXML connection (stage 5) still needs Windows and QuickBooks. The file import covers stage 12's goals on its own.

## Upgrading

Install the new .deb over 0.12.0. A backup is taken first, and migration 0011 adds the import and archive tables. Nothing in your existing books changes.

## Checks

- 166 automated tests pass on Python 3.13 and on Python 3.10 (Mint 21), using the wheels bundled in the package.
- The sample QuickBooks company imports with **every account, customer, supplier and stock item matching**.
- Tested with the Journal in Excel and in CSV (day/month/year dates), stopping part way and carrying on, a failure in the middle of a step, very small batches, a stock valuation that disagrees with the trial balance (it's reported), and permissions.
- A real install of 0.12.0 with data was upgraded to 0.13.0, the sample QuickBooks company was imported into a new company on the installed server, and the package was purged.
