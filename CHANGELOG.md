# Change Log

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](http://keepachangelog.com/)
and this project adheres to [Semantic Versioning](http://semver.org/).

## [In Development] - Unreleased

### Fixed

- New account Discord ping no longer gets stuck on an account without a main character (e.g. a placeholder account), which logged an error twice an hour. Accounts still without a main an hour after joining are skipped; newer ones are retried, as AA sets the main just after creating the account.
- New account Discord ping no longer marks an account as done when Discord rejects the message (e.g. rate limited) or the request fails; it stops and retries that account next run. Webhook requests now have a timeout.

## [0.0.2] - 2024-05-24

### Added

- Settings pages for all settings

### Fixed

- Omega Time page would never have worked

## [0.0.1] - 2023-04-18

### Added

- Initial version
