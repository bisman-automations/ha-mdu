# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.1.7] - 2026-12-04

### Security

- **Account and service numbers stay out of the log.** When a service's usage couldn't be read, or a closed service was skipped, the log named the service by its agreement number, and debug logging also showed the account number on every refresh and the raw portal answer when usage history was missing. Log lines now name a service by its type and a short tag that tells services apart without revealing them. Diagnostics already left these numbers out.

## [1.1.6] - 2026-11-27

### Changed

- **Faster Home Assistant startup.** The latest figures from the portal are saved, so after a restart the sensors show them straight away and the integration checks the portal in the background instead of making Home Assistant wait. A rejected password still asks you to sign in again. The first setup works as before.
- **Tries again sooner.** If the portal can't be reached, the next try is in 30 minutes instead of 12 hours.

## [1.1.5] - 2026-11-22

### Fixed

- **Usage sensors appear without a restart.** If MDU couldn't send a service's usage when Home Assistant started, or a new service is added to your account, its usage sensor now appears on the next update instead of only after a restart.

### Changed

- **Less work when nothing changed.** When an update brings back the same figures as the last one, the sensors and the Energy dashboard statistics are left as they are instead of being written again.

## [1.1.4] - 2026-11-21

### Changed

- **Ruff 0.17.6.** Linting uses the current Ruff release. Nothing changes for you.

## [1.1.3] - 2026-11-13

### Fixed

- **Today is Home Assistant's today.** Usage is read using Home Assistant's time zone instead of the computer's, so the current month is right near midnight.

### Changed

- **Smoother updates.** Each kind of entity now tells Home Assistant how many updates it can take at once, as Home Assistant recommends. Nothing changes in how anything looks or works.

## [1.1.2] - 2026-11-10

### Changed

- **Install from the Marketplace by searching for Montana-Dakota Utilities.** Home Assistant 2026.11 renames HACS to the Marketplace, so the install steps start by searching the Marketplace. Searching HACS stays for Home Assistant 2026.10 and older, and adding the repository as a custom repository remains the fallback.
- **Ruff 0.17.4.** Linting uses the current Ruff release.

## [1.1.1] - 2026-10-30

### Changed

- **Install from the Marketplace.** The README now explains how to install from the Marketplace that replaces HACS in Home Assistant 2026.11, with its own button. The HACS steps stay for Home Assistant 2026.10 and older, and an install you already have moves over by itself.

## [1.1.0] - 2026-10-30

### Added

- **Reconfigure** an account to change its MDU username or password. The new sign-in must still reach the same account, so your sensors and Energy dashboard history are kept.

### Changed

- **Requires Home Assistant 2026.8 or newer.**
- The integration icon has a dark-mode version.
- The README follows the same layout as the other bisman-automations integrations: a button that opens it in HACS, a button that starts setup, and troubleshooting steps for debug logs and diagnostics.
- The changelog no longer keeps an Unreleased section, and the agent notes follow the updated shared release rules.

## [1.0.1] - 2026-10-18

### Changed

- The HACS check now runs every validation, including the brand icon, so the integration can be listed in the HACS catalog.
- Statistics always use the current recorder metadata (`mean_type`,
  `unit_class`). The fallback for Home Assistant versions older than the
  minimum used the `has_mean` form that Home Assistant 2026.11 removes.
- Tests run on Python 3.13 and 3.14, so CI covers current Home Assistant
  releases (newer test packages need Python 3.14).
- Portal tests use a fake MDU portal on a local test server instead of the
  `aioresponses` library, which doesn't work with aiohttp 3.14 (shipped with
  Home Assistant 2026.10). Cookies and redirects are now exercised over real
  HTTP, including a regression test for unquoted session cookies.

## [1.0.0] - 2026-10-09

First stable release, checked against a real MDU account.

### Added

- Last payment amount and Last payment date sensors (the latest completed
  payment).
- Autopay and Budget Pay binary sensors (diagnostic).
- A monthly bill cost statistic (`mdu:<account>_bill_cost`, USD) for the
  Energy dashboard's cost tracking.
- Download diagnostics, with credentials, cookies, account and service
  numbers and addresses removed.
- Icons: a flame for gas usage, a bolt for electric, and icons for the
  billing sensors.

### Fixed

- Last bill amount showed $0 once the bill was paid, and Amount due showed
  Unknown. MDU's account-level figure is what's still owed on the last bill,
  and it has no account-wide amount due; both now come from the latest bill.
- Closed services (an old address, for example) no longer get usage sensors
  or statistics.

## [0.1.5] - 2026-10-09

### Fixed

- Sign-in failed for everyone ("MDU rejected the username or password", or
  an empty page in the logs). aiohttp wraps cookie values containing `=` in
  quotes when sending them back, so the portal didn't recognize its own
  session cookie and dropped the sign-in. Cookies are now sent exactly as the
  portal set them.
- The sign-in form also carries its security token as a header, the way the
  portal's own pages send it.
- Service addresses no longer include the portal's trailing padding.

## [0.1.4] - 2026-10-09

### Changed

- If sign-in still can't be understood, the log includes the response
  headers (cookie names only, never values) and the follow-up page.

### Fixed

- The portal can answer the sign-in form with an empty page. The integration
  now does what a browser would: follows a `Refresh` or `Location` header if
  there is one, otherwise loads the next page, and decides from there whether
  sign-in worked, needs a security code, or was refused.

## [0.1.3] - 2026-10-09

### Changed

- The sign-in form is posted with the `Origin` and `Referer` headers a browser
  sends, in case the portal or its firewall refuses posts without them.
- When sign-in ends on a page the integration doesn't recognise, the log says
  the HTTP status, the redirects taken, and the page's title and opening text.

## [0.1.2] - 2026-10-09

### Changed

- Sign-in problems during setup are logged as warnings with the reason, so
  they show in Home Assistant's logs without debug logging.

### Fixed

- The integration closed its Home Assistant HTTP session, which also shut
  down the connection pool Home Assistant shares between integrations. Later
  sign-in attempts then failed with "Couldn't reach MDU" until a restart.
  Sessions are now detached, as Home Assistant requires.

## [0.1.1] - 2026-10-09

### Fixed

- Sign-in is judged by what the session can do (load the account list, or
  answer the MFA check) instead of only by the address it lands on. A page the
  integration doesn't recognize is reported as a connection problem, not a
  wrong password.
- The portal's trusted-device cookie (`mfa-token`) is always kept, so a
  verified connection isn't asked for a code again.

## [0.1.0] - 2026-10-09

### Added

- First release. Signs in to MDU Online Account Services, with support for
  security codes by email or text (the connection is then trusted, so codes
  aren't asked for again).
- Account sensors: account balance, amount due, last bill amount, due date and
  last bill date.
- Usage sensors for each electric (kWh) and gas (GJ, converted from
  dekatherms) service, showing the most recent billed month.
- Monthly long-term statistics for each service, for the Energy dashboard.
- Reauthentication when the password changes or MDU asks for a new code.

[1.1.7]: https://github.com/bisman-automations/ha-mdu/compare/v1.1.6...v1.1.7
[1.1.6]: https://github.com/bisman-automations/ha-mdu/compare/v1.1.5...v1.1.6
[1.1.5]: https://github.com/bisman-automations/ha-mdu/compare/v1.1.4...v1.1.5
[1.1.4]: https://github.com/bisman-automations/ha-mdu/compare/v1.1.3...v1.1.4
[1.1.3]: https://github.com/bisman-automations/ha-mdu/compare/v1.1.2...v1.1.3
[1.1.2]: https://github.com/bisman-automations/ha-mdu/compare/v1.1.1...v1.1.2
[1.1.1]: https://github.com/bisman-automations/ha-mdu/compare/v1.1.0...v1.1.1
[1.1.0]: https://github.com/bisman-automations/ha-mdu/compare/v1.0.1...v1.1.0
[1.0.1]: https://github.com/bisman-automations/ha-mdu/compare/v1.0.0...v1.0.1
[1.0.0]: https://github.com/bisman-automations/ha-mdu/compare/v0.1.5...v1.0.0
[0.1.5]: https://github.com/bisman-automations/ha-mdu/compare/v0.1.4...v0.1.5
[0.1.4]: https://github.com/bisman-automations/ha-mdu/compare/v0.1.3...v0.1.4
[0.1.3]: https://github.com/bisman-automations/ha-mdu/compare/v0.1.2...v0.1.3
[0.1.2]: https://github.com/bisman-automations/ha-mdu/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/bisman-automations/ha-mdu/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/bisman-automations/ha-mdu/releases/tag/v0.1.0
