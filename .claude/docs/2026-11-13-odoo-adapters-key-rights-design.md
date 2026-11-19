# Odoo adapters, model catalogue, API key rights and app members — design

Date: 2026-11-13
Status: approved (Lots 1–4). Amended 2026-11-16: Lot 3 gains the models an
instance allows for apps (§5.3), and Lot 5, call logs, is added (§5.5). The
owner approved the amendment, including the author's calls, on 2026-11-16.
Scope: `api/` (FastAPI) and `web/` (Vue 3 + PrimeVue)
Lots 1 and 2 are built. Lots 3, 4 and 5 ship in that order: Lot 5 logs the
endpoint that Lot 4 creates.

UI library: the owner chose **PrimeVue** (Aura theme). The existing screens
have been ported from Element Plus to PrimeVue. The UI parts of the lots below
are built in PrimeVue, on top of the ported screens.

Decisions taken by the product owner during the design discussion are stated
plainly. Choices made by the author that the owner has not explicitly reviewed
are marked **[author's call]**: they can be challenged.

---

## 1. Intent

apik-middleware sits between third-party **apps** and **Odoo instances**. An app
holds an API key issued by the middleware. It must never hold the Odoo
credentials, and it must only reach the Odoo models and operations it was
granted.

Today the middleware stores instances, apps and API keys, but it does not talk
to Odoo at all: with its key, an app can only call `GET /app/me`. This work
makes the middleware a **rights-enforcing gateway**:

1. It talks to each Odoo instance through an adapter chosen by the instance's
   `api_type`: XML-RPC (Odoo ≤ 18) or JSON-2 (Odoo 19+).
2. It keeps a catalogue of each instance's models, synchronised from Odoo or
   added by hand.
3. Each instance decides which of its models apps may use at all (none by
   default), and each API key gets rights per model within that set.
4. Apps call the middleware in the **JSON-2 format**. The middleware checks the
   key's rights, then forwards the call to Odoo through the instance's adapter.
5. Access to instances and apps is shared between users with two roles:
   instance admin and app member.
6. Every call that goes through the apps endpoint is logged, so that the
   people in charge can audit usage, find errors and debug the middleware.
   The data that transits is not kept, except during a debug window that an
   admin opens explicitly.

## 2. Goals, non-goals, anti-goals

### Goals

- Two Odoo adapters behind one interface, selected by `instance.api_type`.
- Per-instance model catalogue: synchronised from `ir.model`, manual additions,
  and models that disappeared are kept but marked unavailable.
- Per-instance list of models allowed for apps, empty by default.
- Per-key, per-model rights: `read`, `write`, `create`, `unlink`.
- A JSON-2 compatible endpoint for apps, enforcing those rights.
- A log of every call made through that endpoint, which users can browse,
  filter, search quickly and export over any date range.
- A per-app debug mode, limited in time, that also keeps the request and
  response bodies.
- Instance admins who can add existing users as instance admins or app members.
- Correct authorization everywhere: a user only sees the instances and apps
  their role gives access to.
- UI screens for all of the above.

### Non-goals (this iteration)

- **Listing JSON-2 methods per model and granting individual methods.** Planned
  as phase 2. The data model must allow it without a data migration (§5.3).
- Email invitations, invitation links, inviting people who have no account.
- Periodic or background synchronisation of models.
- Field-level or record-level restrictions (domains) on top of model rights.
- A global administration of users (list or delete any user).
- Rate limiting, response caching, multi-call transactions.
- Usage dashboards and charts. Usage is measured by filtering the logs and
  exporting them **[author's call]**.
- Logs of the user-facing API (instances, apps, members). Only the apps
  endpoint is logged.

### Anti-goals (failure even if it "works")

- **Fail open.** Any doubt (unknown model, unavailable model, method not in
  the mapping, missing right, revoked or expired key, disabled app) must
  reject the call. The middleware never forwards a call the key's rights do
  not explicitly cover.
- Exposing the instance's Odoo API key, to anyone, through any endpoint or log.
- An app member seeing another app of the same instance, or the instance's
  Odoo credentials.
- Revealing that an instance or app exists to a user with no relation to it.
  The existing rule stays: unrelated means 404, never 403.
- Keeping the data that transits (request or response bodies, Odoo records)
  outside a debug window an admin has explicitly opened, or keeping it past
  its retention.
- A member seeing the logs of an app they are not a member of, or seeing any
  debug body.
- A failure to write a log entry making the app's call fail.

## 3. Constraints

### From Odoo

Sources: the Odoo 18 and 19 "External API" documentation pages.

- **XML-RPC** (`/xmlrpc/2/common`, `/xmlrpc/2/object`):
  - `common.authenticate(db, login, api_key, {})` returns the `uid`. **A login
    is required** in addition to the API key.
  - Calls go through `object.execute_kw(db, uid, api_key, model, method, args, kwargs)`.
  - Deprecated: removal is scheduled for Odoo 22 (fall 2028) and Odoo Online
    21.1 (winter 2027).
- **JSON-2** (Odoo 19):
  - `POST {url}/json/2/<model>/<method>` with headers
    `Authorization: bearer <api key>` and `X-Odoo-Database: <db>`, the latter
    needed when the server hosts several databases.
  - The body is a JSON object: `ids` (record ids, omitted for model-level
    methods), `context`, and **named** arguments only.
  - Success is HTTP 200 with the JSON return value. Errors are 4xx/5xx with a
    JSON object containing `name`, `message`, `arguments`, `context`, `debug`.
  - Each call is its own transaction.
- The documentation pages were only partially readable during research. The
  exact JSON-2 error statuses per exception type are **not verified**: see
  §8, items to verify.

### From the existing backend

- Hexagonal layout: `domain/` holds dataclasses and repository Protocols,
  `adapters/` the implementations, `services/` the logic, `routes/` FastAPI.
- Fully async: FastAPI, SQLAlchemy async with psycopg, Alembic migrations.
- Errors: domain exception families map to HTTP statuses in `main.py`
  (`Unauthorized` 401, `Forbidden` 403, `NotFound` 404, `Conflict` 409), with
  the body `{"detail": ...}`.
- Instance visibility goes through the `instance_users` link table. The
  instance creator is linked at creation.
- `instances.api_key` is encrypted at rest (`EncryptedString`, Fernet) and is
  write-only in the API.
- `PATCH` bodies reject explicit `null` (`PartialUpdate`). Request bodies
  reject unknown fields (`extra="forbid"`).
- No automated test suite exists yet. TODO: testing strategy, left to the
  builder (§9).

## 4. Approaches considered: talking to Odoo

The backend is async. Python's standard XML-RPC client is synchronous.

| | Approach | Trade-off |
|---|---|---|
| **A (chosen)** | **httpx for both adapters.** JSON-2 is plain HTTP. For XML-RPC, keep the standard encoder/decoder (`xmlrpc.client.dumps` / `loads`) but send requests with httpx. | One shared HTTP client, the same timeouts for both types, no threads. Costs about 50 lines of glue for XML-RPC, including turning `Fault` into JSON-2 errors. |
| B | Standard `xmlrpc.client.ServerProxy` in `asyncio.to_thread`, httpx for JSON-2. | Less code at first. But each in-flight XML-RPC call holds a thread, the default pool caps concurrency (32), and timeouts are configured differently on each side. |
| Rejected | An existing library (OdooRPC, odoo-client-lib). | Synchronous, and none supports JSON-2: the JSON-2 adapter would still be custom, leaving two styles side by side. |

The owner chose **A**. New dependency: `httpx`.

From the calling app's point of view everything stays **synchronous**: one
request to the middleware, which waits for Odoo and returns Odoo's answer in
the same HTTP response. "Async" only means the server keeps serving other
requests while one waits on Odoo.

## 5. Design

The work ships in four lots, **in this order**. Each lot includes its backend
and UI parts.

### 5.1 Lot 1: roles and app members

#### Roles

| Capability | Instance admin | App member |
|---|---|---|
| See the instance (name, URL, database, API type) | yes | yes |
| See the Odoo login **[author's call: admins only]** | yes | no |
| Edit or delete the instance, sync models, add or delete manual models | yes | no |
| See the instance's model catalogue | yes | yes (needed to set key rights) |
| See apps | all apps of the instance | only the apps they are a member of |
| Create, delete, rename, enable or disable apps **[author's call: admin only]** | yes | no |
| List, create and revoke API keys; edit key rights | all apps | their apps |
| Add or remove instance admins and app members | yes | no |

- There is no intermediate "instance member who sees everything" role.
- The existing `instance_users` table **is** the admin relation. Existing
  rows (instance creators) become admins with no data change.
- A user can be both admin of an instance and member of some of its apps.
  Admin rights prevail.
- **The last admin of an instance cannot be removed** (409). An admin may
  remove themselves if another admin remains.

#### Adding users

The owner chose to add **existing accounts only**: no email, no invitation
link. An admin identifies the user by **username or email** in one field. The
backend tries the username first, then the email **[author's call]**.

- Unknown user: 404 `User not found`.
- Already admin or member: 409.

#### Visibility rules (used by every user-side route)

- **Instance visible** to user U: U is an admin of it, **or** a member of at
  least one of its apps.
- **App visible** to U: U is an admin of its instance, or a member of the app.
- Not visible: **404**, as today. Visible but the role is insufficient:
  **403** (`Forbidden`), e.g. a member trying to edit the instance.

#### Data

New table `app_users`:

| Column | Definition |
|---|---|
| `app_id` | FK `apps.id`, `ON DELETE CASCADE` |
| `user_id` | FK `users.id`, `ON DELETE CASCADE`, indexed |

Primary key: `(app_id, user_id)`.

#### API (bearer session, prefix `/instances`)

Changes to existing routes:

- `GET /instances` returns the visible instances, each with a new `role`
  field: `"admin"` or `"member"`.
- `GET /instances/{id}` is open to admins and members. `odoo_login` is only
  present for admins (Lot 2).
- `PATCH` and `DELETE /instances/{id}`: admin only.
- `GET /instances/{id}/apps`: all apps for admins, the user's apps for members.
- `POST`, `PATCH` and `DELETE` on apps: admin only. `GET` of one app: visible
  app.
- API key routes: visible app.

New routes:

| Method | Path | Who | Body / effect |
|---|---|---|---|
| GET | `/instances/{id}/admins` | admin | `[{id, username, email}]` |
| POST | `/instances/{id}/admins` | admin | `{"user": "<username or email>"}` → 201 with the user |
| DELETE | `/instances/{id}/admins/{user_id}` | admin | 204. 409 if last admin |
| GET | `/instances/{id}/apps/{app_id}/members` | admin | `[{id, username, email}]` |
| POST | `/instances/{id}/apps/{app_id}/members` | admin | `{"user": "<username or email>"}` → 201 |
| DELETE | `/instances/{id}/apps/{app_id}/members/{user_id}` | admin | 204 |

**[author's call]** App members can see neither the member list of their app
nor the instance admins. The table above reserves member management to admins.

#### UI

- Instances list: a "Role" column (Admin / Member). Admin-only actions are
  hidden for members.
- Instance page, admin only: a **Members** section listing admins, with add
  (one field "username or email") and remove.
- App page, admin only: a **Members** section with the same controls.
- For members: no Edit/Delete on the instance, only their apps, no app
  creation.

### 5.2 Lot 2: Odoo adapters and model catalogue

#### Instance changes

- New column `instances.odoo_login`, nullable. **Required by the API schema
  when `api_type = xmlrpc`** (create, and update when switching to `xmlrpc`).
  It is not a DB CHECK constraint, because existing XML-RPC instances have no
  login yet **[author's call]**. Calls on an XML-RPC instance without a login
  fail with a clear error asking an admin to set it.
- New columns recording the last sync: `models_synced_at` (timestamptz,
  nullable) and `models_sync_error` (text, nullable) **[author's call]**. The
  UI shows when the last sync ran and why it failed.

#### Adapter interface (`domain/odoo.py`)

```python
@dataclass
class OdooModelInfo:
    model: str   # technical name, e.g. "res.partner"
    name: str    # label, e.g. "Contact"

class OdooClient(Protocol):
    async def list_models(self) -> list[OdooModelInfo]: ...
    async def call(
        self,
        model: str,
        method: str,
        ids: list[int] | None,
        params: dict[str, Any],
        context: dict[str, Any] | None,
    ) -> Any: ...
```

Domain errors:

- `OdooCallError`: Odoo answered with an error. Carries the JSON-2 shaped
  payload (`name`, `message`, `arguments`, `context`) and an HTTP status.
- `OdooUnreachable`: network failure, 502.
- `OdooTimeout`: 504.

Implementations live in `adapters/odoo/xmlrpc.py` and `adapters/odoo/json2.py`.
A factory picks one from `instance.api_type`.

#### XML-RPC adapter

- `authenticate` on `{url}/xmlrpc/2/common` with
  `(odoo_db, odoo_login, api_key, {})`. The `uid` is cached in process
  memory, keyed by instance id plus a hash of
  `(url, db, login, api_key)`, so a credential change invalidates it. If a
  call fails with an authentication error, re-authenticate once and retry.
  Production runs 4 uvicorn workers, so each worker authenticates on its own,
  which is accepted.
- `list_models()`: one call,
  `execute_kw(db, uid, key, "ir.model", "search_read", [[]], {"fields": ["model", "name"]})`.
- `call()`: `execute_kw(db, uid, key, model, method, args, kwargs)` where
  - `args = [ids]` if `ids` is not `None`, else `[]`;
  - `kwargs = params`, plus `{"context": context}` when a context is given.
- A `Fault` is converted to `OdooCallError` (status mapping: §8).
- **Amended 2026-11-16 (owner decision "B", after the §8 observations):** for
  the methods of the rights mapping (§5.3), the XML-RPC adapter passes the
  main JSON-2 parameters **positionally**, right after `ids`. The reason is
  that Odoo ≤ 18 names them differently from one model to another: for
  instance, `write(vals)` on `res.partner` but `write(values)` on
  `res.company`.

  | Method | JSON-2 names sent as leading positional args, in order |
  |---|---|
  | `create` | `vals_list` |
  | `write` | `vals` |
  | `read` | `fields` |
  | `search`, `search_read`, `search_count`, `read_group` | `domain` |
  | `name_search` | `name`, `domain` |
  | `fields_get`, `unlink` | none |

  - Translation stops at the first name that is missing from the body, since
    positional arguments cannot skip one.
  - Every other parameter is passed by name, unchanged.
  - Methods outside the mapping are passed through unchanged (phase 2).
  - JSON-2 instances receive the body as is.
- The text below, written before that amendment, still applies to the other
  parameters and methods. **Parameter names are passed through unchanged,
  with no renaming per Odoo version** **[author's call]**. JSON-2 names (`domain`, …) match the ORM
  signatures of recent versions. On older instances whose signatures differ
  (e.g. `args` instead of `domain` on `search`), the app must use that
  version's names, and Odoo's error is relayed. The adapter keeps no version
  table and stores no instance version.
- Requests are encoded with `xmlrpc.client.dumps(..., allow_none=True)` and
  decoded with `loads`, over the shared httpx client.

#### JSON-2 adapter

- Headers: `Authorization: bearer <api_key>`, `X-Odoo-Database: <odoo_db>`,
  `Content-Type: application/json`.
- `list_models()`: `POST {url}/json/2/ir.model/search_read` with
  `{"domain": [], "fields": ["model", "name"]}`.
- `call()`: `POST {url}/json/2/{model}/{method}` with
  `{**params, "ids": ids?, "context": context?}`. On success, return the JSON.
  On an Odoo error, raise `OdooCallError` with Odoo's status and body,
  **dropping `debug`** **[author's call]**: the server traceback is not passed
  on to apps.

#### Outbound URL protection (SSRF)

Signup is open, and any account can create an instance with any URL. The
owner decided to **block private networks**:

- **When saving** (create or update): the URL must be `http` or `https` with
  a host. A host that is a literal private, loopback, link-local, multicast or
  unspecified address (IPv4 and IPv6, including `localhost`) is refused with
  422.
- **At connect time**, which is the actual protection: the shared httpx client
  uses a custom transport that resolves the host, rejects any resolved address
  in those ranges, and connects to the address it checked. A DNS change
  between check and connect cannot get around it. The refusal raises
  `OdooUnreachable` with a clear reason ("address not allowed").
- **Redirects are never followed** (`follow_redirects=False`). A redirect from
  Odoo is an error.
- **Exception setting:** `APP_ODOO_ALLOWED_HOSTS`, a comma-separated list of
  host names or CIDR ranges that may resolve to private addresses (e.g. a
  local Odoo in development). Empty by default **[author's call]**.

#### Shared HTTP client and settings

- One `httpx.AsyncClient`, created in the FastAPI `lifespan`, stored in
  `app.state`, and closed on shutdown.
- New setting `APP_ODOO_TIMEOUT_SECONDS`, default 60, used as the httpx
  timeout for every Odoo call.

#### Model catalogue

New table `instance_models`:

| Column | Definition |
|---|---|
| `id` | primary key |
| `instance_id` | FK `instances.id`, `ON DELETE CASCADE`, indexed |
| `model` | technical name; unique together with `instance_id` |
| `name` | label, nullable |
| `source` | `'sync'` or `'manual'` (CHECK constraint) |
| `is_available` | boolean, default `true` |

"Accessible" means what `ir.model` returns to the instance's Odoo user. This
is accepted even though `ir.model` also lists models that user cannot read:
Odoo still refuses those calls, and the middleware relays Odoo's error.

**Sync**, in one DB transaction:

1. Call `list_models()`.
2. For each returned model: insert it as `source='sync'`, or update its
   `name`, set `is_available=true`, and switch `source` from `manual` to
   `sync`.
3. Sync models **not** returned are set to `is_available=false`. **Manual
   models are never marked unavailable by a sync.**
4. Record `models_synced_at`, and clear or set `models_sync_error`.

On Odoo failure the catalogue is left untouched and `models_sync_error` is
recorded.

**When sync runs:**

- At instance creation.
- When `url`, `odoo_db`, `api_type`, `odoo_login` or `api_key` changes.
- On demand, via `POST /instances/{id}/models/sync`.

**Sync at creation or update never blocks saving the instance**
**[author's call]**. The instance is saved, and a sync failure is reported
through `models_sync_error`. Only the explicit sync route returns the error
as its response.

**Manual models:**

- Added by an admin with a technical name and an optional label. The name is
  validated against `^[a-z0-9_]+(\.[a-z0-9_]+)*$` **[author's call]**.
- An existing name gives 409.
- Only manual models can be deleted. Deleting a sync model gives 409, since it
  would come back at the next sync.
- Deleting a manual model deletes its key rights (cascade). The UI confirms
  first and says how many keys are affected.

#### API (bearer session)

| Method | Path | Who | Effect |
|---|---|---|---|
| GET | `/instances/{id}/models` | admin, member | `[{id, model, name, source, is_available}]`, sorted by `model` |
| POST | `/instances/{id}/models/sync` | admin | runs the sync, returns `{added, updated, unavailable, total, synced_at}`; Odoo failure → 502/504 with the reason |
| POST | `/instances/{id}/models` | admin | `{model, name?}` → 201 |
| DELETE | `/instances/{id}/models/{model_id}` | admin | 204; 409 for a sync model |

`InstanceCreate` and `InstanceUpdate` gain `odoo_login`. `InstanceResponse`
gains `odoo_login` (admins only), `models_synced_at` and `models_sync_error`.

#### UI

- Instance form: an "Odoo login" field, shown and required when the API type
  is `xmlrpc`.
- Instance page: a **Models** section with:
  - a table (technical name, label, source, status) with a filter;
  - a "Synchronise" button and the last sync time and error;
  - "Add model" (admin);
  - delete for manual models (admin).
- Unavailable models are greyed, with an "unavailable" tag.

### 5.3 Lot 3: API key rights

#### Models allowed for apps (instance level)

Added 2026-11-16. An instance admin decides which models of the catalogue apps
may use at all. Key rights apply only within that set.

- New column `instance_models.is_allowed`: boolean, not null, default `false`.
  - Every existing, synchronised or manually added model starts as not
    allowed, so a freshly synchronised instance exposes nothing until an
    admin allows models.
  - A sync never changes `is_allowed`.
- **Withdrawing a model makes key rights on it inactive, not deleted.**
  - Calls on that model are refused.
  - The rights stay stored and are shown greyed.
  - Allowing the model again restores them unchanged.

  This is the same rule as for an unavailable model.
- Members see `is_allowed`, read-only.

API (bearer session):

| Method | Path | Who | Effect |
|---|---|---|---|
| GET | `/instances/{id}/models` | admin, member | existing route; each item gains `is_allowed` |
| PATCH | `/instances/{id}/models/allowed` | admin | body `{"model_ids": [...], "allowed": true\|false}`; sets the flag on those models; ids from another instance → 422; returns `{"updated": n}` |

- For admins, each item of `GET /instances/{id}/models` also carries
  `key_count`: the number of keys holding at least one right on that model.
  The UI's confirmations use it (withdrawing models, deleting a manual
  model) **[author's call]**.
- An unavailable model can be allowed. Calls on it stay refused while it is
  unavailable **[author's call]**.

The bulk route exists because allowing 30 models one by one is tedious
**[author's call]**.

UI:
- The instance's **Models** tab gains:
  - an "Allowed for apps" column;
  - row selection, with "Allow selected" and "Withdraw selected" (admin);
  - a filter "allowed only".
- Withdrawing models that keys have rights on asks for confirmation, saying
  how many keys are affected.

#### Rights and method mapping (phase 1, both API types)

There are 4 rights per (key, model). A call is allowed only if its method
belongs to a right the key holds on that model.

| Right | Methods allowed |
|---|---|
| `read` | `read`, `search`, `search_read`, `search_count`, `fields_get`, `name_search`, `read_group` |
| `create` | `create` |
| `write` | `write` |
| `unlink` | `unlink` |

Any other method is refused with 403. This holds for XML-RPC instances (owner
decision "A") and, in phase 1, for JSON-2 instances too. The mapping is one
constant in the domain layer.

#### Data, ready for phase 2

New table `api_key_permissions`:

| Column | Definition |
|---|---|
| `api_key_id` | FK `api_keys.id`, `ON DELETE CASCADE` |
| `instance_model_id` | FK `instance_models.id`, `ON DELETE CASCADE` |
| `method` | text |

Primary key: `(api_key_id, instance_model_id, method)`.

- Phase 1: `method` holds a right, stored with a `right:` prefix
  (`right:read`, `right:create`, `right:write`, `right:unlink`). At check
  time, a right grants all the methods of its mapping row.
- Phase 2 (JSON-2 only): `method` will also hold literal method names, without
  a prefix (`action_confirm`, and even `read` alone), each granting exactly
  that method. The prefix keeps "the read right" (7 methods) apart from "the
  `read` method", so no data migration is needed **[author's call]**.
- The API and the UI speak plain right names (`read`, …). The prefix only
  exists in storage.

#### Rules

- Rights only reference models of the key's own instance. Other model ids
  give 422.
- Rights on an unavailable model are kept and shown, but calls are refused.
- **Rights on a model the instance does not allow** are kept, shown greyed
  as "not allowed by the instance", and not editable **[author's call]**.
  - `PUT` replaces the rights on allowed models only.
  - Rights on non-allowed models are left as they are.
  - A non-allowed model in the body gives 422.
  - Copying rights at key creation copies them too.
- Rights of a revoked key are readable but not editable (409)
  **[author's call]**.
- **Copy at creation:** `POST .../api-keys` accepts
  `copy_permissions_from: <key_id>`, the id of another key of the **same app**,
  revoked or not. The rights are copied in the same transaction.

#### API (bearer session; admin, or member of the app)

| Method | Path | Effect |
|---|---|---|
| GET | `/instances/{id}/apps/{app_id}/api-keys/{key_id}/permissions` | `[{model_id, model, is_available, is_allowed, rights: ["read", ...]}]`, only models with at least one right |
| PUT | same | body `[{model_id, rights: [...]}]`; **replaces** the whole set; an empty list removes all rights |
| POST | `/instances/{id}/apps/{app_id}/api-keys` | existing route; body gains optional `copy_permissions_from` |

#### UI

- On the app page, each key gets a **Rights** action. It opens a screen with:
  - one row per model the instance **allows**, a filter, and 4 checkboxes
    per row;
  - "Show only granted models", on by default.

  Unavailable models, and the inactive rights on models the instance no
  longer allows, are greyed. Saving sends the whole set of allowed models
  (PUT).
- The key creation dialog gains "Copy rights from" with a select of the app's
  other keys.

### 5.4 Lot 4: JSON-2 endpoint for apps

`POST /app/{app_uuid}/json/2/{model}/{method}`, authenticated with `X-API-Key`.

**Amended 2026-11-18 by the owner.** The first version was `POST
/json/2/{model}/{method}`. The owner found a URL that does not name the app
unsafe and odd, and asked for the app in the path. The old route is removed,
with no alias.

- `app_uuid` is a public UUID of the app, never its database id. Each app
  gets one at creation (existing apps get one in the migration). It is
  unique and never changes. The API returns it as `uuid`, and the app page
  shows it with the full base URL and a copy button.
- The key must belong to the app named in the URL. A malformed UUID, an
  unknown app, or a valid key of another app all get the same 401
  `apik_middleware.InvalidApiKey` as a wrong key, so the response never
  reveals which apps exist **[author's call]**. These cases are refused
  before Odoo and are not logged, like a wrong key.

**Request:** the JSON-2 format.

- The body is a JSON object, possibly empty.
- `ids`: optional list of integers.
- `context`: optional object.
- All other keys are named parameters passed through unchanged.

**Processing, in order. Every failure stops the call:**

1. Authenticate the key with the existing `AppAuthService` (revoked, expired,
   disabled app, …), and check that the key's app has the `app_uuid` of the
   URL.
2. Load the app's instance.
3. Find `model` in the instance's catalogue. Missing or unavailable → 403.
4. Check that the instance allows `model` for apps (§5.3). Otherwise 403,
   with the message `Model <model> is not enabled for apps on this instance`.
   On 2026-11-16 the owner asked for this wording, cleaner than their first
   one.
5. Find the right that covers `method` in the mapping. Not covered → 403.
6. Check that the key holds that right on that model. Otherwise 403.
7. Call `OdooClient.call(model, method, ids, params, context)` and return
   Odoo's result with 200.
8. Log the call (§5.5), whatever its outcome, once the key is known valid.
   Lot 4 ships before Lot 5, so it only leaves the hook in place, and Lot 5
   fills it **[author's call]**. Logging needs the key's id and prefix even
   when the app is disabled, so key authentication returns the key as well
   as the app.

**Errors: always the JSON-2 shape `{name, message, arguments, context}`.**
These routes do not use the `{"detail"}` shape of the rest of the API.

| Case | Status | `name` **[author's call for names]** |
|---|---|---|
| Missing, invalid, revoked or expired key; malformed or unknown `app_uuid`; key of another app | 401 | `apik_middleware.InvalidApiKey` |
| App disabled | 403 | `apik_middleware.AppDisabled` |
| Model, method or right not allowed | 403 | `apik_middleware.AccessDenied` |
| Body is not a JSON object, `ids` not a list of ints, `context` not an object | 422 | `apik_middleware.ValidationError` |
| Body larger than `APP_JSON2_MAX_REQUEST_BYTES` (default 50 MB; added 2026-11-18 after the final review of Lots 4-5) | 413 | `apik_middleware.RequestTooLarge` |
| Unexpected middleware error (added 2026-11-18) | 500 | `apik_middleware.InternalError` |
| Odoo returned an error | Odoo's status (JSON-2) or the mapped status (XML-RPC, §8) | Odoo's exception name |
| Odoo unreachable | 502 | `apik_middleware.OdooUnreachable` |
| Odoo timeout | 504 | `apik_middleware.OdooTimeout` |
| XML-RPC instance without login | 502 | `apik_middleware.InstanceMisconfigured` |
| Odoo rejects the **instance's** credentials (expired or revoked Odoo key, wrong login, XML-RPC `authenticate` returning `False` after the retry, JSON-2 401) | 502 | `apik_middleware.InstanceAuthFailed` |

- Odoo rejecting the instance's credentials is never relayed as a 401: the app
  would take it for a problem with its own key. Both adapters raise a
  dedicated domain error (`OdooAuthFailed`). Sync records it in
  `models_sync_error` as "Odoo rejected the instance credentials"
  **[author's call]**.

- Refusal messages tell the app what is missing (model, method, right),
  because the caller holds a valid key **[author's call]**.
- Request and response bodies never go to the server log, since they may
  contain personal data. The call log of Lot 5 keeps the context of each
  call, plus the bodies only during an app's debug window (§5.5). The owner
  confirmed this on 2026-11-16.

### 5.5 Lot 5: call logs

Added 2026-11-16. The owner's purposes are:
- auditing usage;
- seeing errors;
- debugging the middleware.

The owner decided that the data that transits is **not** kept, except during
a debug window an admin opens on purpose (option "B" of the discussion).

#### What is logged

One entry per call to `POST /app/{app_uuid}/json/2/{model}/{method}` **once the API key is
known valid**. That covers successes and refusals: disabled app, model not
allowed, missing right, invalid body. It also covers Odoo errors, timeouts
and unreachable instances.

A call with a missing, invalid, revoked or expired key belongs to no
instance. It goes only to the server log, as today **[author's call]**.
A body that is not valid JSON, with a valid key, is logged as a 422 with
`ids_count` and `param_names` null **[author's call]**.

Each entry holds:

| Field | Content |
|---|---|
| `created_at` | when the call arrived (timestamptz) |
| `instance_id`, `app_id`, `api_key_id` | who called |
| `app_name`, `key_prefix` | copied at log time, so that entries stay readable after an app is renamed or a key revoked |
| `model`, `method` | from the path |
| `status` | HTTP status returned to the app |
| `duration_ms` | total time in the middleware, Odoo included |
| `ids_count` | length of `ids`, or null when absent |
| `param_names` | names of the named parameters, e.g. `["domain", "fields", "limit"]`. Never their values |
| `request_bytes`, `response_bytes` | body sizes |
| `error_name`, `error_message` | for any non-2xx: the JSON-2 error `name`, and `message` truncated to 500 characters |
| `has_payload` | true when debug bodies were kept |

`error_message` is kept even though Odoo messages can quote values (e.g. "the
email x@y already exists"), because it is essential for debugging. The owner
accepted this on 2026-11-16. It is capped at 500 characters.

#### Debug mode (per app)

- An admin turns debug on for one app. It switches itself off **24 hours**
  later, and an admin can switch it off earlier.
- Storage: new column `apps.debug_until` (timestamptz, nullable).
- While `debug_until` is in the future:
  - each entry also keeps the request body as received and the response body
    as returned to the app, errors included;
  - each body is capped at 1 MB and marked as truncated beyond that
    **[author's call]**;
  - bodies are stored in a separate table, encrypted with the same key as
    the instances' Odoo API keys (`APP_ENCRYPTION_KEY`);
  - bodies are deleted after **7 days**, independently of the entry.
- Only instance admins can read the bodies.

#### Storage (approach chosen by the owner: Postgres)

- Table `call_logs`:
  - partitioned by month on `created_at` (Postgres declarative range
    partitioning);
  - primary key `(created_at, id)`;
  - `instance_id` FK `ON DELETE CASCADE`: deleting an instance deletes its
    logs;
  - `app_id` and `api_key_id` carry **no** foreign key, so that the history
    survives when an app or key is deleted **[author's call]**.
- Table `call_log_payloads (log_id, created_at, request_body,
  response_body)`, with the bodies encrypted.
- Indexes:
  - `(instance_id, created_at desc)`;
  - `(app_id, created_at desc)`;
  - `id`, for the detail route, which looks an entry up by id alone;
  - a trigram index (`pg_trgm`) on `model`, `method`, `error_name` and
    `error_message`, for quick search.
- Writing:
  - the entry is inserted **after the response is sent** (a FastAPI
    background task), so the app never waits for it;
  - a failed insert is reported in the server log and never changes the
    app's response;
  - an entry may be lost if the process dies between response and insert.
    The owner accepted this as part of the approach.
- Retention:
  - entries: `APP_LOG_RETENTION_DAYS`, default **180**;
  - bodies: `APP_LOG_PAYLOAD_RETENTION_DAYS`, default **7**.
- Expected volume: up to about one million calls a day across all instances
  **[author's call, the owner did not give a figure]**. 180 days is then
  about 180 million rows, which Postgres handles with monthly partitions.
- Maintenance job:
  - it creates the partitions of the next months ahead of time;
  - it drops partitions that are entirely older than the retention;
  - it deletes the expired rows of the partition that straddles the limit,
    so retention is exact to the day;
  - it deletes expired bodies;
  - it runs at startup and then daily;
  - a Postgres advisory lock makes sure only one of the uvicorn workers runs
    it **[author's call]**.

#### Who sees what

The visibility rules are the same as for apps (§5.1):

- An instance admin sees every entry of the instance, including entries of
  deleted apps, plus the debug bodies.
- A member sees the entries of the apps they are a member of, without
  bodies.
- An unrelated user gets 404.

#### Searching and exporting

- **Filters**, all optional and combinable:
  - app;
  - key;
  - model;
  - method;
  - outcome (success = 2xx, error = anything else);
  - exact status;
  - period.
- **Period:** `from` and `to` as ISO datetimes with a time zone. The default
  is the last 7 days.
- **Quick search** `q`: a case-insensitive substring match on model, method,
  error name and error message.
- **Order and paging:** newest first, 50 per page, with keyset pagination on
  `(created_at, id)`. Offsets are too slow at this volume.
- **Count:** the list shows a count for the current filters, capped at
  "10 000+" so that it stays cheap **[author's call]**.
- **Export:** CSV of the current filters over the chosen period. There is no
  range limit, and the file is streamed. Bodies are never exported. Times are
  rendered in `APP_TIMEZONE`.

#### API (bearer session)

| Method | Path | Who | Effect |
|---|---|---|---|
| GET | `/instances/{id}/logs` | admin, member | filters as query parameters, plus `cursor`; returns `{items, next_cursor, count}` |
| GET | `/instances/{id}/logs/{log_id}` | admin, member of the entry's app | the entry; includes `request_body` / `response_body` for admins when kept |
| GET | `/instances/{id}/logs/export` | admin, member | same filters; `text/csv`, streamed |
| PUT | `/instances/{id}/apps/{app_id}/debug` | admin | body `{"enabled": true\|false}`; sets or clears `debug_until`; returns the app |

`AppResponse` gains `debug_until`.

#### UI

- **Instance page:** a **Logs** tab, for admins and members, with:
  - a filter bar: app, model, status, a period with presets (last hour,
    24 h, 7 days, 30 days, custom), and a search field;
  - an "Export CSV" button;
  - a table: time, app, key prefix, model, method, status tag, duration.
- **Entry detail:** clicking a row opens a side panel with every field. For
  admins it also shows the request and response bodies when debug kept them.
- **App page:**
  - a "Debug" switch (admin), with the time left;
  - a "Logs" link that opens the instance's Logs tab filtered on this app.

```
Logs   [App ▾] [Model ▾] [Status ▾] [Last 7 days ▾] [🔍 search…]      [Export CSV]
  2026-11-16 14:02:11  shop-sync  ak_3f…  res.partner  search_read  200   84 ms
  2026-11-16 14:02:09  shop-sync  ak_3f…  sale.order   write        403    —   App does not have…
```

### 5.6 API documentation for app developers

Added 2026-11-18 at the owner's request: a well-documented reference page for
the endpoint of §5.4, in the spirit of ReDoc or Swagger.

**Private.** Only logged-in users can read it, from the UI and from the API.

- The session is a bearer token in a header, with no cookie. A page served
  straight by the backend could not check the login, so the page lives in the
  Vue client, behind the login.
- FastAPI's own `/docs`, `/redoc` and `/openapi.json` are switched off on the
  backend (port 8000), in every environment. The owner asked for the docs to
  be blocked on :8000.

**Approach chosen by the owner: Scalar** (over ReDoc). It is a Vue component
that renders an OpenAPI spec, themed through CSS variables so it can follow
the `--p-*` tokens. It has a "try it" panel: the user pastes an `X-API-Key`
and sends a real call. ReDoc was set aside: read-only, and it brings React.

**Content.** A dedicated OpenAPI 3 document covering only
`POST /app/{app_uuid}/json/2/{model}/{method}`, served by a backend route that
requires a logged-in user.

- Generated from the code, so it never drifts: the method → right table
  (`RIGHT_METHODS`). The positional parameters of the XML-RPC path
  (`POSITIONAL_PARAMS`) are not shown: the caller always sends named
  parameters, and the adapter handles the rest (amended 2026-11-18 while
  building the page).
- Written by hand:
  - authentication with `X-API-Key`;
  - the body (`ids`, `context`, named parameters);
  - one example per mapped method;
  - the full error table of §5.4, with an example body per error;
  - the models an instance allows (§5.3) and the debug window (§5.5).

**UI.**
- An "API" page in the navigation, for every logged-in user.
- An "API docs" button on the app page opens it with that app's UUID filled
  in.

## 6. Migrations

One Alembic migration per lot, following the existing naming:

1. `app_users`.
2. `instances.odoo_login`, `instances.models_synced_at`,
   `instances.models_sync_error`; `instance_models`.
3. `api_key_permissions`; `instance_models.is_allowed` (default `false`).
5. `CREATE EXTENSION IF NOT EXISTS pg_trgm`; `call_logs` (partitioned) and its
   first partitions; `call_log_payloads`; `apps.debug_until`.

Lot 4 needs no migration.

Existing data needs no transformation: `instance_users` rows become admins,
and existing XML-RPC instances get a null login until an admin sets it.

## 7. Risks

- **Server-side requests to user-supplied URLs (SSRF).** Addressed in Lot 2
  (§5.2, "Outbound URL protection"): private ranges are blocked at connect
  time, no redirects are followed, and exceptions need an explicit setting.
- **Rights apply to the model called, not to what the call reaches (accepted
  limit).**
  - A key with `write` (or `create`) on a model can create, change or delete
    related records through nested x2many commands in the values, e.g.
    `sale.order.line` through `sale.order`.
  - A key with `read` can filter on other models' fields through domains in
    `search`, `search_read` and `read_group`.

  The owner accepted this: the middleware does not inspect values or domains.
  Odoo still applies its own access rights for the instance's Odoo user, which
  remains the real outer boundary. Admins must keep that Odoo user's rights
  minimal. This limit is stated in the UI's rights screen.
- **Large catalogues.** An Odoo database commonly has 800–1000 models. The
  rights screen must filter and default to "granted only".
- **Deprecated XML-RPC.** Instances on Odoo ≥ 22 or Odoo Online ≥ 21.1 must use
  JSON-2.
- **Personal data in logs.**
  - Error messages (capped at 500 characters) can quote values.
  - Debug bodies hold whatever the app sent and received.

  Both are bounded: the message cap, debug only on an admin's explicit
  action, 24 hours of capture, 7 days of retention, encryption, and access
  for admins only.
- **Log volume.** At about one million calls a day, the log table grows by
  roughly 30 million rows a month. Monthly partitions keep purging cheap, and
  keyset pagination keeps browsing fast. A much higher volume would need
  another store (approach 3 of the discussion).
- **`pg_trgm` requires the right to create an extension.** The migration
  fails on a database where the application user cannot create it. In that
  case a DBA creates the extension once, beforehand.
- **Empty allow-list after the Lot 3 deployment.** Every existing instance
  starts with no allowed model, so apps are refused until an admin allows
  models. This is intended, and must be announced before the deployment.

## 8. To verify against real instances before or while building Lot 4

- The exact HTTP status and JSON body Odoo 19 JSON-2 returns for
  `AccessError`, `MissingError`, `UserError`, `ValidationError` and unknown
  methods. JSON-2 errors are relayed as-is, without `debug`.
- The mapping of XML-RPC `Fault` to JSON-2 errors. Proposed: parse the
  exception class from `faultString`, then map
  - `AccessError` → 403,
  - `MissingError` → 404,
  - `UserError` and `ValidationError` → 422,
  - anything else → 500,
  
  with `message` = Odoo's message. Adjust after observing real faults.
- That the instance's Odoo user can `search_read` `ir.model` on both
  versions. If not, sync fails and manual models are the fallback.
- Odoo 19 read-like methods (`web_search_read`, `web_read`,
  `formatted_read_group`) are **not** part of the `read` right for now (owner
  default: fail closed). Adding them later is a one-line change to the mapping.

### Observed on 2026-11-16 (Lot 2, Task 7)

The tests ran on Odoo 18 Enterprise (XML-RPC) and Odoo 19 Enterprise (JSON-2), both local `odoo-test/` instances with a fresh `mw_test` database and demo data. Every call went through the middleware adapters, and the raw Odoo answer was recorded alongside.

| Case | Odoo 18 XML-RPC (raw → adapter) | Odoo 19 JSON-2 (raw = adapter) |
|---|---|---|
| `ir.model` `search_read` (sync) | works, 140 models | works, 146 models |
| `read` on a missing id | no error, returns `[]` | no error, `200 []` |
| `write` / `unlink` on a missing id (MissingError) | `faultCode 2`, message only → 422 `UserError` | 404 `odoo.exceptions.MissingError` |
| AccessError (internal user writes `res.company`) | `faultCode 4` → 403 `AccessError` | 403 `odoo.exceptions.AccessError` |
| ValidationError (partner without name) | `faultCode 2` → 422 `UserError` | 422 `odoo.exceptions.ValidationError` |
| UserError (delete the admin user) | `faultCode 2` → 422 `UserError` | 422 `odoo.exceptions.UserError` |
| Unknown method | `faultCode 1`, `AttributeError` traceback → 500 | 404 `werkzeug.exceptions.NotFound` |
| Private method (`_compute_display_name`) | `faultCode 4` → 403 `AccessError` | 403 `odoo.exceptions.AccessError` |
| Invalid domain field | `faultCode 1`, `ValueError` traceback → 500 | 500 `builtins.ValueError` |
| Unknown model | `faultCode 2` → 422 `UserError` | 404 `werkzeug.exceptions.NotFound` |
| Wrong API key | `authenticate` returns `False` → `OdooAuthFailed` | 401 → `OdooAuthFailed` |

Conclusions:

- **XML-RPC fault codes.** Odoo answers with `faultCode` 2 (UserError and every subclass, MissingError and ValidationError included), 4 (AccessError) and 1 (anything else, with a traceback). Ruling R1 (code first, class parsed only for code 1) matches.
- **MissingError over XML-RPC** cannot be told apart from a UserError: Odoo sends only the message, and that message is translated into the user's language. It stays 422 on XML-RPC and is 404 on JSON-2. This is accepted unless the owner decides otherwise.
- **XML-RPC messages for codes 2 to 4 can span several lines.** The first line carries the main sentence, e.g. "Record does not exist or has been deleted." The adapter currently keeps only the last line ("Contact your administrator…"). **To fix:** for codes 2 to 4, use the whole fault string, collapsed and truncated, as the message.
- **Unknown model and unknown method** give 422 or 500 on XML-RPC but 404 on JSON-2. This is accepted: the error is relayed as Odoo raised it.
- **Parameter names differ by version and by model on Odoo ≤ 18.** Odoo 18 `res.partner.write` takes `vals`, while `res.company.write` takes `values`. Odoo 19 JSON-2 accepts `vals` everywhere tested. With a plain pass-through, an app writing through an XML-RPC instance would have to know each model's own parameter name. **The owner decided "B" on 2026-11-16: the main parameters of the mapped methods are sent positionally over XML-RPC (§5.2, "XML-RPC adapter").**

## 9. Left to the builder

- Module, class and file names within the existing layout conventions.
- Pydantic schema details and response field order.
- UI layout details within PrimeVue, following the existing screens.
- The testing approach. Since Lot 1, the project has a pytest suite on a
  dedicated test database; later lots extend it.
- How the log maintenance job is scheduled inside the app, within the rule
  "startup plus daily, one worker at a time".
- The CSV column order and the cursor encoding.
- How the in-memory `uid` cache is implemented (a dict guarded by a lock is
  enough).
