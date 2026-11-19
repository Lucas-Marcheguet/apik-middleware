# apik-middleware-ui

Web interface for the users of [apik-middleware](../apik-middleware): sign up / sign in,
and self-service management of Odoo instances, their apps and the apps' API keys.

Stack: Vue 3 + Vite + TypeScript, Vue Router, Pinia, [PrimeVue 4](https://primevue.org) (Aura theme, MIT; PrimeVue 5 is under a commercial license).

## Features

| Screen | API endpoints |
| --- | --- |
| Sign in / sign up / sign out | `POST /auth/login`, `POST /auth/signup`, `POST /auth/logout` |
| Profile | `GET /auth/me` |
| Instances (list, create, edit, delete) | `/instances`, `/instances/{id}` |
| Instance apps (list, create, rename, enable/disable, delete) | `/instances/{id}/apps[/{app_id}]` |
| App API keys (list, generate, revoke) | `/instances/{id}/apps/{app_id}/api-keys[/{key_id}]` |

Notes:

- The Odoo API key of an instance is write-only: it is never displayed, and leaving the field
  empty when editing keeps the current key.
- A generated app API key is shown **once**, right after creation. It cannot be retrieved later.
- The session token is kept in `localStorage` until it expires (`APP_SESSION_TTL_MINUTES` on the
  API side). A 401 from the API sends the user back to the sign-in page.

TODO (no API endpoint yet): user administration (list / edit / delete users), profile edition,
password change, password policy.

## Development

Requirements: Node.js `^22.18.0 || >=24.12.0`, and the API running locally
(`uv run dev` in `../apik-middleware`, listening on `http://127.0.0.1:8000`).

```sh
npm install
npm run dev
```

The API has no CORS configuration, so in development the UI calls it through the Vite proxy:
`/api/*` is forwarded to the API with the `/api` prefix removed. Set `API_PROXY_TARGET` to
proxy to another address:

```sh
API_PROXY_TARGET=http://127.0.0.1:9000 npm run dev
```

## Configuration

| Variable | Used at | Default | Description |
| --- | --- | --- | --- |
| `VITE_API_BASE_URL` | build time | `/api` | Base URL of the API, as called by the browser. |
| `API_PROXY_TARGET` | `npm run dev` | `http://127.0.0.1:8000` | Where the dev proxy forwards `/api`. |

In production, either serve the UI and the API on the same origin with a reverse proxy routing
`/api` to the API (stripping the prefix), or set `VITE_API_BASE_URL` to the API URL and enable
CORS on the API (TODO: not implemented in apik-middleware).

The app page sends integrators through this proxy (`<origin>/api/app/...`): set the reverse
proxy's request body limit on `/api` to at least `APP_JSON2_MAX_REQUEST_BYTES` (default 50 MB).
Otherwise a proxy limit (nginx defaults to 1 MB) answers 413 in HTML before the middleware does.

## Scripts

```sh
npm run dev         # dev server with hot reload
npm run build       # type-check + production build (dist/)
npm run type-check  # vue-tsc
npm run lint        # oxlint + eslint (with --fix)
```

## Project layout

```
src/
  api/          HTTP client (fetch + bearer token) and one module per API resource
  stores/       Pinia stores (auth session)
  router/       routes and the authentication guard
  layouts/      AppLayout: side menu + header for authenticated pages
  views/        pages (login, signup, instances, instance, app, profile)
  components/   form dialogs (instance, app, API key creation)
  utils/        error notification, date formatting
```
