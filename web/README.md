# APIK Middleware web interface

The browser interface of [APIK Middleware](../README.md): Vue 3, Vite,
TypeScript, Vue Router, Pinia and [PrimeVue 4](https://primevue.org) (Aura
theme, MIT; PrimeVue 5 is under a commercial licence). The API reference page
uses `@scalar/api-reference` (pinned to 1.80.x). There is no chart library: the
charts and the JSON viewer are in-house SVG/Vue components.

## Screens

| Route | What it does |
| --- | --- |
| `/login`, `/signup` | Password sign-in and sign-up, or the SSO buttons when providers are configured (`GET /auth/providers`). Sign-up is hidden when SSO replaces passwords. |
| `/login/sso` | Receives the SSO session token from the URL fragment and starts the session. |
| `/instances` | List, create, edit and delete Odoo instances. |
| `/instances/:id` | Instance workspace with four sections: **Apps**, **Models** (sync the Odoo model list, choose the models apps may use), **Access** (admins and members), **Settings**. |
| `/instances/:id/apps/:appId` | One app: public URL, debug mode, API keys and their per-model rights. |
| `/logs` | Every gateway call you can see: filters kept in the URL, quick search, KPI tiles and chart, docked detail panel (bodies when debug was on), CSV export. Keyboard: `j`/`k` or the arrows move, `Esc` closes. |
| `/docs/api` | Built-in API reference, full width, no data sent to third parties. |
| `/profile` | Current user. |

Notes:

- The Odoo API key of an instance is write-only: it is never displayed, and an
  empty field when editing keeps the current key.
- An app API key is shown once, at creation.
- The session token lives in `localStorage` until it expires (API setting
  `APP_SESSION_TTL_MINUTES`). A 401 sends the user back to the sign-in page.
- Roles only change what is shown; the API enforces every right.

## Development

Requirements: Node.js `^22.18.0 || >=24.12.0` and the API running on
`http://127.0.0.1:8000` (`uv run dev` in `../api`, or `../dev.sh` for both).

```sh
npm install
npm run dev          # http://localhost:5173
```

The API has no CORS, so in development the UI calls it through the Vite proxy:
`/api/*` is forwarded with the `/api` prefix removed. Point it elsewhere with:

```sh
API_PROXY_TARGET=http://127.0.0.1:9000 npm run dev
```

## Scripts

```sh
npm run dev          # dev server with hot reload
npm run build        # type-check + production build into dist/
npm run preview      # serve dist/ locally
npm run type-check   # vue-tsc
npm run lint         # oxlint + eslint (with --fix)
```

## Configuration

| Variable | Used at | Default | Meaning |
| --- | --- | --- | --- |
| `VITE_API_BASE_URL` | build time | `/api` | Base URL of the API as the browser calls it. |
| `API_PROXY_TARGET` | `npm run dev` | `http://127.0.0.1:8000` | Target of the dev proxy. |

## Production

`npm run build` produces static files in `dist/`; serve them with any static
server. Requirements:

- Serve the UI and the API on the **same origin**: the proxy routes `/api` to
  the API with the prefix removed and every other path to `index.html` (single
  page app fallback). Keep `VITE_API_BASE_URL` at `/api`.
- Set the proxy body limit on `/api` to at least the API's
  `APP_JSON2_MAX_REQUEST_BYTES` (default 50 MB), otherwise the proxy answers
  413 in HTML before the middleware does.
- The UI has no run-time configuration: no environment variable is read by the
  served files.

Full deployment recipes (Docker, Kubernetes, ports, variables) are in the
[root README](../README.md#deployment).

## Project layout

```
src/
  api/          fetch client with the bearer token, one module per API resource
  stores/       Pinia stores (auth session)
  router/       routes and the authentication guard
  layouts/      AppLayout (sidebar: instances, Logs, Docs) and the instance layout
  views/        pages; views/instance/ holds the instance sections
  components/   dialogs, logs table and detail panel, JSON tree, SVG chart
  utils/        error notification, date formatting
```
