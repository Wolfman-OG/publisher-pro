# Add-ons and industry setups

## Industry setups

An industry setup gives a new company a ready start for its kind of business: extra accounts, a few example items and custom fields, and tips on the parts of Publisher Pro that kind of business uses most. It is added on top of your country's chart of accounts and tax codes.

There are setups for retail shops, hardware and building supplies, restaurants and bars, professional services, construction, medical and dental practices, churches and charities, farming, transport, hotels and guest houses, salons, manufacturing, and auto repair. **General business** adds nothing.

### When you create the company

The setup wizard (and **File > New Company…**) asks for the **Kind of business**. The line underneath says what it adds. Untick **Add example items** if you'd rather start with an empty item list.

![Choosing the kind of business](setup_industry)

### Adding one later

1. Choose **Company > Industry Setup…**.
2. Pick the kind of business. The lists show the accounts, example items and custom fields it adds, with tips underneath.
3. Click **Add to my company**.

![Industry Setup](industry_setup)

Only what isn't there yet is added: an account whose number you already use, an item code you already have or a custom field with the same name is left as it is, and the window says so. Nothing is renamed or removed, so you can add a second setup (for example a hardware store that also does construction).

![What was added, with tips](industry_setup_done)

> Tip: The example items have their price set to zero. Rename them, set your prices, or make them inactive in **Lists > Items**. Some examples use the zero-rated or exempt tax code (for example medical services and farm produce): check with your accountant which of yours are taxed.

## Add-on access

Other programs can work with your books: a web shop that sends its orders in, a till, a Power BI report, a Power Automate flow, or your own script. Each one gets its own **add-on key** instead of a username and password.

- A key can do only what you tick for it, never more than an accountant. It can never add users, change company settings or make or restore backups.
- Everything a key does is in the **audit log** under the add-on's name.
- Add-on keys don't use up licence places.

Only administrators can see **Company > Add-on Access…**.

![Add-on Access](addon_access)

### Making a key

1. Choose **Company > Add-on Access…**, and on the **Keys** tab click **New key…**.
2. Type a name for what will use it, for example *Web shop*.
3. Choose what it may do: **Read only**, **Sales** (customers, items, estimates, invoices and payments), **Bookkeeping**, or tick exactly what it needs.
4. If you like, limit it to certain computers (**Only from**), set **At most** a number of requests a minute, or a date when it **Stops working**.
5. Click **Make the key**.

![A new add-on key](addon_new_key)

The key is shown **once**. Click **Copy** and give it to whoever sets up the add-on. Publisher Pro keeps only a fingerprint of it, so it can't be shown again; if it's lost, make a new one and revoke the old one.

![The key, shown once](addon_key_shown)

The add-on connects to the address shown under the list. A program on another computer needs **Network Sharing** turned on (see [Network sharing](company.html#network-sharing)).

### Changing or revoking a key

Select a key and click **Change…** to change its name, what it may do, where it may be used from or its limits. **Revoke** stops it at once, for good. The list shows when each key was last used and how many times.

## Webhooks

A webhook tells another program when something happens in the books: an invoice is posted, a payment comes in, a customer is added. Publisher Pro sends a short message to the program's web address; the program then uses its key to read the details.

1. On the **Webhooks** tab, click **New webhook…**.
2. Type a name and the address the program gave you (it starts with https://, or http:// for a program on your own network).
3. Tick the events to send, or **Anything happens in the books**.
4. Click **OK**. The **signing secret** is shown once: give it to the program, so it can check each message really came from Publisher Pro.

![A new webhook](addon_new_webhook)

Click **Send test** to check it works. The list underneath shows each message: **Sent**, **Waiting** (it will be tried again by itself after 1 minute, then 5 and 30 minutes, then 2, 6, 12 and 24 hours) or **Gave up**. Select one and click **Send again** to retry it now.

![Webhooks and their deliveries](addon_webhooks)

Webhooks are sent while the Publisher Pro service is running. Messages about logins, users, settings, payroll and add-on access are never sent.

> Tip: For Power Automate, start a flow with the trigger **When an HTTP request is received**, and use its address for the webhook. The developer guide (`docs/addon_api.md` in the source, also on the GitHub page) has examples for programmers.
