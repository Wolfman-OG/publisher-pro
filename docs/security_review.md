# Security review (Stage 13, version 0.14.0)

What was checked before the first release, what was fixed, and what's left.
`tests/test_security.py` keeps the main points checked on every build.

## How the app is exposed

- The accounting server runs as its own Linux user (`publisher-pro`) under systemd. On a single computer it listens only on `127.0.0.1`.
- With **Network Sharing** on, other computers connect over **TLS** on a separate port. The documentation recommends a VPN rather than opening that port to the internet.
- Company data is in PostgreSQL, reached through a local socket with peer authentication, so there's no database password to steal. Data and backup folders are `chmod 750`, owned by the service user, and the server config is `640 root:publisher-pro`.

## Findings

| Area | What was checked | Result |
| --- | --- | --- |
| Logins | Password hashing | Argon2id (argon2-cffi). Passwords never logged or stored in clear. |
| Logins | Guessing passwords | Locked for 5 minutes after 5 failures (HTTP 429), recorded in the audit log. Tested. |
| Sessions | Tokens | Random 256-bit tokens; only a SHA-256 hash is stored; 12-hour sliding expiry; deleted on log out. Tested. |
| Access | Every API route needs a login | **Tested on all 217 routes.** Only health, first-run setup (once), log in and the company list for the login screen are open; they return nothing sensitive. |
| Access | Permissions by role | Each change checks a permission (`require(...)`); covered by role tests since stage 6. |
| Input | SQL injection | All queries go through SQLAlchemy with bound parameters. The two places that build SQL text use fixed names (database function names from PostgreSQL's catalog; fixed table names in diagnostics). |
| Input | Oversized requests | **Fixed:** requests over 512 MB are refused before they're read (HTTP 413). Before, any size was accepted. |
| Input | Uploaded files (PDF quotes, QuickBooks exports, logos, attachments, backups) | Only signed-in users with the right permission. Parsed with maintained libraries (pdfplumber, openpyxl, Pillow). Attachments are stored, never run. Restoring a backup needs the `backup.restore` permission. |
| Commands | Running other programs | Only fixed commands with argument lists (no shell): `pg_dump`/`pg_restore`, `ufw`, `systemctl`, and `pkexec` helpers for password reset and network sharing. The password for a reset goes through standard input, not the command line. |
| Network | Encryption | TLS for other computers; the local app uses `127.0.0.1` only. |
| Licences | Forgery | Ed25519 signatures (RFC 8032, checked against the RFC's test values and the `cryptography` library). Only public keys ship with the app. Changing a licence (for example the number of users) breaks the signature. Tested. |
| Updates | Tampered or fake updates | An update is offered only if `SHA256SUMS` carries a valid Ed25519 signature from a key shipped with the app, and the downloaded `.deb` must match its checksum before it's opened. It's then installed by Linux Mint's own installer with the computer's password. Tested with a forged signature and a changed installer. |
| Privacy | What leaves the computer | Only the update check, an anonymous read of the public GitHub release list, which can be turned off. No telemetry. Diagnostics are saved to a file the user chooses to send. |
| Secrets | Keys in the repository | None. The licence and release signing keys are kept off the repository (`tools/make_license.py`, `scripts/sign_release.py`). The release key goes in a GitHub Actions secret. |
| Libraries | Known vulnerabilities (`pip-audit`, 26 Dec 2026) | **Pillow 12.3.0 had 43 known issues** (all fixed in 13.0.0). **Fixed for Python 3.11+** (Mint 22, LMDE 7), which now get Pillow 13.0.0. No issues found in the other 40 libraries. |

## Left to do or accept

1. **Linux Mint 21 (Python 3.10) keeps Pillow 12.3.0**, because Pillow 13 needs Python 3.11 or later. Pillow is used to read images the business itself supplies (its logo; images inside PDF quotes it imports), so the risk is low. Recommend **Linux Mint 22** for new installs, and watch for a 12.x security release.
2. **The pilot keys** (licence and release) were made on the build machine. Before selling, make new keys on your own computer, put the public halves in `server/licensing/keys.py`, set the `RELEASE_SIGNING_KEY` secret on GitHub, and rebuild. The build guide has the steps.
3. **Backups are not encrypted.** They're as sensitive as the books. Keep copies on a drive you control. Encrypting backups is a candidate for a later stage.
4. **A licence counts users through the server.** Someone with administrator rights on the server computer could change the app. That's normal for software sold this way; the licence keeps honest customers honest, as intended.
5. **Run `pip-audit` before each release** (`pip install pip-audit && pip-audit -r requirements.txt`) and update pins as needed.
