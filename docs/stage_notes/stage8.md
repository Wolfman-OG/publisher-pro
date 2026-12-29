# Stage 8 notes: purchasing and banking

Version 0.9.0 · Dec 26, 2026 · database version **0007** (new: `0007_purchasing_banking`).
Installing over 0.8.x backs up every company first, then upgrades each database.

## Purchases menu

| Feature | What it does |
| --- | --- |
| Suppliers (also Lists > Suppliers) | Name, a different name for cheques if needed, contact details, TRN, payment terms, the usual account their bills go to, and a tax code (for example exempt, for a supplier not registered for GCT). The list shows how much is owed to each. |
| Purchase orders | What you have asked a supplier for. Printable. They don't post to the accounts. **Create bill…** bills all of it, or only what arrived; the rest stays open. Voiding a bill gives its quantities back to the order. |
| Bills | A supplier's invoice to you: posts to Accounts Payable. Records their invoice number and refuses the same invoice number twice for one supplier. The due date comes from the supplier's terms. |
| Pay Bills | Choose the supplier, tick off amounts against their bills (part payments allowed), pay by cheque, bank transfer, cash or card. Cheque numbers are suggested (one more than the last used on that account, 1001 to start) and can't be used twice. The cheque prints straight away in the PDF viewer. |
| Write Cheque / Expenses | Money paid out with no bill first: a cheque written on the spot, a card purchase, petty cash. Pick a supplier or just type who was paid. |
| Unpaid Bills (also on Reports) | What you owe, by supplier, by how overdue: current, 1–30, 31–60, 61–90 and over 90 days. |

Items now have a **usual cost** and a **purchase account**. Picking an item on
a purchase fills in its cost. The account it's charged to is the item's purchase
account, otherwise Cost of Goods Sold.

## Banking menu

| Feature | What it does |
| --- | --- |
| Bank Register | Everything in and out of a bank, cash or card account with the running balance; ✓ marks reconciled entries. |
| Transfer Between Accounts | For example bank to petty cash. |
| Make Deposit | Money in that isn't a customer payment: a loan, money the owner puts in, interest. |
| Import Bank Statement | Reads the CSV or OFX/QFX file from online banking. CSV columns are found by their headings (Date, Description, Amount, or Debit and Credit; dates such as 26/12/2026 or 2026-12-26). Importing the same file again adds nothing. |
| Match Bank Statement | Each imported line is matched automatically to an entry in the books with the same amount within 7 days; a cheque number in the bank's description picks the right cheque. Unmatched lines can be matched by hand, **recorded** (money out becomes an expense, with the GCT included worked out; money in becomes a deposit), or ignored. |
| Reconcile | Enter the statement's end date and ending balance. Entries matched to the imported statement are ticked already; tick the rest until the difference is 0.00, then Finish. Save for later keeps the ticks. Reconciled entries can't be voided until the reconciliation is undone (only the latest one can be undone). |

## How the books are kept

| Document | Debit | Credit |
| --- | --- | --- |
| Bill | expense / cost / asset accounts, GCT Recoverable | Accounts Payable (supplier) |
| Bill payment | Accounts Payable (supplier) | Bank, Cash or card |
| Expense / cheque | expense / cost / asset accounts, GCT Recoverable | Bank, Cash or card |
| Transfer | account money goes to | account money comes from |
| Deposit | Bank or Cash | where it came from (loan, owner's equity, interest…) |

GCT on purchases goes to **GCT Recoverable (Input Tax)**, ready for the GCT
return in a later stage. Supplier balances are read from the Accounts Payable
ledger.

## Who can do what

Two new permissions: **purchases.post** (purchase orders, bills, paying bills,
expenses and cheques) and **banking.post** (transfers, deposits, statement
import and matching, reconciliation). Administrators and accountants have both;
sales clerks and viewers can look but not change anything. Adding suppliers uses
lists.edit, like customers.

## Printing cheques

Cheques print on standard Letter-size voucher cheques: the cheque at the top
(date, payee, amount in figures and in words, memo, signature line) and two
stubs (supplier copy and our copy) listing what it pays. The bank's name,
cheque number and MICR line are expected to be pre-printed on the stock. **Do
a test print on plain paper first**: hold it against a real cheque to check the
positions line up, since cheque stock differs between banks.

## Changes from the build guide

- The banking services are as listed. Statement import also reads OFX/QFX, the
  format most banks' online banking offers alongside CSV.
- Supplier credits (returns to a supplier) are not in this stage; for now, void
  and re-enter the bill, or enter the return as a deposit from the supplier.

## Files

- `server/models/purchasing.py`, `server/models/banking.py`, `server/migrations/0007_purchasing_banking.py`
- `server/services/`: `purchasing.py` (shared calculation, cheques, amount in
  words), `purchase_orders.py`, `bills.py`, `expenses.py`, `vendors.py`,
  `banking.py`, `statement_import.py`, `reconciliation.py`
- `server/routes/purchasing.py`, `server/routes/banking.py`
- `server/forms/cheque_pdf.py`, `server/forms/purchase_order_pdf.py`
- `client/ui/purchasing.py`, `client/ui/banking.py` (plus the item form and menus)
- Tests: `tests/test_purchasing_banking.py`, `tests/test_ui_purchasing.py`
