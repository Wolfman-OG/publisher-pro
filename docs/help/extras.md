# Mileage, intercompany and the accountant's copy

## Vehicle mileage

Keep a log of business trips for each vehicle. You can see what the driving costs, and bill customers for travel to their jobs.

### Vehicles and rates

1. Add your vehicles under **Lists > Vehicles** (name and licence plate).
2. In **Accounting > Mileage**, click **Rates…** and enter two rates per kilometre from a date:
   - the **cost** rate: what a km costs you in fuel, wear and insurance (used in the reports);
   - the **billing** rate: what you charge a customer for a billable km.

   When rates change, add a new line from that date. Each trip uses the rates in force on its own date.

![Mileage rates](mileage_rates)

### Recording a trip

In **Accounting > Mileage**, click **Record trip**:

1. Choose the date and the vehicle, and type the driver.
2. Enter the odometer at the start and end, and the distance is worked out. Or just type the distance. The start reading is filled in from the vehicle's last trip.
3. Type the purpose (for example *Site visit, Rose Hall*).
4. Choose the customer (and job) if the trip was for one. Tick **Bill this trip to the customer** to charge them for it.

![Recording a trip](mileage_trip)

![The mileage log](mileage_list)

### Billing mileage

Click **Invoice mileage…**, choose the customer, tick the trips to bill and click **Create invoice**. The invoice gets one line per trip (date, purpose, vehicle and km) at the billing rate, with the customer's usual GCT. Each billed trip shows its invoice number. If the invoice is voided, its trips can be billed again.

![Invoicing billable mileage](mileage_invoice)

**Reports > Mileage by Vehicle** lists every trip by vehicle, with the km and the cost at your cost rate. **Mileage by Customer** shows trips for each customer and job: what's billable and which invoice billed it.

![Mileage by vehicle](report_mileage_by_vehicle)

## Intercompany transactions

If you keep more than one company in Publisher Pro (File > New Company), you can record transactions between them once and have them posted in both companies' books at the same time. Examples:

- one company charges the other a management fee;
- one company lends the other money, or pays it back.

Each company has an **Intercompany Balances** account (1450). A debit balance is what other companies owe it; a credit balance is what it owes them.

1. Choose **Accounting > Intercompany** and click **New intercompany transaction…**.
2. Choose the **other company** and **what happened**:
   - *We charge them*: we record income and they record an expense;
   - *We send them money*: money leaves our bank and arrives in theirs;
   - *They charge us* and *They send us money*: the same the other way round.
3. Enter the date and amount, and check **our account** and **their account** (bank accounts for money sent).
4. Click **Post in both companies**.

You need a login with the **same username** in the other company, allowed to post journal entries.

![A new intercompany transaction](intercompany_new)

The top of the Intercompany screen shows each balance in **our books** and in **their books**, and whether they **match**. Voiding a transaction from either company voids it in both. **Reports > Intercompany Balances** shows what each company owes and is owed.

![Intercompany balances and transactions](intercompany)

## The accountant's copy

Send your accountant a copy of your books for them to review and adjust (for example at year end), while you keep working.

### Making the copy (the business)

1. Choose **Company > Accountant's Copy…**.
2. Choose the **dividing date**, usually the end of the period your accountant is reviewing.
3. Click **Create accountant's copy…** and save the file (*.acopy*). Send it to your accountant by email or USB drive. It contains all your books, so keep it safe.

Until your accountant's changes come back, **nothing dated on or before the dividing date can be posted, voided or changed**. Work dated after it carries on as normal. A note at the bottom of the window reminds everyone.

![Making an accountant's copy](accountant_copy_new)

![While the accountant has the copy](accountant_copy_out)

### Working in the copy (the accountant)

The accountant also uses Publisher Pro:

1. **Company > Open a Client's Accountant's Copy…** and choose the *.acopy* file. It opens as a company of its own. Log into it with your usual username and password.
2. Make your adjustments. In the copy you can make **journal entries** dated on or before the dividing date, **void journal entries**, and **add or change accounts**. Other transactions are entered by the business in its own books.
3. **Company > Accountant's Copy…** lists your changes. Click **Export changes…** and send the *.achanges* file back.

![The accountant's changes](accountant_copy_accountant)

### Importing the changes (the business)

Choose **Company > Accountant's Copy… > Import accountant's changes…** and pick the file. You'll see every change first: new and changed accounts, journal entries and voids. Confirm, and they're posted, marked *From your accountant*, and the restriction is lifted.

If your accountant won't be sending changes, click **Remove restriction…**. Changes for that copy can't be imported afterwards.
