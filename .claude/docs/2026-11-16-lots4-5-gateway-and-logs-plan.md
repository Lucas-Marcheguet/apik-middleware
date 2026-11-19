# Lots 4 and 5 — JSON-2 gateway for apps and call logs — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:**
- Apps call `POST /json/2/{model}/{method}` with their API key. The middleware enforces the instance allow-list and the key's rights, then forwards the call to Odoo.
- Every call made with a valid key is logged. Admins and members can browse, search and export the logs, and an admin can open a 24 h debug window that also keeps the bodies.

**Architecture:**
- Lot 4 adds a `GatewayService` that authorizes a call in the spec's order and then calls `OdooClient.call`. A dedicated route parses the JSON-2 body itself and renders every error in the JSON-2 shape.
- Lot 5 adds a monthly-partitioned `call_logs` table, written after the response by a background task with its own session, plus an encrypted `call_log_payloads` table for debug bodies.
- A daily maintenance job, run by one worker at a time, creates future partitions and enforces retention. A logs API and a Logs tab expose the data.

**Tech Stack:**
- Backend: FastAPI (BackgroundTasks, StreamingResponse), SQLAlchemy 2 async + psycopg, Postgres declarative partitioning and `pg_trgm`, Alembic, pytest.
- UI: Vue 3 + PrimeVue 4 (Aura), TypeScript.

**Spec:** `/home/lma/sandbox/apik-middleware-project/docs/2026-11-13-odoo-adapters-key-rights-design.md`. Read it alongside this plan, in particular:
- §5.2 "XML-RPC adapter" (the 2026-11-16 positional amendment);
- §5.4 (Lot 4);
- §5.5 (Lot 5);
- §6 (migration 5);
- §7 (risks);
- §8 "Observed on 2026-11-16".

## Global Constraints

**Repository and layout**
- Backend root: `/home/lma/sandbox/apik-middleware-project/backend` (git). Work on a feature branch from `main` at `d237358`. Import roots in `src/`: `domain`, `adapters`, `services`, `routes`, `schemas`, `config`.
- UI root: `/home/lma/sandbox/apik-middleware-project/client`. It is **not** a git repository.
- Hexagonal layout:
  - `domain/`: dataclasses and Protocols;
  - `adapters/sqlalchemy/` and `adapters/odoo/`: implementations;
  - `services/`: logic;
  - `routes/`: FastAPI;
  - `schemas/`: Pydantic.

**Errors and access**
- On the user-facing API, error families are mapped in `src/main.py`:
  - 401, 403, 404 → `{"detail"}`;
  - 409 → `{"detail", "field"}`;
  - 422 → `{"detail": "Missing or invalid fields", "missing_fields", "invalid_fields"}`;
  - `OdooError` → 502 or 504 `{"detail"}`.
- **The `/json/2` routes never use those shapes.** Every error there is `{"name", "message", "arguments", "context"}` (spec §5.4).
- Unrelated user → 404, never 403. A member attempting an admin action → 403.

**Fail closed and data protection**
- Fail closed: an unknown model, an unavailable model, a model the instance does not allow, a method outside the mapping, a missing right, a revoked or expired key, a disabled app: each one rejects the call **before** Odoo is contacted.
- The instance's Odoo API key never appears in a response, log line, exception message or repr.
- Request and response bodies **never** go to the server log. They are stored only during an app's debug window, encrypted (`EncryptedString`, `APP_ENCRYPTION_KEY`), readable by admins only, and purged after 7 days.

**Values fixed by the spec**
- Rights mapping: `domain.permission.RIGHT_METHODS`, unchanged.
- Debug window: 24 hours.
- Body cap: 1 MB per body.
- `error_message` cap: 500 characters.
- `APP_LOG_RETENTION_DAYS` = 180. `APP_LOG_PAYLOAD_RETENTION_DAYS` = 7.
- List page size: 50. Count cap: 10 000 (shown as "10 000+").

**Tests, commits, language, UI**
- No test touches the network. API tests use `fake_odoo` from `tests/conftest.py`. The Postgres container must be running.
- Commit on the feature branch only, never push. End each commit with your own Co-Authored-By line.
- All code, comments and identifiers in English.
- UI: build on the patterns of `ModelsPanel.vue`, `KeyRightsDialog.vue` and `InstanceDetailView.vue` (tabs, `?tab=` in the URL); use `notify`, `confirmAction`, `notifyError` and `formatDateTime`; use only the `--app-*` and `--p-*` tokens.

## Review Focus

1. **`ids` that are not a plain list of integers.** `[true, 1]`, `"1"`, `[1.5]` or `null` items give 422 `apik_middleware.ValidationError`, and Odoo is never called (`bool` is an `int` subclass in Python). Test: Task 4.
2. **A model or method the middleware does not know** is refused with 403 before any Odoo call, and the path segment never reaches the Odoo URL. Examples: `RES.PARTNER`, `res.partner.x` (not in the catalogue), `__init__`. Test: Task 4.
3. **An Odoo result that is not JSON-native** comes back as a 200 with a JSON-encodable value, not a 500. XML-RPC can return a `datetime` or bytes. Test: Task 4.
4. **The debug window boundary.** A call made after `debug_until` keeps no body. A call made before it keeps both bodies, and the stored bytes are not the plaintext. Test: Task 6, plus the encryption check of Task 5.
5. **Quick search with `%` or `_`** matches literally: searching `50%` does not match everything. Test: Task 9.

---

### Task 1: Odoo adapter follow-ups from the §8 verification

**Files:**
- Modify: `src/adapters/odoo/xmlrpc.py` (`fault_to_error`, `call`)
- Test: `tests/test_odoo_xmlrpc.py`

**Interfaces:**
- **`fault_to_error`.** For `faultCode` 2, 3 and 4, the message becomes the whole `faultString`: lines stripped, empty ones dropped, joined with `" "`, truncated to 1000 characters **[plan's call]**. Code 1 and other codes keep the current behaviour (class and message parsed from the traceback; the traceback itself is never relayed).
- **Positional parameters.** New module constant in `xmlrpc.py` (spec §5.2 amendment):
  ```python
  POSITIONAL_PARAMS: Mapping[str, tuple[str, ...]] = MappingProxyType({
      "create": ("vals_list",), "write": ("vals",), "read": ("fields",),
      "search": ("domain",), "search_read": ("domain",), "search_count": ("domain",),
      "read_group": ("domain",), "name_search": ("name", "domain"),
      "fields_get": (), "unlink": (),
  })
  def split_args(method: str, ids: list[int] | None, params: dict[str, Any]) -> tuple[list, dict[str, Any]]
  ```
  - The positional list is `[ids]` when `ids is not None`, then the values of the method's names, in order, up to the first name missing from `params`.
  - The returned kwargs are the remaining params.
  - A method absent from the table → `([ids] or [], params)`, unchanged.
- **`XmlRpcOdooClient.call`** uses `split_args`, and adds `context` to the kwargs when it is given.

- [ ] **Step 1: Write the failing tests**

- `test_fault_message_keeps_every_line`: `fault_to_error(Fault(2, "Record does not exist or has been deleted.\n(Record: res.partner(9,), User: 2)"))`.message == `"Record does not exist or has been deleted. (Record: res.partner(9,), User: 2)"`, with status 422.
- `test_fault_message_access_error_multiline`: `Fault(4, "You are not allowed to modify 'Companies' (res.company) records.\n\nContact your administrator to request access if necessary.")` → the message starts with `"You are not allowed to modify"`, status 403.
- `test_split_args`, parametrised:
  - `("write", [7], {"vals": {"name": "x"}, "context": None})` → `([[7], {"name": "x"}], {"context": None})`;
  - `("create", None, {"vals_list": [{"name": "x"}]})` → `([[{"name": "x"}]], {})`;
  - `("search_read", None, {"domain": [], "fields": ["name"], "limit": 5})` → `([[]], {"fields": ["name"], "limit": 5})`;
  - `("name_search", None, {"domain": [], "limit": 5})` → `([], {"domain": [], "limit": 5})`, because `name` is missing so translation stops;
  - `("action_confirm", [3], {"x": 1})` → `([[3]], {"x": 1})`.
- `test_call_sends_positional_vals`: through the MockTransport, `call("res.company", "write", [1], {"vals": {"name": "x"}}, {"lang": "fr_FR"})` sends `args == [[1], {"name": "x"}]` and `kwargs == {"context": {"lang": "fr_FR"}}`.

- [ ] **Step 2: Run them to see them fail**

Run: `uv run pytest tests/test_odoo_xmlrpc.py -v`. Expected: FAIL on the message assertions and on the missing `split_args`.

- [ ] **Step 3: Implement**

- [ ] **Step 4: Run all the tests**

Run: `uv run pytest -v`. Expected: all pass.

- [ ] **Step 5: Commit**

`git commit -m "fix: keep full XML-RPC fault messages and send main params positionally"`

---

### Task 2: Hardening carried from Lots 2 and 3

**Files:**
- Modify: `src/schemas/common.py` (`DbId`)
- Modify: every route module with integer path parameters (`src/routes/users/*.py`), plus `src/schemas/instances/catalogue.py`, `src/schemas/instances/permission.py` and `src/schemas/instances/api_key.py`
- Modify: `src/adapters/sqlalchemy/catalogue.py` (`set_allowed` lock)
- Modify: `src/adapters/sqlalchemy/permission.py` (`lock_for_replace`)
- Test: `tests/test_hardening_api.py`

**Interfaces:**
- **Bounded ids.** `schemas/common.py` gains `DbId = Annotated[int, Field(ge=1, le=2**31 - 1)]`. It is used for:
  - every integer path parameter (`instance_id`, `app_id`, `key_id`, `model_id`, `user_id`);
  - the body ids: the `model_ids` items, `PermissionRow.model_id`, and `ApiKeyCreate.copy_permissions_from`.

  Out-of-range values give 422 instead of a DB error 500.
- **Lock mode.** `set_allowed` locks with `with_for_update(key_share=True)` instead of `with_for_update()`. This removes the deadlock with key creation that copies rights (Lot 3 parked finding).
- **Vanished key.** `lock_for_replace` raises `ApiKeyNotFound` when the locked key row no longer exists.

- [ ] **Step 1: Write the failing tests** (`tests/test_hardening_api.py`)

- `test_huge_path_id_is_422`: `GET /instances/2147483648` → 422, and `GET /instances/0` → 422.
- `test_huge_body_ids_are_422`, each case → 422:
  - `PATCH /models/allowed` with `{"model_ids": [2147483648], "allowed": true}`;
  - `PUT .../permissions` with `[{"model_id": 2147483648, "rights": []}]`;
  - `POST .../api-keys` with `{"copy_permissions_from": 2147483648}`.
- `test_set_allowed_uses_key_share_lock`: assert the compiled SQL of the lock query contains `FOR NO KEY UPDATE`. Build it through a small helper (`SqlCatalogueRepository._allowed_lock_query`) so that it can be compiled with the postgresql dialect.

- [ ] **Step 2: Run them to see them fail**

Run: `uv run pytest tests/test_hardening_api.py -v`. Expected: 500 or DB errors, and a failing assertion on `FOR UPDATE`.

- [ ] **Step 3: Implement**

- [ ] **Step 4: Run all the tests**

Run: `uv run pytest -v`. Expected: all pass.

- [ ] **Step 5: Commit**

`git commit -m "fix: bound database ids and relax the allow-list lock"`

---

### Task 3: Call authorization (Lot 4 core)

**Files:**
- Modify: `src/services/api_key.py` (`AppCaller`, `AppAuthService.resolve`)
- Modify: `src/domain/instance.py` and `src/adapters/sqlalchemy/instance.py` (`InstanceRepository.get`)
- Modify: `src/domain/catalogue.py` and `src/adapters/sqlalchemy/catalogue.py` (`get_by_model`)
- Modify: `src/domain/permission.py` and `src/adapters/sqlalchemy/permission.py` (`has_right`)
- Modify: `src/domain/errors.py` (`GatewayDenied`)
- Create: `src/services/gateway.py`; modify `src/services/__init__.py` (`get_gateway_service`, `get_app_auth_service` unchanged)
- Test: `tests/test_gateway_service.py`

**Interfaces:**
- **`AppCaller` and `AppAuthService`** (`services/api_key.py`):
  ```python
  @dataclass(frozen=True)
  class AppCaller:
      app: App
      key: ApiKey
  class AppAuthService:
      async def resolve(self, raw_key: str) -> AppCaller
          # InvalidApiKey for unknown, revoked or expired keys and a missing app.
          # Does NOT check is_active.
      async def authenticate(self, raw_key: str) -> App   # unchanged behaviour: resolve() + AppDisabled
  ```
- **Repository additions:**
  - `InstanceRepository.get(instance_id: int) -> Instance | None`;
  - `CatalogueRepository.get_by_model(instance_id: int, model: str) -> CatalogueEntry | None`;
  - `PermissionRepository.has_right(key_id: int, entry_id: int, right: Right) -> bool`, which looks up `stored_method(right)`.
- **`GatewayDenied(Forbidden)`** in `domain/errors.py`, built with a message.
- **`GatewayService`** (`services/gateway.py`):
  ```python
  class GatewayService:
      def __init__(self, instances: InstanceRepository, catalogue: CatalogueRepository,
                   permissions: PermissionRepository, odoo: OdooClientFactory): ...
      async def authorize(self, caller: AppCaller, model: str, method: str) -> Instance
      async def call(self, caller: AppCaller, model: str, method: str, ids: list[int] | None,
                     params: dict[str, Any], context: dict[str, Any] | None) -> Any
  ```
- **`authorize` checks, in this order** (spec §5.4). Each failure raises the error below, and the messages are exact **[plan's call]**:
  1. `not caller.app.is_active` → `AppDisabled()`.
  2. The instance is missing → `InvalidApiKey()`.
  3. The model is missing from the catalogue or unavailable → `GatewayDenied(f"Model {model} is not available through the middleware")`.
  4. The model is not allowed → `GatewayDenied(f"Model {model} is not enabled for apps on this instance")`. The owner asked on 2026-11-16 for this cleaner message, in place of their first wording.
  5. `right_for_method(method)` is None → `GatewayDenied(f"Method {method} is not allowed through the middleware")`.
  6. The key lacks the right → `GatewayDenied(f"API key lacks the '{right}' right on model {model}")`.
- **`call`** runs `authorize`, then `catalogue.release_connection()` (no DB transaction stays open during the Odoo call), then `odoo.for_instance(instance).call(...)`. Odoo errors propagate unchanged.

- [ ] **Step 1: Write the failing tests** (`tests/test_gateway_service.py`, through the services on a real DB session; `fake_odoo` stands in for Odoo)

Setup: an instance with P (allowed), S (not allowed) and U (allowed but unavailable); app A1 with key K holding `read` on P and U.

- `test_authorize_order`, one case per check:
  1. disabled app → `AppDisabled`;
  2. unknown model `x.y` → `GatewayDenied` "Model x.y is not available…";
  3. U → "not available";
  4. S → "Model sale.order is not enabled for apps on this instance";
  5. `action_confirm` on P → "Method action_confirm is not allowed…";
  6. `write` on P → "API key lacks the 'write' right on model res.partner".
- `test_authorized_call_reaches_odoo`: `search_read` on P returns `fake_odoo.call_result`, and `fake_odoo.calls == [("res.partner", "search_read", None, {"domain": []}, None)]`.
- `test_refused_call_never_reaches_odoo`: after the 6 refusals, `fake_odoo.calls == []`.
- `test_resolve_keeps_disabled_app`: `resolve` returns the caller for a disabled app, while `authenticate` raises `AppDisabled`. Revoked and expired keys → `InvalidApiKey` from both.

`FakeOdoo` (in `tests/conftest.py`) gains:
- `call_result: Any = None` and `call_error: OdooError | None = None`;
- `calls: list[tuple]`, recording `(model, method, ids, params, context)`.

All three are reset per test.

- [ ] **Step 2: Run them to see them fail**

Run: `uv run pytest tests/test_gateway_service.py -v`. Expected: import errors.

- [ ] **Step 3: Implement**

- [ ] **Step 4: Run all the tests**

Run: `uv run pytest -v`. Expected: all pass.

- [ ] **Step 5: Commit**

`git commit -m "feat: authorize app calls against the allow-list and key rights"`

---

### Task 4: The JSON-2 endpoint

**Files:**
- Create: `src/routes/apps/json2.py`; modify `src/main.py` (`include_router`)
- Test: `tests/test_json2_endpoint.py`

**Interfaces:**
- Consumes: `AppAuthService.resolve`, `GatewayService.call` and `GatewayDenied` (Task 3).
- **Route.** `POST /json/2/{model}/{method}`, tag `json2`.
  - The route reads the `X-API-Key` header itself, through `Request.headers`, so that a missing key is also rendered in the JSON-2 shape.
  - It reads the body with `await request.body()` and parses it with `json.loads`.
- **Body rules.** Each of these → 422:
  - an empty body is `{}`;
  - a body that is not a JSON object → message `"Body must be a JSON object"`;
  - `ids` present but not a list of `int` (bool excluded, each item checked with `type(x) is int`) → `"ids must be a list of integers"`;
  - `context` present but not an object → `"context must be an object"`.

  Every other key is a named parameter.
- **Success.** 200 with `jsonable_encoder(result)`.
- **Errors**, always `JSONResponse(status, {"name", "message", "arguments": [message], "context": {}})`, exactly per the spec §5.4 table:

  | Exception | Status | `name` |
  |---|---|---|
  | `InvalidApiKey`, including a missing header | 401 | `apik_middleware.InvalidApiKey` |
  | `AppDisabled` | 403 | `apik_middleware.AppDisabled` |
  | `GatewayDenied` | 403 | `apik_middleware.AccessDenied` |
  | body errors | 422 | `apik_middleware.ValidationError` |
  | `OdooCallError` | `exc.status` | `exc.name`, with `arguments` = `exc.arguments or [message]` and `context` = `exc.context or {}` |
  | `OdooUnreachable` | 502 | `apik_middleware.OdooUnreachable` |
  | `OdooTimeout` | 504 | `apik_middleware.OdooTimeout` |
  | `InstanceMisconfigured` | 502 | `apik_middleware.InstanceMisconfigured` |
  | `OdooAuthFailed` | 502 | `apik_middleware.InstanceAuthFailed` |

- **Lot 5 hook.** Structure the handler so that one `finally` (or one wrapper) knows, for every outcome: the resolved caller (or None), status, model, method, ids, params, the raw request body, the response body bytes, and the start time. Lot 5 adds logging there.

- [ ] **Step 1: Write the failing tests** (`tests/test_json2_endpoint.py`, with the Task 3 setup through the API)

- `test_success_relays_result`: `fake_odoo.call_result = [{"id": 1, "name": "A"}]`, then `POST /json/2/res.partner/search_read` with `{"domain": [], "fields": ["name"]}` and header `X-API-Key` → 200 and the same JSON.
- `test_ids_and_context_split`: the body `{"ids": [1, 2], "context": {"lang": "fr_FR"}, "fields": ["name"]}` reaches `fake_odoo.calls[-1]` as `ids=[1, 2]`, `params={"fields": ["name"]}`, `context={"lang": "fr_FR"}`.
- `test_bad_bodies` (Review Focus 1), parametrised over:
  - the raw body `[1]` (a JSON array);
  - `"not json"`;
  - `{"ids": [true, 1]}`, `{"ids": "1"}`, `{"ids": [1.5]}`, `{"ids": [null]}`;
  - `{"context": []}`.

  Each gives 422 with `name == "apik_middleware.ValidationError"`, and `fake_odoo.calls == []`.
- `test_unknown_names_refused` (Review Focus 2): `RES.PARTNER/search_read`, `res.partner.x/search_read` and `res.partner/__init__` each give 403 `apik_middleware.AccessDenied`, and `fake_odoo.calls == []`.
- `test_error_shapes`, parametrised over every row of the table above:
  - each 401, 403, 422 and 502 body has exactly the keys `{"name", "message", "arguments", "context"}`;
  - the missing-header case is 401 `apik_middleware.InvalidApiKey`;
  - `fake_odoo.call_error = OdooCallError(404, "odoo.exceptions.MissingError", "Record does not exist")` → 404, with that name;
  - the response never contains a `"detail"` key.
- `test_non_json_native_result` (Review Focus 3): `fake_odoo.call_result = {"when": datetime(2026, 11, 16, 12, 0), "raw": b"ab"}` → 200, `"when"` an ISO string, no 500.

- [ ] **Step 2: Run them to see them fail**

Run: `uv run pytest tests/test_json2_endpoint.py -v`. Expected: 404 on the missing route.

- [ ] **Step 3: Implement**

- [ ] **Step 4: Run all the tests**

Run: `uv run pytest -v`. Expected: all pass.

- [ ] **Step 5: Commit**

`git commit -m "feat: JSON-2 endpoint for apps with JSON-2 error shapes"`

---

### Task 5: Log storage (Lot 5 schema)

**Files:**
- Create: `migrations/versions/2026_11_16_1800-<rev>_call_logs.py` (down_revision `1e6ee80345af`)
- Create: `src/adapters/sqlalchemy/models/call_log.py` (registered in `models/__init__.py`)
- Modify: `src/adapters/sqlalchemy/models/app.py`, `src/domain/app.py`, `src/adapters/sqlalchemy/instance.py`, `src/schemas/instances/app.py` (`debug_until`)
- Create: `src/adapters/sqlalchemy/partitions.py`
- Modify: `src/config/settings.py`; `tests/conftest.py` (`TABLES` gains `call_logs`, `call_log_payloads`)
- Test: `tests/test_call_log_storage.py`

**Interfaces:**
- **DB**, exactly per spec §5.5 "Storage" and the field table.
  - `call_logs`:
    - `id` bigint identity;
    - `created_at` timestamptz;
    - `instance_id` FK `instances.id` `ON DELETE CASCADE`;
    - `app_id` and `api_key_id` integers **without** FKs;
    - `app_name`, `key_prefix`, `model`, `method` (text);
    - `status` int;
    - `duration_ms` int;
    - `ids_count` int null;
    - `param_names` `text[]` null;
    - `request_bytes` and `response_bytes` int;
    - `error_name` and `error_message` text null;
    - `has_payload` bool, default false;
    - `search_text` text `GENERATED ALWAYS AS (lower(model || ' ' || method || ' ' || app_name || ' ' || coalesce(error_name, '') || ' ' || coalesce(error_message, ''))) STORED`.
  - The table is `PARTITION BY RANGE (created_at)`, with primary key `(created_at, id)`.
  - Indexes:
    - `(instance_id, created_at DESC)`;
    - `(app_id, created_at DESC)`;
    - `(id)`;
    - GIN `search_text gin_trgm_ops`.
  - `call_log_payloads`:
    - `log_id` bigint primary key;
    - `created_at` timestamptz indexed;
    - `request_body` and `response_body`, both `EncryptedString` with no length;
    - `request_truncated` and `response_truncated` bool.
  - `apps.debug_until` timestamptz null.
  - The migration starts with `CREATE EXTENSION IF NOT EXISTS pg_trgm`, then creates the partitions of the current month and the next 2 months (UTC). The DDL is hand-written: autogenerate does not handle partitioning.
- **Partition helpers** (`adapters/sqlalchemy/partitions.py`):
  ```python
  def partition_name(month: date) -> str                      # "call_logs_2026_11"
  async def ensure_partitions(conn, first_month: date, last_month: date) -> list[str]   # CREATE TABLE IF NOT EXISTS ... PARTITION OF call_logs FOR VALUES FROM (month start UTC) TO (next month start UTC); returns names created
  async def list_partitions(conn) -> list[tuple[str, date]]
  ```
- **Settings:** `log_retention_days: int = Field(default=180, gt=0)` and `log_payload_retention_days: int = Field(default=7, gt=0)`.
- **App:** `App` and `AppResponse` gain `debug_until: datetime | None`.

- [ ] **Step 1: Write the failing tests** (`tests/test_call_log_storage.py`)

- `test_partitions_exist_for_now`: `list_partitions` includes the current month.
- `test_ensure_partitions_is_idempotent`:
  - for 2027-01..2027-03, the first call creates 3 partitions and the second creates 0;
  - an insert dated 2027-02-10 lands in `call_logs_2027_02`.
- `test_search_text_generated`: inserting `model="res.partner"`, `method="write"`, `app_name="Shop"`, `error_message="Bad Value"` gives `search_text` containing `"res.partner write shop"` and `"bad value"`.
- `test_payload_encrypted_at_rest`: a payload row with `request_body='{"a": 1}'` reads back decrypted through the ORM, while the raw SQL value is not `'{"a": 1}'`.
- `test_app_debug_until_null_by_default`: `GET .../apps/{id}` has `debug_until: null`.

- [ ] **Step 2: Run them to see them fail**

Run: `uv run pytest tests/test_call_log_storage.py -v`. Expected: missing relation errors.

- [ ] **Step 3: Implement and migrate**

Run: `uv run python -m alembic upgrade head`. Also check that `downgrade -1` and then `upgrade head` both succeed.

- [ ] **Step 4: Run all the tests**

Run: `uv run pytest -v`. Expected: all pass.

- [ ] **Step 5: Commit**

`git commit -m "feat: partitioned call_logs table and encrypted debug payloads"`

---

### Task 6: Recording calls

**Files:**
- Create: `src/domain/call_log.py`
- Create: `src/adapters/sqlalchemy/call_log.py` (the `add` part)
- Create: `src/services/call_recorder.py`
- Modify: `src/routes/apps/json2.py` (the Task 4 hook) and `src/main.py` (lifespan: `app.state.call_recorder`)
- Test: `tests/test_call_recording.py`

**Interfaces:**
- **Domain types** (`domain/call_log.py`):
  ```python
  @dataclass
  class CallRecord:
      created_at: datetime; instance_id: int; app_id: int; api_key_id: int; app_name: str; key_prefix: str
      model: str; method: str; status: int; duration_ms: int; ids_count: int | None; param_names: list[str] | None
      request_bytes: int; response_bytes: int; error_name: str | None; error_message: str | None
  @dataclass
  class CallPayload:
      request_body: str; response_body: str; request_truncated: bool; response_truncated: bool
  ERROR_MESSAGE_MAX = 500
  PAYLOAD_MAX_BYTES = 1024 * 1024
  def truncate_body(raw: bytes) -> tuple[str, bool]   # utf-8 decode with errors="replace", cut at PAYLOAD_MAX_BYTES
  ```
- **Repository:** `CallLogRepository.add(record: CallRecord, payload: CallPayload | None) -> int` inserts the entry and, when there is a payload, the payload row with `has_payload=True`, in one transaction.
- **Recorder:** `CallRecorder(session_factory)` with `async def record(record, payload) -> None`.
  - It opens its **own** session.
  - It catches every exception and logs `"call log write failed"` with the exception class only. It never logs bodies.
- **Route wiring** (spec §5.5 "What is logged"):
  - Log only when a caller was resolved, disabled app included. A missing or invalid key → no log.
  - Schedule `recorder.record` with FastAPI `BackgroundTasks`, so it runs after the response.
  - `ids_count`, `param_names` (sorted keys except `ids` and `context`) and the sizes come from the parsed body. A body that is not valid JSON gives `ids_count=None` and `param_names=None`.
  - `error_name` and `error_message` are the JSON-2 error's `name` and `message[:500]`, set for any non-2xx status.
  - A payload is captured only when `app.debug_until is not None and now < app.debug_until`. It holds the raw request body as received and the response body as returned.

- [ ] **Step 1: Write the failing tests** (`tests/test_call_recording.py`, through `/json/2` with `fake_odoo`, then reading `call_logs` directly)

- `test_success_logged`: one entry with:
  - `status=200`;
  - `model="res.partner"` and `method="search_read"`;
  - `param_names=["domain", "fields"]` and `ids_count=None`;
  - `request_bytes == len(body)`;
  - `has_payload False`;
  - `app_name` and `key_prefix` copied from the app and key.
- `test_refusals_logged`: a 403 for a missing right, then a 422 with `ids=[true]` → two entries with those statuses, and the second has `ids_count None`.
- `test_disabled_app_logged`: one entry with 403 and `error_name="apik_middleware.AppDisabled"`.
- `test_invalid_key_not_logged`: a missing key and a wrong key → zero entries.
- `test_odoo_error_logged`: `OdooCallError(422, "odoo.exceptions.ValidationError", "x" * 800)` → `error_message` has length 500.
- `test_debug_payload_window` (Review Focus 4):
  - with `debug_until = now + 1 h`, the call has `has_payload True`, and the payload equals the request and the response bodies;
  - with `debug_until = now - 1 s`, `has_payload False` and there is no payload row.
- `test_large_body_truncated`: under debug, a 1.5 MB request gives `request_truncated True`, with stored length ≤ 1 MB.
- `test_log_failure_does_not_change_response`: the recorder's repository is monkeypatched to raise → the response is still 200 with the result, and the warning is logged without the body.

- [ ] **Step 2: Run them to see them fail**

Run: `uv run pytest tests/test_call_recording.py -v`.

- [ ] **Step 3: Implement**

- [ ] **Step 4: Run all the tests**

Run: `uv run pytest -v`. Expected: all pass.

- [ ] **Step 5: Commit**

`git commit -m "feat: log every gateway call, with bodies during an app's debug window"`

---

### Task 7: Debug mode switch

**Files:**
- Modify: `src/services/instance.py` (`AppService.set_debug`), `src/routes/users/instances.py`, `src/schemas/instances/app.py` (`AppDebugUpdate`)
- Test: `tests/test_app_debug_api.py`

**Interfaces:**
- `DEBUG_WINDOW = timedelta(hours=24)`, in `domain/app.py`.
- `AppService.set_debug(user, instance_id, app_id, enabled: bool) -> App` is admin only (`access.admin_instance`). It sets `debug_until = now + DEBUG_WINDOW`, or `None` when disabling.
- Route: `PUT /instances/{instance_id}/apps/{app_id}/debug`.
  - Body: `AppDebugUpdate(RequestModel)` with `enabled: bool`.
  - Response: `AppResponse`, with `debug_until` rendered in `APP_TIMEZONE`.

- [ ] **Step 1: Write the failing tests**

- `test_admin_enables_debug_for_24h`: `debug_until` is between now + 23 h 59 min and now + 24 h 01 min.
- `test_disable_clears`: `enabled false` → `debug_until null`.
- `test_member_403_stranger_404`.
- `test_debug_enables_payload_capture`: after enabling, a `/json/2` call stores a payload. This is end to end with Task 6.

- [ ] **Step 2: Run them to see them fail**

- [ ] **Step 3: Implement**

- [ ] **Step 4: Run all the tests**

Run: `uv run pytest -v`. Expected: all pass.

- [ ] **Step 5: Commit**

`git commit -m "feat: per-app 24 h debug window"`

---

### Task 8: Log maintenance job

**Files:**
- Create: `src/services/log_maintenance.py`
- Modify: `src/main.py` (lifespan: start and cancel the loop)
- Test: `tests/test_log_maintenance.py`

**Interfaces:**
- Maintenance entry point:
  ```python
  @dataclass
  class MaintenanceResult: skipped: bool; created: list[str]; dropped: list[str]; rows_deleted: int; payloads_deleted: int
  LOG_MAINTENANCE_LOCK = 0x61706B6C
  async def run_log_maintenance(session_factory, settings: Settings, now: datetime) -> MaintenanceResult
  async def log_maintenance_loop(session_factory, settings: Settings) -> None   # run now, then every 24 h; exceptions logged, loop continues
  ```
- `run_log_maintenance` runs in one transaction:
  1. `pg_try_advisory_xact_lock(LOG_MAINTENANCE_LOCK)`. When it is not obtained, return `skipped=True` and do nothing.
  2. Ensure the partitions of the current month and the next 2.
  3. Drop the partitions whose whole range is older than `now - log_retention_days`.
  4. Delete the rows older than the limit in the partition that straddles it.
  5. Delete the `call_log_payloads` older than `now - log_payload_retention_days`, and set `has_payload=False` on their entries.
- The lifespan starts the loop with `asyncio.create_task` and cancels it on shutdown. The test client's lifespan runs it too, which is harmless.

- [ ] **Step 1: Write the failing tests** (`tests/test_log_maintenance.py`, with entries inserted directly)

- `test_creates_partitions_ahead`: `now = 2027-05-15` → the created partitions include `call_logs_2027_05`, `_06` and `_07`.
- `test_retention_is_exact_to_the_day`:
  - insert entries at `now - 200 d`, `now - 181 d`, `now - 179 d` and `now`;
  - the result drops the fully expired partitions and deletes the `181 d` row;
  - the `179 d` and `now` rows remain.
- `test_payloads_purged_after_7_days`: a payload at `now - 8 d` is deleted and its entry gets `has_payload False`; a payload at `now - 6 d` remains.
- `test_second_runner_skips`: while one session holds the advisory lock, `run_log_maintenance` returns `skipped=True`.

- [ ] **Step 2: Run them to see them fail**

- [ ] **Step 3: Implement**

- [ ] **Step 4: Run all the tests**

Run: `uv run pytest -v`. Expected: all pass.

- [ ] **Step 5: Commit**

`git commit -m "feat: daily log maintenance (partitions ahead, retention, payload purge)"`

---

### Task 9: Logs API (browse, detail, export)

**Files:**
- Modify: `src/domain/call_log.py` and `src/adapters/sqlalchemy/call_log.py` (queries)
- Create: `src/services/call_logs.py`, `src/schemas/instances/call_log.py` and `src/routes/users/logs.py`; modify `src/main.py` and `src/services/__init__.py`
- Test: `tests/test_logs_api.py`

**Interfaces:**
- **Filters and paging types** (`domain/call_log.py`):
  ```python
  @dataclass
  class LogFilters:
      instance_id: int; date_from: datetime; date_to: datetime
      app_ids: list[int] | None = None      # member restriction, set by the service
      app_id: int | None = None; api_key_id: int | None = None; model: str | None = None; method: str | None = None
      outcome: Literal["success", "error"] | None = None; status: int | None = None; q: str | None = None
  @dataclass
  class CallLogEntry(CallRecord): id: int; has_payload: bool; payload: CallPayload | None = None
  @dataclass
  class LogPage: items: list[CallLogEntry]; next_cursor: str | None; count: int; count_capped: bool
  ```
- **Repository:**
  - `search(filters, cursor: str | None, limit: int = 50) -> LogPage`:
    - newest first, keyset on `(created_at, id)`;
    - the cursor is opaque (urlsafe base64 of `"<iso created_at>|<id>"`), and a malformed cursor → 422 (`Unprocessable`, field `cursor`);
    - `count` is computed with `LIMIT 10001`, and `count_capped` is true when more than 10 000 entries match.
  - `get(instance_id, log_id) -> CallLogEntry | None`, payload included.
  - `stream(filters) -> AsyncIterator[CallLogEntry]`, read with a server-side cursor (`stream_scalars` / `yield_per(1000)`).
- **`q` matching:** `search_text LIKE '%' || :q || '%' ESCAPE '\'`. `q` is lower-cased, and `\`, `%` and `_` are escaped.
- **Outcome:** `success` means `status < 300`, `error` means `status >= 300`.
- **Service** (`CallLogService`):
  - admins see everything;
  - a member gets `app_ids` = the apps they are a member of;
  - a stranger gets 404;
  - `get`: a member asking for an entry of another app → 404, and the payload is set to None for members.
- **Routes:**

  | Route | Behaviour |
  |---|---|
  | `GET /instances/{id}/logs` | query params `app_id`, `api_key_id`, `model`, `method`, `outcome`, `status`, `from`, `to` (aware datetimes; defaults `to=now`, `from=to-7 d`), `q`, `cursor`; returns `{items, next_cursor, count, count_capped}` |
  | `GET /instances/{id}/logs/{log_id}` | one entry; `request_body`, `response_body`, `request_truncated` and `response_truncated` for admins when kept |
  | `GET /instances/{id}/logs/export` | same filters; `StreamingResponse`, `text/csv`, with `Content-Disposition: attachment; filename="logs-<instance_id>-<from date>-<to date>.csv"` |

  - Datetimes are rendered in `APP_TIMEZONE`.
  - Declare the export route **before** `/{log_id}`.
- **CSV columns**, in this order **[plan's call]**: `created_at,app_id,app_name,key_prefix,model,method,status,duration_ms,ids_count,param_names,request_bytes,response_bytes,error_name,error_message`. `param_names` is joined with `;`, and the export never carries bodies.

- [ ] **Step 1: Write the failing tests** (`tests/test_logs_api.py`)

Setup: entries inserted directly for apps A1 and A2. Bob is a member of A1. Carol is a stranger.

- `test_admin_lists_newest_first_with_paging`: 120 entries → page 1 has 50 items, newest first, plus a `next_cursor`. Page 3 has 20 items and no cursor. `count == 120` and `count_capped False`.
- `test_filters`, one assertion per filter: `app_id`, `model`, `method`, `outcome` (`error` → only `status >= 300`), `status`, `from` / `to`.
- `test_quick_search` (Review Focus 5):
  - `q="bad value"` matches the `error_message "Bad Value"`;
  - `q="50%"` matches only the entry whose message contains `"50%"`;
  - `q="_"` matches only entries with a literal underscore.
- `test_member_visibility`:
  - Bob sees only A1 entries;
  - Bob's detail call on an A2 entry → 404;
  - the detail of an A1 entry with a payload has no `request_body` for Bob, and does for the admin;
  - Carol → 404 on all three routes.
- `test_count_capped`: 10 005 entries (bulk insert) → `count == 10000` and `count_capped True`.
- `test_export_csv`:
  - the header row is exactly the column list above;
  - 3 data rows for 3 entries;
  - `content-type` starts with `text/csv`;
  - no body text appears even when payloads exist.
- `test_bad_cursor_422`.

- [ ] **Step 2: Run them to see them fail**

- [ ] **Step 3: Implement**

- [ ] **Step 4: Run all the tests**

Run: `uv run pytest -v`. Expected: all pass.

- [ ] **Step 5: Commit**

`git commit -m "feat: browse, search and export call logs"`

---

### Task 10: UI — Logs tab and entry detail

**Files:**
- Modify: `web/src/api/types.ts` (`CallLog`, `CallLogDetail`, `LogPage`, `LogFilters`) and `web/src/api/instances.ts` (`logsApi.list`, `logsApi.get`, `logsApi.export`)
- Create: `web/src/components/LogsPanel.vue` and `web/src/components/LogDetailDrawer.vue`
- Modify: `web/src/views/InstanceDetailView.vue` (Tab `logs`, after Models, for both roles)

**Interfaces:**
- Consumes: the Task 9 routes.
- `logsApi.export` fetches the CSV with the bearer token and saves it through an object URL, using the filename from `Content-Disposition`.
- `?tab=logs&app=<id>` opens the tab with the app filter preset. Task 11 uses it.

- [ ] **Step 1: `LogsPanel.vue`**

- **Filter bar:**
  - an App select (the instance's visible apps);
  - a Model text field;
  - a Status select: All, Success, Error;
  - a period select with presets: Last hour, Last 24 hours, Last 7 days (the default), Last 30 days, and Custom (a DatePicker range);
  - a search field, debounced by 300 ms;
  - an "Export CSV" button.
- **Table columns:**
  - Time (`formatDateTime`);
  - App;
  - Key (prefix, in mono);
  - Model;
  - Method;
  - Status, as a Tag: success < 300, warn 4xx, danger ≥ 500;
  - Duration (`… ms`, or `—` when there is no Odoo call).
- **Paging:** a "Load more" button follows `next_cursor`.
- **Count:** the header shows `N results`, or `10 000+ results` when `count_capped`.
- **Detail:** a row click opens the detail drawer.

- [ ] **Step 2: `LogDetailDrawer.vue`**

- A PrimeVue `Drawer` on the right, listing every field.
- For admins, when bodies are present: "Request body" and "Response body" in `<pre>` blocks, each with a copy button. "(truncated at 1 MB)" is shown when truncated.

- [ ] **Step 3: Verify**

Run (from `web/`): `npm run type-check && npm run lint && npm run build-only`. Expected: no errors.

---

### Task 11: UI — app debug switch and logs link

**Files:**
- Modify: `web/src/api/types.ts` (`App.debug_until: string | null`), `web/src/api/instances.ts` (`appsApi.setDebug(instanceId, appId, enabled)`), and `web/src/views/AppDetailView.vue`

- [ ] **Step 1: Debug switch (admin) and Logs link (all roles)**

- **Debug switch:** a "Debug" ToggleSwitch with:
  - while on: `Debug until ${formatDateTime(debug_until)}`;
  - the help text `While debug is on, the request and response bodies of this app are kept for 7 days and visible to instance admins only.`;
  - turning it on asks `confirmAction` with that same text.
- **Logs link:** a "Logs" button that navigates to the instance page with `?tab=logs&app=<appId>`.

- [ ] **Step 2: Verify**

Run (from `web/`): `npm run type-check && npm run lint && npm run build-only`. Expected: no errors.

---

### Task 12: End-to-end check against the local Odoo instances (no commit)

**Files:** a throwaway script in the session scratchpad.

Requires the `odoo-test/` instances running on ports 8018 and 8019, with their `mw_test` databases and the temporary keys from the 2026-11-16 verification.

- [ ] **Step 1: Run the app in-process with real Odoo access**

The script runs the FastAPI app through `httpx.ASGITransport` with lifespan. It sets `APP_ODOO_ALLOWED_HOSTS=localhost,127.0.0.0/8` and uses the real client factory, not the fake. It then:
1. creates one instance per test Odoo;
2. syncs it;
3. allows `res.partner`;
4. creates an app and a key with `read` on `res.partner`;
5. calls `POST /json/2/res.partner/search_read` and `POST /json/2/res.partner/write`.

Expected:
- `search_read` returns 200 with partners on both instances;
- `write` returns 403 `"API key lacks the 'write' right on model res.partner"`;
- after granting `write`, `write` succeeds on both instances. On Odoo 18 this proves the positional `vals`;
- the logs list shows the calls;
- with debug on, the bodies are kept.

- [ ] **Step 2: Record the outcome in the ledger.** Delete the created test instances from the middleware DB afterwards.
