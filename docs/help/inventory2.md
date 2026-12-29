# Advanced inventory

Warehouses, units of measure, lots and serial numbers, barcodes, FIFO costing and assemblies. Each one is optional: if you don't set it up, nothing changes.

## Units of measure

Sell or buy an item in more than one unit, for example single tiles, boxes of 4 and pallets of 160.

1. Open the item (**Lists > Items**). Its **Unit** is the base unit that stock is counted in (*tile*).
2. On the **Units and barcodes** tab, click **Add unit** and enter the unit's name (*box*) and how many base units it **holds** (4). You can also give it its own barcode, price and cost. If you leave the price blank, it's the item's price times what the unit holds.

On invoices, bills and other documents, a **Unit** column appears for items that have extra units. Choose *box* and the price changes to the box price. Stock always moves in base units, so selling 3 boxes takes 12 tiles out.

![An item with extra units](item_units)

## Barcodes

Give an item a **barcode** on its Details tab, and each extra unit its own barcode if it has one (a box often does).

- **Scanning:** on an invoice, sales receipt, bill or expense, click in **Scan a barcode…** under the lines and scan. The item (in the right unit) is added; scan it again to add one more. A USB barcode scanner works like a keyboard, so nothing else needs setting up.
- **Labels:** **Inventory > Print Barcode Labels…** (or **Print barcode labels…** on the Items list) prints Code 128 labels on A4 sheets, 3 across and 8 down, with the item's name, code and price.

![Printing barcode labels](barcode_labels)

## Lots and serial numbers

For an item that tracks stock, choose **Lots / serials** on its Details tab:

- **By lot**: batches, each with an optional expiry date (adhesive, paint, food);
- **By serial number**: each unit has its own number (tools, appliances).

When the item **comes in** (a bill, an expense or an adjustment), type the lots or serial numbers in the **Lot / serial nos.** column:

- lots: `A-2611:40:2027-03-31, A-2612:20` (lot : quantity : expiry date);
- serial numbers: `SW7-10441, SW7-10442, SW7-10443`.

When it **goes out** (an invoice or sales receipt), type the lot or serial numbers sold. If you leave it blank, the app takes the lots that expire first, then the oldest. Items tracked this way can't go below zero. A credit note for an invoice puts back the same lots or serial numbers.

![A bill with units, lots and serial numbers](bill_lots_units)

**Inventory > Lots and Serial Numbers** lists what's in stock by lot and warehouse, with expiry dates (expired lots are shown in red). Select one to see its history: which bill it came in on and which invoices it went out on. **Reports > Lots and Serial Numbers** prints the list.

![Lots and serial numbers, with a lot's history](lots_serials)

## Warehouses

Keep stock in more than one place: a main warehouse and a store, or a van.

1. **Lists > Warehouses** (or **Inventory > Warehouses**): click **New warehouse**. The first one, *Main warehouse*, is the default.
2. Once there are two or more, invoices, bills, expenses and stock adjustments get a warehouse box (**Ship from** / **Into**). It starts at the default.
3. **Transfer stock…** moves stock between warehouses. Type how many of each item to move, and the lot or serial numbers for tracked items. A transfer doesn't change the ledger; the stock is simply somewhere else.

A stock count (**Inventory > Adjust Stock**) counts one warehouse at a time. **Reports > Stock by Warehouse** shows what's in each one and its value.

![Warehouses](warehouses_list)

![Transferring stock to another warehouse](stock_transfer)

![Stock by warehouse](report_stock_by_warehouse)

## Assemblies

An assembly is an item you make (or put together as a kit) from other stock items.

1. Add an item with **Kind** *Assembly*. On its **Components** tab, add each component and how many go into one. The cost of one is shown as you go.
2. To make some, choose **Inventory > Build Assemblies…**. Choose the assembly and how many, and check that there are enough components (shortages show in red).
3. Click **Build**. The components come out of stock and the finished assemblies go in, at the total cost of their components. Then sell them like any other item.

**Assembly Builds** lists every build. Open one to void it, which puts the components back (if none of the assemblies built have been sold).

![An assembly and its components](item_components)

![Building assemblies](build_assembly)

![Selling by the box, scanned, with a serial number](invoice_scan_units)

## Costing method: average or FIFO

**Inventory > Costing Method…** decides how stock going out is valued:

- **Average cost** (the default): every unit is worth the average of what's in stock.
- **FIFO** (first in, first out): what goes out is costed from the oldest purchases first, so what's left is valued at the most recent prices.

Changing the method affects stock from then on; what's on hand keeps its current value. Check with your accountant before changing it in the middle of a year.

![Choosing the costing method](costing_method)
