# 16a: Publisher Pro, and getting ready for GitHub (0.23.0)

## The name

The app is now **Publisher Pro** everywhere: the menu entry, window titles, login, forms, PDFs, the user guide,
the installer and the documents. Behind the scenes:

| Was | Now |
| --- | --- |
| package `accounting-app` | `publisher-pro` (Conflicts/Replaces/Provides `accounting-app`) |
| `/opt`, `/var/lib`, `/var/log`, `/var/backups`, `/etc` `.../accounting-app` | `.../publisher-pro` |
| system and database account `accounting-app` | `publisher-pro` |
| main database `accounting_app` | `publisher_pro` (other companies' databases keep their names) |
| service `accounting-api` | `publisher-pro-api` |
| commands `accounting-app`, `accounting-server` | `publisher-pro`, `publisher-pro-server` |
| environment variables `ACCOUNTING_*` | `PUBLISHER_PRO_*` |
| update repository `Wolfman-OG/accounting-app` | `Wolfman-OG/publisher-pro` |

Licence keys made before the rename (product `accounting-app`, "ACCOUNTING APP LICENCE" markers) are still accepted.

## Installing over Accounting App

When `publisher-pro` is installed over `accounting-app`, dpkg runs the new package's `preinst` first, then removes the
old package, whose removal script deletes everything it made. Before that happens, `preinst`:

1. stops the old service;
2. makes a safety copy of every company database (`pg_dump`), later moved to
   `/var/backups/publisher-pro/before-rename-<date>/`; if a copy fails, nothing is changed and the install stops;
3. renames the database account to `publisher-pro` and the main database to `publisher_pro`, so the old removal
   script finds none of its databases to delete;
4. moves the data, log, backup and settings folders and updates `server.conf`;
5. moves each person's settings (`~/.config`, `~/.local/state`).

`postinst` then hands the moved files to the new `publisher-pro` account, fixes the network-sharing certificate key's
group, and reopens the firewall port if network sharing was on (the old removal closes it).

The order (new `preinst`, then old `postrm remove`) was checked with test packages, and the whole move was tested by
installing 0.22.0 with two companies, a backup and a licence, then installing 0.23.0 over it with `dpkg -i` and with
`apt install`.

## For GitHub

- `README.md` rewritten for the repository: features, install, upgrading from Accounting App, building, releasing.
- `scripts/setup_keys.py`: makes your licence and release signing keys in `~/publisher-pro-keys` (refusing to save
  them inside the repository or overwrite existing ones), writes the public halves into `server/licensing/keys.py`,
  and with `--drop-pilot` stops accepting the pilot keys. Then `gh secret set RELEASE_SIGNING_KEY < ~/publisher-pro-keys/release.key`.
- `.gitignore` also excludes `*.licence` and `*.dump`.
- Customer licence ids now start `PP-`.

## Tests

- `tests/test_setup_keys.py`: the keys are made, saved privately, written to keys.py, and sign and verify.
- `tests/test_packaging_data.py` (from 0.22.0's fix) keeps every data file in the package.
