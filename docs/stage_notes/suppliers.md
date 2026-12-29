# Supplier types, invoicing suppliers and offsets (version 0.18.0)

Added at your request after Stage 14b-2.

## What's new

**Supplier types**
- Each supplier can have a type. The list starts with Materials and stock, Subcontractor, Professional services, Utilities, Rent, Transport and freight, Equipment, Government and statutory, and Other.
- Add your own types from the supplier screen (**New type…**) or under **Lists > Supplier Types**, where you can also rename them or make them inactive.
- **Purchases > Suppliers** has a **Type** filter and a **Group by type** view, plus new **Type** and **They owe us** columns.
- **Purchases by Supplier** is grouped by type with subtotals. Both it and **Supplier Balances by Age** can be filtered by **Supplier type**.

**Invoicing a supplier**
- There are three ways in: **Purchases > Invoice a Supplier…**, **Invoice supplier…** on the Suppliers list, and **Supplier…** next to the customer on a new invoice.
- If the supplier isn't on your list yet, **New supplier…** adds them right there.
- The first time, the supplier is linked to a customer record with the same name and details, or to an existing customer with exactly that name. Invoices, payments, statements and ageing then work as normal.

**Offsets (contra)**
- **Purchases > Offset Supplier Balances…** or **Offset…** on the Suppliers list.
- Sets open invoices to a supplier against their open bills, for the same amount on each side, filled in automatically. The journal entry is Dr Accounts Payable / Cr Accounts Receivable.
- **Purchases > Offsets** lists them, and an offset can be voided. An invoice that has been offset can't be voided until the offset is.
- Offsets are for suppliers in the home currency.

**User guide**: a new chapter, *Supplier types, invoicing suppliers and offsets*, with 7 screenshots.

## Technical
- Migration 0015:
  - New tables `vendor_types` (seeded), `offsets` and `offset_lines`.
  - New columns `vendors.vendor_type_id` and `vendors.customer_id`.
  - Numbering prefix OFS.
- API:
  - `/api/vendor-types` (GET, POST, PUT, DELETE).
  - `/api/vendors?vendor_type_id=` (0 = no type).
  - `POST /api/vendors/{id}/customer`, `/api/vendors/{id}/offset-documents`, `POST /api/vendors/{id}/offsets`.
  - `/api/offsets`, `/api/offsets/{id}/void`.
  - The report parameter `vendor_type_id`.
- Tests: `tests/test_suppliers.py` (3 tests) and `tests/test_ui_suppliers.py` (screens).
