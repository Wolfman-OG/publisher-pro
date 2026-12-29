# Stage 14d: advanced inventory (version 0.20.0)

This completes Stage 14 (Release 2).

## What's new

**Units of measure**
- An item can have extra units (box of 4, pallet of 160), each with its own barcode, price and cost.
- A **Unit** column on invoices, sales receipts, credit notes, estimates, sales orders, purchase orders, bills and expenses. Stock always moves in the base unit.

**Barcodes**
- An item barcode, plus a barcode per unit, kept unique across all items and units.
- **Scan a barcode…** on document lines adds the item in the right unit, and scanning again adds one more. A USB scanner works like a keyboard.
- **Print Barcode Labels…**: Code 128 labels on A4 sheets (3 x 8), with the item's name, code and optional price.

**Lots and serial numbers**
- Items can be tracked by lot (with expiry dates) or by serial number. Lots and serials are typed in one **Lot / serial nos.** column.
- Stock going out without lots named takes the earliest-expiring lots first. Tracked items can't go below zero, and a serial number can't be received twice.
- Credit notes put back the lots or serials that were sold. Voids are refused if a received lot has since gone out.
- **Inventory > Lots and Serial Numbers**: what's on hand by lot and warehouse, expired lots shown in red, and each lot's full history.

**Warehouses**
- Any number of warehouses, one of them the default. Every stock move belongs to a warehouse.
- Invoices, bills, expenses and adjustments choose a warehouse when there's more than one, and stock counts are per warehouse.
- **Transfer Stock…** moves items (and their lots) between warehouses without changing the ledger. Transfers can be voided.

**Assemblies**
- A new item kind, *Assembly*, with components.
- **Build Assemblies…** shows what's needed against what's in stock and how many can be built, then takes the components out and puts the finished items in at their total cost. Builds can be voided while none of them have been sold.

**FIFO costing**
- **Inventory > Costing Method…**: average cost (the default) or FIFO.
- FIFO keeps cost layers (the oldest go out first), which always add up to the item's quantity and value. Voids give the layers back.

**Reports**: Stock by Warehouse, and Lots and Serial Numbers.

**User guide**: a new chapter, *Advanced inventory*, with 11 screenshots.

## Technical
- Migration 0017:
  - New tables `warehouses` (with *Main warehouse* as the default), `item_units`, `cost_layers`, `cost_layer_uses`, `stock_lots`, `stock_move_lots`, `item_components`, `assembly_builds`, `stock_transfers` and `stock_transfer_lines`.
  - New columns `stock_moves.warehouse_id` (existing moves go to the main warehouse), `items.barcode` and `items.tracking`.
  - `unit_id` and `unit_factor` on every document line table.
  - `warehouse_id` on invoices, sales receipts, credit notes, bills, expenses and adjustments.
- All stock goes through `stock_moves.move_in` / `move_out`, which now handle the warehouse, base-unit quantities, lots and FIFO.
- API:
  - `/api/warehouses` (with `/stock`), `/api/stock-transfers`.
  - `/api/assemblies/{id}/can-build`, `/api/builds`.
  - `/api/lots` (with `/{id}/history`).
  - `/api/inventory/costing`, `/api/items/{id}/cost-layers`, `/api/items/barcode/{code}`, `/api/items/labels.pdf`.
  - Document lines accept `unit_id` and `lots`; documents accept `warehouse_id`.
- Tests: `tests/test_inventory2.py` (5 tests) and `tests/test_ui_inventory2.py` (screens).
