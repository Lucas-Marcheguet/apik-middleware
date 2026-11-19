# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.0.0] - 2026-11-18

### Added

- Lot 1: instance and app roles and member management (add, change and remove
  members, with visibility rules for every user-side route).
- Lot 2: Odoo adapters over XML-RPC and JSON-2, and a per-instance model
  catalogue synchronised from Odoo, with manually added models.
- Lot 3: per-key model rights for API keys (with copy from another key of the
  app) and instance-level allowed models for apps.
- Lot 4: JSON-2 endpoint for apps at `/app/{app_uuid}/json/2/...`, with
  JSON-2 error shapes; the API key must match the app.
- Lot 5: call logs for every gateway call (monthly-partitioned table, search,
  browse and export), a per-app 24 h debug mode recording encrypted bodies,
  daily log maintenance (partitions ahead, retention, payload purge) and log
  statistics for the logs dashboard.
- Private API reference page for the apps' JSON-2 endpoint (OpenAPI, shown with
  Scalar), served to logged-in users only.
- UI rework: full-width layout, global Logs page with KPIs, instance
  sub-navigation and Models and Access sections.
- OpenID Connect single sign-on with any provider configured through
  `APP_PUBLIC_URL` and `APP_SSO_PROVIDERS`.
- Production startup checks (missing `APP_ENCRYPTION_KEY`, default database
  password, SSO without `APP_PUBLIC_URL` and disabled login timing protection
  are refused; `APP_DB_SSLMODE=disable` logs a warning).
- Health endpoints `GET /health` and `GET /health/ready`.
- Deployment documentation in the README.

### Changed

- With an SSO provider configured, password login and signup are disabled
  unless `APP_LOCAL_LOGIN_FALLBACK` is set.
- The per-instance log routes are replaced by the global `/logs` routes.
- FastAPI's own documentation pages are turned off.

### Security

- Fail-closed gateway: an unknown or unavailable model, a model the instance
  does not allow, a missing right, a revoked or expired key or a disabled app
  is rejected before Odoo is contacted.
- SSRF guard on outbound Odoo calls (private addresses blocked, operator
  exceptions through `APP_ODOO_ALLOWED_HOSTS`).
- Debug request and response bodies are encrypted at rest and purged after
  `APP_LOG_PAYLOAD_RETENTION_DAYS`.
