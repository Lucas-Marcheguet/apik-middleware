# APIK Middleware API (backend)

Part of the [APIK Middleware](../README.md) repository; deployment recipes for
Docker and Kubernetes are in the [root README](../README.md#deployment).

FastAPI service that sits between apps and Odoo instances: users, instances,
apps, API keys with per-model rights, a JSON-2 gateway for apps and call logs.

No container images are provided: no Dockerfile, no production compose file.
You run the backend yourself (`uv run start`, or any ASGI process manager
running `main:app` from `src/`).

## Development

```
uv run dev
```

Starts the Postgres container, generates `APP_ENCRYPTION_KEY` into `.env` if it
is missing, applies the migrations and runs the API with auto-reload on
`127.0.0.1:8000`. `uv run dev` sets `APP_ENV=dev`.

Tests: `uv run pytest -v`.

## Deployment

### Requirements

- Python >= 3.14 and [uv](https://docs.astral.sh/uv/).
- PostgreSQL >= 13 with the `pg_trgm` extension. The migrations run
  `CREATE EXTENSION IF NOT EXISTS pg_trgm`; the database user needs the right
  to create it (or a superuser creates it beforehand).
- A reverse proxy terminating https (see below).

### Production mode and startup checks

Every `APP_ENV` value except `dev` is production. In production the start is
refused, with a message that never prints a secret, when:

- `APP_ENCRYPTION_KEY` is missing;
- `APP_DB_PASSWORD` is the default `password`;
- `APP_LOGIN_RESPONSE_TIME_MS` is 0 (login timing protection disabled);
- SSO providers are set without `APP_PUBLIC_URL`.

A warning is logged once at start (no refusal) when `APP_DB_SSLMODE=disable`.
Settings are read from the environment, from `.env`, and (outside dev) from
`/run/secrets`.

### Settings

All settings are environment variables. Defaults come from `src/config/settings.py`.

| Variable | Default | Meaning |
| --- | --- | --- |
| `APP_DB_USER` | `user` | PostgreSQL user. |
| `APP_DB_PASSWORD` | `password` | PostgreSQL password. The default is refused in production. |
| `APP_DB_HOST` | `localhost` | PostgreSQL host. |
| `APP_DB_PORT` | `5432` | PostgreSQL port. |
| `APP_DB_NAME` | `middleware` | PostgreSQL database name. |
| `APP_DB_SSLMODE` | `disable` | One of `disable`, `allow`, `prefer`, `require`, `verify-ca`, `verify-full`. `disable` logs a warning in production. |
| `APP_DB_SSLROOTCERT` | none | CA file; required (must exist) for `verify-ca` and `verify-full`. |
| `APP_LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` or `CRITICAL`. |
| `APP_SESSION_TTL_MINUTES` | `60` | Lifetime of a user session. |
| `APP_LOGIN_RESPONSE_TIME_MS` | `500` | Every login answers in at least this time, so the response time does not reveal whether a username exists. Keep it above the real worst-case login duration. 0 is refused in production. |
| `APP_TIMEZONE` | `UTC` | IANA timezone used to render datetimes in API responses. Storage stays in UTC. |
| `APP_ODOO_TIMEOUT_SECONDS` | `60` | Overall deadline of one Odoo HTTP call (also used for SSO provider calls). |
| `APP_ODOO_MAX_RESPONSE_BYTES` | `52428800` (50 MiB) | Largest accepted Odoo answer. |
| `APP_ODOO_ALLOWED_HOSTS` | empty | Comma-separated host names and/or CIDR networks exempted from the private-address block on outbound Odoo calls. |
| `APP_JSON2_MAX_REQUEST_BYTES` | `52428800` (50 MiB) | Largest request body accepted by the JSON-2 endpoint (413 beyond). |
| `APP_LOG_RETENTION_DAYS` | `180` | Call log metadata is kept this many days. |
| `APP_LOG_PAYLOAD_RETENTION_DAYS` | `7` | Request/response bodies recorded in an app's debug window are purged after this many days. |
| `APP_LOG_QUERY_TIMEOUT_MS` | `30000` | A logs query (search, stats, export) running longer is cancelled and answered with 503. |
| `APP_PUBLIC_URL` | none | Browser-facing root of the UI, no trailing slash. Required when an SSO provider is set. |
| `APP_API_PREFIX` | `/api` | Prefix under which the proxy exposes the API; used to build the SSO callback URL. |
| `APP_SSO_PROVIDERS` | `[]` | JSON list of OpenID Connect providers (see SSO). |
| `APP_LOCAL_LOGIN_FALLBACK` | `false` | Keeps password login and signup on when SSO providers are configured. |
| `APP_ENCRYPTION_KEY` | none | Fernet key encrypting instance API keys and debug bodies. Required in production. `ENCRYPTION_KEY` (unprefixed) is still accepted. |

`APP_ENV` is not a setting field: it only selects dev (`dev`) or production
(anything else, including unset).

Generate a key with:

```
uv run python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

### Back up APP_ENCRYPTION_KEY

Losing or changing `APP_ENCRYPTION_KEY` makes every already-encrypted value
(Odoo instance API keys, debug bodies) unreadable. Store a copy outside the
server, separate from the database backups.

### Migrations

Run before each start of a new version:

```
uv run python -m alembic upgrade head
```

(`uv run start` also applies them at start.) This covers every migration,
including the SSO ones.

Downgrading the SSO migration (`d9e3f5a72b18`) deletes every user that has no
password (users created by SSO). Through `ON DELETE CASCADE` this also deletes
their sessions, identities, instance memberships and app memberships. Back up
the database first, and before rolling back either set passwords for those
users or disable SSO.

### Reverse proxy

- Terminate https at the proxy; do not expose the backend port directly.
- Route `/api` to the backend **stripping the prefix** (the backend serves
  `/auth/...`, `/instances/...`, `/app/{app_uuid}/json/2/...`, with no `/api`).
  Keep `APP_API_PREFIX` equal to the prefix the proxy uses.
- Serve the built client for every other path.
- Set the request body limit to at least `APP_JSON2_MAX_REQUEST_BYTES`
  (nginx: `client_max_body_size`), and a read timeout above `APP_ODOO_TIMEOUT_SECONDS`.

### Health endpoints

Public, no authentication, no data and no version string. They do not expose
the API docs (FastAPI's own docs are off; the API reference is for logged-in
users only).

- `GET /health` answers 200 `{"status":"ok"}` without touching the database
  (liveness).
- `GET /health/ready` runs `SELECT 1`: 200 `{"status":"ready"}`, or 503
  `{"status":"unavailable"}` when the database fails (readiness).

Behind the proxy they are at `/api/health` and `/api/health/ready`. Requests to
`/health*` are logged at DEBUG level only.

### Log retention

Call logs live in a monthly-partitioned table maintained daily by the backend:
partitions are created ahead, metadata older than `APP_LOG_RETENTION_DAYS` is
dropped, and debug-window bodies older than `APP_LOG_PAYLOAD_RETENTION_DAYS` are
purged. Size the database for `APP_LOG_RETENTION_DAYS` of traffic.

### Single sign-on (OpenID Connect)

Any OpenID Connect provider is configured through `APP_PUBLIC_URL` and
`APP_SSO_PROVIDERS`, with no code change. SAML is not supported. The callback
URL to allow at the provider is:

```
{APP_PUBLIC_URL}{APP_API_PREFIX}/auth/sso/{id}/callback
```

Each provider has `id` (`^[a-z0-9-]{1,32}$`, unique), `name`, `issuer` (https;
plain http only on a loopback host), `client_id`, `client_secret` and optional
`scopes` (default `openid email profile`). An invalid value stops the start.

Google (callback `https://apik.example.com/api/auth/sso/google/callback`):

```
APP_PUBLIC_URL=https://apik.example.com
APP_SSO_PROVIDERS=[{"id":"google","name":"Google","issuer":"https://accounts.google.com","client_id":"<id>.apps.googleusercontent.com","client_secret":"<secret>"}]
```

Keycloak (callback `https://apik.example.com/api/auth/sso/keycloak/callback`):

```
APP_PUBLIC_URL=https://apik.example.com
APP_SSO_PROVIDERS=[{"id":"keycloak","name":"Company SSO","issuer":"https://sso.example.com/realms/main","client_id":"apik","client_secret":"<secret>"}]
```

Behaviour and caveats:

- As soon as one provider is configured, password login and signup are off.
  `APP_LOCAL_LOGIN_FALLBACK=true` keeps them on; leave it off unless needed.
- The first SSO login creates an account. A provider-reported **verified**
  email equal to an existing account's email links the identity to that
  account; an unverified email never links and creates nothing.
- Every configured provider is trusted to verify emails for account linking.
  Only configure providers that send a truthful `email_verified` (providers
  that omit it, such as Azure-style ones, fail closed).
- Linking by verified email can pre-hijack an account created locally with
  someone else's unverified email. Keep `APP_LOCAL_LOGIN_FALLBACK` off and
  signup closed, and review existing accounts' emails before enabling SSO.
- Any account at a configured public provider (for example any Google account)
  can create a user: there is no allowed-domain or email restriction (a
  possible follow-up setting). Prefer a provider scoped to your organisation.
- The client secret is sent to the token endpoint named in the provider's
  discovery document. Discovery is fetched at every login start and callback
  (not cached). The HTTP client ignores proxy environment variables
  (`HTTP_PROXY`, `HTTPS_PROXY`): corporate proxies are not supported.
- The callback sets a short-lived `sso_binding` cookie (browser binding against
  login CSRF): the browser must reach the API through the same public host as
  the UI.
- Users created by SSO have no password and cannot use password login.

### Release checklist

1. `uv lock --check` (the lock file must match `pyproject.toml`).
2. `uv run pytest -v` (full suite).
3. Build the client (`npm run build` in `web/`).
4. `uv run python -m alembic upgrade head` on the target database.
5. Tag the release (`git tag -a v1.0.0`), after merging.
