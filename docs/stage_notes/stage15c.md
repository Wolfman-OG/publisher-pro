# 15c: add-on access, webhooks and industry setups (0.25.0)

The last part of stage 15 that doesn't need outside services: `server/addons/` and `server/seed/industries/`
from the build guide's "still to do" list.

## Add-on access

Outside programs use the **same API as the desktop app**, with a key instead of a password. Building a separate
API would duplicate every business rule; reusing the routes means a key can do exactly what the app can, through
the same checks, and nothing else.

| Piece | How |
| --- | --- |
| Keys | `pp_<8 hex>_<43 random>`; only the SHA-256 is stored (`api_keys`). Shown once when made |
| Who it is | Each key has its own hidden user (role `addon`, username `addon.<8 hex>`, random password it can never sign in with). Audit entries, "created by" fields and so on name the add-on |
| What it may do | Permissions ticked per key, from the role permission list minus `users.manage`, `settings.manage`, `backup.create`, `backup.restore`. Presets: read only, sales, bookkeeping. `roles.has()` reads a key's own list; a key user loaded any other way has no permissions at all |
| Checking it | `auth.current_session` sees a `pp_` token (`Authorization: Bearer` or `X-Api-Key`), looks it up, checks revoked/expired, the allowed addresses (`ipaddress` networks) and the per-minute limit (in memory), records last used / address / count, and returns a stand-in session |
| Kept apart from people | Not listed in Company > Users and can't be changed there (`role` check constraint widened in migration 0020); password sign-in refuses them; no sessions, so no licence places |
| Stable surface | `GET /api/addons/openapi.json`: OpenAPI 3 for the documented paths only (lists, sales, purchases, journal, reports, inventory, search, PDFs, attachments, whoami); `GET /api/addons/whoami` |

## Webhooks

Every change already writes an audit entry in the same transaction (`services/audit.py`). `audit.record` now also
queues an event `<entity>.<action>` for each active webhook whose patterns match (`fnmatch`: `invoice.*`, `*`), in
that transaction, so an event exists only if the change was saved, with no hooks to add to 150 places in the code.
Private kinds are never queued: users, sessions, settings, licence, email, QuickBooks import, accountant's copy,
payroll, tax filing, add-on access, company, backups.

`WebhookDispatcher` (a thread next to the backup scheduler, every 5 seconds) posts due deliveries as JSON with
`X-Publisher-Pro-Event`, `X-Publisher-Pro-Delivery` and `X-Publisher-Pro-Signature: t=<unix>,v1=<HMAC-SHA256 of
"t.body">`; 2xx is success, otherwise retries after 1, 5, 30, 120, 360, 720 and 1,440 minutes, then "failed".
Sent and failed deliveries are kept 30 days. **Send test** posts a `ping` straight away; any delivery can be sent
again by hand.

## Industry setups

Fourteen JSON files in `server/seed/industries/` (general, retail, hardware, restaurant, professional,
construction, medical, non-profit, farming, transport, hospitality, salon, manufacturing, auto repair), each with
accounts (codes chosen to never clash with the standard chart), example items (prices zero; tax codes S, Z or E,
which every country has), custom fields and tips. `services/industries.apply` adds only what isn't there (by
account code, item code, field name), reports clashes instead of overwriting, and records the industry on the
company. It runs from the setup wizard and New Company (`industry`, `industry_examples` on `CompanyIn`; a wrong
choice is refused before a company database is made) and from **Company > Industry Setup…**.

## Files

| File | Purpose |
| --- | --- |
| `server/addons/api.py`, `webhooks.py`, `server/models/addons.py` | Keys, permission checks, rate limit; webhook queue, signing, delivery, dispatcher |
| `server/routes/addons.py`, `server/routes/industries.py` | `/api/addons/...` (administrators, plus whoami and openapi for keys); `/api/industries...` |
| `server/services/industries.py`, `server/seed/industries/*.json` | Industry setups |
| `server/migrations/0020_addons_industries.py` | `api_keys`, `webhook_endpoints`, `webhook_deliveries`, `company.industry`, role `addon` allowed |
| Changes: `server/auth.py`, `security/roles.py`, `services/audit.py`, `routes/users.py`, `routes/login.py`, `routes/system.py`, `routes/companies.py`, `main.py` | Key sign-in, permissions, events from the audit log, people-only user screens, industry at setup, the dispatcher |
| `client/ui/addons.py`, `client/ui/industries.py`, changes in `setup_wizard.py`, `companies.py`, `main_window.py` | Company > Add-on Access (keys, webhooks, deliveries), Company > Industry Setup, Kind of business when making a company |
| `docs/addon_api.md`, `tools/addon_example.py` | Developer guide; a small standard-library add-on (whoami, customers, invoices, a webhook listener that checks signatures) |
| `tests/test_addons.py`, `test_industries.py`, `test_ui_addons.py`, `docs/help/addons.md` | Tests, screens with screenshots, user guide chapter 19 |

## Tested

Keys: a sales key creates a customer and an invoice, is refused journals, users and key management, shows in the
audit log by name, isn't a person (not listed, can't sign in, can't be edited in Users); presets and the "never"
list; wrong, revoked and expired keys; allowed addresses; the per-minute limit and `Retry-After`; the OpenAPI
subset. Webhooks: only matching, non-private events are queued; a 500 is retried later, then delivered with a
signature that verifies (and fails for a wrong secret or a changed body); giving up after the last try; paused
webhooks; a real local listener for Send test and Send again; only administrators. Industries: every file's
accounts, items and fields are valid and never clash with the standard chart; each applies cleanly and a second
time adds nothing; chosen at setup (with Trinidad and Tobago) without examples; two setups together with a clash
reported; a new company with an industry; a wrong industry refused before a database is made.

## To check

- With a real add-on (your web shop or a Power Automate flow): connecting over Network Sharing, and a webhook to a
  flow's "When an HTTP request is received" address.
- The rate limit is per server process and starts afresh when the service restarts.
- Industry accounts and example items are a starting point: worth a look from an accountant for each kind of
  business you sell to, especially the zero-rated and exempt examples.
