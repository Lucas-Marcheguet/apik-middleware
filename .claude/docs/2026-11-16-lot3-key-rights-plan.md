# Lot 3 — Models allowed for apps and API key rights — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An instance admin decides which catalogue models apps may use (none by default), and each API key gets `read` / `create` / `write` / `unlink` rights per model within that set, editable from the app page.

**Architecture:**
- **Storage.** One migration adds `instance_models.is_allowed` and the `api_key_permissions` table. Rights are stored as `right:<name>` rows, so that phase 2 can add literal method names without a data migration.
- **Code.** A domain module holds the right-to-methods mapping. A `PermissionRepository` and a `PermissionService` manage a key's rights. The catalogue service gains the bulk "allow / withdraw" operation.
- **UI.** The Models tab gains the allow-list, and the app page gains a rights dialog per key plus "copy rights from" at key creation.

**Tech Stack:** FastAPI, SQLAlchemy 2 async + psycopg, Alembic, pytest + pytest-asyncio + httpx. UI: Vue 3 + PrimeVue 4 (Aura), TypeScript.

**Spec:** `/home/lma/sandbox/apik-middleware-project/docs/2026-11-13-odoo-adapters-key-rights-design.md`, §5.3 (this lot, including "Models allowed for apps (instance level)") and §7 (the accepted limit the rights screen must state). Read them alongside this plan. The call-time checks (§5.4) belong to Lot 4, not here.

## Global Constraints

- **Code root.** Backend root: `/home/lma/sandbox/apik-middleware-project/backend` (git, branch `main` at `6509ebc`; work on a feature branch). Import roots are `domain`, `adapters`, `services`, `routes` and `schemas` under `src/`. The UI root is `/home/lma/sandbox/apik-middleware-project/client`, which is **not** a git repository.
- **Hexagonal layout.** Dataclasses and Protocols go in `domain/`, SQLAlchemy in `adapters/sqlalchemy/`, logic in `services/`, FastAPI in `routes/` and Pydantic in `schemas/`.
- **Error families** are mapped in `src/main.py`: `Unauthorized` 401, `Forbidden` 403, `NotFound` 404, `Conflict` 409 (`{"detail", "field"}`), and `Unprocessable` 422 (`{"detail": "Missing or invalid fields", "missing_fields": [], "invalid_fields": [{"field", "message"}]}`).
- **Visibility.** An unrelated user gets 404, never 403. A member attempting an admin action gets 403 (`AccessService.admin_instance`). Key and rights routes are open to the instance's admins and to the app's members (`AccessService.app`).
- **Request bodies** use `schemas.common.RequestModel`, which rejects unknown fields.
- **Fail closed.** A rights request that names anything outside the key's own instance, or outside what the instance allows, is refused. It is never silently ignored.
- **Right storage.** Rights are stored with the `right:` prefix (`right:read`, `right:create`, `right:write`, `right:unlink`). The API and UI speak plain names (`read`, …).
- **The mapping**, verbatim from the spec:
  - `read` → `read`, `search`, `search_read`, `search_count`, `fields_get`, `name_search`, `read_group`;
  - `create` → `create`;
  - `write` → `write`;
  - `unlink` → `unlink`.
- **Tests** never touch the network. API tests use the `fake_odoo` fixture of `tests/conftest.py`. The Postgres container must be running.
- **Commits** go on the feature branch only, and end with the implementer's own Co-Authored-By line. Never push.
- **Language.** All code, comments and identifiers are in English.
- **UI.** Build on `MembersPanel.vue` / `ModelsPanel.vue` patterns: `notify` and `confirmAction` (`src/utils/feedback.ts`), `notifyError`, `formatDateTime` and `useValidation`. Styles use only the `--app-*` / `--p-*` tokens.

## Review Focus

1. **A PUT that names a model of another instance, or a model the instance does not allow**, gives 422 and changes **nothing**, not even the valid rows of the same body. Test: Task 3.
2. **Withdraw, edit, re-allow.** A model is withdrawn while a key has rights on it. The key's rights on other models are then edited, and the model is re-allowed. The original rights on that model come back untouched. Test: Task 3.
3. **A revoked key's rights** can still be read (200) but not replaced (409). Test: Task 3.
4. **Copying rights from a key of another app** gives 422, and no key is created. Test: Task 4.
5. **The same model twice in one PUT body** gives 422, while a right repeated inside one row (`["read", "read"]`) is accepted and de-duplicated. Test: Task 3.

---

### Task 1: Schema: allow-list column and `api_key_permissions`

**Files:**
- Modify: `src/adapters/sqlalchemy/models/catalogue.py` (`is_allowed`)
- Create: `src/adapters/sqlalchemy/models/permission.py` (the `api_key_permissions` Table), registered in the bottom import of `src/adapters/sqlalchemy/models/__init__.py`
- Create: `migrations/versions/2026_11_16_1400-<rev>_allowed_models_and_key_permissions.py` (down_revision `f651ad3cea8d`)
- Modify: `src/domain/catalogue.py`, `src/adapters/sqlalchemy/catalogue.py` (`is_allowed` in `CatalogueEntry`)
- Modify: `src/schemas/instances/catalogue.py` (`ModelResponse.is_allowed`)
- Modify: `tests/conftest.py` (add `api_key_permissions` to `TABLES`)
- Test: `tests/test_allowed_models_api.py`

**Interfaces:**
- Produces (DB), exactly per spec §5.3:
  - `instance_models.is_allowed`: boolean, not null, `server_default false`.
  - table `api_key_permissions`, declared as a `Table` like `app_users` (no surrogate `id`):
    - `api_key_id`: FK `api_keys.id`, `ON DELETE CASCADE`;
    - `instance_model_id`: FK `instance_models.id`, `ON DELETE CASCADE`, indexed;
    - `method`: text;
    - primary key `(api_key_id, instance_model_id, method)`.
- Produces (domain): `CatalogueEntry` gains `is_allowed: bool` after `is_available`. `add_manual` and `apply_sync` inserts never set it, so the server default applies, and `apply_sync` never updates it.
- Produces (schema): `ModelResponse` gains `is_allowed: bool`.

- [ ] **Step 1: Write the failing API tests** (`tests/test_allowed_models_api.py`)

- `test_models_start_not_allowed`:
  - `fake_odoo.models = [OdooModelInfo("res.partner", "Contact")]`, then `make_instance`;
  - a manual model `x_custom.thing` is added;
  - `GET /models` gives `is_allowed is False` for both.
- `test_sync_keeps_is_allowed`: set `is_allowed = true` directly in the DB for `res.partner`, sync again, and it is still `True`.

- [ ] **Step 2: Run them to see them fail**

Run: `uv run pytest tests/test_allowed_models_api.py -v`
Expected: FAIL on the missing `is_allowed` key.

- [ ] **Step 3: Implement the column, the Table, the migration (autogenerate, then check it has exactly the column, table, index and constraints above), and the domain and schema field**

- [ ] **Step 4: Apply the migration and run all the tests**

Run: `uv run alembic upgrade head && uv run pytest -v`
Expected: all passed.

- [ ] **Step 5: Commit**

`git commit -m "feat: add instance_models.is_allowed and api_key_permissions"`

---

### Task 2: Allow and withdraw models (instance level)

**Files:**
- Modify: `src/domain/catalogue.py` (Protocol), `src/adapters/sqlalchemy/catalogue.py`
- Modify: `src/domain/errors.py` (`UnknownModels`)
- Modify: `src/services/catalogue.py`, `src/schemas/instances/catalogue.py`, `src/routes/users/catalogue.py`
- Test: `tests/test_allowed_models_api.py` (extend)

**Interfaces:**
- Consumes: Task 1 schema.
- Produces (`domain/errors.py`): `UnknownModels(Unprocessable)` with `__init__(self, field: str, ids: list[int])`:
  - message: `"Unknown model id(s) for this instance: " + ", ".join(sorted ids)`;
  - `field` as given. Task 3 reuses it with `field="model_id"`.
- Produces (`CatalogueRepository`):
  - `async def set_allowed(self, instance_id: int, entry_ids: list[int], allowed: bool) -> int`:
    - one `UPDATE ... WHERE instance_id = :i AND id IN (:ids)`, returning the number of rows updated;
    - it raises `UnknownModels("model_ids", missing)` **before** writing if any id is not an entry of the instance.
  - `async def key_counts(self, instance_id: int) -> dict[int, int]`: entry id → number of distinct keys with at least one `api_key_permissions` row on it. Entries without rights are absent.
- Produces (`CatalogueService`):
  - `async def set_allowed(self, user, instance_id, entry_ids: list[int], allowed: bool) -> int`, admin only;
  - `list_models` returns `list[tuple[CatalogueEntry, int | None]]`. The `int` is the key count for admins (0 when absent) and `None` for members.
- Produces (schemas):
  - `ModelAllowedUpdate(RequestModel)`: `model_ids: list[int] = Field(min_length=1)`, `allowed: bool`;
  - `ModelResponse` gains `key_count: int | None`, null for members **[plan's call]**: the spec only says admins carry it;
  - response `{"updated": int}`.
- Produces route `PATCH /instances/{instance_id}/models/allowed` in `routes/users/catalogue.py`.

- [ ] **Step 1: Write the failing tests** (extend `tests/test_allowed_models_api.py`)

- `test_admin_allows_and_withdraws`:
  - PATCH `{"model_ids": [p, x], "allowed": true}` → 200 `{"updated": 2}`, and `GET` shows both `is_allowed`;
  - PATCH `{"model_ids": [p], "allowed": false}` → `res.partner` is no longer allowed.
- `test_allow_unavailable_model`: an entry made unavailable by a sync can be allowed (200).
- `test_unknown_ids_change_nothing`:
  - a body mixing a valid id and an id of another instance → 422, `invalid_fields[0]["field"] == "model_ids"`;
  - the valid model is still not allowed.
- `test_member_cannot_change_allowlist`: member → 403; stranger → 404; the member's `GET` shows `is_allowed` and `key_count is None`.
- `test_admin_sees_key_count`: insert two `api_key_permissions` rows on `res.partner` for one key and one row for a second key. Admin `GET` → `key_count == 2` for `res.partner`, and `0` for the others.

- [ ] **Step 2: Run them to see them fail**

Run: `uv run pytest tests/test_allowed_models_api.py -v`
Expected: 405/404 on the missing route.

- [ ] **Step 3: Implement the error, the repository methods, the service method, the schemas and the route**

- [ ] **Step 4: Run all the tests**

Run: `uv run pytest -v`
Expected: all passed.

- [ ] **Step 5: Commit**

`git commit -m "feat: let instance admins allow models for apps"`

---

### Task 3: Key rights (read and replace)

**Files:**
- Create: `src/domain/permission.py`
- Create: `src/adapters/sqlalchemy/permission.py`
- Modify: `src/domain/api_key.py`, `src/adapters/sqlalchemy/api_key.py` (`get`)
- Modify: `src/domain/errors.py`
- Create: `src/services/permission.py`; modify `src/services/__init__.py` (DI)
- Create: `src/schemas/instances/permission.py`
- Modify: `src/routes/users/instances.py` (two routes next to the api-key routes)
- Test: `tests/test_key_permissions_api.py`

**Interfaces:**
- Consumes:
  - `UnknownModels` and `CatalogueRepository` (Task 2);
  - `AccessService.app(user, instance_id, app_id) -> (App, Role)`.
- Produces (`domain/permission.py`):
  ```python
  class Right(StrEnum): READ = "read"; CREATE = "create"; WRITE = "write"; UNLINK = "unlink"
  RIGHT_METHODS: dict[Right, frozenset[str]]       # the spec mapping, verbatim (Global Constraints)
  RIGHT_PREFIX = "right:"
  def right_for_method(method: str) -> Right | None  # Lot 4 uses it

  @dataclass
  class KeyPermission:
      model_id: int; model: str; is_available: bool; is_allowed: bool; rights: list[Right]  # sorted by enum order

  class PermissionRepository(Protocol):
      async def list_for_key(self, key_id: int) -> list[KeyPermission]          # models with ≥ 1 right, ordered by model
      async def replace_allowed(self, key_id: int, instance_id: int, grants: dict[int, set[Right]]) -> None
  ```
  - `replace_allowed`, in **one transaction**:
    - delete the key's `right:*` rows on the instance's **allowed** entries;
    - insert one row per (entry, right) in `grants`;
    - rows on non-allowed entries are untouched.
- Produces (`ApiKeyRepository`): `async def get(self, app_id: int, key_id: int) -> ApiKey | None`.
- Produces (`domain/errors.py`):
  - `ModelNotAllowed(Unprocessable)`: `field = "model_id"`, built as `ModelNotAllowed(model: str)`, with message `f"Model not allowed for apps by the instance: {model}"`;
  - `DuplicateModel(Unprocessable)`: `field = "model_id"`, message `"Each model may appear only once"`;
  - `ApiKeyRevoked(Conflict)`: message `"Rights of a revoked key cannot be changed"`.
- Produces (`services/permission.py`):
  ```python
  class PermissionService:
      def __init__(self, access: AccessService, api_keys: ApiKeyRepository,
                   catalogue: CatalogueRepository, permissions: PermissionRepository): ...
      async def get(self, user, instance_id, app_id, key_id) -> list[KeyPermission]
      async def replace(self, user, instance_id, app_id, key_id, grants: list[tuple[int, list[Right]]]) -> list[KeyPermission]
  ```
  - Both start with `access.app`. A key not of this app → `ApiKeyNotFound`.
  - `replace` checks, before any write and in this order:
    1. revoked key → `ApiKeyRevoked`;
    2. the same model id twice → `DuplicateModel`;
    3. ids that are not entries of the instance → `UnknownModels("model_id", ids)`;
    4. an entry that is not allowed → `ModelNotAllowed(entry.model)`.

    Rights inside a row are de-duplicated. A row with `rights: []` removes that model's rights. `replace` returns `get`'s result.
- Produces (schemas):
  - `PermissionRow(RequestModel)`: `model_id: int`, `rights: list[Right]`;
  - the PUT body is `list[PermissionRow]`;
  - `PermissionResponse`: `model_id`, `model`, `is_available`, `is_allowed`, `rights: list[Right]`.
- Produces routes, exactly per spec §5.3:
  - `GET` and `PUT /instances/{instance_id}/apps/{app_id}/api-keys/{key_id}/permissions` → `list[PermissionResponse]`.

- [ ] **Step 1: Write the failing tests** (`tests/test_key_permissions_api.py`)

Setup: Alice owns an instance whose catalogue holds `res.partner` (P), `sale.order` (S) and `crm.lead` (C). P and S are allowed; C is not. App A1 has key K1; Bob is a member of A1; app A2 has key K2.

- `test_right_mapping`:
  - `right_for_method("search_read") is Right.READ`;
  - `right_for_method("create") is Right.CREATE`;
  - `right_for_method("action_confirm") is None`;
  - `right_for_method("web_search_read") is None`.
- `test_put_then_get`:
  - PUT `[{"model_id": P, "rights": ["read", "write"]}, {"model_id": S, "rights": ["read"]}]` → 200;
  - GET → two rows ordered by model, P with `["read", "write"]`, `is_allowed True`;
  - the DB holds `right:read` / `right:write` rows.
- `test_put_replaces_whole_set`: a second PUT `[{"model_id": S, "rights": ["create"]}]` → GET shows only S `["create"]`.
- `test_empty_body_clears`: PUT `[]` → GET `[]`.
- `test_rejections_change_nothing` (Review Focus 1, parametrised). Each body below gives 422, and the earlier rights stay exactly as they were:
  - a valid P row plus a model id of another instance;
  - a valid P row plus `C`, expecting the `"Model not allowed for apps by the instance: crm.lead"` message.
- `test_duplicate_model_and_rights` (Review Focus 5):
  - P twice → 422 `field == "model_id"`;
  - `["read", "read"]` → 200 and stored once.
- `test_withdraw_keeps_rights_inactive` (Review Focus 2):
  1. grant P `["read"]` and S `["write"]`;
  2. withdraw P (Task 2 route);
  3. GET → P with `is_allowed False`, rights still `["read"]`;
  4. PUT `[{"model_id": S, "rights": ["read"]}]` → 200, and P's rows are untouched;
  5. re-allow P → GET shows P `["read"]` and S `["read"]`.
- `test_revoked_key` (Review Focus 3): revoke K1. GET → 200; PUT → 409 `"Rights of a revoked key cannot be changed"`.
- `test_access`:
  - Bob can GET and PUT on K1 (200);
  - Bob gets 404 on K2's permissions;
  - a stranger gets 404;
  - K2's id under A1's path → 404 `"API key not found"`.
- `test_unknown_right_rejected`: `rights: ["delete"]` → 422.

- [ ] **Step 2: Run them to see them fail**

Run: `uv run pytest tests/test_key_permissions_api.py -v`
Expected: import error on `domain.permission`.

- [ ] **Step 3: Implement the domain module, errors, repositories, service, schemas, routes and DI provider `get_permission_service`**

- [ ] **Step 4: Run all the tests**

Run: `uv run pytest -v`
Expected: all passed.

- [ ] **Step 5: Commit**

`git commit -m "feat: per-key model rights within the instance allow-list"`

---

### Task 4: Copy rights at key creation

**Files:**
- Modify: `src/schemas/instances/api_key.py` (`ApiKeyCreate.copy_permissions_from`)
- Modify: `src/domain/api_key.py`, `src/adapters/sqlalchemy/api_key.py` (`create`)
- Modify: `src/services/api_key.py`, `src/routes/users/instances.py`
- Modify: `src/domain/errors.py` (`InvalidCopySource`)
- Test: `tests/test_key_permissions_api.py` (extend)

**Interfaces:**
- Consumes: `ApiKeyRepository.get` (Task 3).
- Produces:
  - `ApiKeyCreate` gains `copy_permissions_from: int | None = None`.
  - `ApiKeyRepository.create(..., copy_permissions_from: int | None = None)` inserts the key, flushes, then runs `INSERT INTO api_key_permissions SELECT :new_id, instance_model_id, method FROM api_key_permissions WHERE api_key_id = :src`, and commits **once**. Every row is copied, including the inactive ones (spec §5.3).
  - `ApiKeyService.create_key(..., copy_permissions_from: int | None = None)` checks the source with `api_keys.get(app.id, src)`, revoked keys included. When there is none, it raises `InvalidCopySource()` before creating anything.
  - `InvalidCopySource(Unprocessable)`: `field = "copy_permissions_from"`, message `"Rights can only be copied from another key of the same app"`.

- [ ] **Step 1: Write the failing tests**

- `test_copy_rights_at_creation`:
  - K1 has P `["read"]`; P is then withdrawn, so that row is inactive;
  - POST `/api-keys` `{"copy_permissions_from": K1}` → 201;
  - the new key's GET shows P `["read"]`, `is_allowed False`.
- `test_copy_from_revoked_key`: copying from a revoked key of the same app is accepted (201).
- `test_copy_from_other_app_creates_nothing` (Review Focus 4): `copy_permissions_from = K2` (app A2) → 422, `field == "copy_permissions_from"`, and A1's key list is unchanged.

- [ ] **Step 2: Run them to see them fail**

Run: `uv run pytest tests/test_key_permissions_api.py -k copy -v`
Expected: 422 on the unknown field `copy_permissions_from`.

- [ ] **Step 3: Implement**

- [ ] **Step 4: Run all the tests**

Run: `uv run pytest -v`
Expected: all passed.

- [ ] **Step 5: Commit**

`git commit -m "feat: copy rights from another key of the app at creation"`

---

### Task 5: UI — allow-list in the Models tab

**Files:**
- Modify: `web/src/api/types.ts` (`CatalogueModel.is_allowed: boolean`, `key_count: number | null`)
- Modify: `web/src/api/instances.ts` (`modelsApi.setAllowed(instanceId, modelIds: number[], allowed: boolean) => Promise<{ updated: number }>`)
- Modify: `web/src/components/ModelsPanel.vue`

**Interfaces:**
- Consumes: Task 2 route and fields.

- [ ] **Step 1: Columns, selection and filter**

`ModelsPanel` gains:
- an "Allowed for apps" column, with a Tag "allowed" (success) or "—";
- for admins only, row selection (DataTable `selection`, multiple) and two buttons, "Allow selected" and "Withdraw selected", enabled while the selection is non-empty;
- a toggle "Allowed only" next to the text filter.

Members see the column without selection or buttons.

- [ ] **Step 2: Confirmations**

- **Withdraw:** when the selected allowed models have `key_count > 0`, use `confirmAction` with the message `Withdraw ${n} model(s)? ${k} key(s) have rights on them: those rights become inactive until the model is allowed again.` (`k` = the sum of `key_count`). Without affected keys, withdraw directly.
- **Delete a manual model:** the existing confirmation adds `${key_count} key(s) have rights on it and will lose them.` when `key_count > 0`.

After a change, reload the list and clear the selection.

- [ ] **Step 3: Verify**

Run (from `web/`): `npm run type-check && npm run lint && npm run build-only`
Expected: no errors.

---

### Task 6: UI — key rights dialog and copy at creation

**Files:**
- Modify: `web/src/api/types.ts`:
  - `Right = 'read' | 'create' | 'write' | 'unlink'`;
  - `KeyPermission { model_id: number; model: string; is_available: boolean; is_allowed: boolean; rights: Right[] }`;
  - `ApiKeyCreate.copy_permissions_from?: number`.
- Modify: `web/src/api/instances.ts`:
  - `permissionsApi.get(instanceId, appId, keyId)`;
  - `permissionsApi.replace(instanceId, appId, keyId, rows: { model_id: number; rights: Right[] }[])`.
- Create: `web/src/components/KeyRightsDialog.vue`
- Modify: `web/src/views/AppDetailView.vue` (a "Rights" action per key), `web/src/components/ApiKeyCreateDialog.vue` ("Copy rights from")

**Interfaces:**
- Consumes: Task 3 and 4 routes; `modelsApi.list` (Task 5 types).
- Produces: `KeyRightsDialog.vue`, with
  - props `{ instanceId: number; appId: number; apiKey: ApiKey }`;
  - `v-model` visibility;
  - emits `saved`.

- [ ] **Step 1: `KeyRightsDialog.vue`**

- **Data.** On open, load `modelsApi.list` and `permissionsApi.get` in parallel. The rows are every allowed model, plus the models where the key holds rights but that are no longer allowed.
- **Table.** One row per model: technical name, label, and 4 checkboxes (Read, Create, Write, Unlink). Then:
  - a text filter;
  - "Show only granted models", **on by default**;
  - unavailable models and non-allowed rows greyed, with a Tag "unavailable" or "not allowed by the instance";
  - the checkboxes of non-allowed rows disabled.
- **Saving.** Save sends `replace` with the rows of **allowed** models only, those with an empty `rights` list included.
- **Revoked key.** When `apiKey.revoked_at` is set, the dialog is read-only and has no Save button.
- **Spec §7 limit.** The dialog shows this `Message` (severity `info`) above the table:

  > Rights apply to the model called. A key with write or create on a model can also change related records through that model's values, and a key with read can filter on other models' fields. Odoo's own access rights for the instance's Odoo user remain the outer limit: keep that user's rights minimal.

- [ ] **Step 2: Wire the dialog and the copy**

- In `AppDetailView.vue`, add a "Rights" button (icon `pi pi-shield`, tooltip "Rights") to each key row. It opens `KeyRightsDialog`.
- In `ApiKeyCreateDialog.vue`:
  - add the prop `keys: ApiKey[]` (the app's keys, revoked ones included);
  - add a Select "Copy rights from", optional, whose options read `prefix` plus " (revoked)" when revoked;
  - send `copy_permissions_from` when a key is chosen.

- [ ] **Step 3: Verify**

Run (from `web/`): `npm run type-check && npm run lint && npm run build-only`
Expected: no errors.

The browser check is left to the owner:
- an admin allows two models;
- a member opens a key's Rights, grants read on one model and saves;
- the admin withdraws that model, and the row turns grey with its rights kept.
