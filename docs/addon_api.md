# Publisher Pro add-on API (version 1)

Programs work with Publisher Pro through the same HTTP API as the desktop app. This guide covers what an
add-on needs: making a key, signing requests, the parts of the API that stay stable, and webhooks.

## 1. Get a key

An administrator makes one in **Company > Add-on Access > New key…** and chooses what it may do. The key looks
like `pp_1a2b3c4d_…` and is shown once. Each key:

- acts as its own hidden user, so everything it does is in the audit log under its name (`addon.1a2b3c4d`);
- has only the permissions ticked for it, and never `users.manage`, `settings.manage`, `backup.create` or
  `backup.restore`;
- can be limited to addresses or networks (`192.168.1.0/24`), to a number of requests a minute (120 by default),
  and to an expiry date;
- doesn't use a licence place.

## 2. Connect

| | |
| --- | --- |
| Address on the same computer | `http://127.0.0.1:8765` |
| From another computer | `https://<server>:8766` once **Company > Network Sharing** is on. The server uses its own certificate: pin it, or skip the check on a trusted network |
| Authentication | `Authorization: Bearer <key>`, or `X-Api-Key: <key>` |
| Another company | `X-Company: <company id>` (shown when the key is made; leave it out for the first company) |
| Format | JSON in and out; dates `YYYY-MM-DD`; amounts as strings (`"1250.00"`) to keep them exact |

Start with:

```bash
curl -H "Authorization: Bearer $KEY" http://127.0.0.1:8765/api/addons/whoami
```

```json
{"app": "Publisher Pro", "app_version": "0.25.0", "api_version": "1",
 "company": {"id": "main", "name": "Montego Bay Supplies Ltd", "country": "JM", "currency": "JMD"},
 "user": "addon.1a2b3c4d", "addon": "Web shop", "key": "pp_1a2b3c4d",
 "permissions": ["estimates.edit", "invoices.post", "lists.edit", "payments.post", "read", "reports.view"]}
```

`GET /api/addons/openapi.json` gives the full description (OpenAPI 3) of the stable parts, ready for Postman, a
code generator or a Power Platform custom connector.

## 3. What's stable

These stay compatible within API version 1 (new fields may be added; nothing is removed or renamed):

| Area | Paths |
| --- | --- |
| Lists | `/api/customers`, `/api/vendors`, `/api/items`, `/api/accounts`, `/api/account-types`, `/api/tax-codes`, `/api/jobs`, `/api/currencies`, `/api/exchange-rates` |
| Sales | `/api/estimates`, `/api/sales-orders`, `/api/invoices`, `/api/payments`, `/api/sales-receipts`, `/api/credit-notes`, `/api/refunds` |
| Purchases | `/api/purchase-orders`, `/api/bills`, `/api/bill-payments`, `/api/expenses` |
| Books | `/api/journal`, `/api/reports`, `/api/inventory`, `/api/search`, `/api/pdf`, `/api/attachments` |
| Add-on | `/api/addons/whoami`, `/api/addons/openapi.json`, `/api/auth/me` |

Other `/api/...` routes work with the right permission but may change between versions.

Errors come back as `{"detail": "<a sentence for a person>"}` with:

| Code | Meaning |
| --- | --- |
| 400 | Not allowed by the books' rules (for example a closed period); the message says why |
| 401 | Unknown, revoked or expired key |
| 403 | The key isn't allowed to do this, or is used from an address it isn't allowed |
| 404 | Not found |
| 422 | The request was malformed |
| 429 | Too many requests; wait for the seconds in `Retry-After` |

### Example: a web shop order

```python
import httpx

pp = httpx.Client(base_url="http://127.0.0.1:8765", headers={"Authorization": f"Bearer {KEY}"})
taxes = {t["code"]: t["id"] for t in pp.get("/api/tax-codes").json()}
customer = pp.post("/api/customers", json={"name": "Online order: K. Brown",
                                           "email": "kbrown@example.com"}).json()
invoice = pp.post("/api/invoices", json={
    "customer_id": customer["id"], "invoice_date": "2026-12-27",
    "lines": [{"description": "Floor tiles", "quantity": "10", "unit_price": "2000",
               "tax_code_id": taxes["S"]}]}).json()
pp.post("/api/payments", json={...})   # see openapi.json for the fields
```

`tools/addon_example.py` in the source is a complete small add-on (standard library only): `whoami`, list and
add customers, make an invoice, and receive webhooks.

## 4. Webhooks

An administrator adds a webhook in **Company > Add-on Access > Webhooks** with your address and the events you
want. Events are named `<thing>.<action>`, the same as the audit log: `invoice.post`, `invoice.void`,
`payment.post`, `customer.create`, `item.update`, `bill.post`, `journal.post` and so on. Patterns work:
`invoice.*`, or `*` for everything. Events about logins, users, settings, payroll, tax filing and add-on access
are never sent.

Each event is a `POST` of JSON:

```json
{"id": "evt_3f9c…", "event": "invoice.post", "entity": "invoice", "entity_id": 412, "action": "post",
 "summary": "Posted invoice INV-00412 to Half Moon Hotel for 23,000.00", "by": "addon.1a2b3c4d",
 "occurred_at": "2026-12-27T15:04:05.123456+00:00", "company": "main", "api_version": "1"}
```

with headers `X-Publisher-Pro-Event`, `X-Publisher-Pro-Delivery` (the event id; use it to ignore repeats) and
`X-Publisher-Pro-Signature: t=<unix time>,v1=<hex>`, where `v1` is HMAC-SHA256 of `"<t>.<raw body>"` with the
webhook's signing secret. Check it before trusting the message:

```python
import hashlib, hmac, time

def verify(secret: str, body: bytes, header: str) -> bool:
    parts = dict(p.split("=", 1) for p in header.split(","))
    t = int(parts["t"])
    if abs(time.time() - t) > 300:
        return False
    mac = hmac.new(secret.encode(), f"{t}.".encode() + body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(mac, parts["v1"])
```

Answer with any 2xx within 10 seconds. Anything else is retried after 1 minute, then 5 and 30 minutes, 2, 6, 12
and 24 hours (8 tries), then marked as given up; an administrator can send it again from the window. An event is
only sent if the change it describes was saved, and events can arrive more than once or out of order, so fetch
the current record (`GET /api/invoices/412`) rather than relying on the summary.

## 5. Power Platform (Power Automate, Power Apps, Power BI)

- **Being told about events (simplest):** start a flow with **When an HTTP request is received** and use its
  URL as the webhook address. Publisher Pro posts out to Microsoft's cloud, so nothing has to be opened up on the
  office network. Check the signature in the flow, or keep the trigger URL secret.
- **Calling Publisher Pro from a flow:** the cloud must be able to reach the server, either published over HTTPS
  (a reverse proxy or tunnel in front of port 8766) or through the on-premises data gateway. Import
  `/api/addons/openapi.json` as a custom connector, with API-key authentication in the `X-Api-Key` header (or
  `Authorization` with the value `Bearer <key>`). Check Microsoft's documentation for which authentication types
  your connector can use through the gateway.
- **Power BI:** a read-only key and the `/api/reports` endpoints.

## 6. Good practice

- One key per program, with as little as it needs; revoke keys you no longer use.
- Keep keys and signing secrets out of source code and shared documents.
- Respect `Retry-After`; batch your reads.
- Test against a copy of the company (**File > New Company**, or an accountant's copy) before the real books.
