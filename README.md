# APIK Middleware

A gateway between your applications and your Odoo instances. Odoo keeps its own
users and rights; this service adds what Odoo does not give you for an
integration: one API key per application, per-model rights on that key, an
allowlist of the models an app may touch, and a log of every call.

```
 integrator app ──X-API-Key──▶  /api/app/{app_uuid}/json/2/{model}/{method}
                                      │  checks key, app, model allowlist, rights
                                      ▼
 browser ──▶ web (Vue)  ──▶  api (FastAPI)  ──▶  Odoo (JSON-2 or XML-RPC)
                                      │
                                      ▼
                                 PostgreSQL
```

## What it does

- **Instances.** A user registers an Odoo instance (URL, database, a service
  account's API key). The key is stored encrypted and never shown again.
- **Models.** The instance's models are synchronised; the owner chooses which
  ones apps may use (default: none).
- **Apps and API keys.** An instance has apps, each with a public UUID in its
  URL. An app has API keys; each key gets rights (`read`, `write`, `create`,
  `unlink`, ...) per allowed model. A key is shown once at creation.
- **Gateway.** `POST /app/{app_uuid}/json/2/{model}/{method}` with the header
  `X-API-Key`. It mimics Odoo's JSON-2 API, fails closed before reaching Odoo,
  and answers in Odoo's error shape.
- **Logs.** Every gateway call is logged (metadata only). Per app, a debug mode
  records request and response bodies for 24 hours, encrypted and visible to
  instance admins only. The Logs page filters, searches, charts and exports CSV.
- **Access.** Instance admins and members; members see only their apps' logs.
- **Single sign-on.** Any OpenID Connect provider, configured by environment
  variables. Without a provider, users sign up with a password.
- **Docs.** A built-in API reference page for logged-in users.

## Repository layout

| Folder | Content |
| --- | --- |
| [api/](api/) | FastAPI backend, Alembic migrations, tests. See [api/README.md](api/README.md). |
| [web/](web/) | Vue 3 / PrimeVue interface. See [web/README.md](web/README.md). |
| `.claude/docs/` | Design documents and implementation plans. |
| `dev.sh` | Local dev stack launcher (git-ignored). |
| `odoo-test/` | Local Odoo 18 and 19 for end-to-end checks (git-ignored). |

## Quick start (development)

Requirements: Python >= 3.14 with [uv](https://docs.astral.sh/uv/), Node.js
`^22.18.0 || >=24.12.0`, Docker (for the development PostgreSQL).

```sh
./dev.sh            # database + API on :8000 + UI on :5173, Ctrl+C to stop
```

or by hand:

```sh
cd api && uv run dev        # Postgres container, migrations, API on 127.0.0.1:8000
cd web && npm install && npm run dev   # UI on http://localhost:5173, /api proxied to :8000
```

Tests: `cd api && uv run pytest -v`. Client checks: `cd web && npm run type-check && npm run lint`.

## Deployment

No container images are provided and none are required: you run one ASGI
process, one static site and one PostgreSQL. The recipes below show how to
package them with Docker or Kubernetes. They are examples, not files shipped
with the repository.

### Components, ports and traffic

| Component | Listens on | Exposed to | Role |
| --- | --- | --- | --- |
| Reverse proxy / ingress | 443 (https) | Internet | Terminates TLS, routes `/api` to the API (**prefix stripped**), everything else to the static UI. |
| API (`uv run start`) | **8000** (HTTP, 4 workers) | Proxy only | Backend. Never expose it directly. |
| UI (static files from `npm run build`) | 80 (any static server) | Proxy only | Single-page app: unknown paths must fall back to `index.html`. |
| PostgreSQL >= 13 | **5432** | API only | Needs the `pg_trgm` extension (the DB user must be allowed to create it, or a superuser creates it first). |

Outbound traffic from the API: to each Odoo instance (HTTPS), and to the SSO
provider if any. The API blocks private-address targets unless you list them in
`APP_ODOO_ALLOWED_HOSTS`.

Use **one hostname** for the UI and the API (`https://apik.example.com` and
`https://apik.example.com/api`). The UI calls `/api` on its own origin, the API
has no CORS, and the SSO login cookie requires it.

### Environment variables

All variables belong to the API container. The UI needs none at run time
(`VITE_API_BASE_URL` is a build-time option, default `/api`).

Mandatory in production (the API refuses to start otherwise):

| Variable | What it is for |
| --- | --- |
| `APP_ENV` | Any value but `dev` (for example `production`) turns on the production checks. |
| `APP_ENCRYPTION_KEY` | Fernet key encrypting the Odoo API keys and debug bodies. Generate once, **back it up outside the server**: losing it makes stored keys unreadable. Generate: `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`. |
| `APP_DB_HOST`, `APP_DB_PORT`, `APP_DB_NAME`, `APP_DB_USER` | Where PostgreSQL is. |
| `APP_DB_PASSWORD` | Database password. The default `password` is refused. |

Common optional ones:

| Variable | Default | What it is for |
| --- | --- | --- |
| `APP_DB_SSLMODE` | `disable` | Use `require` or `verify-full` (with `APP_DB_SSLROOTCERT`) when the database is not on a private network. `disable` logs a warning. |
| `APP_PUBLIC_URL` | none | Public root of the UI, no trailing slash. Required for SSO. |
| `APP_API_PREFIX` | `/api` | Prefix your proxy uses for the API. Keep it equal to the proxy rule. |
| `APP_SSO_PROVIDERS` | `[]` | JSON list of OpenID Connect providers. See [api/README.md](api/README.md#single-sign-on-openid-connect). |
| `APP_LOCAL_LOGIN_FALLBACK` | `false` | Keep password login and signup on while SSO is configured. |
| `APP_SESSION_TTL_MINUTES` | `60` | Session lifetime. |
| `APP_ODOO_ALLOWED_HOSTS` | empty | Host names or CIDRs of Odoo instances on private networks that the API may call. |
| `APP_ODOO_TIMEOUT_SECONDS` | `60` | Deadline of one Odoo call. Your proxy read timeout must be higher. |
| `APP_JSON2_MAX_REQUEST_BYTES` | 50 MiB | Largest gateway request. Your proxy body limit must be at least this. |
| `APP_LOG_RETENTION_DAYS` | `180` | How long call metadata is kept. |
| `APP_LOG_PAYLOAD_RETENTION_DAYS` | `7` | How long debug bodies are kept. |
| `APP_TIMEZONE` | `UTC` | Timezone of dates in API answers. |
| `APP_LOG_LEVEL` | `INFO` | Log verbosity. |

The complete list, with every default, is in
[api/README.md](api/README.md#settings). A test keeps that table in sync with
the code. Settings are also read from `/run/secrets` outside dev, so
Docker/Kubernetes secrets mounted there work.

### Health checks

Public, no authentication:

- `GET /health`: liveness (does not touch the database).
- `GET /health/ready`: readiness (`SELECT 1`; 503 when the database is down).

Through the proxy they are `/api/health` and `/api/health/ready`.

### Database migrations

Run `python -m alembic upgrade head` (from `api/`) before starting a new
version, once per deployment, not in every replica. `uv run start` also applies
them at start, which is fine with a single replica. Back up the database before
upgrading. Downgrading the SSO migration deletes users created by SSO; see
[api/README.md](api/README.md#migrations).

### Docker (example)

Build the UI once and serve it with any static server; run the API from a
Python image with uv. Sketch of a `compose.yaml`:

```yaml
services:
  db:
    image: postgres:17
    environment:
      POSTGRES_USER: apik
      POSTGRES_PASSWORD_FILE: /run/secrets/db_password
      POSTGRES_DB: apik
    volumes: [dbdata:/var/lib/postgresql/data]
    secrets: [db_password]
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U apik"]
  api:
    build: ./api            # your own Dockerfile: python:3.14, uv sync --frozen, CMD uv run start
    environment:
      APP_ENV: production
      APP_DB_HOST: db
      APP_DB_USER: apik
      APP_DB_NAME: apik
      APP_DB_SSLMODE: disable      # same private network; use require otherwise
      APP_PUBLIC_URL: https://apik.example.com
    secrets: [db_password, encryption_key]   # also expose them as APP_DB_PASSWORD / APP_ENCRYPTION_KEY
    depends_on: { db: { condition: service_healthy } }
    expose: ["8000"]
  proxy:
    image: nginx:stable      # TLS + the two rules below
    ports: ["443:443"]
    depends_on: [api]
volumes: { dbdata: {} }
```

Proxy rules (nginx syntax):

```nginx
location /api/ {
    proxy_pass http://api:8000/;          # trailing slash strips /api
    client_max_body_size 50m;             # >= APP_JSON2_MAX_REQUEST_BYTES
    proxy_read_timeout 90s;               # > APP_ODOO_TIMEOUT_SECONDS
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto https;
}
location / {
    root /usr/share/nginx/html;           # contents of web/dist
    try_files $uri /index.html;           # single-page app fallback
}
```

### Kubernetes (example)

- **Database:** prefer a managed PostgreSQL, or a StatefulSet with a
  PersistentVolumeClaim. Create the `pg_trgm` extension first if the app user
  is not allowed to.
- **Secret:** one Secret holding `APP_ENCRYPTION_KEY`, `APP_DB_PASSWORD` and
  `APP_SSO_PROVIDERS` (it contains client secrets); inject it with `envFrom`.
- **ConfigMap:** the non-secret `APP_*` variables from the tables above.
- **Migration Job:** a Job (or Helm pre-upgrade hook) running
  `python -m alembic upgrade head` with the API image, before the Deployment
  rolls out.
- **API Deployment:** container port `8000`, `replicas` as needed (the
  maintenance loop uses a database advisory lock, so replicas are safe),
  probes below.
- **UI:** a Deployment of any static server image holding `web/dist`, port `80`.
- **Service and Ingress:** one host, TLS. Route `/api` to the API Service with
  the prefix stripped, `/` to the UI Service. Raise the ingress body limit and
  read timeout like the nginx rules above.

```yaml
# API container, relevant fields
ports: [{ containerPort: 8000 }]
envFrom: [{ configMapRef: { name: apik-config } }, { secretRef: { name: apik-secrets } }]
livenessProbe:  { httpGet: { path: /health,       port: 8000 }, periodSeconds: 10 }
readinessProbe: { httpGet: { path: /health/ready, port: 8000 }, periodSeconds: 10 }
```

ingress-nginx annotations for the API path:

```yaml
nginx.ingress.kubernetes.io/rewrite-target: /$2
nginx.ingress.kubernetes.io/proxy-body-size: "50m"
nginx.ingress.kubernetes.io/proxy-read-timeout: "90"
# path: /api(/|$)(.*)   pathType: ImplementationSpecific
```

### Security notes

- Terminate https at the proxy and keep the API off the public network.
- Keep `APP_LOGIN_RESPONSE_TIME_MS` above 0 (it hides whether a username exists).
- With SSO, only configure providers that really verify emails and leave
  `APP_LOCAL_LOGIN_FALLBACK` off. Details in
  [api/README.md](api/README.md#single-sign-on-openid-connect).
- Never put `.env` files or secrets in an image or in git.

## Releases

Versions follow SemVer, changes are in [api/CHANGELOG.md](api/CHANGELOG.md),
releases are annotated tags (`v1.0.0`).
