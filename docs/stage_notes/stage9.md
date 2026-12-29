# Stage 9 notes: inventory

Version 0.10.0 · Dec 26, 2026 · database version **0008** (new: `0008_inventory`).
Installing over 0.9.x backs up every company first, then upgrades each database.
Existing items keep working as before: stock tracking is off until you turn it on.

## Turning it on

Open an item (a product) and tick **Track stock**. Extra fields appear:

| Field | Meaning |
| --- | --- |
| Stock account | The asset account the stock is kept in (Inventory, 1200, unless you add others). |
| When sold, cost goes to | Cost of Goods Sold unless you pick another expense account. |
| Reorder when down to | The reorder point. Leave blank for no alert. |
| Reorder quantity | How many to order; blank suggests enough to reach twice the reorder point. |
| Usual supplier | Used when making purchase orders from the reorder list. |

Then enter what you have now with **Inventory > Adjust Stock / Count**, reason
**Opening stock**: type each quantity and its cost. Owner's Capital is chosen
as the other account automatically.

**If you already have bills for these items in the app** (entered before
0.10.0), that stock was charged to Cost of Goods Sold when it was bought. For
the opening stock count, choose **5000 Cost of Goods Sold** as the other account
instead of Owner's Capital: this moves the cost of what's still on the shelf
back into Inventory, so it isn't counted twice when it's sold.

## What happens from then on

| Event | Stock | Books |
| --- | --- | --- |
| Bill or expense with the item | In, at its cost before GCT | The line goes to Inventory (whatever account is picked) |
| Invoice or sales receipt | Out, at the average cost | Dr Cost of Goods Sold, Cr Inventory, in the same entry as the sale |
| Credit note with "Items were returned" ticked | Back in, at the cost they went out at (the original invoice's cost when the credit note is for an invoice) | Dr Inventory, Cr Cost of Goods Sold |
| Stock count or adjustment | To the counted quantity, or by the change | Dr/Cr Inventory against Inventory Adjustments (5100), or the account chosen |
| Voiding any of these | Exactly reversed | Entry voided |

**Average cost**: total value of the stock divided by the quantity. Each
purchase moves the average towards its price; sales take stock out at the
average. Selling the last of an item takes out exactly the value left, so no
stray cents remain. The average is worked out when each document is entered.

**Selling more than you have** is allowed, because the delivery may not be
entered yet. The app asks first ("only 120 in stock, save anyway?"), the
stock shows below zero in red, and the next purchase brings it back.

**The check**: Stock on Hand shows the total value of stock; it always equals
the Inventory account in the ledger. If it ever doesn't, the footer says so in
red.

## Screens (Inventory menu)

- **Stock on Hand** (also Reports > Stock Value): quantity, quantity on order,
  average cost and value per item, low items in red, total value. History
  shows every movement for an item with the running quantity and value.
- **Adjust Stock / Count**: one item, or tick "Show every stock item" for a
  full count. Type the counted quantity (the change fills in) or the change.
- **Stock Adjustments**: the list, with Void.
- **Reorder List**: items at or below their reorder point, counting what's
  already on order. Choose quantities and suppliers, then **Create purchase
  orders** makes one order per supplier at each item's usual cost.
- The status bar shows **"N item(s) need reordering"**; click it to open the list.

## Who can do what

New permission **inventory.adjust** (administrators and accountants) for
adjustments and counts. Creating purchase orders from the reorder list needs
purchases.post. Everyone can view stock.

## Not in this stage

Several warehouses or locations, assemblies (building one item from others),
units of measure, lots and serial numbers, barcodes and FIFO costing are in the
guide's later "advanced inventory" stage.

## Files

- `server/models/inventory.py`, `server/migrations/0008_inventory.py` (adds the
  Inventory Adjustments account to existing companies)
- `server/services/costing.py`, `stock_moves.py`, `adjustments.py`, `reorder.py`
  (plus hooks in invoicing, sales receipts, credit notes, bills, expenses and
  the purchase calculation)
- `server/routes/inventory.py`
- `client/ui/inventory.py` (plus the item form, invoice, sales receipt and
  credit note screens, and the menus)
- Tests: `tests/test_inventory.py`, `tests/test_ui_inventory.py`
