"""Stage 12: moving a company from QuickBooks Desktop (2024) into Publisher Pro.

QuickBooks Desktop exports its lists (accounts, customers, suppliers, items,
terms) as IIF files but can't export transactions, so the history and the
balances come from its own reports saved to Excel or CSV: Trial Balance,
Journal, Open Invoices, Unpaid Bills Detail and Inventory Valuation Summary.
Nothing here needs QuickBooks installed, so it runs on Linux.

readers/   parse each kind of file
probe      what was found, and the problems
mapping    QuickBooks accounts and sales tax codes to this app's
loader     loads in steps that can be stopped and run again (resume)
archive    the read-only copy of the QuickBooks history
reconcile  compares the new books with QuickBooks
"""
