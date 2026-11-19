# App URL with UUID and private JSON-2 API docs — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Move the apps' endpoint to `POST /app/{app_uuid}/json/2/{model}/{method}` and give logged-in users a Scalar reference page for it, with FastAPI's own docs switched off.

**Architecture:**
- Apps gain a public, immutable `uuid`, and the route checks that the key belongs to the app in the URL.
- A backend route that requires a session serves an OpenAPI 3.1 document for that one endpoint, partly generated from the rights mapping.
- The Vue client renders that document with Scalar on a page behind the login.

**Tech Stack:** FastAPI, SQLAlchemy 2 async, Alembic, pytest (backend); Vue 3, PrimeVue 4, Vite, `@scalar/api-reference` (client).

**Spec:** `docs/2026-11-13-odoo-adapters-key-rights-design.md`, §5.4 as amended on 2026-11-18, and §5.6.

**Starts after:** the final-review fix wave of `docs/2026-11-16-lots4-5-gateway-and-logs-plan.md`, on the same branch `feat/lots4-5-gateway-logs`.

## Global Constraints

The global constraints of the Lots 4-5 plan still apply. They are in `api/.superpowers/sdd/2026-11-16-lots4-5-gateway-and-logs-plan/global-constraints.md`. In addition:

**Route and UUID**
- The route is exactly `POST /app/{app_uuid}/json/2/{model}/{method}`. The old `POST /json/2/{model}/{method}` is removed, with no alias.
- `app_uuid` is the app's public UUID and never its database id.
- These cases are all refused before Odoo with 401 `apik_middleware.InvalidApiKey`, in the JSON-2 error shape, and are not logged:
  - a malformed UUID;
  - an unknown app;
  - a key that belongs to another app.

**Documentation**
- FastAPI's `/docs`, `/redoc` and `/openapi.json` return 404 in every environment.
- The JSON-2 reference document is readable by logged-in users only. Without a session it returns 401 `{"detail"}`.
- The Scalar page is a client route behind the login.

**Client**
- The only new client dependency is `@scalar/api-reference`, pinned with `~` to an exact minor version.

## Review Focus

1. **Another app's URL:** a valid key sent on another app's URL gets 401 and never reaches Odoo. Tested in Task 13.
2. **UUID spelling:** an uppercase or brace-wrapped UUID must not be refused when it names the right app. The route compares parsed UUIDs, not strings. Tested in Task 13.
3. **Migration on existing data:** every existing app row gets a distinct UUID, and the column is `NOT NULL` and unique afterwards. Tested in Task 13.
4. **Document drift:** the reference document lists exactly the methods of `RIGHT_METHODS` and every error name of the §5.4 table. A test fails if either changes without the document. Tested in Task 14.
5. **Old URL and FastAPI docs:** the old `/json/2/...` URL and `/docs` do not answer. Tested in Tasks 13 and 14.

---

### Task 13: App UUID and the new route

**Files:**
- Create: `api/migrations/versions/2026_11_18_1000-<rev>_app_uuid.py`, with `down_revision` = the call_logs migration of Lots 4-5.
- Modify:
  - `src/adapters/sqlalchemy/models/app.py`
  - `src/domain/app.py` (`App.uuid: UUID`)
  - the `SqlAppRepository` mapping in `src/adapters/sqlalchemy/instance.py`
  - `src/schemas/instances/app.py` (`AppResponse.uuid: UUID`)
  - `src/routes/apps/json2.py`
  - `src/main.py`, only if the router prefix moves
- Test:
  - new `tests/test_app_uuid.py`;
  - update every test that posts to `/json/2/...`: `test_json2_endpoint.py`, `test_call_recording.py`, `test_app_debug_api.py`, and any other test found by grep.

**Interfaces:**
- **Database:** `apps.uuid uuid NOT NULL UNIQUE DEFAULT gen_random_uuid()`. Existing rows are filled by the default when the column is added. Downgrade drops the column.
- **Immutability:** no API accepts `uuid` as input.
- **Route:** `POST /app/{app_uuid}/json/2/{model}/{method}`.
  - The path parameter is read as `str`, so FastAPI's 422 `{"detail"}` never appears on this route, and the route parses it itself with `uuid.UUID(...)`.
  - After `resolve()`, the route compares `caller.app.uuid` with the parsed UUID.
  - A parse failure or a mismatch gives the same `InvalidApiKey` 401 as a bad key. Because there is no resolved caller in these cases, nothing is recorded.
  - All the other behaviour of the route is unchanged.

- [ ] **Step 1: Write the failing tests** (`tests/test_app_uuid.py`)
  - `test_app_has_uuid`: `POST .../apps` and `GET .../apps/{id}` return `uuid`, a valid UUID4 string. Two apps have different UUIDs.
  - `test_uuid_route_success`: `POST /app/{uuid}/json/2/res.partner/search_read` with the app's key returns 200 and the relayed result.
  - `test_uuid_case_insensitive` (Review Focus 2): the uppercase form of the UUID returns 200.
  - `test_key_of_other_app_401` (Review Focus 1):
    - setup: app A1 with key K1, app A2 with key K2;
    - K1 on A2's URL returns 401 `apik_middleware.InvalidApiKey`;
    - `fake_odoo.calls == []`;
    - no `call_logs` row is written.
  - `test_bad_or_unknown_uuid_401`:
    - `not-a-uuid`, and a random unknown UUID, each return 401 with exactly the keys `{name, message, arguments, context}`;
    - there is no `detail` key.
  - `test_old_route_gone` (Review Focus 5): `POST /json/2/res.partner/search_read` returns 404.
  - `test_existing_apps_backfilled` (Review Focus 3): select from `apps`; no row has a null `uuid`, and `count(distinct uuid) == count(*)`.
- [ ] **Step 2: Run them to see them fail.**
- [ ] **Step 3: Implement and migrate.**
  - Run `uv run python -m alembic upgrade head`, then `downgrade -1`, then `upgrade head`, against the test DB, as Task 5 did.
- [ ] **Step 4: Update the existing `/json/2` tests to the new URL** through one helper per test module, then run `uv run pytest -v`. Expected: all pass.
- [ ] **Step 5: Commit:** `git commit -m "feat: app UUID in the JSON-2 URL, key must match the app"`

---

### Task 14: Private OpenAPI reference for the endpoint, FastAPI docs off

**Files:**
- Create:
  - `src/services/json2_reference.py`, which builds the document as a `dict`;
  - `src/routes/users/api_docs.py`.
- Modify: `src/main.py`, with `FastAPI(..., docs_url=None, redoc_url=None, openapi_url=None)` and `include_router`.
- Test: `tests/test_json2_reference.py`.

**Interfaces:**
- **Route:** `GET /api-docs/json-2`, with `CurrentUser` required.
  - Without a session: 401 `{"detail"}`, through the existing handler.
  - With a session: 200 and the document.
  - Tag `api-docs`.
- **Builder:** `build_json2_reference() -> dict`, pure, with no DB access.
- **Document content:**
  - `openapi: "3.1.0"`, `info.title` "Apik middleware — JSON-2 API for apps", `info.version` "1".
  - No `servers`: the client sets them.
  - `components.securitySchemes.ApiKey`: `{type: apiKey, in: header, name: X-API-Key}`, applied globally.
  - One path, `/app/{app_uuid}/json/2/{model}/{method}`, with:
    - `app_uuid` as `string`, `format: uuid`;
    - `model` as `string`, example `res.partner`;
    - `method` as `string`, with `enum` = the methods of `RIGHT_METHODS`, sorted. Any other method is refused with 403, and the description says so.
  - Request body: an object with `ids` (integer array), `context` (object), and `additionalProperties: true` for named parameters.
    - One named example per mapped method, written by hand. Each example uses the parameter names of Odoo 19 JSON-2, for example `write` with `ids` and `vals`, `name_search` with `name`, `domain` and `limit`.
  - Responses:
    - 200: any JSON;
    - 401, 403, 413, 422, 500, 502 and 504, each with the error schema `{name, message, arguments, context}` and one example per error `name` of the §5.4 table;
    - Odoo's own errors are described as "status and name relayed from Odoo".
  - `info.description` is Markdown, written by hand, with these sections:
    1. Authentication: the `X-API-Key` header, and the app UUID in the URL, shown on the app page.
    2. Request body.
    3. Rights: a table of right → methods, generated from `RIGHT_METHODS`.
    4. Models: only models the instance allows for apps; ask an instance admin.
    5. Errors: the full table, generated from the same list the responses use.
    6. Debug mode: bodies are kept for 7 days and visible to instance admins only.
    7. Limits: 1 MB stored per body in debug; request cap from settings.
  - `POSITIONAL_PARAMS` is not exposed; it is internal to the XML-RPC adapter.
- **Shared error list:** keep the error names in one module-level list in `json2_reference.py`, the same list used for the responses, the examples and the description table.

- [ ] **Step 1: Write the failing tests** (`tests/test_json2_reference.py`)
  - `test_requires_session`: without a token, 401 with `detail`.
  - `test_document_shape`:
    - `openapi == "3.1.0"`;
    - exactly one path, equal to the route of Task 13;
    - the `ApiKey` scheme is present.
  - `test_methods_match_mapping` (Review Focus 4): `method.enum` equals the sorted methods of `RIGHT_METHODS`, and every right appears in the description.
  - `test_every_error_documented` (Review Focus 4): every name `apik_middleware.InvalidApiKey`, `AppDisabled`, `AccessDenied`, `ValidationError`, `RequestTooLarge`, `InternalError`, `OdooUnreachable`, `OdooTimeout`, `InstanceMisconfigured` and `InstanceAuthFailed` appears in a response example.
  - `test_examples_cover_methods`: there is one request example per mapped method.
  - `test_fastapi_docs_off` (Review Focus 5): `/docs`, `/redoc` and `/openapi.json` each return 404.
- [ ] **Step 2: Run them to see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run all the tests.** `uv run pytest -v`. Expected: all pass.
- [ ] **Step 5: Commit:** `git commit -m "feat: private OpenAPI reference for the apps' JSON-2 endpoint; FastAPI docs off"`

---

### Task 15: UI — API page with Scalar, app UUID and docs link

**Files:**
- Modify:
  - `web/package.json` (`@scalar/api-reference`);
  - `web/src/api/types.ts` (`App.uuid: string`);
  - `web/src/api/instances.ts`, or a new `web/src/api/docs.ts` (`docsApi.json2Reference()`);
  - `web/src/router/index.ts`: a route `api-docs` at `/api-docs`, a child of the authenticated layout, title "API";
  - `web/src/layouts/AppSidebar.vue`: an "API" link;
  - `web/src/views/AppDetailView.vue`.
- Create: `web/src/views/ApiDocsView.vue`.

**Interfaces:**
- **`ApiDocsView.vue`:**
  - It fetches the document with the bearer token, through the existing API client.
  - It sets `servers` to `[{ url: <origin> + <API base URL of api/client.ts> }]`.
  - When `?app=<uuid>` is present, it sets that UUID as the `app_uuid` parameter's `example`, so the "try it" panel is pre-filled.
  - It renders `<ApiReference :configuration="{ content: doc, … }" />`, imported lazily with the route.
  - It sets `hideClientButton` and hides the dark-mode toggle.
  - It follows the app's light and dark mode.
  - It maps Scalar's colour and font variables to `--p-*` / `--app-*` tokens, in CSS scoped under the view's root class.
  - Errors go through `notifyError`.
- **`AppDetailView.vue`, for all roles:**
  - A "Base URL" line showing `<origin><API base>/app/<uuid>/json/2/`, in mono, with a copy button (Clipboard API, then `notify`).
  - An "API docs" button that navigates to `/api-docs?app=<uuid>`.

- [ ] **Step 1: Install the dependency.** Run `npm install @scalar/api-reference@~<current minor>`. Report the version.
- [ ] **Step 2: Implement the files above.**
- [ ] **Step 3: Verify.** From `web/`, run `npm run type-check; echo exit=$?`, `npm run lint; echo exit=$?` and `npm run build-only; echo exit=$?`. Expected: all exit 0. Also report the size of the API page's lazy chunk.

---

### Task 16: End-to-end check against the local Odoo instances (controller, no commit)

- [ ] Update the scratchpad `e2e.py` to the new URL and run it against Odoo 18 and 19. Add these checks:
  - another app's URL with a valid key returns 401;
  - the old URL returns 404;
  - `GET /api-docs/json-2` returns 200 with a session and 401 without;
  - `/docs` returns 404.
- [ ] Record the outcome in the ledger.
