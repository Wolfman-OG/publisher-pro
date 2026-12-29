# Stage 13: Release 1 (version 0.14.0, release candidate)

This is the release candidate for pilots. After the pilots (docs/pilot_plan.md) and with your own signing keys, it becomes **1.0.0**.

## Licences (as you chose)

- **Bought once, updates for life, counted by people signed in at the same time**, across every company on the server. Licences never expire.
- **Trial**: 30 days with every feature and up to 3 people at once. In the last week, and after it ends, a reminder bar appears (with **Not now**). **Nothing is ever locked.**
- **Help > Licence** shows the licence and who is signed in. An administrator can enter a key (pasted, or from a `.licence` file), sign out a computer left on, or remove the licence.
- When every place is taken, the next person's login says who is signed in. The same person on two computers counts once, and a closed app stops counting after a few minutes.
- **Licence keys** are signed text blocks (Ed25519). Changing anything in one, such as the number of users, makes it invalid. Make them with `tools/make_license.py issue --key … --licensee "…" --users 3`.

## Updates

- The app checks **GitHub Releases** when it starts (this can be turned off) and on **Help > Check for Updates**. A newer version shows **Update … available** in the status bar.
- An update is offered only if its **SHA256SUMS is signed** with a key the app ships with. The downloaded `.deb` must match its checksum before Linux Mint's own installer (Captain, or GDebi) opens it, asking for the computer's password. No terminal.
- `scripts/sign_release.py` signs a release. `.github/workflows/release.yml` now signs it with the `RELEASE_SIGNING_KEY` secret and attaches `SHA256SUMS` and `SHA256SUMS.sig`.

## Documents and support

- **Licence agreement** (`LICENSE_AGREEMENT.txt`): a plain-language **draft** for a perpetual licence under Jamaican law, with placeholders for your business name. **Have an attorney review it before selling.** It is accepted in the setup wizard and shown in Help > About.
- **Third-party notices** (`THIRD_PARTY_NOTICES.txt`): made automatically at each build from the bundled packages (41 open-source packages with their licence texts, and notes for the LGPL ones). Shown in Help > About and installed in `/usr/share/doc/publisher-pro/`.
- **Help > Save Diagnostics** saves a zip for support: versions, system details, server settings, record counts and the end of the server log. No names, amounts or passwords.
- The user guide has a new chapter, **Licence, updates and support**, with 8 screenshots. Getting started and Troubleshooting are updated.

## Security review (docs/security_review.md)

- All 217 API routes were checked to need a login, except the five that can't (health, first setup, log in, the company list for the login screen). This is a test now.
- **Fixed**: requests over 512 MB are refused before they're read.
- **Fixed**: Pillow had 43 known vulnerabilities. Mint 22 and LMDE 7 now get Pillow 13.0.0. Mint 21's Python 3.10 can't run Pillow 13, so it keeps 12.3.0 (low risk: it only reads the business's own images). Mint 22 is recommended for new installs.
- Checked: passwords (Argon2), tokens (only hashes stored), lockout after 5 failures, SQL, the commands the app runs, file permissions, TLS, licence and update signatures.

## Large-data tests (docs/performance.md)

- Two years of a busy shop: 1,000 customers, 300 items, 6,000 invoices, 4,000 payments, 1,500 bills and 30,500 ledger lines.
  - Every screen and report tested opens in well under a second, except **Sales by customer (two years)** and the **GCT summary**, at about 1 second.
  - Saving an invoice takes 31 ms.
- **Fixed** two slow spots found this way:
  - **Invoice list**: 2.0 s → 0.3 s.
  - **General ledger**: 2.5 s → 0.3 s.
  - Both were fetching each line's document separately.
- A QuickBooks company with 9,000+ transactions imports in 16 seconds.

## Important

- **Your own keys before selling.** The `pilot` licence and release keys were made on the build machine. The pilot licence-signing key is delivered separately so you can issue pilot licences now. Before 1.0.0, make your own keys on your computer and rebuild; the build guide lists the steps.
- `UPDATE_REPO` is set to `Wolfman-OG/publisher-pro`. Change it in `shared/release.py` if the repository has another name.
- Pilots are for you to run with real businesses; the plan and a feedback form are in `docs/pilot_plan.md`.

## Upgrading

Install over 0.13.0. There's no database change in this stage. Existing installs start their 30-day trial from the upgrade, so enter a licence key to remove the reminder.

## Checks

- 189 automated tests pass on Python 3.13 and on Python 3.10 (Mint 21), using the wheels bundled in the package. The large-data tests also pass.
- A real install of 0.13.0 with data was upgraded to 0.14.0. A pilot licence was entered and the user limit checked on the installed server, then the package was purged.
