# Changelog

## 0.26.0 (January 2, 2027)

- New: **File > Preferences…** for the theme (light, dark or the computer's), text size, list spacing, row shading, grid lines and opening maximised.
- Payslips and the pay run show the hours worked in the pay period.
- Payslips no longer show year-to-date pay.
- Uninstalling removes all company files and data but keeps the backups.
- Build: Linux and Windows have separate GitHub workflows.
- The Linux `.deb` now carries its own Python and PostgreSQL, like the Windows installer: it installs without internet. Existing companies are moved into the app's own database.

## 0.25.0 (December 30, 2026)

Add-on access (API keys, webhooks, developer guide) and industry setups.

### Fixed (December 30, 2026)

- Windows: a new install can now set up its database.
- Windows: setup no longer leaves files in the data folder that can't be opened.
- Windows: a second company can now be created.
- Windows: a failed database setup is logged, and a silent install ends with an error code instead of waiting.
- Windows: uninstalling removes the database service if the first attempt leaves it behind.
- Windows: cancelling an update download no longer fails.
- Releases signed on a Windows computer are now accepted by the app.
- Creating a company is allowed more time on slow computers.

### Build and tests

- The Windows installer test gives up on a stuck setup and keeps its logs.
- Build jobs stop after 45 minutes.
- The tests pass on Linux and on Windows.
